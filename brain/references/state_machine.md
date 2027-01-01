# 状态机定义

> `PROJECT_STATE.md` 的替代物：1368 字节的散文，机器读不了，只能靠 AI 每次重新理解一遍——这是痛点 2。
> 本文件定义机器可读的 `STATE.json`，你是唯一的读写者。

---

## 一、`STATE.json` schema

```json
{
  "project_id": "前海交易广场T4T5公寓_20260504",
  "skill_root": "/abs/path/to/skills",
  "rules_root": "/abs/path/to/skills/_shared",
  "standard_version": "v1",
  "framework_version": "v1.0",
  "dispatch_mode": "subagent",
  "skill_readiness": {
    "framework": true,
    "collect": true,
    "write": false,
    "audit": false
  },
  "inflight": {
    "task_id": "task-xxxx",
    "stage": "draft",
    "section": "ch3",
    "started_at": "2026-10-20T15:00:00+08:00"
  },
  "phase": "WRITE",
  "checkpoint": "FRAMEWORK_CONFIRMED",
  "write_decision": {
    "status": "none",
    "decided_at": null,
    "note": null
  },
  "review_decision": {
    "status": "none",
    "decided_at": null,
    "note": null
  },
  "export_decision": {
    "status": "none",
    "decided_at": null,
    "note": null
  },
  "docx_conversion": {
    "status": "none",
    "decided_at": null,
    "settings_source": null,
    "artifact": null
  },
  "archive_decision": {
    "status": "none",
    "decided_at": null,
    "note": null
  },
  "archive_record": {
    "status": "none",
    "file": null,
    "generated_at": null,
    "evidence": null
  },
  "retrospective": {
    "status": "none",
    "issues_file": null,
    "lessons_file": null,
    "evidence": null
  },
  "chapters": [
    {
      "id": "ch3",
      "title": "微观市场分析",
      "word_target": 4200,
      "fact": "done",
      "draft": "v2",
      "compliance_pass": true,
      "fact_reviewed": true,
      "fact_reviewed_evidence": "用户 2026-10-20 放行 ch3 事实包（C2g）",
      "draft_compliance_pass": true,
      "write_reviewed": false,
      "write_reviewed_evidence": null,
      "review": "pending",
      "review_evidence": null,
      "attempts": { "fact": 1, "draft": 2, "review": 0 },
      "stall": 0,
      "compliance_fail": 0,
      "rework": { "status": "none", "route": null, "scope": null, "target": null, "decided_at": null }
    }
  ],
  "ledger_version": "v3",
  "tools": {
    "fact_editor": {
      "running": false,
      "url": null,
      "port": null,
      "case_id": null
    },
    "draft_editor": {
      "running": false,
      "url": null,
      "port": null,
      "case_id": null
    },
    "audit_editor": {
      "running": false,
      "url": null,
      "port": null,
      "case_id": null
    }
  },
  "phase_transitions": [
    { "from": "FACT", "to": "WRITE", "at": "2026-10-20T15:00:00+08:00", "evidence": "check_phase_gate.py PASS + 用户放行", "gate": "PASS" }
  ],
  "checkpoint_evidence": "用户 2026-10-20 确认框架（B6）",
  "updated": "2026-10-20T13:00:00+08:00"
}
```

**字段纪律**：每章只存索引级字段。不存摘要、不存正文片段、不存判据内容——那些在产物文件里。这是你上下文保持常数级的前提。

**章节字段唯一命名（2026-11-30 起，仅对新项目生效）**：`id` / `fact` / `draft` / `compliance_pass` / `draft_compliance_pass` / `write_reviewed` / `review` 是唯一合法名；禁止 `chId` / `draft_status` / `review_status` 等替代名。历史项目（如 `重庆佛罗伦萨小镇_20261120`）的野生字段**不追溯改写**，仅按需补规范凭证字段，且其 `chId` 保留作定位用。

