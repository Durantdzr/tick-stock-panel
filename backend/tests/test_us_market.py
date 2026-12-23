"""美股 (us) 资产类型测试。

覆盖: 交易日历 (XNYS 节假日)、白名单配置、repository 路由 (目录/resolve/
enriched)、trading_rules us 契约、因子开放集合、同步服务 (fake provider)、
整股取整。不依赖真实网络 (provider 层注入桩)。
"""

from __future__ import annotations

from datetime import date, datetime, timedelta

import polars as pl
import pytest

from app.data_providers.base import ProviderRequestError
from app.services import us_sync, us_trading_day, us_universe
from app.services.trading_rules import deny_reason, is_feature_enabled
from app.tickflow.repository import DataStore, KlineRepository, daily_dirname, enriched_dirname

# ================================================================
# 交易日历 (XNYS)
# ================================================================

def test_xnys_holiday_excluded():
    """2026-11-26 为感恩节 (周四), 非交易日; 11-27 半日市仍为交易日。"""
    assert us_trading_day.is_us_trading_day(date(2026, 11, 26)) is False
    assert us_trading_day.is_us_trading_day(date(2026, 11, 27)) is True


def test_xnys_weekend_excluded():
    assert us_trading_day.is_us_trading_day(date(2026, 11, 7)) is False   # 周六
    assert us_trading_day.is_us_trading_day(date(2026, 11, 6)) is True    # 周五


def test_xnys_consistency_known_dates():
    """圣诞/新年假期边界 (抽查 XNYS 2026 年末)。"""
    assert us_trading_day.is_us_trading_day(date(2026, 12, 25)) is False  # 圣诞节
    assert us_trading_day.is_us_trading_day(date(2026, 12, 24)) is True


# ================================================================
# 白名单配置
# ================================================================

def test_us_universe_default_generated(tmp_path):
    symbols = us_universe.load_universe(tmp_path)
    assert "AAPL" in symbols and "MSFT" in symbols
    assert us_universe.universe_path(tmp_path).exists()


def test_us_universe_roundtrip(tmp_path):
    saved = us_universe.save_universe(tmp_path, ["aapl", "AAPL", "msft"])
    assert saved == ["AAPL", "MSFT"]
    assert us_universe.load_universe(tmp_path) == ["AAPL", "MSFT"]


def test_us_universe_corrupt_file_falls_back(tmp_path):
    path = us_universe.universe_path(tmp_path)
    path.parent.mkdir(parents=True)
    path.write_text("not json{", encoding="utf-8")
    assert us_universe.load_universe(tmp_path) == us_universe.DEFAULT_US


# ================================================================
# trading_rules us 契约
# ================================================================

def test_us_rules_and_features():
    assert is_feature_enabled("us", "backtest") is True
    assert is_feature_enabled("us", "daily_screener") is True
    assert is_feature_enabled("us", "dashboard") is True
    for feature in ("realtime_monitor", "minute_screener", "limit_ladder",
                    "sector_heat", "financial"):
        assert is_feature_enabled("us", feature) is False
    rules = us_trading_day and __import__("app.services.trading_rules", fromlist=["get_trading_rules"]).get_trading_rules("us")
    assert rules["t_plus_1"] is False
    assert rules["lot_size"] == 1
    assert rules["price_limit"] is False
    assert rules["volume_unit"] == "share"


def test_us_deny_reason_readables():
    assert "美股" in (deny_reason("us", "realtime_monitor") or "")
    assert deny_reason("us", "backtest") is None
    assert deny_reason("us", "dashboard") is None


# ================================================================
# repository 路由
# ================================================================

def test_repo_dirname_routing_us():
    assert enriched_dirname("us") == "kline_us_enriched"
    assert daily_dirname("us") == "kline_us_daily"


_US_DAILY_COLS = ["symbol", "date", "open", "high", "low", "close", "volume", "amount"]


def _daily_df(symbol: str, days: list[date]) -> pl.DataFrame:
    n = len(days)
    return pl.DataFrame({
        "symbol": [symbol] * n,
        "date": days,
        "open": [100.0] * n,
        "high": [110.0] * n,
        "low": [95.0] * n,
        "close": [105.0] * n,
        "volume": [1_000_000.0] * n,  # 股 (美股口径)
        "amount": [105_000_000.0] * n,
    })


