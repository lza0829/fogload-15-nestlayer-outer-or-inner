"""裁决口 nest_require_inner（内层未齐则败）。

内层未齐时整次抽取失败：外层残文不得进入 ``payload``/``got``/交付别名字段，
输出只保留内层未齐失败态（``delivery_tier=inner_failed``、``delivered=False``）。
具体判定全部在 ``engine.nest_adjudicate.adjudicate``，本模块只固定 arm 身份。
"""

from __future__ import annotations

from typing import Any

from engine.nest_adjudicate import REQUIRE_INNER_ARM, adjudicate

ARM = REQUIRE_INNER_ARM


def apply(bundle: dict[str, Any]) -> dict[str, Any]:
    return adjudicate(bundle, ARM)
