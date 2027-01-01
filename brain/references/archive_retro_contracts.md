# 归档与复盘统一契约（2026-12-11 用户裁决）

> 本文件是**归档 / 复盘文件形态与读侧消费的唯一规格源**。brain 的 SOP、脚本、四份 SKILL.md 引用本文件，不各自表述。
> 用户三项裁决：① 归档 = **只做基本信息索引记录**，便于日后快速准确调取，**不搬动任何项目文件**；② 归档与复盘文件**全项目统一固定模板**；③ 新增 `ARCHIVE` 阶段。

---

## 一、阶段与时机

- 完整相位：`INIT → FRAMEWORK → FACT → WRITE → REVIEW → EXPORT → DONE → ARCHIVE`。
- `DONE` 表示**交付完成**；`ARCHIVE` 表示**项目收尾已归档**（不是交付阶段，交付物在 DONE 前已定型）。
- D4（Word 排版增值门）发生在 `DONE` 之后、**仍保持可选**；D5 收尾询问在 D4 之后**无条件执行**：**不论用户是否选择转 Word / 转换成功与否 / 转换被拒绝**，brain 都要主动问一次「是否结束项目并进入归档与复盘」。
- 用户答「是」→ 进入 D5–D7 收尾链路；答「否 / 暂不」→ 保持 `phase=DONE`、`checkpoint=EXPORT_DONE`，不算未完成，日后仍可再次询问。

---

## 二、统一固定模板（所有项目同一形式，禁止自由发挥）

### 2.1 归档记录：`archive/ARCHIVE_{PROJECT_ID}.md`

由 `brain/scripts/archive_project.py` 生成。固定四段，字段名与顺序不得改：

```markdown
# 归档记录 · {PROJECT_ID}

> 由 brain/scripts/archive_project.py 生成；只记索引，不记正文。

## 1 基本信息
- 项目ID：
- 立项日期：          # STATE.created_at
- 标准冻结日期：      # STATE.frozen_at
- 交付完成日期：      # phase_transitions 中 EXPORT→DONE 的 at
- 归档日期：          # 本次生成时间
- 项目类型：          # 00_定义/PROJECT_DEFINITION.md 中类型字段；缺失写「未定义」
- 章节数：            # STATE.chapters 长度
- 框架版本 / 标准版本：
- 终稿版本映射：      # STATE.review.summary.final_versions，按 chN 升序列出
- 导出物：            # 05_导出/ 下 REPORT_v*.md / .docx 相对路径，逐行列出

## 2 关键决策索引（只给路径 + 一句话，不抄正文）
- 导出裁决：          # STATE.export_decision.status + note 首句 + 来源 STATE.json
- Word 转换裁决：     # STATE.docx_conversion.status + artifact
- 文风 / 口径规则：   # WRITING_STYLE_DECISIONS.md 路径，不列取值
- 返工记录：          # phase_transitions 中受控回退次数；03_底稿/chN_DECISIONS.md 路径

## 3 复盘索引
- 全量问题留底：      # cases/{case}/06_复盘/ISSUES_ALL.md
- 经验正文：          # lessons/L00N_{case}.md；未生成写「未生成」
- 复盘编辑器勾选：    # 06_复盘/SELECTIONS.json；未生成写「未生成」

## 4 恢复指引
- 项目全貌：cases/{case}/STATE.json
- 定义与标准：cases/{case}/00_定义/
- 交付物：cases/{case}/05_导出/
- 复盘：cases/{case}/06_复盘/ + lessons/
```

### 2.2 全局索引：`archive/INDEX.md`

一行一个已归档项目，表头固定；脚本按 `PROJECT_ID` 幂等 upsert（同项目重复归档只更新该行，不新增重复行）：

```markdown
| 项目ID | 交付完成日期 | 归档日期 | 章节数 | 导出物 | 归档记录 | 经验正文 | 纳入经验条数 |
```

### 2.3 复盘两文件（职责分离，模板固定）