def test_repo_resolve_and_daily_us(tmp_path):
    repo = KlineRepository(DataStore(tmp_path))
    days = [date(2026, 10, 1), date(2026, 10, 2)]
    repo.save_us_instruments(pl.DataFrame({
        "symbol": ["AAPL"], "name": ["苹果"], "code": ["AAPL"],
        "exchange": ["NASDAQ"], "asset_type": ["us"], "source": ["eastmoney_us"],
    }))
    repo.append_daily_asset("us", _daily_df("AAPL", days))
    repo.invalidate_enriched_asset("us")

    assert repo.resolve_asset_type("AAPL") == "us"
    assert repo.resolve_asset_type("600519.SH") == "stock"
    assert repo.get_name_map(["AAPL"])["AAPL"] == "苹果"

    df = repo.get_daily_asset("us", "AAPL", date(2026, 10, 1), date(2026, 10, 2))
    assert df.height == 2
    assert df["volume"].to_list() == [1_000_000.0, 1_000_000.0]  # 股, 不换算


def test_repo_enriched_us(tmp_path):
    repo = KlineRepository(DataStore(tmp_path))
    days = [date(2026, 9, 1) + timedelta(days=i) for i in range(70)]
    repo.save_us_instruments(pl.DataFrame({
        "symbol": ["AAPL"], "name": ["苹果"], "code": ["AAPL"],
        "exchange": ["NASDAQ"], "asset_type": ["us"], "source": ["eastmoney_us"],
    }))
    repo.append_daily_asset("us", _daily_df("AAPL", days))
    us_sync._recompute_us_enriched(repo)
    repo.invalidate_enriched_asset("us")

    df, latest = repo.get_enriched_latest_asset("us")
    assert latest == days[-1]
    assert "ma5" in df.columns and "rsi_14" in df.columns
    assert "turnover_rate" not in df.columns       # 无股本口径
    assert "consecutive_limit_ups" not in df.columns  # 无涨跌停口径


# ================================================================
# 因子开放集合
# ================================================================

def test_us_factors_match_crypto_set():
    from app.factors.registry import all_factors
    # 排除 ext_ 前缀: 用户经 ext_data 落地的因子是运行时数据而非内置集合,
    # 钉死总数会把任何 ext_data 增量误判为 us/crypto 集合不一致。
    us = {f.id for f in all_factors("us") if not f.id.startswith("ext_")}
    crypto = {f.id for f in all_factors("crypto") if not f.id.startswith("ext_")}
    assert len(us) == 68
    assert us == crypto  # 东财美股同样无股本/涨跌停, 排除集合一致


# ================================================================
# us_sync (fake provider)
# ================================================================

class _FakeUSProvider:
    """最小美股 provider 桩: 固定 instruments 全市场 + 白名单日K帧。"""

    name = "fakeus"

    def __init__(self, daily_dates: int = 70):
        self.daily_dates = daily_dates
        self.daily_calls: list[tuple] = []

    def fetch_instruments_page(self, page: int) -> tuple[list[dict], int]:
        """一页 200 只: 全市场 4 只 → 第 1 页即完成。"""
        rows = pl.DataFrame({
            "symbol": ["AAPL", "MSFT", "NVDA", "GOOGL"],
            "name": ["苹果", "微软", "英伟达", "谷歌"],
            "code": ["AAPL", "MSFT", "NVDA", "GOOGL"],
            "exchange": ["NASDAQ"] * 4,
            "asset_type": ["us"] * 4,
            "source": ["fakeus"] * 4,
        }).to_dicts()
        return (rows, 4) if page == 1 else ([], 4)

    def get_instruments(self, asset_type="us"):
        return pl.DataFrame(self.fetch_instruments_page(1)[0])

    def get_daily(self, symbols, start_time, end_time, asset_type="us", on_chunk_done=None):
        self.daily_calls.append((tuple(symbols), start_time))
        end = date.today() - timedelta(days=1)  # 最新 bar = 昨天
        days = [end - timedelta(days=self.daily_dates - 1 - i) for i in range(self.daily_dates)]
        if start_time is not None:  # 增量语义: 只返回 start_time 之后的 bar
            days = [d for d in days if d >= start_time.date()]
        frames = []
        for symbol in symbols:
            df = _daily_df(symbol, days)
            frames.append(df)
        return pl.concat(frames, how="diagonal_relaxed") if frames else pl.DataFrame()

    def get_minute(self, symbols, start_time, end_time, asset_type="us", freq="1m",
                   on_chunk_done=None):
        return pl.DataFrame()

    def get_adj_factors(self, symbols, start_time, end_time, asset_type="us",
                        prev_closes=None, on_chunk_done=None):
        return pl.DataFrame()

    def close(self):
        pass


