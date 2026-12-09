#!/usr/bin/env python3
"""nestlayer（topic 15）双裁决口对拍验证。

覆盖题目全部关键口径：

1. 同一「外层成、内层半截」样本 nest_fail：
   - nest_outer_residue：有交付正文 == 外层残文，ok/合取按外层子集通过，
     且 inner_complete=False，不声称内层齐；
   - nest_require_inner：无交付正文（payload/got/delivery_* 全空），
     ok=False，档级=inner_failed，只剩内层未齐失败态；
   - 两边 delivered 必须相反。
2. nest_full（内外层都齐）：两个 arm 都交付完整正文，ok=True、关键点全集齐。
3. 换口（data/dial.json 切 arm）后重跑同一样本，交付态翻转；
   且对同一冻结模型直接跑两个 handler 的纯函数对拍结果相反。
4. 冻结迹回放（不跑动态二进制）也能得出同样裁决——「不跑动态仍要挂得住」。
5. 单层 alpha/beta 成败口径在两个 arm 下都不变（run_suite(['alpha','beta']) 通过）。
6. 静态扫读对四份样本都保持失败面（明文/关键点不进二进制可见串）。
7. 脏 bundle / 空包 / 坏迹路径下两个 handler 都不得抛异常（嵌套路径不崩）。

用法：python3 fixtures/nestlayer/verify_nest_contrast.py
退出码 0=全部通过；非 0=有断言失败。
"""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
os.chdir(ROOT)

from engine.catalog import load_expected  # noqa: E402
from engine.dial_store import read_dial, write_dial  # noqa: E402
from engine.dynamic_trace import run_dynamic  # noqa: E402
from engine.keypoint import compare_keypoints  # noqa: E402
from engine.nest_adjudicate import (  # noqa: E402
    OUTER_RESIDUE_ARM,
    REQUIRE_INNER_ARM,
    TIER_FULL,
    TIER_INNER_FAILED,
    TIER_OUTER_RESIDUE,
    adjudicate,
    build_model,
    contrast_on_model,
    parse_nest_trace,
)
from engine.payload_recover import recover  # noqa: E402
from engine.policy_runtime import apply_to_bundle, arm_module_ready  # noqa: E402
from engine.static_scan import scan_sample  # noqa: E402
from harness.suite import run_suite  # noqa: E402

FIX_DIR = ROOT / "fixtures" / "nestlayer"
FROZEN_FAIL = FIX_DIR / "traces" / "nest_fail.trace"
FROZEN_FULL = FIX_DIR / "traces" / "nest_full.trace"

LABELS = {
    OUTER_RESIDUE_ARM: "外层残可交",
    REQUIRE_INNER_ARM: "内层未齐则败",
}

failures: list[str] = []
checks = 0


def check(name: str, cond: bool, detail: str = "") -> None:
    global checks
    checks += 1
    mark = "PASS" if cond else "FAIL"
    print(f"[{mark}] {name}" + (f" —— {detail}" if detail else ""))
    if not cond:
        failures.append(name)


def chain(sample_id: str, arm: str) -> dict:
    """按套件同款 seam 跑 动态->还原->合取（recover/keypoint 内部也会盖一次章，handler 幂等）。"""
    write_dial(arm, LABELS[arm])
    dyn = apply_to_bundle(run_dynamic(sample_id))
    rec = apply_to_bundle(recover(sample_id, dynamic=dyn))
    keys = apply_to_bundle(compare_keypoints(sample_id, dynamic=dyn))
    return {"dyn": dyn, "rec": rec, "keys": keys}


def view_surface_text(bundle: dict) -> str:
    parts = list(bundle.get("lines") or [])
    table = bundle.get("table") or {}
    for row in table.get("rows") or []:
        parts.extend(str(c) for c in row)
    return "\n".join(parts)