> **完成凭证字段（2026-11-30 新增，STATE 是阶段完成的唯一凭证）**：
> - `compliance_pass` = 事实包合规凭证；`draft_compliance_pass` = 底稿合规凭证；两者只由 `state_writer.py mark-compliance` 写入，**强制 evidence**。
> - `fact_reviewed` = C2g 章间用户审阅放行的**唯一权威字段**（搜集侧）；必须与 `fact_reviewed_evidence`（来源 / 用户放行时间）同时存在，只由 `state_writer.py mark-fact-reviewed` 写入。
> - `write_reviewed` = C5g 章间用户审阅放行的**唯一权威字段**（撰写侧）；禁止用 `reviewed_at` / `style_revised` / `draft_status="reviewed_approved"` 等替代。必须与 `write_reviewed_evidence`（来源 / 用户放行时间）同时存在，只由 `state_writer.py mark-reviewed` 写入。
> - `review` = ④审核结果凭证，取 `pending` / `pass` / `fail`；`pass` 由 `state_writer.py mark-review-pass` 写入并附 `review_evidence`。
> - `phase` **只由 `state_writer.py transition` 在门控 PASS 后写入**，主控不得直接改；`phase_transitions` 逐次留痕（含 gate 结果与 evidence）。
> - "阶段完成"的唯一判定在 `brain/scripts/stage_completion.py` 的 `evaluate(state, stage)`；`check_phase_gate.py` 与 `state_writer.py` 都调用它，禁止另写一套判定。缺凭证即视为未完成，无论实际做没做。

> **`skill_readiness`**：四个执行 skill 的配置就绪布尔（由 A1.5 经 `check_skill_ready.py` 写入）。它是 `FACT→WRITE` / `WRITE→REVIEW` 转移门的机判前置（见 §三）；`write` 或 `audit` 为 `false` 时，大脑**不得**派发③/④，须先报告用户配置未就绪。这是把"下游 skill 未就绪不得推进"从软纪律转为硬 gate 的落点。
> **`tools`**：子 skill 收尾副作用产生的常驻工具状态（如 `fact_editor`）。由大脑在阶段收尾钩子写入，跨轮次记录"编辑器是否已起 / 地址"，避免重复起或漏起。
> **`write_decision` / `review_decision`（2026-12-19 新增）**：两处**阶段级用户批准门**的状态，同构于 `export_decision`。`write_decision.status` 取 `none` / `pending_decision` / `approved` / `deferred`，是 `FACT→WRITE`（搜集→撰写）的**唯一机判前置**，仅 `approved` 写 `checkpoint=FACT_CONFIRMED`；`review_decision.status` 同构，是 `WRITE→REVIEW`（撰写→审核）的**唯一机判前置**，仅 `approved` 写 `checkpoint=WRITE_CONFIRMED`。二者把「skill 完成后未经用户批准即自动进入下一阶段」的软约束升级为硬 gate——质量前置（合规 + skill 就绪）达标**不再自动推进**，必须取得用户显式放行。
> **`export_decision`**：**导出裁决门 D0 的状态**（本轮新增）。`status` 取值 `none`（未进入裁决）/ `pending_decision`（已向用户呈现审核结果、等待答复）/ `approved`（用户放行导出）/ `deferred`（暂不导出）/ `rework`（用户要求先退回某章，须附 `note` 说明目标章）；`decided_at` 记 ISO8601 时间，`note` 只记决策注、不记正文。它是 `REVIEW→EXPORT` 的**唯一机判前置**（`check_phase_gate.py` 检查 `status == "approved"`，字段缺失即 fail-closed），与 §7.1 第 7 项「等用户信号」恢复互为续做依据。同构于 `chapters[].rework.status` 与 `write_reviewed`，但作用域是**整个项目级**的导出决策，不是单章。
> **`docx_conversion`**：**D4 Word 排版转换（可选增值门）的状态**（本轮新增，见 `execution_runbook.md` D4、`export_docx_settings.md`）。`status` 取值 `none`（未询问）/ `pending_decision`（已询问、等用户答复）/ `approved`（用户要求转 Word，待 brain 跑 `brain/scripts/export_docx.py`）/ `declined`（用户不需要）/ `done`（docx 已落盘并验收）；`settings_source` 记参数来源（`default` / `case_settings` / `call_params` / `mixed`）；`artifact` 只记 docx 相对路径、不记正文。它与 `export_decision` **严格分离**：批准导出 ≠ 批准转换，二者不可互相推定。D4 发生在 `phase=DONE` **之后**，由 **brain 自跑脚本、不派发 sub-agent、不写 RETURN**；它是附加动作，**不产生任何新 phase 转移、不改 checkpoint、不阻塞已完成的 md 交付**，故不计入 S-03 的强制 checkpoint。