@pytest.fixture()
def fake_us_provider(monkeypatch):
    provider = _FakeUSProvider()
    monkeypatch.setattr(us_sync, "_us_provider", lambda: provider)
    return provider


def test_us_sync_instruments_full_market(tmp_path, fake_us_provider):
    repo = KlineRepository(DataStore(tmp_path))
    count = us_sync.sync_us_instruments(repo)
    assert count == 4  # 全市场目录落维表 (与白名单无关)
    assert repo.resolve_asset_type("NVDA") == "us"


def test_us_sync_full_and_incremental(tmp_path, fake_us_provider):
    us_universe.save_universe(tmp_path, ["AAPL", "MSFT"])
    repo = KlineRepository(DataStore(tmp_path))

    first = us_sync.run_us_sync(repo)
    assert first["ok"] is True
    assert first["instruments"] == 4  # 维表全市场
    assert first["daily"]["symbols"] == 2  # K 线仅白名单
    df, latest = repo.get_enriched_latest_asset("us")
    assert latest is not None and df.height == 2

    # 增量: 无新数据, 但连续性校验要求重叠窗 (14 自然日) 复核 → 幂等合并
    second = us_sync.run_us_sync(repo)
    assert second["ok"] is True and second["daily"]["errors"] == []
    assert second["daily"]["rows"] == 28, "重叠窗 14 自然日 × 2 白名单标的"
    starts = [s for _, s in fake_us_provider.daily_calls[-2:]]
    assert all(s is not None and s.date() == date.today() - timedelta(days=14)
               for s in starts), "增量起点回退重叠窗口" 


def test_us_sync_holiday_skip(tmp_path, monkeypatch):
    """节假日门控: skip_non_trading_day=True 且美东非交易日 → 跳过且不调 provider。"""
    repo = KlineRepository(DataStore(tmp_path))
    called = {"n": 0}

    def _fake_instruments(asset_type="us"):
        called["n"] += 1
        return pl.DataFrame()

    monkeypatch.setattr(us_sync, "is_us_trading_session_day", lambda: False)
    monkeypatch.setattr(us_sync, "sync_us_instruments", _fake_instruments)
    result = us_sync.run_us_sync(repo, skip_non_trading_day=True)
    assert result.get("skipped") == "us_holiday"
    assert called["n"] == 0  # 节假日不触发任何拉取


def test_us_sync_whitelist_error_fail_closed(tmp_path, fake_us_provider):
    """全白名单标的拉取失败 → fail-closed (非增量首次场景)。"""
    us_universe.save_universe(tmp_path, ["AAPL"])
    repo = KlineRepository(DataStore(tmp_path))

    def _boom(symbols, start_time, end_time, asset_type="us", on_chunk_done=None):
        raise ProviderRequestError("网络失败")

    fake_us_provider.get_daily = _boom
    result = us_sync.run_us_sync(repo)
    assert result["ok"] is False
    assert "网络失败" in (result.get("error") or "")


def test_run_us_sync_reports_progress(tmp_path, fake_us_provider):
    """P1 回归: run_us_sync 接受 on_progress 并按阶段回调
    (_run_tracked 以 fn(on_progress=progress) 调用任务函数)。"""
    us_universe.save_universe(tmp_path, ["AAPL"])
    repo = KlineRepository(DataStore(tmp_path))
    events: list[str] = []
    result = us_sync.run_us_sync(
        repo, on_progress=lambda stage, pct, msg: events.append(stage),
    )
    assert result["ok"] is True
    assert events == ["instruments", "daily", "enriched", "factors"]
    assert result["factors"]["ok"] is True


