"""目标构建：进攻、防御与分发校验。"""

from __future__ import annotations

from pentad.finance.allweather.engine.targets.attack import (
    build_attack_target,
    equal_weights,
    scale_weights,
)
from pentad.finance.allweather.engine.targets.builder import (
    build_target,
    target_has_executable_code,
)
from pentad.finance.allweather.engine.targets.defense import build_defense_target

__all__ = [
    "build_attack_target",
    "build_defense_target",
    "build_target",
    "equal_weights",
    "scale_weights",
    "target_has_executable_code",
]
