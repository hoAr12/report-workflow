# 版本"最新版"统一规则（跨 skill 唯一规格源）

> 2026-11-19 用户裁决：所有 skill **默认始终读最新版**。本文件是这条裁决的唯一规格源，
> `dispatch_protocol.md` 及各 skill 的版本处理均以此为准。不新增 S-xx / C-xx / F-xx / X-xx 编号。

---

## 一、六条规则（硬性）

| # | 规则 | 要点 |
|---|---|---|
| R1 | **版本号语义比较** | `v{N}` 与 `v{N.M}` 都是点分数字段，按字段**逐位数值比较**：`v1.10 > v1.9`、`v2 > v1.10`、`v1.2 < v1.10`。**禁止字典序 / 字符串 `max()`**（会把 `v1.10` 判小于 `v1.9`）。 |
| R2 | **默认读最新版** | 任何 skill 读取上游产物时，默认选**版本号最大**的文件。不得写死 `v1.0` / `v1.2` / `v2` 等历史常量作为默认值。命令行显式传参时按显式值执行（R6）。 |
| R3 | **锚定首行且唯一** | FRAMEWORK / FACT / DRAFT / REVIEW / RETURN 的锚定声明必须在**产物首行**且全文只出现一次。C-01 校验器**只读首行**，不再全文 `search()`——否则《版本记录》里的历史三元组会抢先匹配，造成假串台或漏串台。 |
| R4 | **写入递增 + 旧版保留** | 新版本按各自约定递增（框架 `v{N.M}` +0.1、章节 `v{N}` +1），旧版物理保留、不覆盖、不删除（S-18；框架细则见 `framework/references/rework_protocol.md` §2/§3）。 |
| R5 | **mtime 仅同版本兜底** | 版本号不同时以 R1 比较结果为准；只有在版本号相同（如手工覆盖）时，才用 mtime 取新。禁止直接按 mtime 选"最新"产物。 |
| R6 | **显式参数例外** | 命令行显式传入 `--framework-version` / `--fact-version` / `--draft-version` / `--draft-versions` / `--review-version` 时按显式值执行；这只是覆盖默认值，不改变 R1–R5。逐章映射（`--draft-versions`）是 R6 的扩展形态，规则见 §三「逐章版本映射」。 |

---

## 二、版本号比较算法（只写一份逻辑）

`brain/scripts/compliance_check.py` 的 `version_key(version)` 是**参考实现**，返回可比较的元组：

```
v1.10  -> (1, 10)
v1.9   -> (1, 9)
v2     -> (2,)
v1.2   -> (1, 2)
```

- 正则提取版本段：优先 `[vV](\d+(?:\.\d+)*)`（支持 `v1.10` / `V1.2` / 文件名 `FRAMEWORK_v1.10.md`），无 `v` 前缀时退回 `(\d+(?:\.\d+)*)`；捕获串按 `.` 分段转 `int`。
- 无匹配（如 `vx`、空串）返回空元组 `()`，**绝不抛异常**（旧版 collect/write 用 `split`，遇大写 `V1.2`、尾点 `v1.`、文件名会 `ValueError`——2026-11-19 已统一消除）。
- 比较用元组比较，不用字符串比较。
- 其余 skill（framework / collect / write / audit）**复制同一函数逐字一致**，禁止各造变体。framework 直接对文件名调用，故必须支持文件名输入。
- 若某 skill 需要"按目录取最新版本"，用 `max(文件列表, key=lambda p: version_key(从文件名提取的版本))`；mtime 只作 R5 的同版本兜底。

---

## 三、各 skill 落点索引

| skill | 落点 | 动作 |
|---|---|---|
| brain | `scripts/compliance_check.py` `_check_c01` / `_check_return_anchor` | 只读首行正则匹配；C-01 不新增编号 |
| brain | `references/dispatch_protocol.md` / `SKILL.md` / `references/compliance_check.md` | 版本注入说明、产物目录说明、C-01 描述同步 |
| framework | `scripts/framework-editor/server.py` `list_framework_files` | 文件名排序改语义比较，默认打开最新版 |
| framework | `references/dispatch_template.md` | 三元组首行且唯一写成硬约束 |
| collect | `scripts/fact-editor/server.py` | 去掉写死的 `v1.2` / `v2` 默认值，扫目录取最大 |
| write | `scripts/draft-editor/server.py` `_latest_fact_version` | 字符串 `max()` 改语义比较 |
| audit | `scripts/review-viewer/server.py` `_resolve_draft_path` | mtime 改版本号优先，mtime 仅同版本兜底 |
| write | `scripts/draft-editor/server.py` `DRAFT_VERSION_DEFAULT` / `list_draft_files` | 2026-12-02：`--draft-version` 默认值由写死 `v1` 改为按章扫目录取语义最大者 |
| audit | `scripts/export_report.py` `parse_args` / `latest_draft` | 2026-12-02：三个版本参数去写死；回退由 mtime 盲选改语义最大 + 同版本 mtime 兜底 |

