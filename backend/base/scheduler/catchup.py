"""启动后分时补跑策略任务。"""

import time


def _quad_startup_catchup() -> None:
    """启动补跑: 四标的任一落后于最近交易日即追更(增量秒级, 未种子时暂不自动拉全量)。"""
    time.sleep(25)
    try:
        from quad import store
        from quad.fetch import task_quad_freshness_guard

        if not store.codes_with_rows():
            print("[SCHEDULER] quad 未种子, 跳过启动补跑(页面点拉取数据首次建库)")
            return
        res = task_quad_freshness_guard()
        if not res.get("fresh"):
            print("[SCHEDULER] quad catch-up done")
    except Exception as e:
        print(f"[SCHEDULER] quad catch-up failed: {type(e).__name__} {e}")


def _bottom_startup_catchup() -> None:
    """启动补跑: 双指数落后于最近交易日即追更(增量秒级, 种子缺失时跳过)。"""
    time.sleep(20)
    try:
        from bottom import store
        from bottom.fetch import task_bottom_freshness_guard

        if store.row_count() == 0:
            print("[SCHEDULER] bottom 未种子, 跳过启动补跑(数据管理页手动触发 bottom_update)")
            return
        res = task_bottom_freshness_guard()
        if not res.get("fresh"):
            print("[SCHEDULER] bottom catch-up done")
    except Exception as e:
        print(f"[SCHEDULER] bottom catch-up failed: {type(e).__name__} {e}")


def _value_startup_catchup() -> None:
    """启动补跑: 任一个股落后于最近交易日(含部分落后)即追更, 保证重启后页面数据最新。"""
    time.sleep(15)
    try:
        from value.fetch import task_value_freshness_guard

        res = task_value_freshness_guard()
        if not res.get("fresh"):
            print("[SCHEDULER] value catch-up done")
    except Exception as e:
        print(f"[SCHEDULER] value catch-up failed: {type(e).__name__} {e}")
