# 跨 skill 统一契约（唯一规格源）

> 2026-11-19 用户裁决：跨 skill 的"对齐类"问题由主控窗口集中修订，不再分派各 skill 窗口分别改，避免同一口径被改成多种写法（前车之鉴：`version_key` 曾被四窗口改出三种边界行为）。
> 本文件是**锚定形态 / 首行字段 / 端口 / 自检输出 / 摘要上限引用**的统一规格源。各 skill 的 SKILL.md 与脚本以此为据，不再各自表述。版本号规则另见 `version_rules.md`（本文件不重复）。

---

## 一、锚定三元组与产物首行（对应 C-01）

| 项 | 口径 |
|---|---|
| 身份字段 | `PROJECT_ID` + `FRAMEWORK_VERSION` + `STANDARD_VERSION`（三项固定，所有环节、所有产物首行必写，全文唯一） |
| 第 4 项（可选，仅 ③ 撰写） | `FACT_VERSION = {v}` —— 声明本底稿所基于的事实包版本；属数据版本维度，**不参与身份核对**，由 write 侧 C-01b 校验对应 FACT 文件存在 |
| `SECTION_ID` | **仅派发参数**（告诉 ②③④ 本次处理哪一章），**不写入产物首行**。派发模板的锚定块只列三项身份字段；章节定位另以 `SECTION_ID:` 行给出，不进首行正则 |
| 首行格式 | `PROJECT_ID = {v} ; FRAMEWORK_VERSION = {v} ; STANDARD_VERSION = {v}`；③ 可为 `… ; FACT_VERSION = {v}`。等号两侧留一个空格、分号后留一个空格（书写约定，正则不强求空格数） |
| 机判 | brain `compliance_check.py` 的 `FIRST_LINE_ANCHOR_RE` **只读首行**、只比对前三项身份；第 4 项 FACT_VERSION 由 write 本地自检负责（`check_draft_fields.py` C-01b，软提示不阻塞） |

**为何这样分**：身份三元组用于机判"串台"（本产物是否属于本次派发的项目/版本），必须全环节一致；FACT_VERSION 是 ③ 的数据血缘，只影响断链对照版本解析，两者职责不同，不可混为一个"四元组身份"。

---

## 二、编辑器 / 审阅器端口（跨 skill 统一）

| skill | 工具 | 默认端口 | 占用时行为 |
|---|---|---|---|
| ① 框架 | `framework-editor/server.py` | 8789 | 从默认端口顺序探测空闲（跳过 8790 = ②保留端口），**不杀任何进程** |
| ② 搜集 | `fact-editor/server.py` | 8790 | 从默认端口顺序探测空闲，**不杀任何进程**（原 `kill -9` 行为已废弃） |
| ③ 撰写 | `draft-editor/server.py` | 8791 | 从默认端口顺序探测空闲，**不杀任何进程** |
| ④ 审阅 | `review-viewer/server.py` | 8792 | 从默认端口顺序探测空闲，**不杀任何进程**（探测 socket 设 `SO_REUSEADDR` 防 TIME_WAIT 误判） |
| 归档复盘 | `brain/scripts/retro-editor/server.py` | 8793 | 从默认端口顺序探测空闲，**不杀任何进程**；若被 ④ 链式顺延占用则继续顺延 |

- **统一的是行为，不是端口数字**：五个编辑器一律「从自己默认端口起顺序探测第一个空闲端口，占用则 +1 顺延，绝不 kill 占用进程」。各工具保留已落地的探测实现与默认端口，不推翻重来。
- 链式顺延属既有可接受行为：③ 从 8791 顺延可能落到 8792，④ 从 8792 再顺延到 8793，复盘编辑器再从 8793 顺延。**调用方必须取服务打印的实际端口**（写 `STATE.tools` / 回报地址），不得写死默认端口。
- **`--port` 显式传入**：framework / collect 按既有约定清理「本端口旧实例」以固定端口（用于需要固定端口的场景）；③④ 从传入端口起顺延。任何情况下**不得杀掉非本工具的进程**——② 的原实现无差别 `kill -9` 是本次要修的核心缺陷。
- 启动后必须锚定核对（`GET /api/file` 返回的 `projectId`/`frameworkVersion`/`standardVersion` 与注入值逐项一致）；锚定不符即停用该 URL、换端口重启，**严禁回报锚定不符的地址**。

