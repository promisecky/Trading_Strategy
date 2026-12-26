"""全天候模块建表入口：allweather_* 四张日度表。"""

from __future__ import annotations

from pentad.finance.allweather.data.store import ensure_schema

__all__ = ["ensure_schema"]