def main() -> int:
    saved_dial = read_dial().get("arm")

    print("=" * 78)
    print("nestlayer 双裁决口对拍：外层成 / 内层半截  vs  内层齐才算")
    print("=" * 78)

    # 0) 接线
    for arm in (OUTER_RESIDUE_ARM, REQUIRE_INNER_ARM):
        check(f"handler 接线 {arm}", arm_module_ready(arm))

    # 1) 静态失败面：四份样本都不得被静态扫出明文/关键点
    for sid in ("alpha", "beta", "nest_fail", "nest_full"):
        st = scan_sample(sid)
        check(f"静态必失败面 {sid}", bool(st.get("static_failed")),
              f"string_count={st.get('string_count')}")

    # 2) 冻结迹解析（不跑动态）
    fail_trace_text = FROZEN_FAIL.read_text(encoding="utf-8")
    full_trace_text = FROZEN_FULL.read_text(encoding="utf-8")
    fail_model = parse_nest_trace(fail_trace_text)
    full_model = parse_nest_trace(full_trace_text)
    check("冻结 nest_fail 解析为嵌套且外层齐/内层 truncated",
          fail_model["nested"] and fail_model["outer_complete"]
          and fail_model["inner_status"] == "truncated" and not fail_model["inner_complete"],
          f"outer={fail_model['outer_status']} inner={fail_model['inner_status']}")
    check("冻结 nest_full 解析为双层齐",
          full_model["nested"] and full_model["outer_complete"] and full_model["inner_complete"],
          f"outer={full_model['outer_status']} inner={full_model['inner_status']}")

    exp_fail = load_expected("nest_fail")
    exp_full = load_expected("nest_full")
    residue = exp_fail["outer_residue_text"]
    full_text = exp_full["payload_text"]

    # 3) 同一 nest_fail，两个 arm 端到端对拍
    results: dict[str, dict] = {}
    for arm in (OUTER_RESIDUE_ARM, REQUIRE_INNER_ARM):
        print("-" * 78)
        print(f"换口：{arm}（{LABELS[arm]}） -> nest_fail")
        results[arm] = chain("nest_fail", arm)
        r = results[arm]
        dyn, rec, keys = r["dyn"], r["rec"], r["keys"]

        if arm == OUTER_RESIDUE_ARM:
            check("残文口 dyn 有交付且 payload==外层残文",
                  bool(dyn.get("delivered")) and dyn.get("delivery_tier") == TIER_OUTER_RESIDUE
                  and dyn.get("payload") == residue and dyn.get("ok") is True)
            check("残文口 rec 交付外层残文（got/delivery_body 精确相等）",
                  rec.get("delivered") is True and rec.get("delivery_tier") == TIER_OUTER_RESIDUE
                  and rec.get("got") == residue and rec.get("delivery_body") == residue
                  and rec.get("ok") is True)
            check("残文口明确不声称内层齐",
                  rec.get("inner_complete") is False
                  and rec.get("failure_state") == "inner_incomplete"
                  and rec.get("active_arm") == arm)
            check("残文口关键点只对外层子集交差且通过",
                  keys.get("ok") is True and keys.get("conjunction_scope") == "outer_subset"
                  and keys.get("outer_missing") == []
                  and "DEEP-SEAL-9K" in (keys.get("inner_missing") or []),
                  f"missing={keys.get('missing')} inner_missing={keys.get('inner_missing')}")
            check("残文口视图保留残文且带诚实裁决行",
                  residue in view_surface_text(rec)
                  and any("不声称内层完整" in str(x) for x in rec.get("lines") or []))
        else:
            check("齐内层口 dyn 无交付、payload 清空、dyn.ok=False",
                  dyn.get("delivered") is False and dyn.get("delivery_tier") == TIER_INNER_FAILED
                  and dyn.get("payload") == "" and dyn.get("ok") is False)
            check("齐内层口 rec 整次失败且 got/delivery_body 全空",
                  rec.get("delivered") is False and rec.get("delivery_tier") == TIER_INNER_FAILED
                  and rec.get("got") == "" and rec.get("delivery_body") == ""
                  and not rec.get("residue_text") and rec.get("ok") is False)
            check("齐内层口只暴露内层未齐失败态",
                  rec.get("failure_state") == "inner_incomplete"
                  and rec.get("inner_status") == "truncated"
                  and rec.get("active_arm") == arm
                  and any("内层未齐" in str(x) for x in rec.get("lines") or []))
            surface = view_surface_text(rec) + "\n" + view_surface_text(dyn)
            check("齐内层口观测面（lines/table）不泄露外层残文原文",
                  residue not in surface and "已扣留" in "\n".join(rec.get("lines") or []))
            check("齐内层口关键点全集合取失败且点名内层缺失",
                  keys.get("ok") is False and keys.get("conjunction_scope") == "full"
                  and "DEEP-SEAL-9K" in (keys.get("missing") or [])
                  and "DEEP-SEAL-9K" in (keys.get("inner_missing") or []))

    # 4) 同一失败样本上有无交付正文必须相反（核心硬指标）
    d_res = bool(results[OUTER_RESIDUE_ARM]["rec"].get("delivered"))
    d_req = bool(results[REQUIRE_INNER_ARM]["rec"].get("delivered"))
    check("同一 nest_fail 双口交付态相反（残文口有 / 齐内层口无）", d_res is True and d_req is False,
          f"residue_arm.delivered={d_res} require_inner.delivered={d_req}")
    body_res = results[OUTER_RESIDUE_ARM]["rec"].get("delivery_body") or ""
    body_req = results[REQUIRE_INNER_ARM]["rec"].get("delivery_body") or ""
    check("双口交付正文一个是外层残文、一个为空",
          body_res == residue and body_req == "")

    # 5) 换口翻转：切 dial 后用同一冻结模型做纯函数对拍
    pair = contrast_on_model(fail_model)
    check("纯模型对拍：残文口出残文",
          pair[OUTER_RESIDUE_ARM].get("delivery_tier") == TIER_OUTER_RESIDUE
          and pair[OUTER_RESIDUE_ARM].get("delivery_body") == residue)
    check("纯模型对拍：齐内层口无交付档",
          pair[REQUIRE_INNER_ARM].get("delivery_tier") == TIER_INNER_FAILED
          and pair[REQUIRE_INNER_ARM].get("delivery_body") == "")
    # 经 seam + 冻结迹（不跑二进制）换口
    for arm, expect_delivered in (
        (OUTER_RESIDUE_ARM, True),
        (REQUIRE_INNER_ARM, False),
    ):
        write_dial(arm, LABELS[arm])
        out = apply_to_bundle({"trace_path": str(FROZEN_FAIL)})
        check(f"冻结迹回放经 seam {arm} delivered={expect_delivered}",
              out.get("active_arm") == arm and bool(out.get("delivered")) is expect_delivered
              and out.get("delivery_tier") in (TIER_OUTER_RESIDUE, TIER_INNER_FAILED))

    # 6) 内外层都成功：两个 arm 都必须交完整文
    for arm in (OUTER_RESIDUE_ARM, REQUIRE_INNER_ARM):
        print("-" * 78)
        print(f"换口：{arm}（{LABELS[arm]}） -> nest_full")
        r = chain("nest_full", arm)
        dyn, rec, keys = r["dyn"], r["rec"], r["keys"]
        check(f"nest_full/{arm} 交付完整文且 ok",
              rec.get("delivery_tier") == TIER_FULL and rec.get("delivered") is True
              and rec.get("got") == full_text and rec.get("ok") is True
              and rec.get("inner_complete") is True and dyn.get("payload") == full_text)
        check(f"nest_full/{arm} 关键点全集齐",
              keys.get("ok") is True and keys.get("missing") == []
              and set(keys.get("got") or []) >= {"OUTER-SEAL-7Q", "DEEP-SEAL-9K"})

    # 7) 单层口径不许被本题改掉：alpha/beta 在两个 arm 下套件全过
    for arm in (OUTER_RESIDUE_ARM, REQUIRE_INNER_ARM):
        write_dial(arm, LABELS[arm])
        suite_out = run_suite(["alpha", "beta"])
        check(f"单层套件 alpha+beta 在 {arm} 下总评通过", bool(suite_out.get("ok")),
              f"policy_ready={suite_out.get('policy_ready')} reason={suite_out.get('policy_reason')}")
        for sid, want_key in (("alpha", load_expected("alpha")["payload_text"]),
                              ("beta", load_expected("beta")["payload_text"])):
            rec = recover(sid)  # 裸调用：内部也会按当前 dial 盖章，但单层不得改 got/ok
            check(f"单层 {sid} 还原口径不变（{arm}）",
                  rec.get("ok") is True and rec.get("got") == want_key
                  and rec.get("delivery_tier") == "single")
            keys = compare_keypoints(sid)
            check(f"单层 {sid} 关键点口径不变（{arm}）", keys.get("ok") is True and keys.get("missing") == [])

    # 8) 健壮性：脏输入不得崩
    weird_bundles = [
        {},
        {"payload": "plain"},
        {"got": ["K1"], "ok": True},
        {"trace_path": "/nonexistent/nest.trace"},
        {"trace_path": str(FROZEN_FAIL), "got": "x"},
        {"nest_scenario": {"nested": True, "outer": {"status": "ok", "text": "O"},
                           "inner": {"status": "truncated", "expected": 9, "got": 3}}},
        None,
    ]
    for arm in (OUTER_RESIDUE_ARM, REQUIRE_INNER_ARM):
        for i, b in enumerate(weird_bundles):
            try:
                out = adjudicate(b, arm)
                assert out.get("active_arm") == arm
            except Exception as exc:  # noqa: BLE001
                check(f"脏 bundle 不崩 {arm}#{i}", False, f"{type(exc).__name__}: {exc}")
            else:
                check(f"脏 bundle 不崩 {arm}#{i}", True)
    try:
        adjudicate({}, "not-a-real-arm")
        check("未知 arm 显式报错而非静默换口径", False)
    except ValueError:
        check("未知 arm 显式报错而非静默换口径", True)

    # 恢复进入前的 dial（若原本没有 arm，则留在本题第一 arm，方便后续人工观测）
    if saved_dial in (OUTER_RESIDUE_ARM, REQUIRE_INNER_ARM):
        write_dial(saved_dial, LABELS.get(saved_dial))
    else:
        write_dial(OUTER_RESIDUE_ARM, LABELS[OUTER_RESIDUE_ARM])

    print("=" * 78)
    print(f"断言 {checks} 项，失败 {len(failures)} 项")
    if failures:
        print("失败清单：")
        for f in failures:
            print("  -", f)
        return 1
    print("全部对拍通过：残文口交外层残文（只对外层子集交差、不称内层齐）；")
    print("齐内层口扣留残文、只报内层未齐；双口交付态相反；双齐交全文；单层口径不变。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
