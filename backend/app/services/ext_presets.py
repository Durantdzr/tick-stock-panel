"""内置扩展数据预设 — 概念/行业。

设计原则:
  - 出厂即写【完整可用的拉取配置】(URL / 鉴权 / 两级请求配方), 不是空壳。
    这样「数据」页展开表 → 拉取 就能看到一份真实可跑的配方, 照抄即可接入
    自有源; 也免去"点获取按钮才拉"的隐藏路径。
  - 扩展数据通用逻辑零改动 (ExtConfig / fetch_and_ingest / API / 前端均不动):
    概念/行业所需的「目录 → 逐条目」形态由 PullConfig.fanout 声明式表达,
    通用引擎 (ext_fanout) 执行, 无按 id 的特例分支。
  - 「只播种一次」: 预设仅在首次安装 (ext_data 下无播种标记) 时创建;
    之后缺失 = 用户删除过, 重启不复活 (用户可能已接自有概念/行业源,
    复活会叠加每日重复拉取)。标记独立于表目录, 删表不会误清。
  - 「已存在则跳过」: 绝不覆盖用户已有配置与数据, 老用户零影响。
  - 出厂值变更时定向迁移: 仅当现有配置的 pull 精确命中历代出厂值时整体替换,
    用户自定义过的一律不碰 (见 _RETIRED_FACTORY_PULLS)。迁移不受播种标记
    限制 — 存活表的出厂配方升级必须继续送达。
  - 拉取失败只记 warning, 不阻断启动 (保持「没数据也能跑」)。

数据来源 (概念/行业共用 fuyao 同花顺指数接口):
  - 板块清单: /api/a-share-index/catalog/ths-index-list (tag=cn_concept / industry)
  - 板块成分: /api/a-share-index/constituents/ths-stock-list (单板块一次)
  接口方向为「板块→股票」, fanout 反转为「股票→板块名清单」。
  鉴权复用 fuyao 行情插件同一凭据 (auth.key_ref = fuyao_api_key), 用户只需
  在一处填 Key。全量约 390+320 次成分股调用, 8 并发可承受。

接入点: app.main.lifespan → ensure_builtin_presets(store.data_dir)
"""
from __future__ import annotations

import logging
from pathlib import Path

from app.services.ext_data import (
    ExtConfig,
    ExtConfigStore,
    ExtField,
    PullConfig,
)
from app.services.fs_utils import atomic_write_text

logger = logging.getLogger(__name__)

# fuyao 同花顺指数接口 (鉴权 X-api-key, 信封 {code, message, data:{item:[...]}})
_FUYAO_BASE = "https://fuyao.aicubes.cn"
_FUYAO_CATALOG_PATH = "/api/a-share-index/catalog/ths-index-list"
_FUYAO_CONSTITUENTS_PATH = "/api/a-share-index/constituents/ths-stock-list"
# 成分股逐板块拉取: 全量 710 次调用, 8 并发 + 单板块失败重试 1 次 (实测无 429)
_FUYAO_CONCURRENCY = 8
_FUYAO_TIMEOUT_S = 20.0
_FUYAO_BOARD_RETRIES = 1
# 复用 fuyao 行情插件的凭据 (secrets.json: fuyao_api_key / 环境变量 FUYAO_API_KEY)
_FUYAO_KEY_REF = "fuyao_api_key"

# 东财 push2 clist 公开接口 (免 Key, 信封无 code 键; pz 服务端上限 100 需翻页)
# 板块 fs 码: m:90+t:1 地域 / t:2 行业 (申万三级细分) / t:3 概念; 个股 f100 = 申万行业
_EM_CLIST = "https://push2.eastmoney.com/api/qt/clist/get"
_EM_FS_BOARD_CONCEPT = "m:90+t:3"
_EM_FS_A_SHARE = "m:0+t:6,m:0+t:80,m:1+t:2,m:1+t:23,m:0+t:81+s:2048"
_EM_CONCURRENCY = 8
_EM_TIMEOUT_S = 20.0
_EM_BOARD_RETRIES = 1
_EM_PAGES_MAX = 50          # fanout 目录/成员翻页上限 (目录 6 页即完; 巨型指数型
                            # 板块如富时罗素概念 3895 成员需 40 页)