> **`archive_decision` / `archive_record` / `retrospective`（2026-12-11 新增）**：D5–D7 收尾链路的项目级字段。`archive_decision.status` 取 `none` / `pending_decision` / `approved` / `deferred`，**仅 `approved` 写 `checkpoint=ARCHIVE_CONFIRMED`**；`archive_record.status` 取 `none` / `generated`（归档记录与 INDEX 已生成）；`retrospective.status` 取 `none` / `draft`（仅全量留底）/ `exported`（经验正文已导出，允许 0 条）。三者与归档/复盘文件形态的统一契约见 `archive_retro_contracts.md`；进入 `ARCHIVE` 的凭证由 `stage_completion.py` 唯一判定，缺项 fail-closed。

### `skill_root`：文件层根（换机器必填）

五个 skill 目录平级的那一层的**绝对路径**。由 `execution_runbook.md` A1.5 在立项前确定：校验 `../framework/` `../collect/` `../write/` `../audit/` 均存在且各含 `SKILL.md`，缺任一即报告用户并停止。

- 脚本一律按 `{skill_root}/brain/scripts/compliance_check.py` 调用，**不用相对路径**（相对路径在换宿主后无意义）
- 形态 B 的派发单必须写明「加载 `{skill_root}/{目录}/SKILL.md`」
- 宿主按 skill 名匹配时字段仍要写，用于存在性自检

### `rules_root`：领域规则来源（换机器必填）

`section_rules/` 六份与 `writing_principles.md` 所在目录。默认 `{SKILL_ROOT}/_shared/`；若沿用机器上的既有资产，填其实际绝对路径。加载时确认一次并写入本字段，之后一律引用它——**不要在 SKILL.md 或派发单里写死用户级绝对路径**。

### 卡死检测字段（由 `execution_runbook.md` §5 引入）

| 字段 | 含义 | 加一条件 | 阈值 |
|---|---|---|---|
| `attempts.{fact/draft/review}` | 各环节派发次数 | 每派发一次 | > S-16 |
| `stall` | 连续无进展次数 | 本次回传摘要与前次实质相同 | ≥ S-15 |
| `compliance_fail` | 累计合规失败 | 每次 `FAIL` | > S-17 |

> `stall` 的判据**不用内容哈希**——大脑不读正文。只比对回传摘要（摘要本就在上下文内）。
> `dispatch_mode` 取值：`sync`（A1）/ `async`（A2 后台任务 + 宿主通知）/ `dispatch_note`（B 降级为派发单）。首次派发前确定，**同一项目全程不变**（锁定语义仅约束本项目，不限制新项目立项时选择；预计 > 15 分钟或需大量外部检索的长任务，立项时应优先评估 A2 并把选择写入 `STATE.json`）。

### `last_dispatch`：A1 下的在途派发记录（仅 sync 模式）

A1 同步阻塞下，`inflight` 恒为 `null`（见下），导致「已派发、sub-agent 正在跑、但返回值还没回」这段时间在 `STATE.json` 里**没有任何记录**——一旦中断，大脑醒来完全不知道上一轮派了什么。

- sync 模式派发后**立即写入** `last_dispatch`：`{ "stage": "{环节}", "section": "{章ID}", "dispatched_at": "{ISO8601}", "return_file_expected": "{04_回传/RETURN_{环节}_{章ID}_v{N}.md 绝对路径}" }`
- 收到回传**并验收通过**后**置 `null`**
- **解决的问题**：A1 下「已派发未回传无记录」。每轮开工先读 `last_dispatch`——非空即表明上一轮派发可能中断，进入 `execution_runbook.md` §7.1 的未消费产物扫描，而非盲目重派。
- **与 `inflight` 不并存**：A2 用 `inflight`、sync 用 `last_dispatch`，两种模式各自只记一个在途字段，**不重复记、不并存**。

### `inflight`：在途后台任务（仅 A2 模式需要）

A2 下你在等待期间**已经结束了本轮**，若用户此时插话，你会被唤醒——但你不记得还有任务在跑。
`inflight` 就是这个记忆的落地：

