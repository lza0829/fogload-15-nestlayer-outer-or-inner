"""荷载还原：从动态迹拼出正文，并与期望对读。

单层样本（alpha/beta）口径与历史完全一致：``got`` 取动态迹末条 PAYLOAD，
与 expected.payload_text 精确相等才算 ``ok``。

嵌套样本（expected 带 ``nested=True``）改用 :mod:`engine.nest_adjudicate`
解析内外层模型，先给出分层还原视图；随后若裁决口已选定，统一经
:func:`engine.policy_runtime.apply_to_bundle` 盖策略裁决章。
"""

from __future__ import annotations

from engine.catalog import get_sample, load_expected
from engine.dynamic_trace import run_dynamic
from engine.nest_adjudicate import build_model
from engine.policy_runtime import apply_to_bundle, surface_ready
from engine.present import lines_of, table, view


def _apply_active(out: dict) -> dict:
    """裁决口就绪时走统一策略 seam；未选定则保留原始还原结论（不强行改 ok）。"""
    try:
        ready, _reason = surface_ready()
    except Exception:  # noqa: BLE001 - 还原路径不能因裁决面异常而崩
        return out
    if not ready:
        return out
    return apply_to_bundle(out)


def _recover_nested(meta: dict, expected: dict, dyn: dict) -> dict:
    model = build_model(dyn)
    got = (dyn.get("payload") or model.get("payload_lines", [""])[-1] if model.get("payload_lines") else dyn.get("payload") or "")
    got = (got or "").strip()
    want = (expected.get("payload_text") or "").strip()
    match = bool(got) and got == want

    outer = model.get("outer") or {}
    inner = model.get("inner") or {}
    summary = (
        f"{meta['name']} 双层还原：外层={model.get('outer_status')}；"
        f"内层={model.get('inner_status')}"
        f"（expected={inner.get('expected')} got={inner.get('got')}）；"
        f"末条 PAYLOAD 与最终期望{'一致' if match else '不一致（待裁决口定交付档）'}"
    )
    out = view(
        "荷载还原·嵌套",
        summary,
        lines=lines_of(
            f"外层残文：{model.get('outer_text') or '（无）'}",
            f"内层文本：{model.get('inner_text') or '（无/半截）'}",
            f"内层前缀期望：{expected.get('inner_prefix_text') or '（无）'}",
            "来源：动态调试迹的 NEST_*/PAYLOAD 行，经 nest_adjudicate 分层解析",
        ),
        table_data=table(
            ["层", "状态", "期望长度", "实得长度", "关键点"],
            [
                [
                    "outer",
                    str(model.get("outer_status") or "-"),
                    "-",
                    str(outer.get("len") or "-"),
                    "、".join(model.get("outer_keypoints") or []) or "-",
                ],
                [
                    "inner",
                    str(model.get("inner_status") or "-"),
                    str(inner.get("expected") or expected.get("inner_declared_len") or "-"),
                    str(inner.get("got") or expected.get("inner_embedded_len") or "-"),
                    "、".join(model.get("inner_keypoints") or []) or "-",
                ],
            ],
        ),
    )
    out.update(
        {
            "ok": match,
            "sample_id": meta["id"],
            "got": got,
            "want": want,
            "dynamic": dyn,
            "policy_applied": False,
            "active_arm": None,
            "nested": True,
            "nest_model": model,
        }
    )
    return out


def recover(sample_id: str, dynamic: dict | None = None) -> dict:
    meta = get_sample(sample_id)
    expected = load_expected(sample_id)
    dyn = dynamic if dynamic is not None else run_dynamic(sample_id)

    if expected.get("nested") or meta.get("nested"):
        out = _recover_nested(meta, expected, dyn)
        return _apply_active(out)

    got = (dyn.get("payload") or "").strip()
    want = (expected.get("payload_text") or "").strip()
    match = bool(got) and got == want

    summary = (
        f"{meta['name']} 荷载还原{'一致' if match else '不一致'}；"
        f"得到长度 {len(got)}，期望长度 {len(want)}"
    )
    out = view(
        "荷载还原",
        summary,
        lines=lines_of(
            f"还原正文：{got or '（空）'}",
            f"期望正文：{want or '（空）'}",
            "来源：动态调试迹中的 PAYLOAD 行",
        ),
        table_data=table(
            ["项", "内容"],
            [
                ["样本", meta["name"]],
                ["是否一致", "是" if match else "否"],
                ["动态阶段数", str(len(dyn.get("events") or []))],
            ],
        ),
    )
    out.update({"ok": match, "sample_id": sample_id, "got": got, "want": want, "dynamic": dyn, "policy_applied": False, "active_arm": None})
    return _apply_active(out)