_EM_STOCK_PAGES_MAX = 65    # 全 A 股扁平拉取 (约 5900 只 / 59 页)

_PRESET_IDS = ("ext_gn_ths", "ext_hy_ths", "ext_gn_em", "ext_hy_em")
# v2 播种: 东财预设晚于 v1 机制上线, 老库需按 v2 标记补建 (语义与 v1 一致:
# 补建一次, 之后用户删除不复活)
_V2_PRESET_IDS = ("ext_gn_em", "ext_hy_em")
_SEED_MARKER_V2 = ".builtin_presets_seeded_v2"

# 播种标记: 出厂预设只在标记缺失 (首次安装/老库首次升级到播种机制) 时创建。
_SEED_MARKER = ".builtin_presets_seeded"


# ---------------------------------------------------------------------------
# 预设定义: 字段结构 + 完整拉取配方
# ---------------------------------------------------------------------------

def _fuyao_auth() -> dict:
    """fuyao 鉴权: X-api-key 头, 凭据复用行情插件的 fuyao_api_key。"""
    return {"type": "header", "header": "X-api-key", "key_ref": _FUYAO_KEY_REF}


def _concept_preset() -> ExtConfig:
    """扩展概念 (ext_gn_ths)。

    两级拉取: 板块目录 (tag=cn_concept) → 逐板块成分股, 反转为
    「股票 → 所属概念」, 多个概念以分号拼接。
    输出 schema: 股票代码 / 股票简称 / 所属概念 / symbol / code
    """
    return ExtConfig(
        id="ext_gn_ths",
        label="扩展概念",
        mode="snapshot",
        fields=[
            ExtField("symbol", "string", "标的代码"),
            ExtField("code", "string", "代码"),
            ExtField("股票代码", "string", "股票代码"),
            ExtField("股票简称", "string", "股票简称"),
            ExtField("所属概念", "string", "所属概念"),
        ],
        description="同花顺概念分类 (fuyao 同花顺指数接口; 拉取配方见「拉取」页, 可照抄接自有源)",
        symbol_map={"type": "mapped", "col": "股票代码"},
        code_map={"type": "computed", "from": "symbol", "method": "strip_exchange"},
        pull=PullConfig(
            url=f"{_FUYAO_BASE}{_FUYAO_CATALOG_PATH}?tag=cn_concept",
            method="GET",
            response_path="data.item",
            auth=_fuyao_auth(),
            timeout_seconds=int(_FUYAO_TIMEOUT_S),
            schedule_minutes=1440,
            enabled=True,
            fanout={
                "url": f"{_FUYAO_BASE}{_FUYAO_CONSTITUENTS_PATH}",
                "param": "thscode",
                "id_field": "thscode",
                "label_field": "name",
                "items_path": "data.item",
                "member_id_field": "thscode",
                "member_label_field": "name",
                "symbol_col": "股票代码",
                "name_col": "股票简称",
                "value_col": "所属概念",
                "separator": ";",
                "concurrency": _FUYAO_CONCURRENCY,
                "retries": _FUYAO_BOARD_RETRIES,
            },
        ),
    )