- **用户驱动候选项留底**：`cases/{case}/06_复盘/ISSUES_ALL.md` + `.json`，由 `brain/scripts/retro_extract.py` 生成。2026-12-26 用户裁决收紧口径：**只收「用户明确提出 + 确实有后续改动行为」的事项；机器自助裁决不进候选项池**（`RETURN_*.md` 的 `ISSUES:` / `REWORK_ADVICE:` 自检与按标准自动降级、无用户标记的 STATE 字段项、纯流程性「继续 / 放行」一律排除）。重跑会整体重写，旧版须先备份。`.json` 每条字段固定：`id / kind / suggest / title / raw / source / note / applies`。`applies` 是**建议适用环节**（`framework`/`collect`/`write`/`audit` 的子集，空=通用未指定），由脚本按 kind + 来源推断，人在编辑器可改。
- **经验正文**：`lessons/L00N_{case}.md`，由 `brain/scripts/retro-editor/` 的 `/api/export` 生成，只含勾选为「纳入经验」且**通过 §2.4.1 机械闸门**的条目；**每条固定输出一句自然语言标题 + 四个决策信息维度：`问题与成因 / 普适性判断 / 触发条件与例外 / 可复用做法与代价`**（2026-12-26 用户裁决；「背景/出现位置/后续方案」仅为用户举例，非固定模板），不写条目 ID、类别、适用环节、来源路径、规则代号或任何机器标签。去重命中项不输出，只在机器索引记 `dropped`。存量 `L001`/`L002` 仍为旧格式，读侧兼容（§五第 3 条）。
- **机器消费索引**：`lessons/.index/L00N_{case}.json`，与经验正文同一次导出、同备份/原子写纪律；保存 `id / title / kind / applies / source / text / dedupOverride` 与 `dropped`，供 brain 按环节过滤与条目级反选。人读不打开此文件。
- `lessons/SAMPLE_*.md` 只是演示草案，**不是正式模板、不作读侧输入**。

### 2.4 写侧质量闸门（读侧改为必读后收紧，2026-12-11）

历史经验自 2026-12-11 起是**新项目默认全量必读**输入，误收一条就会给所有后续项目注入一条无谓硬约束。因此在复盘编辑器勾选「纳入经验」之前，brain 必须逐条过闸：

1. **普适性检验**：遮住项目名、城市、竞品名与所有具体数值后，这条经验是否仍成立？不成立 → 只能标「仅本案」或「待验证」，**不得导出**。
2. **定制排除**：同一用户在同一项目里出现的定制需求（如 K-07 类结构性重构），一律「仅本案」，不上升为经验、撰写原则或 SKILL.md 规则。
3. **来源随行（机器侧）**：每条经验仍须保留 `来源`（STATE 字段 / 决策史锚点），无来源不导出；来源只写进 `lessons/.index/L00N_{case}.json`，不进人读经验正文。
4. **适用环节必标**：每条「纳入经验」须确认 `applies`——提炼脚本给建议值，人在编辑器勾选时核对/改。只标真正受这条经验约束的环节；拿不准就多标一个（宁可多读，不可漏约束）。全环节通用则留空（导出为 `未指定（通用）`）。
5. **条数复核**：导出后 brain 核对条数并回报用户；允许 0 条（空经验正文文件也算合格）。

> `ISSUES_ALL.json` 的 `suggest` 与 `applies` 都是写侧**建议值**（标记 / 适用环节），由提炼脚本给出、人在编辑器确认；读侧只认编辑器最终保存的「纳入经验」与 `applies`，两者是不同阶段，不混用。`applies` 决定该条经验被派发到哪些 skill（见 §五），是防「无关经验注入硬约束」的关键闸门。

### 2.4.1 导出机械闸门（2026-12-11 增补，与上述人工闸门叠加）

人工闸门管「该不该升为经验」，机械闸门管「升格时怎么写」。后者在 `retro-editor` 导出瞬间执行，**只做可机械判定的处理，不做语义摘要**；`retro_extract.py` 仍忠实留底、不改原文。

