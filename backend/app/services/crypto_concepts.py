"""加密货币概念板块映射 (DeFi/MEME/L1 等板块等价物) 配置。

data/user_data/crypto_concepts.json 结构 (正向映射, 概念 → 成员):
    {"DeFi": ["ETHUSDT", "LINKUSDT"], "MEME": ["DOGEUSDT", ...], ...}

- 概念名自由命名 (如 DeFi/MEME/L1/预言机/数字黄金), 成员为白名单内 symbol。
- 缺省生成默认映射 (覆盖默认白名单 10 标的); 损坏 fail-closed 回退默认。
- 白名单之外的成员在聚合时自然落空 (不报错), 由看板概念行 count 体现。
"""

from __future__ import annotations

import json
import logging
import time
from pathlib import Path
from typing import Any

import httpx
import polars as pl

logger = logging.getLogger(__name__)

# 默认概念映射 (覆盖 crypto_universe 默认白名单 10 标的; 可经 API 修改)
DEFAULT_CONCEPTS: dict[str, list[str]] = {
    "L1": ["BTCUSDT", "ETHUSDT", "SOLUSDT", "BNBUSDT", "ADAUSDT", "AVAXUSDT", "TONUSDT"],
    "DeFi": ["ETHUSDT", "SOLUSDT", "LINKUSDT", "AVAXUSDT"],
    "MEME": ["DOGEUSDT", "SOLUSDT"],
    "支付结算": ["XRPUSDT", "DOGEUSDT", "TONUSDT"],
    "预言机": ["LINKUSDT"],
    "数字黄金": ["BTCUSDT"],
    "CEX 平台币": ["BNBUSDT"],
}

# CoinGecko 分类自动刷新: category_id → 概念名 (id 经 /coins/categories/list 实测校准,
# 2026-11-29; payments 无对应公开分类故缺席, 用户可手动维护)。
# 刷新只替换这些「标准概念」, 用户自定义概念 (其他名字) 原样保留。
_CG_BASE = "https://api.coingecko.com/api/v3"
CG_CATEGORY_CONCEPTS: dict[str, str] = {
    "layer-1": "L1",
    "layer-2": "L2",
    "decentralized-finance-defi": "DeFi",
    "meme-token": "MEME",
    "oracle": "预言机",
    "smart-contract-platform": "智能合约",
}
_CG_TIMEOUT_S = 15.0
_CG_PER_PAGE = 250  # 白名单均为市值前列, 首页 250 足够覆盖


def concepts_path(data_dir: Path) -> Path:
    return Path(data_dir) / "user_data" / "crypto_concepts.json"


def default_concepts() -> dict[str, list[str]]:
    return {name: list(members) for name, members in DEFAULT_CONCEPTS.items()}


def _clean(concepts: dict[str, list[str]]) -> dict[str, list[str]]:
    """清洗: 剔除空概念/空成员, 成员去重 + 大写, 保留概念插入顺序。"""
    out: dict[str, list[str]] = {}
    for name, members in (concepts or {}).items():
        label = str(name).strip()
        if not label:
            continue
        seen: list[str] = []
        for item in members or []:
            text = str(item).strip().upper()
            if text and text not in seen:
                seen.append(text)
        if seen:
            out[label] = seen
    return out


def load_concepts(data_dir: Path) -> dict[str, list[str]]:
    """读取概念映射; 缺失生成默认, 损坏/清洗后为空回退默认 (fail-closed)。"""
    path = concepts_path(data_dir)
    if not path.exists():
        concepts = default_concepts()
        save_concepts(data_dir, concepts)
        return concepts
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as e:
        logger.warning("crypto 概念映射文件损坏, 回退默认: %s (%s)", path, e)
        return default_concepts()
    cleaned = _clean(raw if isinstance(raw, dict) else {})
    if not cleaned:
        return default_concepts()
    return cleaned


def save_concepts(data_dir: Path, concepts: dict[str, list[str]]) -> dict[str, list[str]]:
    """清洗并写入概念映射。"""
    cleaned = _clean(concepts)
    path = concepts_path(data_dir)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(cleaned, ensure_ascii=False, indent=2), encoding="utf-8")
    return cleaned


