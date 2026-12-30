"""测试辅助：构造可覆写单项依赖的 Readers 集合。

依赖统一走 `composition.build_readers()`（与生产装配同一入口），
测试只需覆盖自己关心的 Reader fake。
"""

from __future__ import annotations

from dataclasses import replace
from typing import Any

from pentad.application.queries.readers import Readers
from pentad.composition import build_readers


def readers_with(**overrides: Any) -> Readers:
    """返回基于真实装配的 `Readers`，按关键字覆盖指定依赖。"""
    return replace(build_readers(), **overrides)