---

## 三、本地自检脚本输出契约（对应 X / F / C-xx 系列）

| skill | 脚本 | 结构化输出 | 退出码 |
|---|---|---|---|
| ① 框架 | `check_framework_fields.py` | `--json` → `{"pass":bool,"issues":[...]}` | 0=pass / 1=fail / 2=用法错误 |
| ② 搜集 | `check_fact_fields.py` | `--json` → `{"pass":bool,"issues":[...],"warnings":[...]}`（新增，对齐 ①③） | 0=pass / 1=fail |
| ③ 撰写 | `check_draft_fields.py` | `--json` → `{"pass":bool,"issues":[...],"notes":[...],"warnings":[...]}` | 0=pass / 1=fail / 2=用法错误 |
| ④ 审阅 | 无独立 `check_*`（用 `compliance_check.py --stage review` + viewer L9 巡检） | 复用 brain 统一机判 | 同 brain |

- 所有 `check_*.py` 一律支持 `--json`，字段 `pass` 必须有、`issues` 数组必须有、`warnings` 可选。
- **正文不进输出**：issues/warnings 只放编号 + 一句定位信息，不放产物正文（防止污染上下文）。
- 退出码统一：`0` = 全部通过，`1` = 有 fail，`2` = 用法/文件错误（无 2 的脚本至少保证 0/1）。

---

## 四、回传摘要上限（S-09）

- S-09 是**可变项**（按预期读者取 150 / 200 / 300，默认 200），任何 skill 文档**不得写死具体字数**。
- 统一写法：`SUMMARY: {单行 ≤ S-09 取值}`，具体数值由 `EXEC_STANDARD.md` 的 S-09 定档，派发时以 `{S-09 取值}` 占位符注入。
- brain `compliance_check.py --max-summary <S-09 取值>` 是唯一机判入口，按注入值机械截断。

---

## 五、STATE 完成凭证与 phase 转移（2026-11-30 新增）

