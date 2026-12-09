#!/usr/bin/env bash
# 反复进出内外层断点，对拍「gdb 断点内存 / 动态迹 HEX / Python 独立还原 / 合取裁决」。
# 产物落在 fixtures/nestlayer/debug/：gdb_<mode>_run<i>.{log,trace} 与 mem_<mode>_run<i>/。
# 用法：bash fixtures/nestlayer/debug_nest_crosscheck.sh
set -euo pipefail

ROOT="$(CDPATH= cd -- "$(dirname "$0")/../.." && pwd)"
DBG="$ROOT/fixtures/nestlayer/debug"
mkdir -p "$DBG"

if [ -n "${GDB:-}" ]; then
  GDB_BIN="$GDB"
elif command -v gdb >/dev/null 2>&1; then
  GDB_BIN="$(command -v gdb)"
elif [ -x /home/node/toolchain/bin/gdb ]; then
  GDB_BIN="/home/node/toolchain/bin/gdb"
else
  echo "未找到 gdb（可设置 GDB=/path/to/gdb）" >&2
  exit 2
fi
echo "使用 gdb：$GDB_BIN"
"$GDB_BIN" --version | head -1

for mode in fail full; do
  BIN="$ROOT/samples/bin/sample_nest_${mode}"
  [ -x "$BIN" ] || { echo "缺少二进制 $BIN，请先 PATH 含 cc 运行 samples/build.sh" >&2; exit 2; }
  for i in 1 2; do
    TAG="${mode}_run${i}"
    LOG="$DBG/gdb_${TAG}.log"
    TRACE="$DBG/gdb_${TAG}.trace"
    MEM="$DBG/mem_${TAG}"
    GDB_SCRIPT="$DBG/gdb_${TAG}.gdb"
    rm -rf "$MEM" "$TRACE" "$LOG"
    mkdir -p "$MEM"

    cat > "$GDB_SCRIPT" <<EOF
set pagination off
set confirm off
break outer_decode
break unhex_field
break inner_decode
run
printf "GDB_STAGE outer_entry n=%zu enc=%p out=%p\\n", n, enc, out
dump binary memory ${MEM}/gdb_outer_enc.bin enc enc+n
set \$outer_n = n
finish
printf "GDB_STAGE outer_exit outer_bytes=%zu\\n", \$outer_n
dump binary memory ${MEM}/gdb_outer_decoded.bin outer outer+\$outer_n
continue
printf "GDB_STAGE unhex_hit hex_chars=%zu\\n", hex_chars
continue
printf "GDB_STAGE inner_entry n=%zu enc=%p\\n", n, enc
dump binary memory ${MEM}/gdb_inner_enc.bin enc enc+n
set \$inner_n = n
finish
printf "GDB_STAGE inner_exit inner_bytes=%zu\\n", \$inner_n
dump binary memory ${MEM}/gdb_inner_decoded.bin inner inner+\$inner_n
continue
quit
EOF

    echo "=== gdb 会话 $TAG ==="
    FOGLOAD_DUMP=1 FOGLOAD_TRACE="$TRACE" \
      "$GDB_BIN" -batch -x "$GDB_SCRIPT" "$BIN" >"$LOG" 2>&1 || true
    grep -E "GDB_STAGE|Breakpoint [0-9]+, (outer_decode|inner_decode|unhex_field)|exited normally|Error|error" "$LOG" | sed 's/^/  /' || true
  done
done

echo "=== Python 对拍 ==="
python3 "$ROOT/fixtures/nestlayer/crosscheck_gdb.py"