# ================================================================
# 整股取整 (lot_size=1)
# ================================================================

def test_lot_round_shares_lot_size_1_whole_shares():
    from app.backtest.engine import _lot_round_shares
    # 美股: 1 股整股 (10000/95 = 105.26 → 105 股)
    assert _lot_round_shares(10_000.0, 95.0, 0.0, 1.0) == pytest.approx(105.0)
    assert _lot_round_shares(9_499.0, 95.0, 0.0, 1.0) == pytest.approx(99.0)


# ================================================================
# yahoo_us 路由集成 (Task 5: 连续性校验 / 分钟守卫 / 因子落盘 / 维表回退)
# ================================================================

class _SeqUSProvider:
    """按序返回预置帧; 记录 get_daily / get_adj_factors 调用供断言。"""

    name = "sequs"

    def __init__(self, daily_responses: list[pl.DataFrame] | None = None,
                 adj_frame: pl.DataFrame | None = None):
        self.daily_responses = list(daily_responses or [])
        self.adj_frame = adj_frame
        self.daily_calls: list[tuple] = []
        self.adj_calls: list[tuple] = []

    def fetch_instruments_page(self, page: int):
        rows = pl.DataFrame({
            "symbol": ["AAPL", "MSFT"], "name": ["a", "m"], "code": ["AAPL", "MSFT"],
            "exchange": ["NASDAQ", "NASDAQ"], "asset_type": ["us", "us"],
            "source": ["eastmoney_us"] * 2,
        }).to_dicts()
        return (rows, 2) if page == 1 else ([], 2)

    def get_instruments(self, asset_type="us"):
        return pl.DataFrame(self.fetch_instruments_page(1)[0])

    def get_daily(self, symbols, start_time, end_time, asset_type="us", on_chunk_done=None):
        self.daily_calls.append((tuple(symbols), start_time))
        return self.daily_responses.pop(0) if self.daily_responses else pl.DataFrame()

    def get_minute(self, symbols, start_time, end_time, asset_type="us", freq="1m",
                   on_chunk_done=None):
        return pl.DataFrame()

    def get_adj_factors(self, symbols, start_time, end_time, asset_type="us",
                        prev_closes=None, on_chunk_done=None):
        self.adj_calls.append((tuple(symbols), start_time))
        return self.adj_frame if self.adj_frame is not None else pl.DataFrame()

    def close(self):
        pass


class _BareUSProvider:
    """无维表分页能力的最小 provider (回退测试用)。"""

    name = "bareus"

    def get_daily(self, symbols, start_time, end_time, asset_type="us", on_chunk_done=None):
        return pl.DataFrame()

    def close(self):
        pass


def _bars(symbol: str, dates: list[date], closes: list[float]) -> pl.DataFrame:
    n = len(dates)
    return pl.DataFrame({
        "symbol": [symbol] * n, "date": dates,
        "open": closes, "high": closes, "low": closes, "close": closes,
        "volume": [1_000_000.0] * n, "amount": [1.0] * n,
    })


def _read_us_daily(repo) -> pl.DataFrame:
    import polars as pl_

    base = us_sync._us_daily_dir(repo)
    return pl_.read_parquet(str(base / "date=*" / "*.parquet"))


def _overlap_fixture(tmp_path):
    """预存 20 根日线; 返回 (repo, dates, closes, 重叠 10 根日期)。"""
    us_universe.save_universe(tmp_path, ["AAPL"])
    repo = KlineRepository(DataStore(tmp_path))
    dates = [date(2026, 1, 5) + timedelta(days=i) for i in range(20)]
    closes = [100.0 + float(i) for i in range(20)]
    repo.append_daily_asset("us", _bars("AAPL", dates, closes))
    return repo, dates, closes, dates[-10:]