| 项 | 统一口径 |
|---|---|
| 唯一凭证源 | `STATE.json` 是阶段完成的**唯一凭证**；产物文件存在 / "实际做过"均不构成凭证 |
| 唯一判定 | `brain/scripts/stage_completion.py::evaluate(state, stage)`；`check_phase_gate.py` 与 `state_writer.py` 共用，禁止另写判定 |
| 唯一写入 | `brain/scripts/state_writer.py`：`mark-compliance` / `mark-fact-reviewed` / `mark-reviewed` / `mark-review-pass` / `set-export` / `set-write-decision` / `set-review-decision` / `set-checkpoint` / `set-archive-decision` / `mark-archived` / `transition`，全部强制 `--evidence`（来源脚本 / RETURN 判定 / 用户放行时间） |
| phase 转移 | 只由 `state_writer.py transition` 在 `check_phase_gate.py` PASS 后执行；主控不得直接改 `phase` / `checkpoint` |
| C2g 权威字段 | `chapters[].fact_reviewed=true` **且** `fact_reviewed_evidence` 非空；搜集侧章间用户审阅放行的唯一权威字段，只由 `mark-fact-reviewed` 写入——审阅动作发生过但没留痕，凭证上就是未完成 |
| C5g 权威字段 | `chapters[].write_reviewed=true` **且** `write_reviewed_evidence` 非空；禁止用 `reviewed_at` / `style_revised` / `draft_status="reviewed_approved"` 等替代——审阅动作发生过但没留痕，凭证上就是未完成 |
| 合规凭证字段 | `compliance_pass`（事实包）、`draft_compliance_pass`（底稿）、`review=="pass"`（审核）；各自附 `*evidence` |
| checkpoint | 仅 `INIT_COMPLETE` / `FRAMEWORK_CONFIRMED` / `FACT_CONFIRMED` / `WRITE_CONFIRMED` / `EXPORT_CONFIRMED` / `EXPORT_DONE` / `ARCHIVE_CONFIRMED` / `ARCHIVE_DONE` 八个合法值（`ARCHIVE_CONFIRMED`/`ARCHIVE_DONE` 为 2026-12-11 归档条件值，`FACT_CONFIRMED`/`WRITE_CONFIRMED` 为 2026-12-19 阶段批准值）；`FACT_COMPLETE` 等自造值一律非法并 fail-closed |
| 阶段批准门（2026-12-19） | `FACT→WRITE` 须 `write_decision.status=="approved"`、`WRITE→REVIEW` 须 `review_decision.status=="approved"`——质量前置达标**不再自动推进**，须用户显式放行 |
| 章间门（2026-12-19） | 搜集（C2g）/ 撰写（C5g）各自逐章循环内，派发下一章前**必须跑** `brain/scripts/check_chapter_gate.py --stage {fact\|draft}`：存在「已合规但未放行」的章即 exit 1 硬停——章间流转从「靠大脑自律」升级为脚本 fail-closed |
| ARCHIVE 凭证 | `DONE → ARCHIVE` 须用户同意收尾（`archive_decision.status=approved`）+ 归档记录已生成（`archive_record.status=generated`，file/evidence 非空）+ 复盘全量留底已生成（`retrospective.issues_file`/`evidence` 非空）；经验正文允许 0 条。统一文件模板与读侧消费见 `archive_retro_contracts.md` |
| 章节字段命名 | `id` / `fact` / `draft` / `compliance_pass` / `fact_reviewed` / `draft_compliance_pass` / `write_reviewed` / `review` 为唯一合法名；历史项目野生字段（`chId` / `draft_status` 等）不追溯改写，仅按需补规范凭证 |

> 补记纪律：历史项目凭证缺失时，按用户实际裁决补记（evidence 注明"补记 + 依据 + 时间"），不回退、不伪造、不把野生字段当凭证迁就脚本。

---

## 六、逐章版本映射（2026-12-02 新增）

> 本节只写跨 skill 对齐口径。版本号语义比较算法、六条规则与优先级链细节见 `version_rules.md` §三「逐章版本映射」，此处不重复。

| 项 | 统一口径 |
|---|---|
| 参数名 | `--draft-versions 'ch1=v3,ch2=v2,...'` —— write 与 audit 同名同语义，解析函数 `parse_version_map` 逐字一致（以 `audit/scripts/export_report.py` 为参考实现） |
| 优先级 | 显式映射（缺失拒绝回退）> 显式全局 `--draft-version` > 目录内各章版本号语义最大者（默认，R2）；mtime 仅同版本兜底（R5） |
| 默认行为 | 不传任何版本参数时，编辑器 / 导出脚本都必须按章取语义最大——不得写死 `v1` / `v1.0`，不得按 mtime 盲选 |
| 显式映射缺失 | 一律报错拒绝（编辑器跳过该章并 exit 2；导出脚本记 error 且不落盘），严禁拿旧稿冒充终稿 |
| 适用范围 | 仅 write（展示）与 audit（导出）有逐章分叉场景；framework / collect 单文件场景不引入，review-viewer 以 REVIEW「审核对象」声明定位底稿 |
| 文档落点 | `write/SKILL.md` 底稿编辑器段、`audit/SKILL.md` 导出段均须列出该参数与命令模板，不得只写在脚本 help 里 |
| 已知边界 | 显式全局版本指定但某章无该版本时：write 跳过该章、audit 回退语义最新并警示——两种容错不同，登记不强改（非默认路径） |

