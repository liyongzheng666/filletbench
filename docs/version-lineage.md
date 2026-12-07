# 版本谱系与历史快照隔离说明

FilletBench 在演进过程中保留了不同阶段的冻结输入与对比轨道。为了确保历史记录字节级可复现，旧快照包与历史对照序列**刻意保持只读不覆盖**，但不得与当前主基准（`#series=original`）混用或互相冒充。

## 轨道与快照边界

| 轨道 / 快照 | 位置 / 入口 | 第 11 项 BREP SHA-256（前 16 位） | 第 36 项输入边界 | 定位与使用边界 |
|---|---|---|---|---|
| 早期静态候选包 | `filletbench-candidate`（本地发布前只读快照） | `6ad4bd0ab1398117` | `c88672f2fa73d5b4`（未执行目标圆角） | 仅作早期 34 组圆角前重建与 194 项 `SHA256SUMS` 溯源，不代表当前圆角评测输入。 |
| 历史普通对照矩阵 | `#series=comparison`（`data/models/11.brep`、`data/jobs/11.*`） | `9959f6889063c0ee`（旧 231.59° 凹谷输入） | `c88672f2fa73d5b4`（旧 104 项普通边矩阵） | 冻结历史实验轨道；其中第 11 项仍为凹凸性修正前的旧输入，**严禁当作当前物理凸肩真值**。 |
| 当前主基准系列 | `#series=original`（`web/data/original-occ/cases/*.json`） | `db6c6a783a9e19b1`（`data/case11-convexity/candidate-v6.brep`，90° 凸肩） | `c88672f2fa73d5b4`（原有限面 R8 四裁剪模式 + 独立 OCCT 原生基准） | 当前权威基准入口，共 **135 个视图**（34 组模型 + 1 说明项），含第 08 项 R12–R18 扩展。 |

## 审计基线与当前口径

- `docs/original-series-audit.json` 与 `docs/original-smlib-pairing-audit.json` 冻结记录初始 **129 视图**基线（受 `docs/original-smlib-column-verification.json` 中的 `baseline_pairing_audit_sha256` 校验绑定，不就地改写）。
- 当前 **135 视图**第四栏完整绑定与核验以 `docs/original-smlib-column-verification.json` 为准：78 个同约束视图（76 个独立 SMLib 请求）、55 个 `protocol_not_encoded`、1 个仅输入辅助叶片（`31/blade-input`）、1 个 OCCT 原生控制项（`36/native-faceface-r8`）。