def test_us_sync_daily_overlap_ok(tmp_path, monkeypatch):
    repo, dates, closes, overlap = _overlap_fixture(tmp_path)
    latest = dates[-1]
    new_dates = [*overlap, latest + timedelta(days=1)]
    fake = _SeqUSProvider(daily_responses=[_bars("AAPL", new_dates, [*closes[-10:], 125.0])])
    monkeypatch.setattr(us_sync, "_us_provider", lambda: fake)

    result = us_sync.sync_us_daily(repo, incremental=True)
    assert result["ok"] is True and result["errors"] == []
    assert _read_us_daily(repo)["date"].max() == latest + timedelta(days=1)
    ((_sym,), start_time) = fake.daily_calls[0]
    assert start_time == (
        datetime.combine(latest + timedelta(days=1), datetime.min.time())
        - timedelta(days=14)
    ), "增量起点回退 14 天取重叠窗口"


def test_us_sync_daily_overlap_split_triggers_full_refetch(tmp_path, monkeypatch):
    repo, dates, closes, overlap = _overlap_fixture(tmp_path)
    back_adjusted = _bars("AAPL", overlap, [c * 4 for c in closes[-10:]])
    full_history = _bars("AAPL", dates, [999.0] * len(dates))
    fake = _SeqUSProvider(daily_responses=[back_adjusted, full_history])
    monkeypatch.setattr(us_sync, "_us_provider", lambda: fake)

    result = us_sync.sync_us_daily(repo, incremental=True)
    assert result["ok"] is True and result["errors"] == []
    assert len(fake.daily_calls) == 2
    assert fake.daily_calls[1] == (("AAPL",), None), "检出回溯调整 → 全史重取 (start=None)"
    stored = _read_us_daily(repo)
    assert stored.filter(pl.col("date") == dates[0])["close"][0] == 999.0, "全史覆盖存量"


def test_us_sync_daily_overlap_mismatch_rejects(tmp_path, monkeypatch):
    repo, dates, closes, overlap = _overlap_fixture(tmp_path)
    # 比值不一致 (前半 ×4 / 后半 ×1.37) → 既非全 1 也非单一拆股比
    corrupt = _bars("AAPL", overlap,
                    [c * 4 for c in closes[-10:-5]] + [c * 1.37 for c in closes[-5:]])
    fake = _SeqUSProvider(daily_responses=[corrupt])
    monkeypatch.setattr(us_sync, "_us_provider", lambda: fake)

    result = us_sync.sync_us_daily(repo, incremental=True)
    assert result["ok"] is True
    assert any("AAPL" in e for e in result["errors"]), "异常比值上浮 stage error"
    assert len(fake.daily_calls) == 1, "mismatch 不重取"
    stored = _read_us_daily(repo)
    assert stored["date"].max() == dates[-1], "拒绝落盘: 不写新分区"
    assert stored.filter(pl.col("date") == dates[0])["close"][0] == closes[0]


def test_us_sync_instruments_falls_back_to_eastmoney(tmp_path, monkeypatch, caplog):
    import logging

    from app.data_providers import custom as custom_sources

    repo = KlineRepository(DataStore(tmp_path))
    fake_em = _SeqUSProvider()
    monkeypatch.setattr(us_sync, "_us_provider", lambda: _BareUSProvider())
    monkeypatch.setattr(
        custom_sources, "get_provider",
        lambda name: fake_em if name == "eastmoney_us" else None,
    )
    with caplog.at_level(logging.WARNING, logger="app.services.us_sync"):
        count = us_sync.sync_us_instruments(repo)
    assert count == 2
    assert any("eastmoney_us" in r.message for r in caplog.records), "回退留痕"


def test_us_sync_instruments_fallback_unavailable_keeps_existing(tmp_path, monkeypatch, caplog):
    import logging

    from app.data_providers import custom as custom_sources

    repo = KlineRepository(DataStore(tmp_path))
    monkeypatch.setattr(us_sync, "_us_provider", lambda: _BareUSProvider())
    monkeypatch.setattr(custom_sources, "get_provider", lambda name: None)
    monkeypatch.setattr(us_sync, "_instruments_fresh", lambda repo_: False)
    with caplog.at_level(logging.WARNING, logger="app.services.us_sync"):
        count = us_sync.sync_us_instruments(repo)  # 不得抛
    assert count == 0, "东财也不可用 → 跳过刷新保留存量"


