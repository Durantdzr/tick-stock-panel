"""crypto 概念板块 (DeFi/MEME/L1 等) 测试。

覆盖: 概念映射配置 (默认/清洗/损坏回退)、concept_rank 聚合 (排序/leader/
多概念成员口径)、trading_rules 门禁。
"""

from __future__ import annotations

import pytest

from app.services import crypto_concepts
from app.services.crypto_overview import _concept_rank

# ================================================================
# 概念映射配置
# ================================================================

def test_concepts_default_generated(tmp_path):
    concepts = crypto_concepts.load_concepts(tmp_path)
    assert "DeFi" in concepts and "MEME" in concepts and "L1" in concepts
    assert "BTCUSDT" in concepts["L1"]
    assert crypto_concepts.concepts_path(tmp_path).exists()


def test_concepts_roundtrip_cleaned(tmp_path):
    saved = crypto_concepts.save_concepts(tmp_path, {
        "DeFi": ["ethusdt", "ETHUSDT", "LINKUSDT"],
        "": ["BTCUSDT"],          # 空概念名剔除
        "MEME": ["DOGEUSDT", ""],  # 空成员剔除
    })
    assert saved == {"DeFi": ["ETHUSDT", "LINKUSDT"], "MEME": ["DOGEUSDT"]}


def test_concepts_corrupt_file_falls_back(tmp_path):
    path = crypto_concepts.concepts_path(tmp_path)
    path.parent.mkdir(parents=True)
    path.write_text("not json{", encoding="utf-8")
    assert crypto_concepts.load_concepts(tmp_path) == crypto_concepts.default_concepts()


def test_concepts_empty_after_clean_falls_back(tmp_path):
    crypto_concepts.save_concepts(tmp_path, {"DeFi": []})
    assert crypto_concepts.load_concepts(tmp_path) == crypto_concepts.default_concepts()


def test_concept_of_symbol_reverse_mapping():
    rev = crypto_concepts.concept_of_symbol({"L1": ["BTCUSDT", "ETHUSDT"], "DeFi": ["ETHUSDT"]})
    assert rev == {"BTCUSDT": ["L1"], "ETHUSDT": ["L1", "DeFi"]}


# ================================================================
# concept_rank 聚合
# ================================================================

def _rows():
    return [
        {"symbol": "BTCUSDT", "name": "BTC", "change_pct": 0.01, "amount": 100.0},
        {"symbol": "ETHUSDT", "name": "ETH", "change_pct": 0.05, "amount": 200.0},
        {"symbol": "DOGEUSDT", "name": "DOGE", "change_pct": -0.10, "amount": 50.0},
    ]


def test_concept_rank_aggregation(tmp_path, monkeypatch):
    crypto_concepts.save_concepts(tmp_path, {
        "L1": ["BTCUSDT", "ETHUSDT"],
        "MEME": ["DOGEUSDT", "SOLUSDT"],  # SOLUSDT 不在 rows → 自然落空
    })
    monkeypatch.setattr("app.config.settings", type("S", (), {"data_dir": tmp_path})())

    rank = _concept_rank(_rows(), tmp_path)
    names = [i["name"] for i in rank["leading"]]
    assert names == ["L1", "MEME"]  # L1 均值 +3% > MEME 均值 -10%
    l1 = rank["leading"][0]
    assert l1["count"] == 2
    assert l1["avg_pct"] == pytest.approx(0.03)
    assert l1["up_count"] == 2 and l1["down_count"] == 0
    assert l1["leader"]["symbol"] == "ETHUSDT"
    assert l1["source_field"] is None  # crypto 无 ext 源, 静态行


def test_concept_rank_empty_rows_returns_empty(tmp_path, monkeypatch):
    monkeypatch.setattr("app.config.settings", type("S", (), {"data_dir": tmp_path})())
    assert _concept_rank([], tmp_path) == {"leading": [], "lagging": []}


