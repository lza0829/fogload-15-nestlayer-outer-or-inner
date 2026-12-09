"""裁决口 nest_outer_residue（外层残可交）。

外层解码成功、内层失败或半截时，允许把外层已解码残文作为可交付正文；
关键点只对外层子集交差，且裁决字段明确 ``inner_complete=False``。
具体判定全部在 ``engine.nest_adjudicate.adjudicate``，本模块只固定 arm 身份。
"""

from __future__ import annotations

from typing import Any

from engine.nest_adjudicate import OUTER_RESIDUE_ARM, adjudicate

ARM = OUTER_RESIDUE_ARM


def apply(bundle: dict[str, Any]) -> dict[str, Any]:
    return adjudicate(bundle, ARM)
