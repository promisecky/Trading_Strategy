"""兼容导出：进攻目标规则已移至 targets/attack.py。"""

from __future__ import annotations

from pentad.finance.allweather.engine.targets.attack import (
    build_attack_target,
    equal_weights,
    scale_weights,
)

__all__ = ["build_attack_target", "equal_weights", "scale_weights"]
