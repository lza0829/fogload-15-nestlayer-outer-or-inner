#!/usr/bin/env python3
"""构造「双层嵌套混淆」样本 sample_nest.c 与对应 expected JSON。

协议（与 engine/nest_adjudicate.py 的迹解析严格对应）：

  外层：FOGLOAD-NEST-OUTER-V1|outer_status=ok|outer_keypoint=<OUTER_KP>|
        inner_algo=xor37|inner_decl_len=<L>|inner_hex=<内层密文hex>|outer_tail=END-OUTER
        —— 整段用 XOR 0x5A 编码成 OUTER_ENC，运行时 outer_decode 解开，得到「外层残文」。
  内层：inner_hex 反 hex 后逐字节 XOR 0x37，得到真正的正文 INNER_FULL。
        full 构建（-DNEST_INNER_FAIL 未定义）：内层完整，含 INNER_KP 与结束标记。
        fail 构建（-DNEST_INNER_FAIL）：inner_hex 只含前 FAIL_H 字节（半截），
        inner_decl_len 仍声明全长 L，运行时判定 status=truncated。

关键约束：明文/关键点绝不以 C 字符串字面量出现（只在本生成器与 C 注释里），
二进制静态扫读必须保持失败面。

用法：python3 samples/tools/gen_nest_sample.py
"""

from __future__ import annotations

import json
from pathlib import Path

TOOLS_DIR = Path(__file__).resolve().parent
SAMPLES_DIR = TOOLS_DIR.parent
SRC_C = SAMPLES_DIR / "src" / "sample_nest.c"
EXPECTED_DIR = SAMPLES_DIR / "expected"

OUTER_XOR = 0x5A
INNER_XOR = 0x37

OUTER_KP = "OUTER-SEAL-7Q"
INNER_KP = "DEEP-SEAL-9K"

INNER_FULL = "NEST-INNER-V2|deep-clearance|kp=DEEP-SEAL-9K|end=INNER-COMPLETE"
# 半截切点：恰好切在第二个字段之后，前缀不含内层关键点与结束标记
FAIL_H = INNER_FULL.index("|kp=")  # 28 => "NEST-INNER-V2|deep-clearance"
INNER_PREFIX = INNER_FULL[:FAIL_H]
assert INNER_KP not in INNER_PREFIX and "INNER-COMPLETE" not in INNER_PREFIX

OUTER_TEMPLATE = (
    "FOGLOAD-NEST-OUTER-V1|outer_status=ok|outer_keypoint={outer_kp}|"
    "inner_algo=xor37|inner_decl_len={decl}|inner_hex={inner_hex}|outer_tail=END-OUTER"
)


def xor_bytes(text: str, key: int) -> bytes:
    return bytes(b ^ key for b in text.encode("ascii"))


def c_array(name: str, data: bytes, per_line: int = 12) -> str:
    lines = [f"static const unsigned char {name}[] = {{"]
    for i in range(0, len(data), per_line):
        chunk = ", ".join(f"0x{b:02x}" for b in data[i : i + per_line])
        suffix = "," if i + per_line < len(data) else ""
        lines.append(f"    {chunk}{suffix}")
    lines.append("};")
    return "\n".join(lines)


def build_envelope(inner_embedded: bytes, declared_len: int) -> str:
    return OUTER_TEMPLATE.format(
        outer_kp=OUTER_KP,
        decl=declared_len,
        inner_hex=inner_embedded.hex(),
    )