- 派发后台任务后立即写入 `inflight`；收到通知并处理完毕后**置为 `null`**
- **每轮开工第一件事**：读 `STATE.json`，若 `inflight` 非空 → 不得再派发任何 sub-agent（无配额隔离、文件总线无锁）
- `sync` / `dispatch_note` 模式下恒为 `null`

---

## 二、phase 取值

`INIT` → `FRAMEWORK` → `FACT` → `WRITE` → `REVIEW` → `EXPORT` → `DONE` → `ARCHIVE`

> `DONE` = 交付完成（md 已落盘）；`ARCHIVE` = 用户同意收尾后的归档复盘阶段。D4 Word 转换仍发生在 `DONE` 之后且可选；D5 收尾询问**无条件执行**（不论用户是否转 Word），仅用户同意才进 `ARCHIVE`。统一模板与读侧规则见 `archive_retro_contracts.md`。

---

## 三、合法转移表

**你只认这张表。** 不在表内的转移一律拒绝并报错。

| 当前 | 可转移到 | 前置条件 |
|---|---|---|
| `INIT` | `FRAMEWORK` | 标准 v1 已冻结 |
| `FRAMEWORK` | `FACT` | **人工确认已通过** + 框架形式校验通过 |
| `FACT` | `WRITE` | **FACT 阶段全部章节**事实包合规（C-01 / C-04 / C-05）**且全部 `fact_reviewed == true` 且 `fact_reviewed_evidence` 非空**（搜集章间用户审阅门已逐章放行并留痕）**且 `skill_readiness.write == true`**（质量前置）**且 `write_decision.status == "approved"`（用户批准进入撰写）**；机判见 `check_phase_gate.py`，未过则硬停上报，见 runbook §4 C2b/C2c/C2g |
| `WRITE` | `REVIEW` | **WRITE 阶段全部章节**底稿合规（`draft_compliance_pass == true`）**且**全部 `write_reviewed == true` 且 `write_reviewed_evidence` 非空（章间用户审阅门已逐章放行并留痕）**且 `skill_readiness.audit == true`**（质量前置）**且 `review_decision.status == "approved"`（用户批准进入审核）**；机判见 `stage_completion.py` / `check_phase_gate.py` |
| `REVIEW` | `WRITE` | 审核 fail 且 `route=write`（含用户裁决或轻量自动）：定向退回**目标章**③重做（计数 +1）；目标章 = `REWORK_ADVICE.target`，可 ≠ 被审章；仅 redo 目标章，不回退 FACT 阶段、不重跑其他已 done 章 |
| `REVIEW` | `FACT` | 审核 fail 且 `route=collect`，**经用户显式裁决后**定向退回目标章②重搜集；**绝不由大脑自动触发**（与旧版"自动按章交错"语义不同） |
| `REVIEW` | `FRAMEWORK` | 审核 fail 且 `route=framework`，**经用户显式裁决 + 走 B7′ 框架重做流程**（罕见；**自动路由不实现，人工裁决路径已生效**） |
| `REVIEW` | `EXPORT` | 全部章节 pass **且** `export_decision.status == "approved"`（**D0 导出裁决门**已由用户显式放行）；机判见 `check_phase_gate.py`，未过则硬停上报，**绝不因全部 pass 自动进 EXPORT** |
| `EXPORT` | `DONE` | 导出物存在 |
| `DONE` | `ARCHIVE` | **用户显式同意收尾**（`archive_decision.status=="approved"`，D5）+ 归档记录已生成（`archive_record.status=="generated"` 且 `file`/`evidence` 非空）+ 复盘全量留底已生成（`retrospective.issues_file`/`evidence` 非空）；机判见 `stage_completion.py` / `check_phase_gate.py`。经验正文允许 0 条，不作前置 |

**checkpoint 取值**：`INIT_COMPLETE` · `FRAMEWORK_CONFIRMED`（**计划内强制人工 1/4**）· `FACT_CONFIRMED`（**计划内强制人工 2/4**，搜集→撰写）· `WRITE_CONFIRMED`（**计划内强制人工 3/4**，撰写→审核）· `EXPORT_CONFIRMED`（**计划内强制人工 4/4**）· `EXPORT_DONE`（交付完成标记，非等待门）· `ARCHIVE_CONFIRMED`（用户同意收尾时写，条件值）· `ARCHIVE_DONE`（归档终态标记，条件值）

