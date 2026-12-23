"""行情轮询暂停看门狗测试 — paused() 持有线程卡死时超时强制恢复。

2026-12-17 NAS 事故的行情停摆机制: 重任务线程卡死在网络读里,
`with qs.paused():` 上下文永不退出 → `_paused` 永远 True → 轮询循环
每轮跳过 fetch (running=true 但 quote_age 冻结 6 天)。
"""
from __future__ import annotations

import time

from app.services.quote_service import QuoteService, _PAUSE_MAX_HOLD_S


def _qs(paused: bool, paused_since: float | None = None) -> QuoteService:
    """__new__ 构造最小实例 (仿 test_realtime_quotes_settings, 不启动线程)。"""
    qs = QuoteService.__new__(QuoteService)
    qs._paused = paused
    qs._paused_since = paused_since
    return qs


def test_over_limit_hold_forces_resume() -> None:
    qs = _qs(True, time.monotonic() - _PAUSE_MAX_HOLD_S - 1)
    qs._auto_resume_if_paused_too_long()
    assert qs._paused is False
    assert qs._paused_since is None


def test_within_limit_hold_keeps_paused() -> None:
    qs = _qs(True, time.monotonic() - 60.0)
    qs._auto_resume_if_paused_too_long()
    assert qs._paused is True
    assert qs._paused_since is not None


def test_not_paused_is_noop() -> None:
    qs = _qs(False, None)
    qs._auto_resume_if_paused_too_long()
    assert qs._paused is False


def test_missing_since_attr_is_tolerated() -> None:
    """__new__ 构造且未设 _paused_since 的实例 (旧测试兼容) 不抛异常。"""
    qs = QuoteService.__new__(QuoteService)
    qs._paused = True
    if hasattr(qs, "_paused_since"):
        del qs._paused_since
    qs._auto_resume_if_paused_too_long()
    assert qs._paused is True


def test_pause_resume_roundtrip_resets_since() -> None:
    qs = _qs(False, None)
    qs.pause()
    assert qs._paused is True
    assert qs._paused_since is not None
    qs.resume()
    assert qs._paused is False
    assert qs._paused_since is None