def test_concept_rank_lagging_takes_bottom(tmp_path, monkeypatch):
    crypto_concepts.save_concepts(tmp_path, {
        "A": ["BTCUSDT"], "B": ["ETHUSDT"], "C": ["DOGEUSDT"],
        "D": ["DOGEUSDT"], "E": ["DOGEUSDT"], "F": ["DOGEUSDT"], "G": ["DOGEUSDT"],
    })
    monkeypatch.setattr("app.config.settings", type("S", (), {"data_dir": tmp_path})())
    rank = _concept_rank(_rows(), tmp_path)
    # leading 按 avg_pct 降序前 5, lagging 为其余按升序回排
    assert [i["name"] for i in rank["leading"]] == ["B", "A", "C", "D", "E"]  # B(+5%) > A(+1%)
    assert [i["name"] for i in rank["lagging"]] == ["C", "D", "E", "F", "G"]  # 升序前 5 (与 A 股同口径, 平局按插入序)


# ================================================================
# 多概念成员重复计数口径 (与 A 股多概念归属同口径)
# ================================================================

def test_multi_concept_member_counted_per_concept(tmp_path, monkeypatch):
    crypto_concepts.save_concepts(tmp_path, {"L1": ["ETHUSDT"], "DeFi": ["ETHUSDT"]})
    monkeypatch.setattr("app.config.settings", type("S", (), {"data_dir": tmp_path})())
    rank = _concept_rank([_rows()[1]], tmp_path)
    assert rank["leading"][0]["count"] == 1
    assert rank["leading"][1]["count"] == 1


# ================================================================
# trading_rules 门禁
# ================================================================

def test_crypto_sector_heat_enabled():
    from app.services.trading_rules import is_feature_enabled
    assert is_feature_enabled("crypto", "sector_heat") is True


# ================================================================
# CoinGecko 分类自动刷新 (标准概念替换, 用户自定义保留)
# ================================================================

def _instruments_df():
    import polars as pl
    return pl.DataFrame({
        "symbol": ["BTCUSDT", "ETHUSDT", "DOGEUSDT", "PEPEUSDT", "PEPEUSDT.P", "1000PEPEUSDT.P"],
        "name": ["btc", "eth", "doge", "pepe", "pepe", "1000pepe"],
        "code": ["BTCUSDT", "ETHUSDT", "DOGEUSDT", "PEPEUSDT", "PEPEUSDT", "1000PEPEUSDT"],
        "exchange": ["BINANCE"] * 6,
        "asset_type": ["crypto"] * 6,
        "source": ["binance"] * 6,
        "market": ["spot", "spot", "spot", "spot", "futures", "futures"],
    })


def test_base_symbol_map_prefers_spot_and_excludes_perp():
    m = crypto_concepts.base_symbol_map(_instruments_df())
    assert m == {"btc": "BTCUSDT", "eth": "ETHUSDT", "doge": "DOGEUSDT", "pepe": "PEPEUSDT"}
    assert "1000pepe" not in m, "合约 1000 前缀 base 不参与概念映射"


def test_base_symbol_map_empty_frame():
    import polars as pl
    assert crypto_concepts.base_symbol_map(pl.DataFrame()) == {}


def test_refresh_replaces_standard_keeps_user_concepts(tmp_path, monkeypatch):
    """标准概念按 CoinGecko 结果替换; 用户自定义概念 (AI) 原样保留。"""
    crypto_concepts.save_concepts(tmp_path, {
        "L1": ["BTCUSDT"],                     # 旧标准概念 (将被替换)
        "AI": ["FETUSDT"],                     # 用户自定义 (保留)
    })
    members_by_cat = {
        "layer-1": ["btc", "eth", "sol"],
        "meme-token": ["doge", "pepe", "unknown-coin"],  # 白名单外自然剔除
        # 其余标准分类给有效成员, 聚焦断言「标准替换 + 用户保留」
        "layer-2": ["eth"],
        "decentralized-finance-defi": ["eth"],
        "oracle": ["eth"],
        "smart-contract-platform": ["eth"],
    }
    monkeypatch.setattr(
        crypto_concepts, "coingecko_category_members",
        lambda cid, **k: members_by_cat.get(cid, []),
    )

    result = crypto_concepts.refresh_concepts_from_coingecko(
        tmp_path, crypto_concepts.base_symbol_map(_instruments_df()))

    concepts = result["concepts"]
    assert result["errors"] == []
    assert concepts["L1"] == ["BTCUSDT", "ETHUSDT"], "标准概念被 CoinGecko 结果替换 (白名单外剔除)"
    assert concepts["MEME"] == ["DOGEUSDT", "PEPEUSDT"]
    assert concepts["AI"] == ["FETUSDT"], "用户自定义概念被保留"
    assert crypto_concepts.load_concepts(tmp_path) == concepts, "刷新结果已落盘"