> **硬规则（2026-11-30 新增）**：① 上列 8 值（2026-12-11 扩入两个归档条件值、2026-12-19 扩入两个阶段批准值）是**唯一合法取值**，`FACT_COMPLETE` 等自造值一律判非法，所有受门控转移都会检查；② **phase 转移只能由 `state_writer.py transition` 在 `check_phase_gate.py` PASS 后执行**，主控不得直接改 `phase`/`checkpoint` 字段绕过凭证（checkpoint 单独调整须用 `state_writer.py set-checkpoint --evidence`）；③ 完成标记（`compliance_pass` / `fact_reviewed` / `draft_compliance_pass` / `write_reviewed` / `review="pass"` / `export_decision.approved`）只能由 `state_writer.py` 写入且强制 evidence。参见 `stage_completion.py` 的唯一判定。

> **D4 不在此转移表内，也不新增 checkpoint 取值**：`phase=DONE` 之后的「是否把 md 转成 Word 排版输出」是**可选增值动作**（用户裁决的一次附加派发），既不改变 `phase`，也不重开 `EXPORT`，更不新增第 3 处 S-03 强制 checkpoint。转换产物与 `05_导出/REPORT_v1.md` 并存，不覆盖基准交付物。状态只记在 `STATE.docx_conversion`，恢复见 `execution_runbook.md` §7.1 第 8 项；参数规格见 `export_docx_settings.md`。

> **S-03 取值已按 S-24 变更**（2026-11-10 首次、2026-12-19 再次，均用户显式裁决）：旧取值「框架产出后（唯一强制）」→（2026-11-10）「框架产出后 + 导出前（两处强制）」→（2026-12-19）「框架产出后 + 搜集→撰写 + 撰写→审核 + 导出前（四处强制）」；旧版保留于 `standard_schema.md` 变更留痕注。`FACT_CONFIRMED` / `WRITE_CONFIRMED` / `EXPORT_CONFIRMED` 才是「用户放行进入下一阶段」那一刻写入的 checkpoint，`EXPORT_DONE` 只是 D3 的终态标记，二者不可混用。

> **三阶段先后串行（设计意图 · 覆盖旧版逐章交错）**：`FACT` → `WRITE` → `REVIEW` 是**三个先后独立的阶段**——② 全部章节完成后才进 ③，③ 全部章节完成后才进 ④，④ 全部章节 pass 才 `EXPORT`。各阶段**内部**才按 S-02 逐章派发（因 sub-agent 一次性，每章一次派发），**不是**跨阶段按章交错（旧版 `REVIEW → FACT` 回退正是把 ②、③ 按章交错的误实现，已删除）。S-02「逐章循环」的粒度是**阶段内部逐章**，本转移表据此解读，标准 S-02 取值不变。
> **REVIEW→WRITE 是章级定向回退**：审核 fail 只把那一张章退回③重做并重新审核，不重启整个 WRITE 阶段、不重跑其他已 `done` 章、更不回退 FACT 阶段。
> **REVIEW→FACT / REVIEW→FRAMEWORK 为受控重引（本期新增）**：审核 fail 且根因在数据时，可经**用户显式裁决**退回目标章②重搜集（REVIEW→FACT）；根因在框架规格本身时，经用户裁决 + 走 B7′ 框架重做（REVIEW→FRAMEWORK，罕见；自动路由不实现、人工裁决路径已生效）。两条转移**绝不由大脑自动触发**——旧版"自动按章交错"之错在"自动、按章、交错"，本方案要求"用户显式批准 + 整章定向"，语义本质不同。
> **WRITE 阶段内章间流转（C5 → C5g → C3 下一章）**：C5 底稿合规、台账合入后须经**用户审阅放行**门（`chapters[chN].write_reviewed=true`）才进下一章的③派发；**未放行则等待，不派发下一章**。该门复用 C3' 已起的同一 `draft-editor` 实例（单服务器增量编辑器模型），不每章新开端口。**注意区分两个门**：`write_reviewed` 是**章间**用户审阅门（放行「进下一章」），`review_decision` 是**阶段级**用户批准门（放行「WRITE 全部完成后进 REVIEW」，见 runbook C8-R）——全章 `write_reviewed=true` **不等于**用户批准进入④，二者缺一都不得 `WRITE→REVIEW`。FACT→WRITE 的 C2b/C2c 阶段门、REVIEW 阶段章间流转均不受影响。
> **FACT 阶段内章间流转（C2 → C2g → C1 下一章）**：C2 事实包合规、`compliance_pass=true` 后须经**用户审阅放行**门（`chapters[chN].fact_reviewed=true`）才进下一章的②派发；**未放行则等待，不派发下一章**。该门复用 C2' 已起的同一 `fact-editor` 实例（单服务器增量编辑器模型），不每章新开端口。`fact_reviewed` 是搜集侧**章间**用户审阅门，与 `write_decision`（FACT→WRITE **阶段级**批准门）严格区分：全章 `fact_reviewed=true` **不等于**用户批准进入③，二者缺一都不得 `FACT→WRITE`。
> **章间门升级为硬 gate（2026-12-19 用户裁决）**：搜集（C2g）与撰写（C5g）两处章间流转，从「靠大脑自律不自动连续派发」升级为**脚本级 fail-closed 硬拦截**——大脑在**派发下一章 sub-agent 之前**必须跑 `brain/scripts/check_chapter_gate.py --stage {fact|draft}`，存在「已合规但未放行」的章即 exit 1 硬停。双保险：① 章间**即时**拦截（`check_chapter_gate.py`，派发下一章前）；② 阶段边界**事后**兜底（`stage_completion.py` 进入 WRITE 校验全章 `fact_reviewed`、进入 REVIEW 校验全章 `write_reviewed`）。缺任一即视为未完成，无论实际做没做。
> **REVIEW→EXPORT 是用户裁决门，不是自动推进**：全部章节 pass 只满足「质量前置」，还必须经 D0 取得用户显式放行（`export_decision.status == "approved"`）才能 `phase → EXPORT`。大脑**不自动导出、不代为决定**；④ 只在收到大脑「最终章」标记后执行合并导出（技术执行），不持有导出时机的决策权。此门与 C5g（WRITE 章间审阅门）、C7'（重路由裁决）同属「等用户信号」类 checkpoint，恢复见 `execution_runbook.md` §7.1 第 7 项。