0. **四维决策信息 + 分级必填 + 零机器噪声（2026-12-26 用户裁决）**：原始记录是机器逐字提取的长串留痕，连提炼后的候选仍充满 `[卡点]`、`I-001`、`ISSUE-L1-01`、`S-10`、`Tier 0`、`[*]`、`audit/write`、`STATE.json#...` 等标签、代号与编码，对判断「该不该纳入经验」毫无帮助。编辑器按四个决策维度组织人工改写内容，写入 `customText`（`维度名：` 逐行）：① **问题与成因**（发生了什么、为什么会发生）；② **普适性判断**（遮住项目名、城市、竞品名与具体数值后是否仍成立，是通病还是本案定制——决定「纳入经验」还是「仅本案」）；③ **触发条件与例外**（何时适用、何时不适用、有哪些限定条件）；④ **可复用做法与代价**（以后怎么处理、不这么做的后果）。**分级必填**：勾选「纳入经验」四维齐备 + 自然语言 `customTitle`（因会成为后续所有项目的必读硬约束）；标「仅本案 / 待验证 / 不纳入」只需 ①② 即可完成处置判断。缺必填维、留空或照搬原文记 `needSummary`（附缺失维度）；标题或已填维度仍含内部编号、来源锚点、文件名/路径、英文环节代号、占位与档位标记等机器符号的，记 `needPlain` 并回报命中片段。两类命中均返回 400 且**不生成经验正文与机器索引**，前端按处置动态标注必填/选填、导出前拦截并折叠原始留痕。此为共享编辑器机制改造，适用于所有项目。

1. **去项目信息与机器符号**：标题与四维正文自动去除项目 ID 与本案内部规则编号；其余标签/代号/编码按 §2.4.1 第 0 条拦截要求人工改写，不做自动语义摘要。机器追溯所需的来源、ID、类别、适用环节全部随条目保存在 `lessons/.index/L00N_{case}.json`，不进入人读正文。
2. **机械截断修复**：标题以 `…` / `...` 结尾或为空，判定为 `clip()` 硬截，自动按经验正文首句重建标题，警告随 `report.warnings` 返回。**语义提炼仍由人在编辑器 `customTitle` / `customText` 完成**：自动摘要会删掉限定条件（如「实质区分性的『而非』可保留」），丢限定比多留几个字危害更大。
3. **同类去重**：规范化文本（去编号、去标点、去空白）经相似度比对 ≥ 0.72 判重，范围含**同批条目**与**既有正式 `lessons/L00N_*.md`**（`SAMPLE_*` 不参与读侧，也不参与去重）。命中默认剔除，记入机器索引 `dropped`（如 `I-006（同批重复 I-004）`），不进人读正文。人若判定不是重复，须在 `SELECTIONS.json` 该条写 `dedupOverride` 理由（≤200 字）才保留，理由随勾选持久化。

> 机械结果随 `/api/export` 的 `report`（`dropped` / `warnings` / `cleaned`）返回，前端导出后显示摘要；brain 条数复核以**剔除后条数**为准。全部命中去重导致 0 条时**不生成空文件**，API 返回 400 + report（与「允许 0 条」的人工裁决区别在于：那是人主动勾 0 条，这是闸门把所有条目判为重复，须人工介入）。


### 2.5 反选清单：`cases/{case}/00_定义/EXPERIENCE_OPTOUT.md`

用户**不点名**经验（默认全量必读），但可**反选排除**不适用条目。反选必须落盘，否则换会话 / 换模型后失效。无此文件 = 全量纳入。固定模板：

```markdown
# 历史经验反选清单 · {PROJECT_ID}

> 由 brain 在立项对话中按用户口头反选写入；只列排除项，不列采纳项。

## 排除条目
- {lessons/L00N_*.md 路径}#{条目ID} —— 理由：{用户原话摘要}

## 排除整份
- {lessons/L00N_*.md 路径} —— 理由：{用户原话摘要}
```

---

## 三、生成脚本（brain 自跑，不派发 sub-agent）

| 脚本 | 作用 | 输出 |
|---|---|---|
| `brain/scripts/retro_extract.py --case {case} [--user-log <主会话工作日志>]` | 按用户驱动口径扫描留痕，生成候选项（可多次传 `--user-log`；未提供时退化为仅扫 case 内决策史/确认回传/STATE 裁决） | `06_复盘/ISSUES_ALL.{md,json}` |
| D6' 钩子：`brain/scripts/launch_tool.py --tool retro --case {case} --json` | 自动调起 `retro-editor/server.py`（默认 8793 顺延），深自检并原子写 `STATE.tools.retro_editor` | 编辑器 URL + `STATE.tools.retro_editor` |
| `brain/scripts/retro-editor/server.py --case {case}` | 可视化勾选 + 人工改写，导出经验正文（由 D6' 自动调起，不手工直跑） | `lessons/L00N_{case}.md` |
| `brain/scripts/archive_project.py --case {case} --state {STATE} --json` | 生成归档记录 + upsert 全局索引 | `archive/ARCHIVE_{PROJECT_ID}.md`、`archive/INDEX.md` |