def _industry_preset() -> ExtConfig:
    """扩展行业 (ext_hy_ths)。

    fuyao 为扁平板块清单, 无一/二/三级层级路径, 单级粒度。
    输出 schema: 股票代码 / 股票简称 / 所属同花顺行业 / symbol / code
    """
    return ExtConfig(
        id="ext_hy_ths",
        label="扩展行业",
        mode="snapshot",
        fields=[
            ExtField("symbol", "string", "标的代码"),
            ExtField("code", "string", "代码"),
            ExtField("股票代码", "string", "股票代码"),
            ExtField("股票简称", "string", "股票简称"),
            ExtField("所属同花顺行业", "string", "所属同花顺行业"),
        ],
        description="同花顺行业分类 (fuyao 同花顺指数接口, 扁平板块无层级; 拉取配方见「拉取」页)",
        symbol_map={"type": "mapped", "col": "股票代码"},
        code_map={"type": "computed", "from": "symbol", "method": "strip_exchange"},
        pull=PullConfig(
            url=f"{_FUYAO_BASE}{_FUYAO_CATALOG_PATH}?tag=industry",
            method="GET",
            response_path="data.item",
            auth=_fuyao_auth(),
            timeout_seconds=int(_FUYAO_TIMEOUT_S),
            schedule_minutes=1440,
            enabled=True,
            fanout={
                "url": f"{_FUYAO_BASE}{_FUYAO_CONSTITUENTS_PATH}",
                "param": "thscode",
                "id_field": "thscode",
                "label_field": "name",
                "items_path": "data.item",
                "member_id_field": "thscode",
                "member_label_field": "name",
                "symbol_col": "股票代码",
                "name_col": "股票简称",
                "value_col": "所属同花顺行业",
                "separator": "-",
                "concurrency": _FUYAO_CONCURRENCY,
                "retries": _FUYAO_BOARD_RETRIES,
            },
        ),
    )


def _eastmoney_concept_preset() -> ExtConfig:
    """扩展概念 (ext_gn_em) — 东财概念板块, 免 Key 公开接口。

    与 ext_gn_ths (fuyao, 需 API Key) 共存: overview 聚合按组名合并,
    无 Key 部署 (NAS) 由本表提供概念口径。两级拉取: 概念板块目录
    (m:90+t:3, 562 个) → 逐板块成分股 (fs=b:BKxxxx), 反转为
    「股票 → 所属概念」。pz 服务端上限 100, 目录/成员均按 total 翻页。
    """
    catalog_url = (
        f"{_EM_CLIST}?pz=100&po=1&np=1&fltt=2&invt=2&fid=f12"
        f"&fs={_EM_FS_BOARD_CONCEPT}&fields=f12,f14"
    )
    member_url = f"{_EM_CLIST}?pz=100&po=1&np=1&fltt=2&invt=2&fid=f12&fields=f12,f14"
    return ExtConfig(
        id="ext_gn_em",
        label="东财概念",
        mode="snapshot",
        fields=[
            ExtField("symbol", "string", "标的代码"),
            ExtField("code", "string", "代码"),
            ExtField("股票代码", "string", "股票代码"),
            ExtField("股票简称", "string", "股票简称"),
            ExtField("所属东财概念", "string", "所属东财概念"),
        ],
        description="东财概念板块分类 (push2 clist 公开接口, 免 Key; 板块目录+成分股翻页拉全)",
        symbol_map={"type": "mapped", "col": "股票代码"},
        code_map={"type": "computed", "from": "symbol", "method": "strip_exchange"},
        pull=PullConfig(
            url=catalog_url,
            method="GET",
            response_path="data.diff",
            timeout_seconds=int(_EM_TIMEOUT_S),
            schedule_minutes=1440,
            enabled=True,
            fanout={
                "url": member_url,
                "param": "fs",
                "id_prefix": "b:",  # 目录项只有 BKxxxx, 成分接口要求 fs=b:BKxxxx
                "id_field": "f12",
                "label_field": "f14",
                "items_path": "data.diff",
                "member_id_field": "f12",
                "member_label_field": "f14",
                "symbol_col": "股票代码",
                "name_col": "股票简称",
                "value_col": "所属东财概念",
                "separator": ";",
                "concurrency": _EM_CONCURRENCY,
                "retries": _EM_BOARD_RETRIES,
                "page_param": "pn",
                "max_pages": _EM_PAGES_MAX,
            },
        ),
    )