### 逐章版本映射（`--draft-versions`，2026-12-02 新增）

多章返工后各章终稿版本可能分叉（如 ch1=v3 而 ch3=v1），单一 `--draft-version` 会把某章旧稿当终稿。统一优先级链：

| 层 | 参数 | 行为 |
|---|---|---|
| 1 显式映射 | `--draft-versions 'ch1=v3,ch2=v2,...'` | 按章锁定版本；**指定版本缺失即报错，禁止回退其他版本** |
| 2 显式全局 | `--draft-version vN` | 所有章锁定到该版本；两脚本容错不同（write 跳过该章、audit 回退该章语义最新并警示），属既有边界，登记不强改 |
| 3 默认 | 不传 | 每章取该章目录内版本号语义最大者（R2）；mtime 仅同版本兜底（R5） |

- 格式 `chN=vN,chN=vN,...`；章 ID 须 `^ch\d+$`、版本须 `^v\d+(?:\.\d+)?$`、重复章 ID 报错。
- `parse_version_map(spec)` 返回 `(映射, 错误列表)`：write / audit 两处**逐字一致**，以 `audit/scripts/export_report.py` 为参考实现；brain 不另写解析器。
- 落点仅 `write/scripts/draft-editor/server.py::list_draft_files`（展示）与 `audit/scripts/export_report.py::latest_draft`（导出）。framework（单框架文件）/ collect（单章事实包）无多章分叉场景，不引入该参数；review-viewer 以 REVIEW「审核对象」声明定位底稿，亦不新增。
- **「最新版」≠「终稿版」**：默认层按版本号最大取；「终稿版」靠显式映射锁定（如审核未过的 v4 存在但终稿仍是 v3）。两层互补，不可混为一个默认值。

---

## 四、与既有契约的关系

- **不改编号体系**：S-01..S-24、C-01..C-13、F-xx、X-xx 原样；本规则是运行约定，不占编号。
- **不改 phase / checkpoint / STATE.json 结构**：版本选择是读取策略，不是状态机转移。
- **不改锚定三元组格式**：`PROJECT_ID + FRAMEWORK_VERSION + STANDARD_VERSION`（章节稿可加 `FACT_VERSION`），只是把"必须首行且唯一"从建议升为硬约束并机判化。
- **既有案例不追溯**：历史产物若首行格式合规，继续通过 C-01；不因本规则回改 cases/。

---

## 五、变更留痕

- 2026-11-19：用户裁决建立本规则（起因：C-01 全文首匹配会读历史三元组；各编辑器版本定位方式不一致）。brain 侧为首个落点，其余四个 skill 由对应窗口按 TASKS.md 新批次任务 12–15 对齐。
- 2026-11-19（补）：五份 `version_key` 由"核心场景一致但边界行为分叉"收敛为**逐字同一实现**（brain / framework / collect / write / audit）。原 collect/write 的 `split` 版遇大写 `V1.2`、尾点 `v1.`、文件名会抛 `ValueError`，现统一为"正则提取版本段 + 无匹配返回 `()` 不抛异常"。framework 因直接对文件名排序，统一实现同时兼容 `FRAMEWORK_v1.10.md` 形态。此项从遗留债务中移除。
- 2026-12-02：用户裁决"各 skill 始终以最新版本为主"，主控统一修订。起因：12-01 撰写编辑器新增逐章版本映射解决终稿分叉，但映射口径未进规格源、两份 SKILL.md 未记载，且 `export_report.py` 漏掉 11-19 对齐批次（三参数写死 + mtime 盲选）。本轮 R6 扩列 `--draft-versions`，新增 §三「逐章版本映射」优先级链；write / audit 两个脚本去写死、默认按章语义最大、显式映射缺失拒绝回退；13/13 夹具实测通过（含显式缺失负例与旧版兼容正例）。