def concept_of_symbol(concepts: dict[str, list[str]]) -> dict[str, list[str]]:
    """正向映射 → symbol → 命中的概念列表 (聚合/展示用)。"""
    out: dict[str, list[str]] = {}
    for name, members in concepts.items():
        for symbol in members:
            out.setdefault(symbol, []).append(name)
    return out


# ---------------------------------------------------------------------------
# CoinGecko 分类自动刷新
# ---------------------------------------------------------------------------

def _cg_get_json(url: str, *, attempts: int = 2) -> Any:
    """CoinGecko 公开接口 GET (httpx trust_env 默认走代理), 短退避重试。"""
    last: Exception | None = None
    for attempt in range(attempts):
        try:
            resp = httpx.get(
                url, timeout=_CG_TIMEOUT_S, follow_redirects=True,
                headers={"User-Agent": "tick-stock-panel/1.0"},
            )
            resp.raise_for_status()
            return resp.json()
        except Exception as e:  # noqa: BLE001 — 重试后统一抛出
            last = e
            time.sleep(1.5 * (attempt + 1))
    raise last  # type: ignore[misc]


def coingecko_category_members(category_id: str, *, per_page: int = _CG_PER_PAGE) -> list[str]:
    """某 CoinGecko 分类下的币种 base symbol 清单 (小写, 市值降序首页)。"""
    data = _cg_get_json(
        f"{_CG_BASE}/coins/markets?vs_currency=usd&category={category_id}"
        f"&per_page={per_page}&page=1"
    )
    if not isinstance(data, list):
        raise ValueError(f"CoinGecko 分类 {category_id} 响应形态异常")
    return [
        str(c.get("symbol") or "").strip().lower()
        for c in data if isinstance(c, dict)
    ]


def base_symbol_map(instruments: pl.DataFrame) -> dict[str, str]:
    """现货维表 (Binance baseAsset 写在 name 列, 小写) → 白名单现货 symbol。

    合约行 (.P, 含 1000 前缀 base) 不参与映射 — 概念成员统一为现货 symbol,
    聚合层已按现货口径消费; 同名 base 现货优先。
    """
    if instruments.is_empty() or "name" not in instruments.columns:
        return {}
    out: dict[str, str] = {}
    for base, symbol in zip(
        instruments["name"].to_list(), instruments["symbol"].to_list(), strict=True,
    ):
        sym = str(symbol or "").strip().upper()
        if not sym or sym.endswith(".P"):
            continue
        base_l = str(base or "").strip().lower()
        if base_l and base_l not in out:
            out[base_l] = sym
    return out


def refresh_concepts_from_coingecko(
    data_dir: Path, base_to_symbol: dict[str, str],
) -> dict:
    """从 CoinGecko 分类自动刷新概念映射 (标准概念替换, 用户自定义保留)。

    base_to_symbol: base_symbol_map() 产物 — 现货维表小写 base → 白名单 symbol。
    合并口径: CG_CATEGORY_CONCEPTS 覆盖的标准概念按拉取结果整体替换;
    用户自定义概念 (其余名字) 原样保留; 拉取失败/白名单无成员的标准概念
    沿用旧值。全部分类失败不动盘。
    返回 {"concepts": 清洗后映射, "errors": [..]}。
    """
    existing = load_concepts(data_dir)
    refreshed: dict[str, list[str]] = {}
    errors: list[str] = []
    for category_id, label in CG_CATEGORY_CONCEPTS.items():
        try:
            members = coingecko_category_members(category_id)
        except Exception as e:  # noqa: BLE001 — 单分类失败: 沿用旧值留痕
            errors.append(f"{label}({category_id}): {e}")
            continue
        syms = sorted({base_to_symbol[b] for b in members if b in base_to_symbol})
        if syms:
            refreshed[label] = syms
        else:
            errors.append(f"{label}({category_id}): 白名单内无成员 (维表未同步?)")
    if not refreshed:
        return {"concepts": existing, "errors": errors or ["CoinGecko 全部分类拉取失败"]}

    # 标准概念: 拉到才替换 (未拉到/无成员沿用旧值); 用户自定义概念始终保留
    merged = {**{k: v for k, v in existing.items() if k not in refreshed}, **refreshed}
    saved = save_concepts(data_dir, merged)
    return {"concepts": saved, "errors": errors}