- **「最新版」与「终稿版」是两层**：前者按版本号最大自动取，后者靠显式映射锁定；审核未过的 v4 存在时，终稿仍可能是 v3。不得把映射当作新默认值，也不得用映射否定 R2。

---

## 七、编辑器 / 审阅器调起机制（2026-12-13 四工具统一，2026-12-26 扩为五工具）

> 起因：四个工具的调起范式原本分三套（framework sub-agent 自起 / fact 钩子起 / draft 双轨 / review 专用 launcher），调起主体、幂等语义、健康校验散落各 SKILL.md。用户裁决「每个阶段产物落盘后自动调起、不需用户主动提出；四工具方式统一」。2026-12-26 用户指出「升格为跨项目经验的环节没有像其他 skill 一样自动调起编辑器」，据此将 D6 复盘编辑器 `retro` 纳入同一 launcher 与收尾钩子（D6'），四工具扩为五工具。口径：统一入口 / 状态 / 自检 / 输出，**仅幂等策略按工具可写性分档**。本节是唯一规格源；端口数字见 §二。

### 7.1 统一入口（brain 收尾副作用钩子）

五个工具**一律由大脑的阶段收尾钩子自动调起**，不经用户主动提出；sub-agent 不自起服务、不写 `STATE.tools`。钩子读各自 `post_actions.json` 的 `launch_service` 动作、执行其 `command`：

| 阶段钩子 | 工具 | command（`{skill_root}` = 项目根） | STATE.tools 键 |
|---|---|---|---|
| B6'（框架 PASS 后） | framework | `python3 -u {skill_root}/brain/scripts/launch_tool.py --tool framework --case {case_id} --json` | `tools.framework_editor` |
| C2'（本章 FACT PASS） | fact | `... --tool fact --case {case_id} --json` | `tools.fact_editor` |
| C3'（本章 DRAFT PASS） | draft | `... --tool draft --case {case_id} --json` | `tools.draft_editor` |
| C6'（首章 REVIEW 落盘） | review | `... --tool review --case {case_id} --json` | `tools.audit_editor` |
| D6'（D6① `retro_extract.py` 生成 ISSUES_ALL 后、勾选前） | retro | `... --tool retro --case {case_id} --json` | `tools.retro_editor` |

- **唯一 launcher**：`brain/scripts/launch_tool.py`（stdlib only），工具元数据表为唯一真相源；旧 `audit/scripts/launch_reviewer.py` 退役。各工具的 `post_actions.json` 分别在对应 skill 目录，retro 的声明位于 `brain/post_actions.json`。
- **自动调起 = 满足**：五工具均已自动，无需用户开口；钩子调起**不阻塞**后续 gate / 人工门（B6/B7、C4/C5、C7/C8、D6 勾选）。
- **retro 的特殊前置**：`retro-editor` 启动时会检查 `06_复盘/ISSUES_ALL.json`，缺失即退出码 2，因此 D6' **必须排在 `retro_extract.py` 之后**；retro 属 brain 自跑工具、不派发 sub-agent，但调起机制与其余四工具完全一致。
- **sub-agent 侧**：只产出触发条件的产物文件 + 落 `EDITOR_LAUNCH.json`（framework/write 的产物级启动清单，供补偿，**非完成凭证**），不自起服务、不写 `STATE.json`。

### 7.2 统一自检（深健康）

launcher 起服后从**启动首行解析实际端口**（不写死默认端口、不复用占用端口），再做深自检：

