"""通用网络调用守护 deadline — 防「单次无限阻塞读」连坐卡死执行线程。

背景: SDK/插件的传输层超时只保护其覆盖的请求阶段, 真挂死在不可中断的
socket 读里时调用永不返回 —— 持有重任务槽/行情轮询的线程被连坐卡死,
后续所有重任务无限排队(2026-12-17 NAS 事故的持有侧根因)。

机制: 在 daemon 线程执行一次调用, join 超时即放弃并抛 DeadlineExceededError。
放弃后调用方按既有分块失败路径继续(记 warning / 标记本批失败), 协作式
取消在下一分块边界生效, 重任务槽得以释放。被放弃的线程为 daemon:
不阻塞进程退出, 迟到的结果被丢弃。

注意: 放弃只是「不再等」, 不杀线程 —— 若被调方持有进程级锁(如 baostock
的模块级连接锁), 必须在传输层本身加超时(baostock provider 的 socketutil
补丁), 不能只靠本包装。
"""
import threading
from collections.abc import Callable
from typing import Any

DEFAULT_CALL_DEADLINE_S = 600.0


class DeadlineExceededError(TimeoutError):
    """单次调用超过守护 deadline 仍未返回(调用线程已放弃等待)。"""


def call_with_deadline(fn: Callable[[], Any], *, timeout_s: float = DEFAULT_CALL_DEADLINE_S) -> Any:
    """在 daemon 线程执行 fn, join 超时即放弃并抛 DeadlineExceededError。"""
    outcome: dict[str, Any] = {}

    def _worker() -> None:
        try:
            outcome["result"] = fn()
        except BaseException as e:  # noqa: BLE001 — 原样转交调用方
            outcome["error"] = e

    t = threading.Thread(target=_worker, daemon=True, name="call-deadline")
    t.start()
    t.join(timeout_s)
    if t.is_alive():
        raise DeadlineExceededError(f"调用超过 {timeout_s:.0f}s 未返回, 已放弃等待")
    if "error" in outcome:
        raise outcome["error"]
    return outcome.get("result")
