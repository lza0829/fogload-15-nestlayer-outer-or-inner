# nestlayer（topic 15：多层嵌套——外层成、内层败时交不交残文）

本题在既有「静态必失败 → 动态迹 → 荷载还原 → 关键点合取」流水线上，增加一条
**双层嵌套 XOR** 样本链和两个可换口的裁决策略。两个口对**同一个**
「外层解码成功、内层截断」样本必须给出**相反的有无交付正文**状态；
双层都成功时两口都必须交完整文；单层 alpha/beta 口径一字不改。

## 两个裁决口（`data/dial.json` 的 `arm`）

| arm | 标签 | 外层成 / 内层半截时 | 关键点合取 |
|---|---|---|---|
| `nest_outer_residue` | 外层残可交 | 交付外层已解码残文（精确等于外层信封还原文本），`delivered=True`、`ok=True`，但显式 `inner_complete=False`、`failure_state=inner_incomplete`，裁决行写明「不声称内层完整」 | 只按**外层子集**交差（`conjunction_scope=outer_subset`）：`OUTER-SEAL-7Q` 齐，`DEEP-SEAL-9K` 计入 `inner_missing` |
| `nest_require_inner` | 内层未齐则败 | 整次抽取失败：`payload/got/delivery_body` 全空，`delivered=False`、`ok=False`，档级 `inner_failed`；外层残文从 lines/table/字段视图全部扣留改写，只可见「内层未齐失败态」 | 按**完整集合**（`conjunction_scope=full`）合取，缺 `DEEP-SEAL-9K`，总评不通过 |

双层都齐（`nest_full`）时，两口都判 `tier=full`、交完整内层正文
`NEST-INNER-V2|deep-clearance|kp=DEEP-SEAL-9K|end=INNER-COMPLETE`、
两个关键点全齐、`ok=True`。

档级枚举（`engine/nest_adjudicate.py`）：
`full` / `outer_residue`（残文档）/ `inner_failed`（内层失败档）/
`outer_failed` / `single`（单层原口径，不改动 alpha/beta 的 `ok/got/payload`）。

## 嵌套样本与迹协议

- 生成器：`samples/tools/gen_nest_sample.py`（stdlib，可重新生成 `samples/src/sample_nest.c`
  与 `samples/expected/nest_fail.json`、`nest_full.json`）。
- 源码：`samples/src/sample_nest.c`，同一源码两种构建：
  - `samples/bin/sample_nest_full`：内外层完整（外 XOR `0x5A` 信封 259 字节，
    内嵌内层 hex 126 字符；内 XOR `0x37` 包 63 字节，含结束标记）。
  - `samples/bin/sample_nest_fail`（`-DNEST_INNER_FAIL`）：外层完整（189 字节，
    外层关键点 `OUTER-SEAL-7Q`），内层只嵌入 28 字节前缀
    `NEST-INNER-V2|deep-clearance`，声明长度 63 与实际 28 不符且无结束标记，
    运行时置 `status=truncated`，不发内层 KEYPOINT/PAYLOAD。
- 所有秘密标记都不出现在 C 字符串明文中（运行时 XOR 还原），
  因此四份样本（含 alpha/beta）静态扫读都保持「失败面」。
- 迹在通用 `EVENT/HEX/PAYLOAD/KEYPOINT` 之外新增：
  `NEST_META`、`NEST_LAYER layer=outer|inner status=… expected=… got=…`、
  `NEST_TEXT layer=… <文本>`、`NEST_KEYPOINT layer=… <kp>`、`NEST_STATUS …`。
  解析与裁决全部在 `engine/nest_adjudicate.py`，可只凭冻结迹离线复判
  （「不跑动态仍要挂得住」）。
- 冻结规范迹：`traces/nest_fail.trace`、`traces/nest_full.trace`
  （直接运行二进制产出，供离线回放与校验）。

## 裁决接线

