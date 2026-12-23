"""call_with_deadline 公共原语单元测试 (从 test_kline_sync_sdk_deadline 移植)."""
import time

import pytest

from app.services.call_deadline import DeadlineExceededError, call_with_deadline


def test_result_passthrough():
    assert call_with_deadline(lambda: 42) == 42


def test_exception_propagates_unchanged():
    def _boom():
        raise ValueError("boom")

    with pytest.raises(ValueError, match="boom"):
        call_with_deadline(_boom)


def test_deadline_exceeded_abandons_wait():
    with pytest.raises(DeadlineExceededError):
        call_with_deadline(lambda: time.sleep(3), timeout_s=0.1)


def test_kline_sync_reexports_share_hierarchy():
    """kline_sync 的 SDK 专用名是公共原语的子类/别名, 旧导入方不受影响."""
    from app.services.kline_sync import SDKCallTimeoutError, _sdk_call_with_deadline

    assert issubclass(SDKCallTimeoutError, DeadlineExceededError)
    assert _sdk_call_with_deadline(lambda: 42) == 42
    with pytest.raises(SDKCallTimeoutError):
        _sdk_call_with_deadline(lambda: time.sleep(3), timeout_s=0.1)
