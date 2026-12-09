#!/usr/bin/env python3
"""调试器断点对拍：gdb 在内外层解码断点处 dump 的内存 <-> 动态迹 HEX <-> Python 独立重放。

由 debug_nest_crosscheck.sh 驱动（每个模式跑两轮，反复进出内外层断点）。
校验链条：

  gdb outer_decode 入口 enc 内存 == 迹 stage=outer_enc HEX
  gdb outer_decode 返回后 outer 内存 == 迹 stage=outer_decoded HEX
                                 == outer_enc XOR 0x5A（独立还原）
  外层信封 inner_hex 字段反 hex    == gdb inner_decode 入口 enc == 迹 inner_enc HEX
  gdb inner_decode 返回后 inner 内存 == 迹 stage=inner_decoded HEX
                                 == inner_enc XOR 0x37（独立还原）== NEST_TEXT layer=inner
  最后把同一轮迹喂给两个裁决口，核对「还原 -> 合取」的交付档。

任何一环不一致即退出码 1。
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from engine.nest_adjudicate import (  # noqa: E402
    OUTER_RESIDUE_ARM,
    REQUIRE_INNER_ARM,
    adjudicate,
    parse_nest_trace,
)

DEBUG_DIR = ROOT / "fixtures" / "nestlayer" / "debug"
MODES = ("fail", "full")
RUNS = (1, 2)
OUTER_KEY = 0x5A
INNER_KEY = 0x37

failures: list[str] = []
count = 0


def check(name: str, cond: bool, detail: str = "") -> None:
    global count
    count += 1
    print(f"[{'PASS' if cond else 'FAIL'}] {name}" + (f" —— {detail}" if detail else ""))
    if not cond:
        failures.append(name)


def read_bin(path: Path) -> bytes:
    return path.read_bytes() if path.is_file() else b""


def trace_stages(trace_text: str) -> dict[str, bytes]:
    """从迹里取每个 EVENT stage 后紧跟的 HEX 字节。"""
    stages: dict[str, bytes] = {}
    stage = None
    for line in trace_text.splitlines():
        if line.startswith("EVENT "):
            m = re.search(r"stage=(\S+)", line)
            stage = m.group(1) if m else None
        elif line.startswith("HEX ") and stage:
            try:
                stages[stage] = bytes.fromhex(line[4:].strip())
            except ValueError:
                stages[stage] = b""
    return stages


def xor_bytes(data: bytes, key: int) -> bytes:
    return bytes(b ^ key for b in data)


def extract_hex_field(envelope: str, field: str = "inner_hex=") -> bytes:
    i = envelope.index(field) + len(field)
    j = envelope.find("|", i)
    hx = envelope[i:j if j >= 0 else len(envelope)]
    return bytes.fromhex(hx)


def main() -> int:
    print("=" * 80)
    print("gdb 内外层断点 <-> 迹 <-> 独立重放 对拍（fail/full × 两轮）")
    print("=" * 80)

    for mode in MODES:
        expect_inner_len = 28 if mode == "fail" else 63
        expect_outer_len = 189 if mode == "fail" else 259
        expect_status = "truncated" if mode == "fail" else "ok"
        for run_i in RUNS:
            tag = f"{mode}/run{run_i}"
            trace_path = DEBUG_DIR / f"gdb_{mode}_run{run_i}.trace"
            log_path = DEBUG_DIR / f"gdb_{mode}_run{run_i}.log"
            mem = DEBUG_DIR / f"mem_{mode}_run{run_i}"
            if not trace_path.is_file() or not log_path.is_file():
                check(f"{tag} 调试产物存在", False, f"缺 {trace_path.name} 或 {log_path.name}")
                continue

            trace_text = trace_path.read_text(encoding="utf-8", errors="replace")
            log_text = log_path.read_text(encoding="utf-8", errors="replace")
            stages = trace_stages(trace_text)

            # 0) 调试器确实进出了内外层断点
            check(f"{tag} gdb 命中 outer_decode 断点", "Breakpoint 1, outer_decode" in log_text)
            check(f"{tag} gdb 命中 inner_decode 断点", "Breakpoint" in log_text and "inner_decode" in log_text)
            check(f"{tag} gdb 记录外层入口长度", f"GDB_STAGE outer_entry n=" in log_text)
            check(f"{tag} gdb 完成 finish 出外层缓冲", "GDB_STAGE outer_exit" in log_text)
            check(f"{tag} gdb 完成 finish 出内层缓冲", "GDB_STAGE inner_exit" in log_text)
            check(f"{tag} 被调试进程正常退出", "exited normally" in log_text)

            # 1) 外层入口 enc == 迹 outer_enc
            gdb_outer_enc = read_bin(mem / "gdb_outer_enc.bin")
            tr_outer_enc = stages.get("outer_enc", b"")
            check(f"{tag} outer 入口内存 == 迹 outer_enc",
                  gdb_outer_enc == tr_outer_enc and len(gdb_outer_enc) == expect_outer_len,
                  f"gdb={len(gdb_outer_enc)} trace={len(tr_outer_enc)} expected={expect_outer_len}")

            # 2) 外层返回后 out == 迹 outer_decoded == XOR 重放
            gdb_outer_dec = read_bin(mem / "gdb_outer_decoded.bin")
            tr_outer_dec = stages.get("outer_decoded", b"")
            replay_outer = xor_bytes(tr_outer_enc, OUTER_KEY)
            check(f"{tag} outer 出口内存 == 迹 outer_decoded",
                  gdb_outer_dec == tr_outer_dec and len(gdb_outer_dec) == expect_outer_len,
                  f"gdb={len(gdb_outer_dec)} trace={len(tr_outer_dec)} expected={expect_outer_len}")
            check(f"{tag} 外层独立 XOR0x5A 重放一致", replay_outer == tr_outer_dec)
            envelope = tr_outer_dec.decode("ascii", errors="replace")
            check(f"{tag} 外层残文含 outer_keypoint 字段",
                  "outer_keypoint=OUTER-SEAL-7Q" in envelope)

            # 3) 信封 inner_hex -> 内层密文 == gdb inner 入口 == 迹 inner_enc
            nested_inner_enc = extract_hex_field(envelope)
            gdb_inner_enc = read_bin(mem / "gdb_inner_enc.bin")
            tr_inner_enc = stages.get("inner_enc", b"")
            check(f"{tag} 信封内嵌 inner_hex == gdb inner 入口",
                  nested_inner_enc == gdb_inner_enc == tr_inner_enc
                  and len(nested_inner_enc) == expect_inner_len,
                  f"len={len(nested_inner_enc)}")

            # 4) 内层返回后 out == 迹 inner_decoded == XOR0x37 重放 == NEST_TEXT
            gdb_inner_dec = read_bin(mem / "gdb_inner_decoded.bin")
            tr_inner_dec = stages.get("inner_decoded", b"")
            replay_inner = xor_bytes(tr_inner_enc, INNER_KEY)
            model = parse_nest_trace(trace_text)
            check(f"{tag} inner 出口内存 == 迹 inner_decoded",
                  gdb_inner_dec == tr_inner_dec and len(gdb_inner_dec) == expect_inner_len)
            check(f"{tag} 内层独立 XOR0x37 重放一致", replay_inner == tr_inner_dec)
            check(f"{tag} 重放内层 == NEST_TEXT layer=inner",
                  replay_inner.decode("ascii", errors="replace") == (model.get("inner_text") or ""))
            check(f"{tag} 层状态符合预期 {expect_status}",
                  model.get("inner_status") == expect_status
                  and (model.get("inner") or {}).get("got") == expect_inner_len)

            # 5) 还原结果对接合取裁决（同一轮迹，两个口）
            bundle = {"trace_path": str(trace_path)}
            r_res = adjudicate(bundle, OUTER_RESIDUE_ARM)
            r_req = adjudicate(bundle, REQUIRE_INNER_ARM)
            if mode == "fail":
                check(f"{tag} 合取对拍：残文口交付外层残文",
                      r_res.get("delivery_tier") == "outer_residue"
                      and r_res.get("delivery_body") == envelope
                      and r_res.get("ok") is True
                      and r_res.get("inner_complete") is False)
                check(f"{tag} 合取对拍：齐内层口无交付且失败档",
                      r_req.get("delivery_tier") == "inner_failed"
                      and r_req.get("delivered") is False
                      and r_req.get("delivery_body") == ""
                      and r_req.get("ok") is False)
                check(f"{tag} 双口交付态相反",
                      bool(r_res.get("delivered")) is True and bool(r_req.get("delivered")) is False)
            else:
                full = "NEST-INNER-V2|deep-clearance|kp=DEEP-SEAL-9K|end=INNER-COMPLETE"
                check(f"{tag} 合取对拍：双齐时两口都交完整文",
                      r_res.get("delivery_tier") == "full" and r_req.get("delivery_tier") == "full"
                      and r_res.get("delivery_body") == full and r_req.get("delivery_body") == full
                      and r_res.get("ok") and r_req.get("ok"))

    print("=" * 80)
    print(f"对拍断言 {count} 项，失败 {len(failures)} 项")
    if failures:
        for f in failures:
            print("  -", f)
        return 1
    print("调试器断点内外层还原与合取对拍全部一致。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