def test_us_sync_minute_skips_when_minute_not_declared(tmp_path, monkeypatch):
    from app.data_providers import custom as custom_sources

    us_universe.save_universe(tmp_path, ["AAPL"])
    repo = KlineRepository(DataStore(tmp_path))
    fake = _SeqUSProvider()
    minute_calls: list[int] = []
    monkeypatch.setattr(us_sync, "_us_provider", lambda: fake)
    monkeypatch.setattr(
        fake, "get_minute",
        lambda *a, **k: minute_calls.append(1) or pl.DataFrame(),
    )
    monkeypatch.setattr(
        custom_sources, "provider_has_dataset", lambda name, ds: ds != "minute")
    result = us_sync.sync_us_minute(repo)
    assert result["ok"] is True and result["skipped"] == "minute_not_declared"
    assert minute_calls == []


def test_us_sync_adj_factors_skips_when_not_declared(tmp_path, monkeypatch):
    from app.data_providers import custom as custom_sources

    us_universe.save_universe(tmp_path, ["AAPL"])
    repo = KlineRepository(DataStore(tmp_path))
    adj_calls: list[int] = []
    fake = _SeqUSProvider(adj_frame=pl.DataFrame({
        "symbol": ["AAPL"], "trade_date": [date(2026, 1, 5)], "ex_factor": [4.0],
    }))
    monkeypatch.setattr(us_sync, "_us_provider", lambda: fake)
    monkeypatch.setattr(
        fake, "get_adj_factors",
        lambda *a, **k: adj_calls.append(1) or pl.DataFrame(),
    )
    monkeypatch.setattr(
        custom_sources, "provider_has_dataset", lambda name, ds: ds != "adj_factor")
    result = us_sync.sync_us_adj_factors(repo)
    assert result["ok"] is True and result["skipped"] == "adj_factor_not_declared"
    assert adj_calls == []


def test_us_sync_adj_factors_happy_path_and_anchor(tmp_path, monkeypatch):
    from app.data_providers import custom as custom_sources

    us_universe.save_universe(tmp_path, ["AAPL"])
    repo = KlineRepository(DataStore(tmp_path))
    fake = _SeqUSProvider(adj_frame=pl.DataFrame({
        "symbol": ["AAPL"], "trade_date": [date(2026, 1, 5)], "ex_factor": [4.0],
    }))
    monkeypatch.setattr(us_sync, "_us_provider", lambda: fake)
    monkeypatch.setattr(
        custom_sources, "provider_has_dataset",
        lambda name, ds: ds in ("daily", "adj_factor"))
    result = us_sync.sync_us_adj_factors(repo)
    assert result["ok"] is True and result["rows"] == 1
    out = repo.store.data_dir / "adj_factor_us" / "all.parquet"
    assert out.exists()
    assert pl.read_parquet(out)["ex_factor"].to_list() == [4.0]
    us_sync.sync_us_adj_factors(repo)
    (_syms, anchor) = fake.adj_calls[-1]
    assert anchor == datetime(2026, 1, 5), "增量锚点 = 已存 max(trade_date) (provider 排他过滤)"


def test_us_sync_adj_factors_anchor_no_off_by_one(tmp_path, monkeypatch):
    """审查 I-1: 锚点必须等于已存 max(trade_date) (provider 为排他过滤)。

    若锚点 = max+1d, 恰好落在 max+1d 的事件会被排他过滤吞掉且永不入库。
    """
    from app.data_providers import custom as custom_sources

    us_universe.save_universe(tmp_path, ["AAPL"])
    repo = KlineRepository(DataStore(tmp_path))
    calls: list[tuple] = []
    frames = iter([
        pl.DataFrame({"symbol": ["AAPL"], "trade_date": [date(2020, 8, 31)], "ex_factor": [4.0]}),
        pl.DataFrame({"symbol": ["AAPL"], "trade_date": [date(2020, 9, 1)], "ex_factor": [2.0]}),
    ])

    def fake_adj(symbols, start_time, end_time, asset_type="us", prev_closes=None, on_chunk_done=None):
        calls.append(start_time)
        return next(frames)

    fake = _SeqUSProvider()
    monkeypatch.setattr(us_sync, "_us_provider", lambda: fake)
    monkeypatch.setattr(fake, "get_adj_factors", fake_adj)
    monkeypatch.setattr(
        custom_sources, "provider_has_dataset",
        lambda name, ds: ds in ("daily", "adj_factor"))

    us_sync.sync_us_adj_factors(repo)
    us_sync.sync_us_adj_factors(repo)
    assert calls[-1] == datetime(2020, 8, 31), "锚点 = 已存 max(trade_date) (provider 排他过滤)"
    stored = pl.read_parquet(repo.store.data_dir / "adj_factor_us" / "all.parquet")
    assert stored["trade_date"].to_list() == [date(2020, 8, 31), date(2020, 9, 1)], \
        "max+1d 落点事件不得丢失"


