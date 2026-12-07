# 原版第四栏：SMLib 对应关系

原版四栏按 **PDF / 基础模型与选边 / OCC / SMLib** 展示。只有可核对的同约束记录进入第四栏，不能用同编号但不同输入、选边、半径或构造方式的图补位。

## 当前发布口径（135 视图）与初始基线（129 视图）对照

- **当前实际发布状态**（以 `docs/original-smlib-column-verification.json` 与 `web/data/original-occ/cases/*.json` 为准）：共 **135 个视图**，其中 **78 个**为 `matched_constraints_different_representation`（对应 76 个独立 SMLib 请求：50 个 ordinary 既有请求 + 14 个有效补半径请求 + 5 个第 08 项 R12–R18 请求 + 3 个第 11 项 `candidate-v6` 凸肩请求 + 4 个第 36 项原有限面四模式请求）、**55 个**为 `protocol_not_encoded`、**1 个** `not_applicable_input_only`（`31/blade-input`）、**1 个** `not_applicable_native_api_control`（`36/native-faceface-r8`）。
- **初始 129 视图基线审计**（冻结于 `docs/original-smlib-pairing-audit.json`，受 `baseline_pairing_audit_sha256` 哈希绑定）：纳入第 08 项半径扩展、第 11 项 `candidate-v6` 替换和第 36 项原有限面四模式替换之前，初始只读核对得到 55 个可复用视图（53 条独立既有 SDK 请求）、15 个仅缺同半径（补跑后 11 个返回候选、3 个 API 失败候选、1 个原生调用崩溃）、59 个存在协议/输入差异或不适用，合计 70 个同约束视图、58 个未表达与 1 个仅输入辅助叶片。

## 匹配门

- 冻结原基础几何SHA与SMLib源SHA一致；导入的部件与实际操作输入相符。
- 有限世界坐标目标集合、所给半径或物理端点半径、操作及前处理契约相同。
- 核对原生调用、实际选边、输入准入、源fixture和运行摘要身份。
- OCCT解析BREP和SMLib显式有限NURBS仍是不同表示；采样与标量指标不是全域裁剪等价证明。
- 两端变R只证明端点约束匹配，不证明内插规律一致。

原组合封口/限位、派生共边与原有限面pair、G2的alpha代理与thumbweight等不互相代替。特别35的softness标签不能直接当SMLib thumbweight，36的延伸14mm公共带也不能当原有限片体面pair。

## 复现与更新

配置好 `SMLIB_ROOT`、`SMLIB_LIBRARY` 后：

```sh
# 仅只读核查当前 14 项有效补半径请求（默认跳过已淘汰的旧凹谷第 11 项，不改写 data/）
python tools/complete_original_smlib_radii.py
# 如需重跑补半径（加 --write-jobs 才重新生成 data/original-smlib/jobs）
python tools/complete_original_smlib_radii.py --run --output runs/new-radius-completion
python tools/attach_original_smlib.py
python tools/audit_original_smlib_column.py
```

第 08 项（`data/case08-radius/smlib-jobs/`）、第 11 项凸肩修正版（`data/case11-convexity/smlib-candidate-v6-r*.job.json`）与第 36 项原有限面四模式（`tools/run_case36_smlib.py`，支持可选 `--mode` 单模式过滤）分别通过各自的冻结请求入口复现。

补跑工具只允许改变审计认可模板的常半径，源、部件、目标、公差与内核选项保持不变；使用新输出目录，失败不覆盖历史。每个第四栏详情给出其精确请求命令。默认发布索引使用 `runs/original-smlib-radius-completion/index.json`；其他运行目录的结果需先审阅再选择发布。网页已发布的补跑摘要会按原定义哈希保留，克隆仓库后无需私有运行目录即可查看。