def _eastmoney_industry_preset() -> ExtConfig:
    """扩展行业 (ext_hy_em) — 东财个股 f100 申万行业, 免 Key。

    行业走扁平拉取 (无需 fanout): 全 A 股 clist 自带 f100 行业字段,
    每股一条直接成表 (约 5900 只 / 59 页)。行业名为干净标签 (无 "-" 层级),
    overview industry_rank 聚合按标签分组即可。
    """
    return ExtConfig(
        id="ext_hy_em",
        label="东财行业",
        mode="snapshot",
        fields=[
            ExtField("symbol", "string", "标的代码"),
            ExtField("code", "string", "代码"),
            ExtField("股票代码", "string", "股票代码"),
            ExtField("股票简称", "string", "股票简称"),
            ExtField("所属东财行业", "string", "所属东财行业"),
        ],
        description="东财行业分类 (个股 clist f100 申万行业, push2 公开接口, 免 Key; 扁平翻页拉全 A 股)",
        symbol_map={"type": "mapped", "col": "股票代码"},
        code_map={"type": "computed", "from": "symbol", "method": "strip_exchange"},
        pull=PullConfig(
            url=(
                f"{_EM_CLIST}?po=1&np=1&fltt=2&invt=2&fid=f12"
                f"&fs={_EM_FS_A_SHARE}&fields=f12,f14,f100"
            ),
            method="GET",
            response_path="data.diff",
            field_map={"f12": "股票代码", "f14": "股票简称", "f100": "所属东财行业"},
            timeout_seconds=int(_EM_TIMEOUT_S),
            schedule_minutes=1440,
            enabled=True,
            page_param="pn",
            page_size_param="pz",
            page_size=100,
            page_start=1,
            max_pages=_EM_STOCK_PAGES_MAX,
        ),
    )


def _presets() -> list[ExtConfig]:
    return [
        _concept_preset(),
        _industry_preset(),
        _eastmoney_concept_preset(),
        _eastmoney_industry_preset(),
    ]


def get_preset(config_id: str) -> ExtConfig | None:
    """按 id 取预设定义 (供 API 层校验 id 合法性)。"""
    for c in _presets():
        if c.id == config_id:
            return c
    return None


# 历代出厂 pull 配方指纹 — 仅比对 url + fanout 是否存在, 命中即视为未改过的出厂值。
# 换源/改配方后, 老用户的出厂配置需要整体替换为新配方; 用户自己填过 URL 的不动。
_RETIRED_FACTORY_PULLS: dict[str, tuple[dict, ...]] = {
    "ext_gn_ths": (
        # 换源前的自维护种子源
        {"url": "https://shy313.com/api/plugins/market_flow/exports/ths-concepts"},
        # 过渡期的 fuyao 目录标记 (无 fanout, 拉不到成分股)
        {"url": f"{_FUYAO_BASE}{_FUYAO_CATALOG_PATH}?tag=cn_concept"},
    ),
    "ext_hy_ths": (
        {"url": "https://shy313.com/api/plugins/market_flow/exports/ths-industries"},
        {"url": f"{_FUYAO_BASE}{_FUYAO_CATALOG_PATH}?tag=industry"},
    ),
}
# 出厂 description 前缀 (历代文案) — 命中则同步为当前文案, 用户自定义描述不动
_FACTORY_DESC_PREFIXES = (
    "同花顺概念分类",
    "同花顺行业分类",
    "东财概念板块分类",
    "东财行业分类",
)