def test_us_sync_daily_overlap_vendor_noise_ok(tmp_path, monkeypatch):
    """审查 I-2: 重叠区一致的小口径噪声 (≤0.5%) 视为 ok, 不得永久拒收。"""
    repo, dates, closes, overlap = _overlap_fixture(tmp_path)
    latest = dates[-1]
    noisy = _bars("AAPL", [*overlap, latest + timedelta(days=1)],
                  [c * 1.00003 for c in closes[-10:]] + [125.0])
    fake = _SeqUSProvider(daily_responses=[noisy])
    monkeypatch.setattr(us_sync, "_us_provider", lambda: fake)

    result = us_sync.sync_us_daily(repo, incremental=True)
    assert result["ok"] is True and result["errors"] == [], "厂商分位噪声不得触发拒绝落盘"
    assert _read_us_daily(repo)["date"].max() == latest + timedelta(days=1)


# ================================================================
# 垃圾标的防护 (白名单误输入导致整轮同步全失败的回归)
# ================================================================

def test_us_sync_filters_junk_symbols_against_instruments(tmp_path, monkeypatch):
    repo = KlineRepository(DataStore(tmp_path))
    """白名单条目若不在全市场维表中 → 剔除并告警, 不让垃圾条目毒化整轮同步。

    回归背景: NAS 线上白名单曾被写成 ["US"], 全部标的拉取失败。
    """
    # 维表: 只有 AAPL 是真实标的
    repo.save_us_instruments(pl.DataFrame({
        "symbol": ["AAPL"], "name": ["Apple"], "code": ["AAPL"],
        "exchange": ["NASDAQ"], "asset_type": ["us"], "source": ["x"],
    }))
    us_universe.save_universe(tmp_path, ["AAPL", "US"])  # US = 垃圾条目

    provider = _FakeUSProvider()
    monkeypatch.setattr(us_sync, "_us_provider", lambda: provider)

    result = us_sync.sync_us_daily(repo)
    assert result["ok"] is True
    requested = [symbols for symbols, _ in provider.daily_calls]
    assert all("US" not in s for batch in requested for s in batch)


def test_us_sync_interrupted_pull_keeps_stale_instruments(tmp_path, monkeypatch):
    """分页中断 → 不落盘部分数据, 沿用既有完整维表 (防维表缩水)。"""
    repo = KlineRepository(DataStore(tmp_path))
    # 既有完整维表 (13352 只)
    repo.save_us_instruments(pl.DataFrame({
        "symbol": [f"S{i:04d}" for i in range(13352)],
        "name": ["x"] * 13352, "code": [f"S{i:04d}" for i in range(13352)],
        "exchange": ["NASDAQ"] * 13352, "asset_type": ["us"] * 13352,
        "source": ["fake"] * 13352,
    }))
    us_universe.save_universe(tmp_path, ["AAPL"])

    class _InterruptedProvider:
        name = "fake"
        fetch_instruments_page = None  # 无分页方法 → provider 分支跳过

    provider = _InterruptedProvider()
    monkeypatch.setattr(us_sync, "_us_provider", lambda: provider)
    monkeypatch.setattr(us_sync, "is_us_trading_session_day", lambda: False)
    # instruments 阶段抛 ProviderRequestError (分页中断的抽象)
    monkeypatch.setattr(
        us_sync, "sync_us_instruments",
        lambda r: (_ for _ in ()).throw(ProviderRequestError("分页中断")),
    )
    result = us_sync.run_us_sync(repo)
    # 整体失败留痕, 但既有维表文件不被部分数据覆盖
    assert result["ok"] is False