1. `GET /api/health`——必须返回 `tool` / `case` / `readonly` / `port`，且 `tool` + `case` + `readonly` 三项与期望逐项一致（防串台 / 错案 / 工具误判）；
2. `GET /api/files`——**兼容两种形态**：framework/fact/draft/retro 返回裸列表，review 返回 `{"files":[...]}`；逐文件查 `error`，命中 "execution attempt" / "已关闭" 即判**僵尸态**；
3. `GET /api/file?name=<首个文件>`——抽查文件真能解析出结构化模型（retro 返回单条候选项详情）。

三项全过记 `health="deep_ok"`。**health 200 不等于可用**——僵尸态必须靠第 2/3 步抓。五个 server 均须提供 `/api/health`（含 `tool` 字段）、`/api/files`、`/api/file`。

### 7.3 精确终止（不误杀）

重启前按 `lsof` 端口段反查 → 逐个 `GET /api/health` → 仅当 `health.tool == 本工具` 且 `health.case == 本案例` 才认定为旧实例并终止。其它工具 / 其它案例 / 健康接口不匹配者一律不碰。launcher **不向 server 传 `--port`**：framework/fact 的 server 收到显式 `--port` 会 `kill -9` 清理该端口旧实例，可能误杀恰好占用该端口的其它工具进程；不传则五工具统一走默认端口顺延探测。

### 7.4 统一状态与输出

- **状态**：`STATE.tools.<键>` 字段一致——`running / url / port / pid / case_id / tool / readonly / health / checked_files / started_at / last_checked_at / note`；原子写、保留其它 tools 键；launcher 是唯一写入方。
- **输出契约**：`--json` 机读（action/case_id/tool/url/port/pid/health/checked_files/killed_pids/state_written）、`--check-only` 只自检不重启不写 STATE（D0 复用 viewer 前的僵尸诊断：`launch_tool.py --tool review --check-only --json`，`healthy=false` 则重调 C6'）、`--dry-run` 干跑。钩子读 `url` 回报用户、`health=="deep_ok"` 作**调起成功凭证**（非 deep_ok 不回报地址）。

### 7.5 唯一保留的差异：幂等策略按可写性分档

| 工具 | 可写性 | 幂等策略 | 理由 |
|---|---|---|---|
| framework / fact / draft / retro | 可写编辑器 | `reuse_if_healthy`：健康则复用现有实例，不健康才重启 | 用户可能在编辑器里改数据或勾选经验，每次重启会打断会话、丢未保存输入 |
| review | 只读查看器 | `always_restart`：每次调起杀旧起新 | 无写回路、重启零成本；僵尸态就是这么治的 |

这不是"不统一"，而是统一了入口 / 状态 / 自检 / 输出后，在确实不同的地方保留不同策略；强行让可写编辑器每次重启是倒退。

---

## 八、变更留痕

