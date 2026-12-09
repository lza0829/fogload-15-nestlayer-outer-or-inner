"""关键点对读：动态出现的标志串是否覆盖期望集合。

单层样本口径不变：期望全集必须全部命中（``ok = not missing``）。
嵌套样本额外注入 ``outer_expected`` / ``inner_expected`` 分层期望，
由策略裁决决定合取范围：残文口只对外层子集交差，内层齐败口要求全集。
"""

from __future__ import annotations

from engine.catalog import get_sample, load_expected
from engine.dynamic_trace import run_dynamic
from engine.policy_runtime import apply_to_bundle, surface_ready
from engine.present import lines_of, table, view


def _apply_active(out: dict) -> dict:
    try:
        ready, _reason = surface_ready()
    except Exception:  # noqa: BLE001
        return out
    if not ready:
        return out
    return apply_to_bundle(out)


def compare_keypoints(sample_id: str, dynamic: dict | None = None) -> dict:
    meta = get_sample(sample_id)
    expected = load_expected(sample_id)
    dyn = dynamic if dynamic is not None else run_dynamic(sample_id)
    got = list(dyn.get("keypoints") or [])
    want = list(expected.get("keypoints") or [])
    missing = [k for k in want if k not in got]
    extra = [k for k in got if k not in want]
    ok = not missing

    rows = []
    for k in want:
        rows.append([k, "命中" if k in got else "缺失"])
    for k in extra:
        rows.append([k, "多余"])

    nested = bool(expected.get("nested") or meta.get("nested"))
    summary = (
        f"{meta['name']} 关键点对读：期望 {len(want)}，命中 {len(want) - len(missing)}，"
        f"缺失 {len(missing)}，多余 {len(extra)}"
    )
    lines = lines_of(
        f"缺失：{'、'.join(missing) if missing else '无'}",
        f"多余：{'、'.join(extra) if extra else '无'}",
    )
    if nested:
        outer_want = list(expected.get("outer_keypoints") or [])
        inner_want = list(expected.get("inner_keypoints") or [])
        lines = lines + lines_of(
            f"外层子集关键点：{'、'.join(outer_want) or '无'}",
            f"内层子集关键点：{'、'.join(inner_want) or '无（内层未齐时不出现）'}",
        )

    out = view(
        "关键点对读",
        summary,
        lines=lines,
        table_data=table(["关键点", "结果"], rows or [["（无）", "-"]]),
    )
    out.update(
        {
            "ok": ok,
            "sample_id": sample_id,
            "missing": missing,
            "got": got,
            "trace_path": dyn.get("trace_path"),
            "policy_applied": False,
            "active_arm": None,
        }
    )
    if nested:
        out["nested"] = True
        out["expected_keypoints"] = want
        out["outer_expected"] = list(expected.get("outer_keypoints") or [])
        out["inner_expected"] = list(expected.get("inner_keypoints") or [])
    return _apply_active(out)