三脚本共同纪律：只读产物索引、不读正文；原子写 + 覆盖前备份；只回路径 / 计数 / 警告，不回灌正文。脚本**不写 STATE**，状态凭证只由 `state_writer.py` 写入（**例外**：统一 launcher 只写 `STATE.tools.retro_editor` 运行态记录，不写任何完成凭证）。

> **自动调起与深自检（2026-12-26 统一）**：升格经验的复盘编辑器与其余四工具同构，由 D6' 钩子经 `launch_tool.py --tool retro` 在 `retro_extract.py` 生成 `ISSUES_ALL.json` 后自动调起，不需用户提出；server 提供 `GET /api/health`（含 `tool:"retro"`）、`/api/files`（候选项裸列表）、`/api/file?name=<id>`（单条详情）供深自检；健康则复用现有实例，不打断未保存勾选。完整入口 / 状态 / 自检 / 输出 / 幂等口径见 `cross_skill_contracts.md` §七。

---

## 四、STATE 字段与阶段凭证（与 state_machine.md 同步）

```json
"archive_decision": { "status": "none", "decided_at": null, "note": null },
"archive_record":   { "status": "none", "file": null, "generated_at": null, "evidence": null },
"retrospective":    { "status": "none", "issues_file": null, "lessons_file": null, "evidence": null }
```

- `archive_decision.status`：`none`（未问）/ `pending_decision`（已问、等用户）/ `approved`（用户同意收尾）/ `deferred`（暂不归档）。**仅 `approved` 时写 `checkpoint=ARCHIVE_CONFIRMED`**。
- `archive_record.status`：`none` / `generated`（归档记录与 INDEX 已生成且存在）。
- `retrospective.status`：`none` / `draft`（仅 ISSUES_ALL 已生成）/ `exported`（经验正文已导出，允许 0 条但文件必须存在）。
- **进入 `ARCHIVE` 的凭证（缺一不可）**：`archive_decision.status=="approved"` + `archive_record.status=="generated"` 且 `file`/`evidence` 非空 + `retrospective.issues_file` 非空 + `retrospective.evidence` 非空 + `checkpoint` 合法。
- `checkpoint` 新增两个合法值：`ARCHIVE_CONFIRMED`（用户同意收尾时写）、`ARCHIVE_DONE`（转移后写的终态标记）。**二者均为条件值，仅项目进入归档时出现，不进入 S-03 强制 checkpoint 清单**（S-03 现为框架确认 + 搜集→撰写 + 撰写→审核 + 导出裁决四处，2026-12-19 起）。
- 转移 `DONE → ARCHIVE` 必须先过 `check_phase_gate.py`，再由 `state_writer.py transition` 写 phase；完成后 `set-checkpoint --value ARCHIVE_DONE --evidence`。
- 所有凭证字段只由 `state_writer.py` 写入并强制 evidence；主控不得手改 `phase` / `checkpoint`。

---

## 五、读侧消费规则（经验如何进新项目 · 2026-12-11 翻转）

> **旧规则已废止**：原「A1–A9 不自动读 + 用户点名才读 + 选读不进 C-11」整套作废。理由：经验会持续累积，用户不可能逐项目重过点名；点名机制在经验变多后必然失效。新规则是**默认全量必读 + 用户反选排除**，质量责任前移到写侧闸门（§2.4）。