- 2026-11-19：主控集中修订跨 skill 对齐问题，起因是用户指出分派各窗口会把统一口径改得五花八门。本轮同时修复 C-01 四元组误判、collect 端口 kill -9、S-09 写死 190、check_fact_fields 无 --json、ANCHOR 形态混用；低优先级（默认 6 章表述残留、REWORK_ADVICE 双写无交叉校验、`version_key` 边界差异）按"宁缺毋滥"登记不动。
- 2026-11-30：新增第五节「STATE 完成凭证与 phase 转移」，起因是 WRITE→REVIEW 门控只查 `skill_readiness.audit` 一项、C5g `write_reviewed` 长期空转、项目自造 `FACT_COMPLETE` checkpoint。确立"STATE 是唯一凭证"：凭证清单化（`stage_completion.py`）、门控全量检查（`check_phase_gate.py`）、写入器强制 evidence 且原子写（`state_writer.py`）、phase 转移禁绕过门控。`version_key` 边界差异已于 2026-11-19 另行收敛关闭；剩余两项债务仍登记不动。
- 2026-12-02：新增第六节「逐章版本映射」，起因是 12-01 撰写编辑器为终稿分叉新增 `--draft-versions`，但口径未进规格源、两份 SKILL.md 未记载，且 `export_report.py` 漏掉 11-19 对齐批次（三参数写死 + mtime 盲选）。主控统一修订：write / audit 默认按章取语义最大、显式映射缺失拒绝回退、SKILL.md 同步命令模板；规则细则集中在 `version_rules.md` §三，本文件只写跨 skill 对齐口径。
- 2026-12-11：新增 `ARCHIVE` 阶段的跨 skill 口径，起因是用户裁决「复盘写进 brain 工作流；D4 后无论是否转 Word 都主动询问是否收尾；归档只做索引记录、模板全项目统一、新增 ARCHIVE 阶段」。第五节扩为 6 个 checkpoint 值、补 `set-archive-decision` / `mark-archived` 写入器与 ARCHIVE 凭证行；统一文件模板、生成脚本、读侧消费规则另立 `archive_retro_contracts.md` 为唯一规格源，两份文件不重复表述细节。S-03 强制 checkpoint 仍为两处，归档两值为条件值，未重走 S-24。
- 2026-12-13：新增第七节「编辑器 / 审阅器调起机制统一」，起因是用户指出四工具调起范式不一致（framework 自起 / fact 钩子 / draft 双轨 / review 专用 launcher），要求「产物落盘后自动调起、不需用户主动提出；四工具方式统一」。裁决：统一入口（brain 钩子 B6'/C2'/C3'/C6' → 唯一 launcher `brain/scripts/launch_tool.py`）、状态（STATE.tools 字段一致）、深自检（health+files+file，兼容两种 files 形态）、输出（--json/--check-only/--dry-run），仅幂等策略按可写性分档（可写复用 / review 重启）。四个 server 补 `GET /api/health`（含 tool 字段）；framework 新建 post_actions.json；四 SKILL.md 清理 sub-agent 自起、runbook 钩子改指通用 launcher；旧 `launch_reviewer.py` 退役。实现期修复一处隐患：launcher 原向 server 传显式 `--port` 触发 framework/fact 的 `kill -9` 清理分支、会误杀占用该端口的其它工具进程，改为不传 `--port` 走顺延探测。验证：编译 + 四工具起服深自检 deep_ok + 幂等分档（可写 reuse PID 一致 / review 每次 launch 且精确杀旧）+ 深自检正负例（串台/错案拒绝）+ 端口清理，全过。
- 2026-12-19：新增「阶段级用户批准门」跨 skill 口径，起因是武汉项目「②搜集完成后未经用户批准即自动进入③撰写」——用户裁决 FACT→WRITE、WRITE→REVIEW 两处软约束（质量前置达标即 `transition`）全部升级为用户批准门。S-03 强制 checkpoint 由两处扩为四处；第五节 checkpoint 由 6 值扩为 8 值（新增 `FACT_CONFIRMED`/`WRITE_CONFIRMED`）、补 `set-write-decision`/`set-review-decision` 写入器与 `write_decision`/`review_decision` 凭证；`stage_completion.py` 的 `evaluate` 对 WRITE/REVIEW 增 `approved` 检查。属 S-24 恒定条目取值调整（旧值保留、原因入账），非新增编号。
- 2026-12-26：第七节「编辑器 / 审阅器调起机制统一」由四工具扩为五工具。起因是用户指出「升格为跨项目经验的环节没有像其他 skill 一样自动调起编辑器」——D6 复盘编辑器此前由 brain 直接跑 `retro-editor/server.py`，未走统一 launcher。裁决纳入同一自动调起机制：新增 D6' 钩子与 `brain/post_actions.json`（`trigger=phase_end_RETRO`）、`launch_tool.py` TOOLS 增 `retro`（8793、可写复用、`STATE.tools.retro_editor`）、`retro-editor/server.py` 的 `/api/health` 补 `tool:"retro"` 并新增 `/api/files` + `/api/file` 深自检端点；§二端口表补 retro 行。不改 S-03 / checkpoint / STATE 凭证契约。