def _is_retired_factory_pull(config_id: str, pull: PullConfig | None) -> bool:
    """现有 pull 是否为历代出厂值 (不含当前配方), 需要补齐/替换为当前配方。

    True 的三种情形:
      - pull 为 None / 空 URL: 出厂空壳 (#199 之后、本次改动之前的形态)
      - URL 命中历代出厂源, 且未带 fanout (换源前的种子源 / 只有目录的过渡配方)
    用户自定义过 URL 或已带 fanout 的配置一律 False (绝不覆盖)。
    """
    if pull is None:
        return True
    url = (pull.url or "").strip()
    if not url:
        return True   # 空 URL 的空壳配置: 由出厂空壳演进而来, 需补齐
    if pull.fanout:
        return False  # 已带两级配方 (当前形态或用户自建), 不碰
    return any(url == retired["url"] for retired in _RETIRED_FACTORY_PULLS.get(config_id, ()))


async def ensure_builtin_presets(data_dir: Path) -> None:
    """启动时: 首次安装创建预设配置, 并把历代出厂空壳/旧配方补齐为当前配方。

    安全保证:
      - 创建仅发生在播种标记缺失时 (全新数据目录, 或老库首次升级到本机制);
        已播种后预设缺失 = 用户删除过, 绝不复活 (用户可能已接自有源,
        复活会叠加每日 710 次成分股调用)
      - 已存在且是用户自定义配置 → 跳过, 绝不覆盖用户数据
      - 仅当 pull 为空 / 命中历代出厂配方指纹时, 用当前完整配方替换
        (配方迁移不受播种标记限制, 存活表的出厂配方升级必须送达)
      - description 仅当命中出厂前缀时同步, 用户自定义描述不动
      - 只写 config.json (不拉数据), 失败只记 warning 不阻断启动

    数据获取: 由拉取调度器按 schedule_minutes 执行, 或用户在数据页点「拉取 → 执行」。
    """
    store = ExtConfigStore(data_dir)
    marker = data_dir / "ext_data" / _SEED_MARKER
    marker_v2 = data_dir / "ext_data" / _SEED_MARKER_V2
    first_install = not marker.exists()
    seed_v2_pending = not marker_v2.exists()
    for config in _presets():
        try:
            existing = store.get(config.id)
            if existing is None:
                # v1 预设仅在首装创建; v2 (东财) 预设对已播种老库按 v2 标记补建一次
                allow_create = first_install or (
                    config.id in _V2_PRESET_IDS and seed_v2_pending)
                if allow_create:
                    store.upsert(config)
                    logger.info("内置扩展表 %s 配置已就绪 (含出厂拉取配方)", config.id)
                continue  # 已播种后缺失 = 用户删除过, 不复活

            changed = False
            if _is_retired_factory_pull(config.id, existing.pull):
                existing.pull = config.pull
                changed = True
            if not (existing.description or "").strip() or \
                    (existing.description or "").startswith(_FACTORY_DESC_PREFIXES):
                if existing.description != config.description:
                    existing.description = config.description
                    changed = True

            if changed:
                store.upsert(existing)
                logger.info("内置扩展表 %s 出厂配方已更新为当前版本", config.id)
        except Exception as e:  # noqa: BLE001 — 启动契约: 预设写入失败不阻断
            logger.warning("内置扩展表 %s 配置写入失败 (不影响启动): %s", config.id, e)
    if first_install:
        # 先建配置后落标记: 中途失败下次启动幂等重试 (已建的命中「已存在跳过」)
        try:
            marker.parent.mkdir(parents=True, exist_ok=True)
            atomic_write_text(marker, "")
        except Exception as e:  # noqa: BLE001 — 启动契约: 标记失败不阻断
            logger.warning("内置预设播种标记写入失败 (下次启动会重试创建): %s", e)
    if seed_v2_pending:
        try:
            marker_v2.parent.mkdir(parents=True, exist_ok=True)
            atomic_write_text(marker_v2, "")
        except Exception as e:  # noqa: BLE001 — 启动契约: 标记失败不阻断
            logger.warning("v2 播种标记写入失败 (下次启动会重试补建): %s", e)
