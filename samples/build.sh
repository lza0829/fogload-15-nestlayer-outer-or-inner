#!/bin/sh
set -eu
ROOT="$(CDPATH= cd -- "$(dirname "$0")" && pwd)"
mkdir -p "$ROOT/bin"
cc -O0 -g -o "$ROOT/bin/sample_alpha" "$ROOT/src/sample_alpha.c"
cc -O0 -g -o "$ROOT/bin/sample_beta" "$ROOT/src/sample_beta.c"
# 双层嵌套样本：同一源码两种构建（full=内外双齐；fail=外层成、内层半截）
cc -O0 -g -o "$ROOT/bin/sample_nest_full" "$ROOT/src/sample_nest.c"
cc -O0 -g -DNEST_INNER_FAIL -o "$ROOT/bin/sample_nest_fail" "$ROOT/src/sample_nest.c"
echo "built alpha beta nest_full nest_fail"