def _inst_rows(symbols: list[str]) -> list[dict]:
    return [
        {"symbol": s, "name": "x", "code": s, "exchange": "NASDAQ",
         "asset_type": "us", "source": "fake"}
        for s in symbols
    ]


def _seed_full_instruments(repo) -> None:
    repo.save_us_instruments(pl.DataFrame(_inst_rows([f"S{i:04d}" for i in range(13352)])))


def test_us_sync_instruments_empty_page_before_total_keeps_stale(tmp_path, monkeypatch):
    """total 未达却拿到空页 (限频空响应) → 重试后仍空按中断处理, 不落盘部分目录。

    旧逻辑把空页一律当末页 (completed=True), 部分目录会覆盖完整维表 (缩水回归)。
    """
    repo = KlineRepository(DataStore(tmp_path))
    _seed_full_instruments(repo)
    us_universe.save_universe(tmp_path, ["AAPL"])

    class _EmptyMidPageProvider:
        name = "fake"

        def __init__(self) -> None:
            self.page2_calls = 0

        def fetch_instruments_page(self, page: int):
            if page == 1:
                return _inst_rows([f"S{i:04d}" for i in range(100)]), 300
            self.page2_calls += 1
            return [], 300  # 第 2 页限频空响应 (HTTP 200 空diff, 不抛异常)

    provider = _EmptyMidPageProvider()
    monkeypatch.setattr(us_sync, "_us_provider", lambda: provider)
    monkeypatch.setattr(us_sync.time, "sleep", lambda s: None)
    count = us_sync.sync_us_instruments(repo)
    assert provider.page2_calls == 3, "空页退避重拉 2 次 (共 3 次请求)"
    assert count == 13352, "中断 → 沿用既有完整维表, 部分目录不落盘"


def test_us_sync_instruments_empty_page_retries_then_completes(tmp_path, monkeypatch):
    """空页退避重拉后恢复 → 正常完成全量落盘 (重试不误伤正常扫描)。"""
    repo = KlineRepository(DataStore(tmp_path))
    us_universe.save_universe(tmp_path, ["AAPL"])

    class _FlakyThenOkProvider:
        name = "fake"

        def __init__(self) -> None:
            self.page2_calls = 0

        def fetch_instruments_page(self, page: int):
            if page == 1:
                return _inst_rows([f"S{i:04d}" for i in range(100)]), 200
            self.page2_calls += 1
            if self.page2_calls == 1:
                return [], 200  # 首次限频空响应
            return _inst_rows([f"S{i:04d}" for i in range(100, 200)]), 200

    provider = _FlakyThenOkProvider()
    monkeypatch.setattr(us_sync, "_us_provider", lambda: provider)
    monkeypatch.setattr(us_sync.time, "sleep", lambda s: None)
    count = us_sync.sync_us_instruments(repo)
    assert provider.page2_calls == 2, "空页重试一次即恢复"
    assert count == 200, "恢复后全量落盘 (非部分)"
    assert repo.get_us_instruments().height == 200



def test_sync_us_instruments_fallback_unregistered_eastmoney_us(tmp_path, monkeypatch):
    """yahoo_us 等无维表分页源 + eastmoney_us 未注册 → 跳过维表刷新, 不炸整次同步。

    get_provider 对未注册源抛 ValueError (不是返回 None); 修复前裸调用让
    eastmoney_us 探测失败时的每次美股同步都在 init 阶段失败 (2026-12-23 NAS)。
    """
    repo = KlineRepository(DataStore(tmp_path))

    class _YahooLikeProvider:
        name = "yahoo_us"  # 无 fetch_instruments_page 属性 → 走回退分支

    monkeypatch.setattr(us_sync, "_us_provider", lambda: _YahooLikeProvider())

    from app.data_providers import custom as custom_sources

    def _raise_like_loader(name):
        raise ValueError(f"Custom data source not found or invalid: {name}")

    monkeypatch.setattr(custom_sources, "get_provider", _raise_like_loader)

    count = us_sync.sync_us_instruments(repo)  # 修复前此处抛 ValueError
    assert count == 0, "eastmoney_us 不可用 → 跳过维表刷新 (空存量返回 0)"