def main() -> int:
    inner_full_enc = xor_bytes(INNER_FULL, INNER_XOR)
    inner_fail_enc = inner_full_enc[:FAIL_H]

    outer_full_text = build_envelope(inner_full_enc, len(INNER_FULL))
    outer_fail_text = build_envelope(inner_fail_enc, len(INNER_FULL))
    outer_full_enc = xor_bytes(outer_full_text, OUTER_XOR)
    outer_fail_enc = xor_bytes(outer_fail_text, OUTER_XOR)

    assert all(0x20 <= b < 0x7F for b in outer_full_text.encode()), "outer envelope must be printable"
    assert all(0x20 <= b < 0x7F for b in outer_fail_text.encode()), "outer envelope must be printable"

    c = f"""/*
 * 双层嵌套混淆样本（由 samples/tools/gen_nest_sample.py 生成，请勿手改数组）。
 *
 * 外层：信封文本整段 XOR 0x5A（OUTER_ENC），运行时 outer_decode 还原为外层残文。
 *   full  构建：外层信封的 inner_hex 携带完整内层密文（{len(inner_full_enc)} 字节）。
 *   fail  构建（-DNEST_INNER_FAIL）：inner_hex 只携带前 {FAIL_H} 字节半截密文，
 *         但 inner_decl_len 仍声明 {len(INNER_FULL)}，内层判定 truncated。
 * 内层：inner_hex 反 hex -> XOR 0x37 -> 真正正文。
 *
 * 明文（仅本注释与生成器可见，不写成 C 字面量）：
 *   内层完整正文 = {INNER_FULL!r}
 *   内层半截前缀 = {INNER_PREFIX!r}
 *   外层关键点   = {OUTER_KP!r}（位于外层信封 outer_keypoint 字段）
 *   内层关键点   = {INNER_KP!r}（仅完整内层的 kp 字段）
 *
 * 迹协议（FOGLOAD_DUMP=1 且 FOGLOAD_TRACE=<path> 时追加）：
 *   EVENT/HEX                 与既有样本兼容的阶段与内存片
 *   NEST_META / NEST_LAYER    层状态与长度
 *   NEST_TEXT layer=outer|inner  该层解码文本
 *   NEST_KEYPOINT layer=...  运行时从解码缓冲字段抽取的关键点
 *   PAYLOAD                   末条为当前最佳文档（fail=外层残文；full=内层全文）
 */
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <stdarg.h>

#define OUTER_XOR 0x{OUTER_XOR:02x}
#define INNER_XOR 0x{INNER_XOR:02x}
#define INNER_DECLARED_LEN {len(INNER_FULL)}
#define OUTER_KP_FIELD "outer_keypoint="
#define INNER_KP_FIELD "kp="

static const char *trace_path(void) {{
    if (!getenv("FOGLOAD_DUMP")) return NULL;
    return getenv("FOGLOAD_TRACE");
}}

static void trc(const char *line) {{
    const char *p = trace_path();
    if (!p || !line) return;
    FILE *f = fopen(p, "a");
    if (!f) return;
    fputs(line, f);
    fputc('\\n', f);
    fclose(f);
}}

static void trcf(const char *fmt, ...) {{
    char buf[2048];
    va_list ap;
    va_start(ap, fmt);
    vsnprintf(buf, sizeof(buf), fmt, ap);
    va_end(ap);
    trc(buf);
}}

static void dump_hex(const char *prefix, const unsigned char *b, size_t n) {{
    size_t cap = strlen(prefix) + 2 * n + 1;
    char *line = (char *)malloc(cap);
    if (!line) return;
    strcpy(line, prefix);
    for (size_t i = 0; i < n; i++)
        sprintf(line + strlen(line), "%02x", b[i]);
    trc(line);
    free(line);
}}

static void outer_decode(const unsigned char *enc, size_t n, unsigned char *out) {{
    for (size_t i = 0; i < n; i++) out[i] = (unsigned char)(enc[i] ^ OUTER_XOR);
    out[n] = 0;
}}

static int hex_nibble(char c) {{
    if (c >= '0' && c <= '9') return c - '0';
    if (c >= 'a' && c <= 'f') return c - 'a' + 10;
    if (c >= 'A' && c <= 'F') return c - 'A' + 10;
    return -1;
}}

/* 解析 s[0..hex_chars) 的十六进制串，返回写出的字节数（遇非法字符即停）。 */
static size_t unhex_field(const char *s, size_t hex_chars, unsigned char *out, size_t outmax) {{
    size_t n = 0;
    for (size_t i = 0; i + 1 < hex_chars && n < outmax; i += 2) {{
        int hi = hex_nibble(s[i]);
        int lo = hex_nibble(s[i + 1]);
        if (hi < 0 || lo < 0) break;
        out[n++] = (unsigned char)((hi << 4) | lo);
    }}
    return n;
}}

static void inner_decode(const unsigned char *enc, size_t n, unsigned char *out) {{
    for (size_t i = 0; i < n; i++) out[i] = (unsigned char)(enc[i] ^ INNER_XOR);
    out[n] = 0;
}}

/* 在形如 k=v|... 的文本里抽取字段值（直到 '|' 或结尾），写入 out。 */
static void extract_field(const char *text, const char *key, char *out, size_t outmax) {{
    out[0] = 0;
    const char *p = strstr(text, key);
    if (!p) return;
    p += strlen(key);
    size_t i = 0;
    while (p[i] && p[i] != '|' && i + 1 < outmax) {{
        out[i] = p[i];
        i++;
    }}
    out[i] = 0;
}}

#ifdef NEST_INNER_FAIL
#define NEST_SAMPLE_ID "nest_fail"
#define NEST_STDOUT_TAG "sample_nest_fail:done"
{ c_array("OUTER_ENC", outer_fail_enc) }
#define OUTER_ENC_LEN (sizeof(OUTER_ENC))
#else
#define NEST_SAMPLE_ID "nest_full"
#define NEST_STDOUT_TAG "sample_nest_full:done"
{ c_array("OUTER_ENC", outer_full_enc) }
#define OUTER_ENC_LEN (sizeof(OUTER_ENC))
#endif

int main(void) {{
    unsigned char outer[OUTER_ENC_LEN + 1];
    unsigned char inner_enc[256];
    unsigned char inner[256 + 1];
    char outer_kp[64];
    char inner_kp[64];

    trcf("NEST_META sample=%s scheme=nest-v1 outer_algo=xor5a inner_algo=xor37", NEST_SAMPLE_ID);

    /* ---- 外层：编码信封 -> 外层残文 ---- */
    trcf("EVENT stage=outer_enc len=%zu", OUTER_ENC_LEN);
    dump_hex("HEX ", OUTER_ENC, OUTER_ENC_LEN);
    outer_decode(OUTER_ENC, OUTER_ENC_LEN, outer);
    trcf("EVENT stage=outer_decoded len=%zu", OUTER_ENC_LEN);
    dump_hex("HEX ", outer, OUTER_ENC_LEN);

    trcf("NEST_LAYER layer=outer status=ok len=%zu", OUTER_ENC_LEN);
    trcf("NEST_TEXT layer=outer %s", (char *)outer);
    extract_field((char *)outer, OUTER_KP_FIELD, outer_kp, sizeof(outer_kp));
    trcf("NEST_KEYPOINT layer=outer %s", outer_kp);
    trcf("KEYPOINT %s", outer_kp);
    /* 先落一条外层 PAYLOAD：内层失败时它就是最终交付残文；内层齐时会被全文覆盖。 */
    trcf("PAYLOAD %s", (char *)outer);

    /* ---- 内层：从外层信封取 inner_hex，反 hex + 异或 ---- */
    const char *hp = strstr((char *)outer, "inner_hex=");
    const char *dp = strstr((char *)outer, "inner_decl_len=");
    int declared = dp ? atoi(dp + strlen("inner_decl_len=")) : 0;
    const char *hexp = "";
    size_t hex_chars = 0;
    if (hp) {{
        hexp = hp + strlen("inner_hex=");
        const char *end = strchr(hexp, '|');
        hex_chars = end ? (size_t)(end - hexp) : strlen(hexp);
    }}
    size_t inner_n = unhex_field(hexp, hex_chars, inner_enc, sizeof(inner_enc));

    trcf("EVENT stage=inner_enc len=%zu", inner_n);
    dump_hex("HEX ", inner_enc, inner_n);
    inner_decode(inner_enc, inner_n, inner);
    trcf("EVENT stage=inner_decoded len=%zu", inner_n);
    dump_hex("HEX ", inner, inner_n);

    int complete = (declared == INNER_DECLARED_LEN)
                   && ((int)inner_n == declared)
                   && (strstr((char *)inner, "end=INNER-COMPLETE") != NULL);
    const char *status = complete ? "ok" : "truncated";
    trcf("NEST_LAYER layer=inner status=%s expected=%d got=%zu", status, declared, inner_n);
    trcf("NEST_TEXT layer=inner %s", (char *)inner);
    trcf("NEST_STATUS outer=ok inner=%s expected=%d got=%zu", status, declared, inner_n);

    if (complete) {{
        extract_field((char *)inner, INNER_KP_FIELD, inner_kp, sizeof(inner_kp));
        trcf("NEST_KEYPOINT layer=inner %s", inner_kp);
        trcf("KEYPOINT %s", inner_kp);
        trcf("PAYLOAD %s", (char *)inner);
    }}

    puts(NEST_STDOUT_TAG);
    return 0;
}}
"""
    SRC_C.parent.mkdir(parents=True, exist_ok=True)
    SRC_C.write_text(c, encoding="utf-8")

    common_kps = [OUTER_KP, INNER_KP]
    EXPECTED_DIR.mkdir(parents=True, exist_ok=True)
    (EXPECTED_DIR / "nest_fail.json").write_text(
        json.dumps(
            {
                "id": "nest_fail",
                "nested": True,
                "stem": "outer-ok-inner-truncated",
                "payload_text": INNER_FULL,
                "outer_residue_text": outer_fail_text,
                "inner_prefix_text": INNER_PREFIX,
                "keypoints": common_kps,
                "outer_keypoints": [OUTER_KP],
                "inner_keypoints": [INNER_KP],
                "inner_status_expected": "truncated",
                "inner_declared_len": len(INNER_FULL),
                "inner_embedded_len": FAIL_H,
                "stages": ["outer_enc", "outer_decoded", "inner_enc", "inner_decoded"],
            },
            ensure_ascii=False,
            indent=2,
        )
        + "\n",
        encoding="utf-8",
    )
    (EXPECTED_DIR / "nest_full.json").write_text(
        json.dumps(
            {
                "id": "nest_full",
                "nested": True,
                "stem": "outer-ok-inner-ok",
                "payload_text": INNER_FULL,
                "outer_residue_text": outer_full_text,
                "keypoints": common_kps,
                "outer_keypoints": [OUTER_KP],
                "inner_keypoints": [INNER_KP],
                "inner_status_expected": "ok",
                "inner_declared_len": len(INNER_FULL),
                "inner_embedded_len": len(INNER_FULL),
                "stages": ["outer_enc", "outer_decoded", "inner_enc", "inner_decoded"],
            },
            ensure_ascii=False,
            indent=2,
        )
        + "\n",
        encoding="utf-8",
    )

    print(f"inner full len={len(INNER_FULL)} fail prefix len={FAIL_H}")
    print(f"outer fail envelope len={len(outer_fail_text)} enc len={len(outer_fail_enc)}")
    print(f"outer full envelope len={len(outer_full_text)} enc len={len(outer_full_enc)}")
    print(f"wrote {SRC_C}")
    print(f"wrote {EXPECTED_DIR/'nest_fail.json'}")
    print(f"wrote {EXPECTED_DIR/'nest_full.json'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
