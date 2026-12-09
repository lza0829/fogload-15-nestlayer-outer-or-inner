"""多层嵌套裁决核心：分层迹模型 + 两个裁决口共用的交付判定。

本题（fogload topic 15 / nestlayer）的两种口径：

* ``nest_outer_residue``（外层残可交）：外层解码已齐、内层失败或半截时，
  把**外层已解码残文**当作可交付正文；关键点合取只对外层子集交差；
  裁决结果里 ``inner_complete=False``，绝不声称内层齐。
* ``nest_require_inner``（内层未齐则败）：内层未齐则**整次抽取失败**，
  外层残文不得进入任何交付字段，只暴露 ``inner_incomplete`` 失败态。

不变量：

* 单层样本（alpha/beta，迹里没有 ``NEST_*`` 分层标记）走 ``single`` 档，
  ``ok`` / ``got`` / ``payload`` 原样保留——单层成败口径不被本题改动。
* 同一外层成内层败样本，两个 arm 的 ``delivered`` 必须相反。
* 内外层都齐时，两个 arm 都交付完整正文（``full`` 档）。
* 所有入口对缺字段/坏迹/空包都不得抛异常（嵌套路径不崩）。

handler 的 ``apply(bundle)`` 只是把固定 arm 名交给 :func:`adjudicate`；
裁决纯函数化，模型始终从迹文件或显式 scenario 重新解析，因此重复 apply 幂等。
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

#: 两个裁决口（与 fogload.topic.json 的 arms 一致）
OUTER_RESIDUE_ARM = "nest_outer_residue"
REQUIRE_INNER_ARM = "nest_require_inner"
ARMS = (OUTER_RESIDUE_ARM, REQUIRE_INNER_ARM)

#: 交付档：完整文 / 外层残文档 / 内层失败档（无交付）/ 外层失败 / 单层原样
TIER_FULL = "full"
TIER_OUTER_RESIDUE = "outer_residue"
TIER_INNER_FAILED = "inner_failed"
TIER_OUTER_FAILED = "outer_failed"
TIER_SINGLE = "single"

TIER_LABELS = {
    TIER_FULL: "内外层齐·完整文",
    TIER_OUTER_RESIDUE: "外层残文档（内层未齐）",
    TIER_INNER_FAILED: "内层未齐失败档（残文扣留）",
    TIER_OUTER_FAILED: "外层失败档",
    TIER_SINGLE: "单层样本（原口径）",
}

FAILURE_INNER_INCOMPLETE = "inner_incomplete"
FAILURE_OUTER_FAILED = "outer_failed"

SCOPE_FULL = "full"
SCOPE_OUTER_SUBSET = "outer_subset"
SCOPE_SINGLE = "single"

_VERDICT_LINE_PREFIX = "【裁决】"


# --------------------------------------------------------------------------- #
# 迹 / bundle -> 分层模型
# --------------------------------------------------------------------------- #

def _kv(tokens: str) -> dict[str, str]:
    out: dict[str, str] = {}
    for tok in tokens.split():
        if "=" in tok:
            k, v = tok.split("=", 1)
            out[k] = v
    return out


def _as_int(value: Any) -> int | None:
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def parse_nest_trace(text: str) -> dict[str, Any]:
    """解析嵌套样本的 trace 文本（只认 NEST_* 分层行，兼容经典 EVENT/HEX/PAYLOAD/KEYPOINT）。"""
    model: dict[str, Any] = {
        "nested": False,
        "meta": {},
        "outer": {},
        "inner": {},
        "outer_text": None,
        "inner_text": None,
        "outer_keypoints": [],
        "inner_keypoints": [],
        "payload_lines": [],
        "keypoint_lines": [],
        "hex_stages": [],
    }
    for line in text.splitlines():
        if line.startswith("EVENT "):
            fields = _kv(line[6:])
            model["hex_stages"].append(
                {"stage": fields.get("stage"), "len": _as_int(fields.get("len")), "hex": None}
            )
        elif line.startswith("HEX ") and model["hex_stages"]:
            model["hex_stages"][-1]["hex"] = line[4:].strip()
        elif line.startswith("NEST_META "):
            model["meta"] = _kv(line[10:])
            model["nested"] = True
        elif line.startswith("NEST_LAYER "):
            fields = _kv(line[11:])
            layer = fields.pop("layer", None)
            if layer in ("outer", "inner"):
                model[layer].update({k: (_as_int(v) if k in ("expected", "got", "len") else v)
                                     for k, v in fields.items()})
                model["nested"] = True
        elif line.startswith("NEST_TEXT "):
            # 形如 ``NEST_TEXT layer=outer <正文>``；正文允许含空格，按第一个空格切
            rest = line[10:]
            if " " in rest:
                layer_field, text = rest.split(" ", 1)
                if layer_field.startswith("layer="):
                    layer = layer_field.split("=", 1)[1]
                    if layer == "outer":
                        model["outer_text"] = text
                    elif layer == "inner":
                        model["inner_text"] = text
                    model["nested"] = True
        elif line.startswith("NEST_KEYPOINT "):
            parts = line[14:].split(" ", 2)
            if len(parts) >= 2 and parts[0].startswith("layer="):
                layer = parts[0].split("=", 1)[1]
                kp = parts[1] if len(parts) > 1 else ""
                if layer == "outer" and kp:
                    model["outer_keypoints"].append(kp)
                elif layer == "inner" and kp:
                    model["inner_keypoints"].append(kp)
        elif line.startswith("PAYLOAD "):
            model["payload_lines"].append(line[8:])
        elif line.startswith("KEYPOINT "):
            model["keypoint_lines"].append(line[9:])
    return finalize_model(model)


def finalize_model(model: dict[str, Any]) -> dict[str, Any]:
    """补出每一层的规范化成败判定。"""
    outer = model.get("outer") or {}
    inner = model.get("inner") or {}

    outer_status = str(outer.get("status") or ("ok" if model.get("outer_text") else "absent"))
    inner_status = str(inner.get("status") or ("ok" if model.get("inner_text") else "absent"))

    expected = inner.get("expected")
    got = inner.get("got")
    length_mismatch = (
        isinstance(expected, int) and isinstance(got, int) and got < expected
    )

    model["outer_status"] = outer_status
    model["inner_status"] = inner_status
    model["outer_complete"] = outer_status == "ok" and bool(model.get("outer_text"))
    # truncated/partial/failed 以及长度不足都算内层未齐
    model["inner_complete"] = (
        inner_status == "ok"
        and bool(model.get("inner_text"))
        and not length_mismatch
    )
    model["inner_incomplete"] = not model["inner_complete"]
    model["residue_text"] = model.get("outer_text")
    model["full_text"] = model.get("inner_text") if model["inner_complete"] else None
    return model


def _model_from_scenario(scn: dict[str, Any]) -> dict[str, Any]:
    """把测试/调用方直接给的 scenario 字典规整成模型（兼容多种字段写法）。"""
    scn = scn if isinstance(scn, dict) else {}
    outer_in = scn.get("outer") if isinstance(scn.get("outer"), dict) else {}
    inner_in = scn.get("inner") if isinstance(scn.get("inner"), dict) else {}

    def _layer(inp: dict[str, Any], text_keys: tuple[str, ...]) -> dict[str, Any]:
        text = None
        for k in text_keys:
            if inp.get(k):
                text = str(inp[k])
                break
        return {
            "status": inp.get("status") or ("ok" if text else "absent"),
            "expected": _as_int(inp.get("expected") or inp.get("expected_len") or inp.get("declared_len")),
            "got": _as_int(inp.get("got") or inp.get("got_len") or inp.get("embedded_len")),
            "len": _as_int(inp.get("len")),
            "text": text,
            "keypoints": list(inp.get("keypoints") or []),
        }

    outer = _layer(outer_in, ("text", "residue_text", "body"))
    inner = _layer(inner_in, ("text", "full_text", "body", "prefix_text"))

    model = {
        "nested": bool(scn.get("nested", True)),
        "meta": dict(scn.get("meta") or {}),
        "outer": {k: v for k, v in outer.items() if k != "text"},
        "inner": {k: v for k, v in inner.items() if k != "text"},
        "outer_text": outer.get("text") or scn.get("outer_text") or scn.get("residue_text"),
        "inner_text": inner.get("text") or scn.get("inner_text") or scn.get("full_text"),
        "outer_keypoints": list(outer.get("keypoints") or scn.get("outer_keypoints") or []),
        "inner_keypoints": list(inner.get("keypoints") or scn.get("inner_keypoints") or []),
        "payload_lines": [],
        "keypoint_lines": list(scn.get("keypoints") or []),
        "hex_stages": [],
    }
    return finalize_model(model)


def _flat_model(bundle: dict[str, Any]) -> dict[str, Any]:
    """没有分层证据时，把 bundle 当单层样本（alpha/beta 或普通调用）。"""
    payload = bundle.get("payload")
    if payload is None:
        got = bundle.get("got")
        payload = got if isinstance(got, str) else None
    kps = bundle.get("keypoints")
    if kps is None:
        got = bundle.get("got")
        kps = got if isinstance(got, list) else []
    return finalize_model(
        {
            "nested": False,
            "meta": {},
            "outer": {"status": "ok" if payload else "empty"},
            "inner": {"status": "absent"},
            "outer_text": payload,
            "inner_text": None,
            "outer_keypoints": list(kps or []),
            "inner_keypoints": [],
            "payload_lines": [payload] if payload else [],
            "keypoint_lines": list(kps or []),
            "hex_stages": [],
        }
    )


def build_model(bundle: dict[str, Any] | None) -> dict[str, Any]:
    """从 policy bundle 构造分层模型；任何输入都安全降级。"""
    bundle = bundle if isinstance(bundle, dict) else {}

    explicit = bundle.get("nest_model") or bundle.get("nest_scenario") or bundle.get("scenario")
    if isinstance(explicit, dict):
        return _model_from_scenario(explicit)

    trace_path = bundle.get("trace_path")
    if not trace_path:
        dyn = bundle.get("dynamic")
        if isinstance(dyn, dict):
            trace_path = dyn.get("trace_path")
    if trace_path:
        try:
            p = Path(str(trace_path))
            if p.is_file():
                text = p.read_text(encoding="utf-8", errors="replace")
                model = parse_nest_trace(text)
                if model.get("nested"):
                    return model
                # 经典单层迹：仍可复用解析出的 PAYLOAD/KEYPOINT
                model["nested"] = False
                return finalize_model(model)
        except Exception:  # noqa: BLE001 - 裁决路径不许被坏迹打崩
            pass

    if bundle.get("nested"):
        return _model_from_scenario(bundle)

    return _flat_model(bundle)


# --------------------------------------------------------------------------- #
# 裁决
# --------------------------------------------------------------------------- #

def _observed_keypoints(bundle: dict[str, Any], model: dict[str, Any]) -> set[str]:
    observed = set(model.get("keypoint_lines") or [])
    observed.update(model.get("outer_keypoints") or [])
    observed.update(model.get("inner_keypoints") or [])
    kps = bundle.get("keypoints")
    if isinstance(kps, list):
        observed.update(str(k) for k in kps)
    got = bundle.get("got")
    if isinstance(got, list):
        observed.update(str(k) for k in got)
    return {k for k in observed if k}


def _expected_scopes(bundle: dict[str, Any], model: dict[str, Any]) -> tuple[list[str], list[str]]:
    outer_want = list(bundle.get("outer_expected") or model.get("outer_keypoints") or [])
    inner_want = list(bundle.get("inner_expected") or model.get("inner_keypoints") or [])
    # 显式 expected 全集（compare_keypoints 注入）优先
    all_want = bundle.get("expected_keypoints")
    if isinstance(all_want, list) and all_want:
        # 若调用方只给全集，按模型层归属不好拆；保持 outer/inner 已给的拆分，缺省把全集归内层补?
        if not outer_want and not inner_want:
            return list(all_want), []
    return [str(k) for k in outer_want], [str(k) for k in inner_want]


def _verdict_lines(arm: str, tier: str, model: dict[str, Any], body: str, scope: str) -> list[str]:
    arm_label = "外层残可交" if arm == OUTER_RESIDUE_ARM else "内层未齐则败"
    lines = [f"{_VERDICT_LINE_PREFIX}裁决口={arm_label}；交付档={TIER_LABELS[tier]}（{tier}）"]
    if tier == TIER_FULL:
        lines.append(f"{_VERDICT_LINE_PREFIX}内外层均齐，交付完整正文（{len(body)} 字符）。")
    elif tier == TIER_OUTER_RESIDUE:
        inner = model.get("inner") or {}
        lines.append(
            f"{_VERDICT_LINE_PREFIX}外层已解码成残文（{len(body)} 字符）准予交付；"
            f"内层状态={model.get('inner_status')}（expected={inner.get('expected')} got={inner.get('got')}），"
            "内层未齐，不声称内层完整；关键点仅按外层子集交差。"
        )
    elif tier == TIER_INNER_FAILED:
        inner = model.get("inner") or {}
        lines.append(
            f"{_VERDICT_LINE_PREFIX}内层未齐（status={model.get('inner_status')}，"
            f"expected={inner.get('expected')} got={inner.get('got')}），整次抽取失败；"
            "外层残文扣留不交付，仅可见内层未齐失败态。"
        )
    elif tier == TIER_OUTER_FAILED:
        lines.append(f"{_VERDICT_LINE_PREFIX}外层未成功（status={model.get('outer_status')}），无残文可交付。")
    else:
        lines.append(f"{_VERDICT_LINE_PREFIX}单层样本，沿用原成败口径（scope={scope}）。")
    return lines


def _apply_verdict_view(out: dict[str, Any], new_lines: list[str], summary: str) -> None:
    """把裁决写进观测视图；重复 apply 时先摘掉旧裁决行，保证幂等不堆积。"""
    old_lines = [ln for ln in (out.get("lines") or []) if not str(ln).startswith(_VERDICT_LINE_PREFIX)]
    out["lines"] = old_lines + new_lines
    out["summary"] = summary


def _withhold_residue_from_view(out: dict[str, Any], residue: str) -> None:
    """require-inner 档：外层残文不得从观测 lines/table 里漏出，改写为扣留说明。"""
    if not residue:
        return
    withheld = "外层残文：已扣留（内层未齐，本裁决口不交付外层残文）"
    new_lines: list[str] = []
    for ln in out.get("lines") or []:
        s = str(ln)
        if residue in s or s.startswith("外层残文："):
            new_lines.append(withheld)
        else:
            new_lines.append(s)
    out["lines"] = new_lines
    table = out.get("table")
    if isinstance(table, dict) and isinstance(table.get("rows"), list):
        rows = []
        for row in table["rows"]:
            if isinstance(row, list):
                rows.append(["（外层残文已扣留）" if isinstance(c, str) and residue in c else c for c in row])
            else:
                rows.append(row)
        table["rows"] = rows


def _sanitize_withheld_bundle(out: dict[str, Any], residue: str) -> None:
    """失败档下把 bundle 内嵌套引用里的残文交付面一并清空（不改原始输入对象）。"""
    _withhold_residue_from_view(out, residue)
    dyn = out.get("dynamic")
    if isinstance(dyn, dict):
        dyn2 = dict(dyn)
        if "payload" in dyn2:
            dyn2["payload"] = ""
        if isinstance(dyn2.get("got"), str):
            dyn2["got"] = ""
        _withhold_residue_from_view(dyn2, residue)
        out["dynamic"] = dyn2
    # 注意：out["nest_model"] 是从迹文件解析的诊断模型（二次 apply 的确定性来源），
    # 不在交付字段白名单内，保留原样；交付面由 payload/got/delivery_* 与 lines/table 承担。


def adjudicate(bundle: dict[str, Any] | None, arm: str) -> dict[str, Any]:
    """按指定 arm 对一个 engine bundle 做裁决，返回新的 bundle dict（不改入参）。"""
    if arm not in ARMS:
        # 未知名裁决口不应静默换口径；但也不允许打崩调用链
        raise ValueError(f"unknown nest policy arm: {arm!r}")

    src = bundle if isinstance(bundle, dict) else {}
    out = dict(src)
    model = build_model(src)

    out["active_arm"] = arm
    out["policy_applied"] = True
    out["policy_ready"] = True
    out["arm_label"] = TIER_LABELS  # 供页面/脚本取中文档名映射（无副作用）

    is_keypoint_bundle = isinstance(src.get("got"), list)
    is_recover_bundle = isinstance(src.get("got"), str) and "want" in src
    is_dynamic_bundle = "payload" in src and isinstance(src.get("payload"), str)

    # ---- 单层：口径原样，只盖裁决章 ----
    if not model.get("nested"):
        body = src.get("payload") if is_dynamic_bundle else (src.get("got") if isinstance(src.get("got"), str) else "")
        body = body or ""
        out.update(
            {
                "delivery_tier": TIER_SINGLE,
                "tier_label": TIER_LABELS[TIER_SINGLE],
                "delivered": bool(body.strip()),
                "delivery_present": bool(body.strip()),
                "delivery_body": body,
                "delivered_text": body,
                "outer_complete": True,
                "inner_complete": None,
                "outer_status": model.get("outer_status", "ok"),
                "inner_status": "absent",
                "failure_state": None,
                "conjunction_scope": SCOPE_SINGLE,
                "conjunction_ok": bool(src.get("ok", True)),
            }
        )
        vlines = _verdict_lines(arm, TIER_SINGLE, model, body, SCOPE_SINGLE)
        _apply_verdict_view(out, vlines, f"[{TIER_LABELS[TIER_SINGLE]}] 单层样本成败口径不变；裁决口={arm}")
        return out

    # ---- 嵌套：先定档 ----
    outer_ok = bool(model.get("outer_complete"))
    inner_ok = bool(model.get("inner_complete"))
    residue = model.get("residue_text") or ""
    full = model.get("full_text") or ""
    observed_kps = _observed_keypoints(src, model)
    outer_want, inner_want = _expected_scopes(src, model)

    if outer_ok and inner_ok:
        tier = TIER_FULL
        body = full
        delivered = True
        verdict_ok = True
        scope = SCOPE_FULL
        failure_state = None
        reason = None
    elif outer_ok and not inner_ok:
        if arm == OUTER_RESIDUE_ARM:
            tier = TIER_OUTER_RESIDUE
            body = residue
            delivered = bool(residue)
            # 外层子集合取：只要求外层关键点命中
            outer_hit = [k for k in outer_want if k in observed_kps]
            outer_missing = [k for k in outer_want if k not in observed_kps]
            verdict_ok = not outer_missing if outer_want else True
            scope = SCOPE_OUTER_SUBSET
            failure_state = FAILURE_INNER_INCOMPLETE
            reason = "outer_decoded_inner_incomplete"
        else:
            tier = TIER_INNER_FAILED
            body = ""
            delivered = False
            verdict_ok = False
            scope = SCOPE_FULL
            failure_state = FAILURE_INNER_INCOMPLETE
            reason = "inner_incomplete_residue_withheld"
    else:
        tier = TIER_OUTER_FAILED
        body = ""
        delivered = False
        verdict_ok = False
        scope = SCOPE_FULL
        failure_state = FAILURE_OUTER_FAILED
        reason = "outer_decode_failed"

    out.update(
        {
            "ok": verdict_ok,
            "delivery_tier": tier,
            "tier_label": TIER_LABELS[tier],
            "delivered": delivered,
            "delivery_present": delivered,
            "delivery_body": body,
            "delivered_text": body,
            "outer_complete": outer_ok,
            "inner_complete": inner_ok,
            "outer_status": model.get("outer_status"),
            "inner_status": model.get("inner_status"),
            "failure_state": failure_state,
            "failure_reason": reason,
            "conjunction_scope": scope,
            "conjunction_ok": verdict_ok,
            "nest_verdict": {
                "tier": tier,
                "outer_status": model.get("outer_status"),
                "inner_status": model.get("inner_status"),
                "outer_expected": (model.get("outer") or {}).get("expected"),
                "inner_expected": (model.get("inner") or {}).get("expected"),
                "inner_got": (model.get("inner") or {}).get("got"),
                "outer_keypoints": model.get("outer_keypoints") or [],
                "inner_keypoints": model.get("inner_keypoints") or [],
                "outer_want": outer_want,
                "inner_want": inner_want,
                "observed_keypoints": sorted(observed_kps),
            },
        }
    )

    # 残文只在残文策略的交付字段里出现；require-inner 的任何交付别名字段都为空。
    if tier == TIER_OUTER_RESIDUE:
        out["residue_text"] = residue
        out["outer_residue_text"] = residue
    else:
        out.pop("residue_text", None)
        out.pop("outer_residue_text", None)

    # require-inner 失败档：观测视图、嵌套 dynamic、附着模型里的外层残文一并扣留
    if tier == TIER_INNER_FAILED:
        _sanitize_withheld_bundle(out, residue)

    vlines = _verdict_lines(arm, tier, model, body, scope)

    # ---- 按 bundle 种类把裁决落到既有消费字段 ----
    if is_keypoint_bundle:
        if tier == TIER_OUTER_RESIDUE:
            outer_missing = [k for k in outer_want if k not in observed_kps]
            inner_missing = [k for k in inner_want if k not in observed_kps]
            out["ok"] = not outer_missing
            out["missing"] = outer_missing
            out["outer_missing"] = outer_missing
            out["inner_missing"] = inner_missing
            out["keypoint_scope"] = "outer_subset"
            vlines.append(
                f"{_VERDICT_LINE_PREFIX}关键点合取（外层子集）：外层命中 "
                f"{len(outer_want) - len(outer_missing)}/{len(outer_want)}；"
                f"内层关键点 {inner_want or '（未声明）'} 不纳入本次交差。"
            )
        else:
            # full / inner_failed / outer_failed：全集合取，沿用原始 missing 并补分层明细
            raw_missing = src.get("missing")
            if isinstance(raw_missing, list):
                out["missing"] = list(raw_missing)
            else:
                out["missing"] = [k for k in (outer_want + inner_want) if k not in observed_kps]
            out["outer_missing"] = [k for k in outer_want if k not in observed_kps]
            out["inner_missing"] = [k for k in inner_want if k not in observed_kps]
            out["ok"] = bool(src.get("ok", verdict_ok)) if tier == TIER_FULL else False
            out["keypoint_scope"] = "full"
            if tier == TIER_INNER_FAILED:
                vlines.append(
                    f"{_VERDICT_LINE_PREFIX}关键点合取（全集）不通过：内层未齐，"
                    f"内层缺失 {out['inner_missing'] or '（见内层状态）'}；残文档不成立。"
                )
        out["conjunction_ok"] = bool(out.get("ok"))
        _apply_verdict_view(out, vlines, f"[合取裁决·{TIER_LABELS[tier]}] {arm}")
        return out

    if is_recover_bundle:
        # 还原 bundle：canonical got 就是交付正文；失败档清空，绝不把残文放进 got
        out["got"] = body
        out["ok"] = verdict_ok
        out["restoration_ok"] = verdict_ok
        _apply_verdict_view(out, vlines, f"[还原裁决·{TIER_LABELS[tier]}] {arm}")
        return out

    if is_dynamic_bundle:
        out["payload"] = body
        out["ok"] = verdict_ok
        _apply_verdict_view(out, vlines, f"[动态迹裁决·{TIER_LABELS[tier]}] {arm}")
        return out

    # 其它形态（直接 handler.apply(场景 dict)）：只盖裁决字段与视图行
    _apply_verdict_view(out, vlines, f"[嵌套裁决·{TIER_LABELS[tier]}] {arm}")
    return out


def contrast_on_model(model: dict[str, Any]) -> dict[str, dict[str, Any]]:
    """对同一分层模型分别跑两个 arm，返回两边裁决（供换口对拍/测试）。"""
    return {
        arm: adjudicate({"nest_model": model}, arm)
        for arm in (OUTER_RESIDUE_ARM, REQUIRE_INNER_ARM)
    }