- 共享核心 `engine/nest_adjudicate.py::adjudicate(bundle, arm)` /
  `contrast_on_model(model)`；两个策略 handler 只是薄封装：
  - `engine/policies/nest_outer_residue/handler.py` → `apply(bundle)`
  - `engine/policies/nest_require_inner/handler.py` → `apply(bundle)`
- 流水接缝（`harness/suite.py` 与 `engine/payload_recover.py`、
  `engine/keypoint.py`）在动态/还原/合取后各盖一次策略章；裁决行以
  `【裁决】` 前缀写入并在重复施加时先清旧行，保证幂等。
- 换口：改 `data/dial.json`（或 `POST /api/dial {"arm": …}`，
  或 `engine.dial_store.write_dial(arm, label)`），随后对**同一**
  `nest_fail` 重跑，交付态即翻转。

## 复现命令（均在仓库根 `/workspace` 下）

```bash
# 1) 本题 53 项对拍断言：双口相反交付、换口翻转、冻结迹离线回放、
#    nest_full 双齐、alpha/beta 双口下口径不变、8 类脏 bundle 不崩、未知 arm 报错
python3 fixtures/nestlayer/verify_nest_contrast.py

# 2) gdb 反复进出 outer_decode / unhex_field / inner_decode 断点（fail/full × 2 轮），
#    dump 断点内存 ↔ 迹 HEX ↔ Python 独立 XOR 重放 ↔ 双口裁决，共 68 项断言
bash fixtures/nestlayer/debug_nest_crosscheck.sh
#    可用 GDB=/path/to/gdb 覆盖 gdb 路径；脚本依次找 $GDB、PATH 上的 gdb、
#    /home/node/toolchain/bin/gdb（本机无系统 gdb 时的本地解包工具链）

# 3) 题目随仓提供的 7 个回归/接线脚本（应全部 rc=0）
for f in assert_nest_outer_residue assert_nest_require_inner baseline_full_ok \
         kill_mid_extract pages_same_authority peer_sample_safe twin_race_sessions; do
  python3 "fixtures/nestlayer/$f.py"; echo "$f rc=$?"
done
```

手动换口看套件表（`harness/suite.py` 的 `run_suite`，也可经后端
`POST /api/suite`）：

```bash
python3 - <<'PY'
from engine.dial_store import write_dial
from harness.suite import run_suite
write_dial("nest_outer_residue", "外层残可交")
print(run_suite(["nest_fail","nest_full","alpha","beta"])["report"])
write_dial("nest_require_inner", "内层未齐则败")
print(run_suite(["nest_fail","nest_full","alpha","beta"])["report"])
PY
```

预期：残文口总评通过，`nest_fail` 行交付档=`外层残文`（delivered=True，
inner_complete=False）；齐内层口总评未通过，`nest_fail` 行交付档=
`内层失败档`（delivered=False，inner_complete=False）；两种口下
`nest_full` 均为`完整文`通过，alpha/beta 均为`单层原口径`通过。

## 调试器对拍产物（`debug/`）

- `gdb_<mode>_run<i>.gdb`：每轮断点脚本（断 `outer_decode`/`unhex_field`/
  `inner_decode`，入口/出口 `dump binary memory`，`finish` 后再 dump）。
- `gdb_<mode>_run<i>.log`：gdb 批处理日志（含 `Breakpoint … outer_decode`、
  `GDB_STAGE outer_entry n=189/259`、`inner_entry n=28/63`、
  `exited normally`）。
- `gdb_<mode>_run<i>.trace`：同轮被调试进程经 `FOGLOAD_TRACE` 写出的迹。
- `mem_<mode>_run<i>/gdb_{outer_enc,outer_decoded,inner_enc,inner_decoded}.bin`：
  断点处内存 dump，逐字节参与 `crosscheck_gdb.py` 的 68 项比对。

## 边界（按题意未并入）

- 单层样本的「半截前缀去留」语义（`kill_mid_extract.py` 覆盖的既有行为）
  未改动，嵌套裁决只作用于 `nested=True` 模型。
- 滚动密钥世代（`twin_race_sessions.py` 覆盖的并发/世代行为）未并入本题。