def test_refresh_failed_category_keeps_old_value(tmp_path, monkeypatch):
    """单分类拉取失败 / 白名单无成员 → 该标准概念沿用旧值, 其余照常替换。"""
    crypto_concepts.save_concepts(tmp_path, {"L1": ["BTCUSDT"], "MEME": ["DOGEUSDT"]})

    def fake_members(cid, **k):
        if cid == "layer-1":
            raise RuntimeError("proxy down")
        if cid == "meme-token":
            return ["boring-coin"]  # 白名单内无成员
        return ["eth"]  # 其余分类正常

    monkeypatch.setattr(crypto_concepts, "coingecko_category_members", fake_members)
    result = crypto_concepts.refresh_concepts_from_coingecko(
        tmp_path, {"btc": "BTCUSDT", "eth": "ETHUSDT"})

    assert len(result["errors"]) == 2
    assert any("L1" in e for e in result["errors"])
    assert any("MEME" in e for e in result["errors"])
    assert result["concepts"]["L1"] == ["BTCUSDT"], "失败分类沿用旧值"
    assert result["concepts"]["MEME"] == ["DOGEUSDT"], "无成员分类沿用旧值"
    assert result["concepts"]["DeFi"] == ["ETHUSDT"], "正常分类照常替换"


def test_refresh_all_fail_keeps_disk_untouched(tmp_path, monkeypatch):
    """全部分类失败 → 不动盘, 原映射原样返回 (fail-soft)。"""
    crypto_concepts.save_concepts(tmp_path, {"L1": ["BTCUSDT"]})
    before = crypto_concepts.concepts_path(tmp_path).read_text(encoding="utf-8")

    def boom(cid, **k):
        raise RuntimeError("network down")

    monkeypatch.setattr(crypto_concepts, "coingecko_category_members", boom)
    result = crypto_concepts.refresh_concepts_from_coingecko(tmp_path, {"btc": "BTCUSDT"})

    assert result["concepts"] == {"L1": ["BTCUSDT"]}
    assert result["errors"], "失败原因留痕"
    assert crypto_concepts.concepts_path(tmp_path).read_text(encoding="utf-8") == before, "全失败不动盘"


def test_refresh_sync_hook_fail_soft(tmp_path, monkeypatch):
    """run_crypto_sync 维表重扫后触发刷新, 刷新抛异常不影响同步 ok。"""
    from app.services import crypto_sync

    monkeypatch.setattr(crypto_sync, "_instruments_fresh", lambda repo: False)
    monkeypatch.setattr(crypto_sync, "sync_crypto_instruments", lambda repo: 3)
    monkeypatch.setattr(
        crypto_sync, "sync_crypto_daily", lambda repo, **k: {"ok": True, "rows": 0})
    monkeypatch.setattr(
        "app.services.crypto_concepts.refresh_concepts_from_coingecko",
        lambda data_dir, base_map: (_ for _ in ()).throw(RuntimeError("boom")),
    )
    monkeypatch.setattr(
        "app.services.crypto_concepts.base_symbol_map", lambda df: {})

    class _Store:
        def __init__(self, d):
            self.data_dir = d

    class _Repo:
        def __init__(self, d):
            self.store = _Store(d)

        def get_crypto_instruments(self):
            import polars as pl
            return pl.DataFrame()

    status = crypto_sync.run_crypto_sync(_Repo(tmp_path))
    assert status["ok"] is True, "概念刷新失败不阻断同步"