---

## 四、跨章一致性台账

逐章循环下，跨章数字/口径的一致性**由你负责**——这是你唯一与内容相关的职责。

`CROSS_CHAPTER_LEDGER.json`：

```json
{
  "version": "v3",
  "entries": [
    {
      "key": "片区平均租金",
      "value": "128",
      "unit": "元/㎡·月",
      "caliber": "甲级写字楼 · 2026Q1",
      "appears_in": ["ch2", "ch3", "ch6"]
    }
  ]
}
```

**填充链路**：撰写 skill 在 RETURN 文件的 `KEY_NUMBERS` 字段回传本节关键数字（结构化，非正文）
→ 脚本 `--write-ledger` 自动合入台账 → 你只看输出的「合入 N 条 · 冲突 M」→ 冲突随派发④交审核 skill。

**你既不写台账，也不读数字。**写由脚本做，判由审核做——中间没有你的位置，这正是「只读索引」的落点。

**边界**：
- 你做：同一 `key` 出现两个不同值 → 标红，随派发交给审核 skill
- 你**不做**：裁决哪个值对、判断哪个口径正确

---

## 五、恢复机制

跨会话/跨日恢复时，按顺序读取：

1. `STATE.json` —— 当前 phase、各章状态、版本三元组
2. `00_定义/EXEC_STANDARD.md` —— 本项目标准版本与取值
3. `00_定义/STANDARD_CHANGELOG.md` —— 变更史
4. `CROSS_CHAPTER_LEDGER.json` —— 跨章锚点

**不读**：任何章节底稿或事实包正文。要判断进度，读 `STATE.json` 足够。

---

## 六、卡死检测

| 信号 | 判定 | 处理 |
|---|---|---|
| 重复操作 | 同一派发连续 ≥3 次无进展（S-15） | 强制中断，报告用户 |
| 单节停滞 | 同一节超过 S-16 轮次未完成 | 报告用户请求决策 |
| 合规 fail 超限 | 累计 fail > S-17 | 升级人工，不得自行放行 |
| 内容漂移 | 产物明显偏离框架 | 立即停止，重新对照框架（C-03） |

中断后恢复：向用户报告信号与有效进度 → 询问方向 → 从断点续做。**断点信息来自 `STATE.json`，不是你的记忆。**