1. **默认全量必读（文件级）**：新项目自 A3″（立项对话）起，**所有正式经验正文 `lessons/L00N_*.md` 均为必读输入**（不含 `SAMPLE_*`）。brain 扫 `lessons/` 得清单，向用户报「历史 N 个项目、M 条纳入经验」，**不需要用户点名**，全部进入每次派发的必读清单。**文件级必读不因适用环节而变**——每个 skill 都要把列出的 `L00N` 文件读进 `TRACE`；环节过滤只决定「读后执行哪些条目」，不决定「读不读文件」（见第 3、4 条）。这样 C-11 按文件名比对，机判逻辑不动。
2. **用户反选（可选）**：用户可口头排除某条 / 某整份经验；brain 写入 `cases/{case}/00_定义/EXPERIENCE_OPTOUT.md`（§2.5）。反选只影响本项目，不改 `lessons/` 原件、不影响其他项目。**两种粒度的机判处理不同，不得混同**：
   - **排除整份**：该 `L00N` 文件路径不写入派发单、不计入 `--required-inputs`，执行体完全不读。
   - **排除单条**：**该文件路径仍须列入必读并写进 `TRACE`**（文件里其他「纳入经验」条目仍要执行）；只在派发单该节行内注明「跳过条目 {ID}（用户反选）」，执行体读文件但跳过该条。机判按文件名比对，不受条目级跳过影响。
   - 无反选文件 = 全量必读。
3. **按环节过滤（派发单指令层，brain 执行）**：brain 在生成每份派发单时，于 `## 必读输入（历史经验）` 节按**目标 skill** 标注本次应执行的条目——规则：优先读 `lessons/.index/L00N_{case}.json` 的 `entries[].applies`（新格式）；无索引的存量经验（如 `L001`/`L002`）仍按 `L00N` 每个条目的 `适用环节` 行兼容读取。`applies` 含目标 skill 或为空（通用）的 → 本次执行；不含的 → 读但不执行（仍写进 `TRACE`）。即：①框架 只看标 `framework` 或通用的条目，②搜集 只看 `collect`/通用，③撰写 只看 `write`/通用，④审核 只看 `audit`/通用。**此为 brain 的派发职责，不交给执行体自行判断**（执行体零记忆、无全局视角，自行判断会漂移）；执行体只按派发单明确列出的「本次执行条目 ID」执行。
4. **派发单落位**：历史经验文件路径写进派发单 `## 必读输入（历史经验）` 节，**并入 `--required-inputs`**，与框架 / 事实包 / 底稿同等待遇，受 C-11「必读 ⊆ TRACE」机判约束（逐字读则逐字写进 TRACE，少一项即 fail）；该节同时列「本次执行条目 ID（按环节过滤后）」。仅当历史上无任何正式经验文件时该节写「无」，机判清单相应为空。
5. **四 skill 消费纪律（四份 SKILL.md 逐字一致）**：「派发单的历史经验文件是**必读**，须全部读取并写入 `TRACE`；但**只按派发单『本次执行条目 ID』列出的条目执行**（brain 已按适用环节过滤），来源随条目一起读。未给出（历史为空）则跳过。『仅本案』、具体数值、历史项目裁决一律不跨项目套用。」四执行体**不得自行决定跳过文件或增补未列条目**——文件排除由用户立项反选决定，条目执行范围由 brain 派发决定。
6. **禁止事项**：不把 `ISSUES_ALL` 整份喂给新项目（读侧只吃 `L00N` 经验正文）；不把「仅本案」用户定制上升为经验 / 撰写原则 / SKILL.md 规则；不得用「用户没点名」或「本条不适用本环节」为由**跳过读文件**（读后不执行可以，不读不行）。
7. 归档记录与经验正文**都不构成任何阶段完成凭证**，不进 `stage_completion.py` 的凭证清单（必读是**执行标准** C-11 的事，不是阶段完成的事）。

---

## 六、禁止事项

- 不搬动 / 不删除 `cases/` 下任何项目文件（归档只写 `archive/` 索引）。
- 不把 `ISSUES_ALL` 整份喂给新项目；读侧只读 `lessons/L00N_*.md` 经验正文中的「纳入经验」条目。
- 不以「用户没点名」为由跳过必读；不以「历史经验是参考」为由不写进 `TRACE` 或漏读。
- 不把「仅本案」的用户定制需求上升为经验、撰写原则或 SKILL.md 规则。
- 不为 D4 / D5 新增第 10 个 RETURN 字段、不改 REWORK_ADVICE、不改 D0/C7′ 契约。
