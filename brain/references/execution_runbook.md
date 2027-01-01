# 执行细则（Runtime Runbook）

> `SKILL.md` 定义「你是什么、边界在哪」。
> 本文件定义「你在每一个具体时刻做什么、按什么顺序、读什么、写什么」。
> 前者的抽象层级是角色，后者是动作。**执行时以本文件为准。**

---

## 0. 一句话总览

大脑是唯一常驻节点。所有环节推进都由大脑**读 `STATE.json` 后显式决定**，不存在任何自动触发。

---

## 1. 唤起机制（三层，性质完全不同）

| 层 | 谁被唤起 | 触发方式 | 自动？ | 生命周期 |
|---|---|---|---|---|
| **brain skill** | 本 skill 自身 | 宿主按 frontmatter `description` 语义匹配加载；或用户点名 | 半自动 | **常驻整个会话**，不随单个任务结束卸载 |
| **四个执行 skill** | 框架设计 / 数据搜集 / 报告撰写 / 审核输出 | 大脑显式派发 | **从不自动** | 一次性，返回即销毁 |
| **`references/*.md`** | 5 份参考文件 | 大脑按 `SKILL.md` §九 索引主动读 | 不自动 | 按需装载，用完不主动复述 |
| **`scripts/*.py`** | 合规校验器 | 大脑显式 bash 调用 | 不自动 | 单次进程 |

### 三条必须记住的澄清

**① 没有任何事件驱动。**
不会出现「事实包写好了自动触发撰写」「文件落盘自动跑校验」。所有推进由大脑在动作点读 `STATE.json` 决定。
理由有二：本架构无服务端、无监听器；更重要的是自动触发会让大脑失去对 Step 边界的掌控（S-14），而 Step 边界正是防串台的核心手段之一。

**② brain skill 只加载一次。**
会话开始时加载，之后不要在每个阶段重读 `SKILL.md`。它应当始终在你的行为规范里，不需要反复装载。

**③ references 是按需装载，不是全量常驻。**

| 文件 | 装载时机 | 装载后 |
|---|---|---|
| `standard_schema.md` | 立项订立标准时 | 取值定完即不再引用 |
| `standard_mapping.md` | 同上 | 同上 |
| `dispatch_protocol.md` | 每次派发 / 每次接收回传 | 按模板拼装，不复述模板 |
| `compliance_check.md` | 每次验收 | 只取编号，不取正文 |
| `state_machine.md` | 每次推进阶段 | 只查转移表 |
| `execution_runbook.md`（本文件） | 会话开始 + 每次阶段切换 | 查当前阶段动作清单 |

---

## 2. 派发的物理形态与回传信号（契约不变）

本 skill 的契约是按「入参 = prompt 模板 + 文件路径，出参 = RETURN 文件 + 一行路径」设计的，**与宿主的调度能力无关**。

落地有三种形态，**区别只在回传信号怎么到达你这里**：

### 形态 A1 · 同步阻塞（默认，理想）

```
你发起调用 →【阻塞等待】→ sub-agent 在空白上下文执行 → 返回一行 RETURN_FILE 路径 → 该上下文销毁
```

- 你**阻塞等待**，期间不做其他事（见 §3）
- 返回值只有一行路径，**sub-agent 的中间过程与正文都不进你的上下文**
- 你在**同一轮内**就拿到信号，无需用户介入

### 形态 A2 · 后台任务 + 宿主通知

```
你发起后台调用 → 你结束本轮 → sub-agent 执行 →【宿主通知"任务已完成"】→ 你读 RETURN 文件
```

- **发声的是宿主，不是 sub-agent**。sub-agent 的全部输出就是返回值，执行完即销毁，没有独立通信能力。
- 宿主通知只报「任务结束」，**不带内容** → 内容仍从 RETURN 文件经脚本读取，正文依旧不进上下文。
- 适用于单环节耗时很长的场景。默认不采用——A1 更简单。
- ⚠️ **并发禁令在此同样生效**：等待期间不得再派发第二个 sub-agent（无配额隔离、文件总线无锁）。
  具体做法：派发后立即写 `STATE.json.inflight`；收到通知处理完置 `null`；**每轮开工先读它**——因为你等待时已结束本轮，用户随时可能插话把你唤醒，醒来时你不记得还有任务在跑。
- **通知可能携带返回值。**宿主通知常把任务的返回内容一并带回主上下文——**正因如此，「返回值只允许一行路径」这条硬约束在 A2 下更关键**：整段带回也只有一行，正文照样进不来。
- **环境依赖**：需宿主支持「后台任务完成通知」。首次使用前实测一次；不支持则退回 A1 或 B。

### 形态 B · 人肉唤醒（降级）

```
你写 DISPATCH 单 →【你停止存在】→ 用户开新窗口执行 → 用户发下一条消息把你唤醒 → 你读 RETURN 文件
```

- 派发单落 `00_定义/DISPATCH_{序号}_{环节}.md`，内容即 `dispatch_protocol.md` §二 模板
- ⚠️ **形态 B 下你收不到任何信号。**写完派发单你就停了，直到用户下一句话。
- 用户只需说「ch3 完成了」——你读 `04_回传/` 下的 RETURN 文件即可，**不需要他粘贴正文**
- **契约、校验、状态机完全不变**，只是「谁按下执行、谁把你唤醒」换了人

### 必须记住的一条

> **你不是常驻进程，是每一轮被调用才存在的函数。**
> 没有消息推送、没有文件监听、没有定时器。「跨轮次存活」靠 `STATE.json` 恢复，不是靠持续运行。
> 因此：**产物落文件是唯一可靠的交接方式**，回传也不例外。

**判定动作**：首次派发前确认一次宿主能力，写入 `STATE.json` 的 `dispatch_mode`（`sync` / `async` / `dispatch_note`），全程不再变更。

---

## 3. 等待语义

- 派发是**阻塞**的。等待期间大脑不做任何其他动作。
- **禁止并发**：无配额隔离、无并发控制、文件总线无锁，两个 sub-agent 同时写同一项目目录会互相覆盖。
- **FACT/WRITE 阶段（C2/C3）逐章派发，禁止并行多章**：每章②/③派发后，必须等该章回传被消费（RETURN 存在 + 契约校验 PASS/FAIL + STATE 推进）后才派下一章。严禁同一轮内对 ch1–chN（N=框架实际章节数）同时发起多个②/③派发。守住 state_machine「单一在途任务」约束，避免 A1 非原子收尾在长任务上放大残局。**（此约束是各阶段「内部」逐章串行，与「②、③ 为先后独立阶段」不矛盾——它禁止同轮并行多章，不禁止阶段分离；阶段分离见 §4。）**
- **长章优先 A2**：单章②/③预计 >15 分钟或需大量外部检索（整章数十数据点逐条取证 / 长章数十节撰写）时，该章必须用 A2 后台派发（写 inflight、靠宿主通知恢复），非 A1 同步。dispatch_protocol §3.1 的 A2 推荐在本环节升为强制。
- 用户在此期间的插话：如实回答「当前有 sub-agent 在执行，等它返回后处理」，**不中断、不追加派发**。

### 你什么时候会被叫醒（人工介入点全表）

「B6 是唯一强制 checkpoint」是 **2026-11-10 之前的旧口径**。按 S-24 变更后的 S-03，**计划内的强制 checkpoint 有四处**：框架确认（B6）、搜集→撰写批准（C2c）、撰写→审核批准（C8-R）、导出前裁决（D0）；此外还有若干**异常触发**的介入点，跑得顺就不会出现。**阶段完成不再「凭证达标就自动进下一阶段」**——②→③、③→④ 两处软约束已于 2026-12-19 升级为用户批准门，见 §4 D0。

| # | 介入点 | 触发条件 | 性质 | 你能做什么 |
|---|---|---|---|---|
| 1 | **框架确认**（B6） | 框架形式校验 PASS 后 | **计划内、必走**（S-03 1/4） | 认可 / 要求改（走 B7′ 返工） |
| 2 | **搜集→撰写批准**（C2c） | 全部章节事实包合规后 | **计划内、必走**（S-03 2/4） | 批准进入撰写 / 暂不 |
| 3 | **撰写→审核批准**（C8-R） | 全章底稿合规且逐章审阅放行后 | **计划内、必走**（S-03 3/4） | 批准进入审核 / 暂不 |
| 4 | 卡死中断 | `stall` ≥ S-15（连续 3 次无进展） | 异常触发 | 定方向，从断点续做 |
| 5 | 停滞决策 | `attempts.{环节}` > S-16 | 异常触发 | 决定继续 / 降目标 / 换路径 |
| 6 | fail 超限 | `compliance_fail` > S-17 | 异常触发 | **不得由你自行放行**，必须用户裁决 |
| 7 | `blocked` 升级 | 回传 `STATUS=blocked` | 异常触发 | 给授权 / 走 S-24 改标准 / 砍掉该数据点 |
| 8 | 标准变更 | 任何 S-xx 取值要改 | 非常规中断（S-24） | 审批，旧版保留、原因入账 |
| 9 | 形态 B 搬运 | 每个环节、每章 | **降级形态特有** | 只是搬运派发单与唤醒，**不是判断** |
| 10 | **导出裁决**（D0） | 全部章节审核 pass 后 | **计划内、必走**（S-03 4/4） | 导出 / 暂不导出 / 先退回某章 redo（复用 C7′ 的 `REWORK_ADVICE` 分流） |

**读法**：第 1、2、3、10 项是「无论顺不顺利都要停下来」（四个阶段级授权点）；第 4–8 项是「撞墙才停」；第 9 项是降级形态特有。一次顺利的项目，人工介入 = **4 次**（框架确认 + 搜集→撰写 + 撰写→审核 + 导出裁决）+ 0 次异常。这是 **2026-12-19 用户裁决后的口径**——原设计只在框架确认与导出裁决两处停，实测暴露「②搜集完成自动进③撰写」的软约束，用户要求四个阶段边界全部改为用户批准；为此**每阶段边界停一次**，阶段**内部**仍逐章自动派发、不每章询问。

> **D4 的「是否转 Word」询问不计入上表、也不计入这 4 次**：它是 `phase=DONE` **之后**的可选增值动作，用户拒绝 / 暂不决定 / 会话中断都不影响 md 交付完成，`phase` 与 checkpoint 一概不动。若把它改成「每次必停必问」，就是第 5 处计划内强制 checkpoint，**须重走 S-24**。详见 §4「D4 导出后 Word 排版增值门」。

**两个必须知道的风险**：

> **风险 A：质量守门全押在④审核 skill 上。** 你不读正文、不判质量；S-21 的 L3 抽检（6 个数据点）是④自己抽、自己核。若④「合规地判了个 pass 但判定其实不准」，整条链会一路绿灯到导出，**你直到拿到成品才发现**。而 C-xx 验的是「④有没有按标准做」，不是「④判得对不对」——**没有任何环节验收④的判定质量**。
>
> **风险 B：加中途质检点的成本是改标准，不是改流程。** `S-03 人工 checkpoint 位置` 是**恒定条目**——2026-11-10 经用户显式裁决由「框架产出后（唯一强制）」改为「框架产出后 + 导出前（两处强制）」，2026-12-19 再经用户显式裁决改为「框架产出后 + 搜集→撰写 + 撰写→审核 + 导出前（四处强制）」，旧版保留于 `standard_schema.md` 变更留痕注、原因入账 `CHANGELOG.md`。这是**已完成的 S-24 变更**，不是随手改调度；今后若想再加「第 3 章写完让我看一眼」或删减某处批准，仍须重走 S-24 审批。

---

## 4. 逐动作清单

> 记号：`读` = 载入上下文；`写` = 落盘；`跑` = 调脚本。
> **除特别标注外，大脑一律不读产物正文。**

### 阶段 INIT —— 立项与立法

| # | 触发 | 动作 | 读 / 写 |
|---|---|---|---|
| A1 | 用户说启动新项目 | 确认 brain skill 已加载；若未加载则加载 | 读 `SKILL.md`（一次） |
| **A1.5** | brain 已加载 | **确定 `SKILL_ROOT`**：跑 `brain/scripts/check_skill_ready.py --skill-root <root>`，校验四 skill 结构就绪（目录 + `SKILL.md` + 非空 `scripts/` + 非空 `references/`，对照 framework/collect 同款）。**任一 `NOT READY` → 报告用户具体哪个 skill 缺什么，并停止立项，不得开始**。全部 ready 后写 `STATE.json.skill_root` 与 `STATE.json.skill_readiness`（四布尔，写/审未配齐即 `false`） | 读目录 + 跑脚本 |
| A2 | A1.5 通过 | 建 `cases/{项目ID}/` 六个子目录，初始化 `STATE.json`（`phase=INIT`，`chapters=[]`） | 写 `STATE.json` |
| A3 | 目录就绪 | **立项对话**：与用户确认 7 维度。分轮进行，每轮 2–3 维，不一次甩七个问题 | 对话 |
| A3′ | 用户答非所问 | 用专业身份当场指出（如：声称商业地产却只交得出户型数据 → 追问客流/业态/租金） | 对话 |
| **A3″** | A3 立项对话中（7 维度确认时一并） | **历史经验必读告知 + 一次性反选**：扫 `lessons/L00N_*.md`（正式经验正文，不含 `SAMPLE_*`），向用户报「历史 N 个项目、M 条纳入经验，将作为本项目全部派发的必读输入」→ 用户**无需点名**；若口头指出某条/某份不适用，写 `00_定义/EXPERIENCE_OPTOUT.md`（模板见 `archive_retro_contracts.md` §2.5），被排除项不进任何派发的必读清单。无经验文件时告知「历史为空」并跳过。此步骤**不读 `archive/`、不读 `ISSUES_ALL`、不读经验正文**，只读文件名与 `INDEX.md` 计数。**按环节过滤不在此刻做**——它在后续每次派发时由 brain 逐条读经验正文的「适用环节」行完成（见 `dispatch_protocol.md` 历史经验节）；立项时只需用户反选，不要提前读正文判环节 | 读文件名 + 按需写 OPTOUT |
| A4 | 7 维度齐 | 写 `00_定义/PROJECT_DEFINITION.md` | 写 |
| A5 | 定义落盘 | 读标准骨架与映射表（**仅此刻读**） | 读 `standard_schema.md` + `standard_mapping.md` |
| A6 | 骨架在手 | 逐条定 S-01..S-24 取值。恒定 15 条直接填；可变 9 条按映射表取；表外组合由专业身份给建议值并标注 | 运算 |
| A7 | 取值定完 | **向用户复述定档结果**（条目 / 取值 / 理由），用户确认后冻结 | 对话 |
| A8 | 冻结 | 写 `EXEC_STANDARD.md` + `STANDARD_CHANGELOG.md`（v1 首条，记「初始订立」） | 写 |
| A9 | 标准落盘 | `phase → FRAMEWORK`，`checkpoint=INIT_COMPLETE`，写入 `dispatch_mode` | 写 `STATE.json` |

**出口**：`STATE.json.phase == FRAMEWORK`。

---

### 阶段 FRAMEWORK —— 派发① + 计划内人工 checkpoint 1/2

| # | 触发 | 动作 | 读 / 写 |
|---|---|---|---|
| B1 | `phase=FRAMEWORK` | 读派发模板，拼装①的 prompt（锚定三元组 + 6 条必读路径 + 边界声明）；按 `STATE.json.skill_root` 定位①的 skill（路径或宿主名） | 读 `dispatch_protocol.md` |
| B2 | prompt 就绪 | 派发①（形态 A 阻塞等待 / 形态 B 落派发单） | — |
| B3 | 收到 `RETURN_FILE` 路径（A1/A2），或被用户唤醒（B） | 确认 RETURN 文件存在。**不要打开它**——内容由脚本读 | — |
| B4 | RETURN 文件就位 | `跑 compliance_check.py --stage framework --return-file <路径>` —— 三元组比对 / 摘要长度 / 段落检测全部由脚本完成 | 跑脚本 |
| B5 | `FAIL` | 退回①重做，携带违规编号 + 「只修正这几项，其余不要动」；`compliance_fail +1` | 写 `STATE.json` |
| B6 | `PASS` | **进入人工确认**：向用户呈现**章节级索引**——全部章节标题 + 每章字数 + 三级标题数 + 数据点总数。**不呈现每节规格详情全文** | 对话 |
| B6' | 框架产物 PASS（B6 前后，与确认门解耦） | **收尾副作用钩子**：读 `{skill_root}/framework/post_actions.json`（`trigger=phase_end_FRAMEWORK`），执行其 `command`：`python3 -u {skill_root}/brain/scripts/launch_tool.py --tool framework --case {case_id} --json`。launcher 让 server 从 8789 顺延探测（不杀占用进程）、从启动首行解析实际端口、深自检（health + `/api/files` + `/api/file`，排除僵尸态）、写 `STATE.tools.framework_editor={running,url,port,pid,tool,health:"deep_ok",...}`。读 JSON 的 `url` 回报用户、`health=="deep_ok"` 作成功凭证（非 deep_ok 不回报地址）；可写编辑器健康则复用、不健康才重启。此动作**不阻塞** B6/B7 人工门。framework 编辑器调起统一归此钩子，① sub-agent 不自起（见 `cross_skill_contracts.md` §七） | 跑脚本 + 写 STATE |
| B7 | 用户认可 | `checkpoint=FRAMEWORK_CONFIRMED`，`phase → FACT` | 写 `STATE.json` |
| B7′ | 用户要求改 | 派发①重做，框架版本 `+0.1`（v1.0 → v1.1），旧版保留 | 写 `STATE.json` |

> **B6 是 S-03 四处计划内强制 checkpoint 中的第 1 处**（第 2 处是 C2c 搜集→撰写、第 3 处是 C8-R 撰写→审核、第 4 处是 §4 的 D0 导出裁决门）。大脑在这里**停下来等**，不自行往下走。
> 呈现索引而非全文，是为了守住「大脑只读索引」——用户要看细节可自行打开 `01_框架/FRAMEWORK_v{N.M}.md`。

**出口**：`checkpoint == FRAMEWORK_CONFIRMED`。

---

### 阶段 FACT / WRITE / REVIEW —— 三阶段先后串行（非逐章交错）

> **结构原则（设计意图 · 覆盖旧版「单章循环 ×6」交错）**：② 数据搜集、③ 内容撰写、④ 审核输出是**三个先后独立的阶段，必须"分开"**，不是同一条按章交错循环：
> 1. **FACT 阶段（②）**：对全部章节（ch1–chN，N=框架实际章节数）逐章派发②（搜集 + 审阅，含 fact-editor 复核），**本阶段全部章节完成后才进 ③**。
> 2. **WRITE 阶段（③）**：在 FACT 阶段整体完成、且过 C2b 就绪门后，对全部章节逐章派发③（撰写），**本阶段全部章节完成后才进 ④**；每章 DRAFT 合规后须经**章间用户审阅门**（`write_reviewed=true`，复用同一 draft-editor 实例）才放行下一章，未放行保持等待。
> 3. **REVIEW 阶段（④）**：在 WRITE 阶段整体完成后，对全部章节逐章派发④（审核）；某章 fail 只**定向退回③重做该章**并重新审核该章，不回退整个 WRITE 阶段、不回退 FACT 阶段。
> **S-02 逐章循环的粒度是「阶段内部逐章」**（每阶段各对全部章节逐一派发，因 sub-agent 一次性、每章一次；N 以框架 `## chN` 块数为准），**不是「跨阶段按章交错」**——旧版 `REVIEW → FACT` 回退正是把 ②、③ 按章交错的误实现，已从 `state_machine.md` 转移表删除。阶段内部"逐章串行、禁止同轮并行多章"仍是技术硬约束（见 §3），与阶段分离不矛盾。
> **各阶段完成判据（2026-11-30 收紧：STATE 是唯一凭证）**：FACT 阶段完成 = `STATE.chapters[].compliance_pass` 全为 true；WRITE 阶段完成 = `chapters[].draft_compliance_pass` 全为 true **且** `chapters[].write_reviewed` 全为 true 且 `write_reviewed_evidence` 非空；REVIEW 阶段完成 = `chapters[].review == "pass"` 全章成立。**产物文件存在或"实际上做过"都不算完成凭证**——凭证缺失即未完成，须补记（带 evidence）后才推进。唯一判定在 `brain/scripts/stage_completion.py::evaluate()`，门禁与写入器共用。**（"全部章节"的 N 取自 `STATE.json.chapters` 长度 / 框架 `## chN` 块数，不得写死 6。）**
>
> **完成标记写入纪律（硬）**：所有完成字段只能通过 `brain/scripts/state_writer.py` 写入并附 `--evidence`（`mark-compliance` / `mark-reviewed` / `mark-review-pass` / `set-export` / `set-checkpoint`）；**phase 只能通过 `state_writer.py transition` 在 `check_phase_gate.py` PASS 后转移**，主控不得直接改 `phase` / `checkpoint`。缺凭证时先补记（注明"补记 + 依据"），不回退、不伪造。历史项目的野生字段不追溯改名，但补记须用规范字段名。

#### FACT 阶段（②）—— 数据搜集 + 审阅 · 逐章循环（章数 N=框架实际 `## chN` 块数）

章序取「第一个缺合规 FACT 的章」。本阶段**只派发②**，不碰③/④。

| # | 触发 | 动作 | 读 / 写 |
|---|---|---|---|
| C1 | 进入本轮 | 选定本章，取 `SECTION_ID`、`word_target`、上游产物版本号 | 读 `STATE.json` |
| C2 | 章选定 | 派发②数据搜集 → 收 `RETURN_FILE` → `跑 --stage fact --return-file <路径>`（C-01 / C-04 / C-05） | 跑脚本 |
| C2' | 本章事实包 PASS | **收尾副作用钩子**：读 `{skill_root}/collect/post_actions.json`（`trigger=phase_end_FACT`），执行其 `command`：`python3 -u {skill_root}/brain/scripts/launch_tool.py --tool fact --case {case_id} --json`。launcher 让 server 从 8790 顺延探测（不杀占用进程）、从启动首行解析实际端口、深自检（health + `/api/files` + `/api/file`，排除僵尸态）、写 `STATE.tools.fact_editor={running,url,port,pid,tool,health:"deep_ok",...}`。读 JSON 的 `url` 回报用户、`health=="deep_ok"` 作成功凭证；可写编辑器健康则复用、不健康才重启。此动作**不阻塞**后续 gate。② sub-agent 不自起（见 `cross_skill_contracts.md` §七）。 | 跑脚本 + 写 STATE |
| C2fail | 事实包 `FAIL` | 退回②重做该章，携带：违规编号 + 「只修正这几项，其余不要动」；`compliance_fail +1`；`attempts.fact +1` | 写 `STATE.json` |
| C2g | 本章事实包 PASS、进下一章前（末章则直接进 C2b） | **章间用户审阅门（硬 gate，仅影响 FACT 阶段章间流转）**：向用户回报本章 `fact-editor` 地址（`STATE.tools.fact_editor.url`，**复用 C2' 已起的同一实例，不新起服务**）或本章 `FACT_{chID}_v{N}.md` 要点，并**显式等待用户「审阅通过 / 放行」信号**；**未收到放行前不得派发下一章**。收到放行后用 `state_writer.py mark-fact-reviewed --chapter <chID> --evidence "<用户放行时间 + 依据>"` 写 `fact_reviewed=true` **并强制带证据**——禁止只改布尔、禁止用替代字段。之后**跑 `python3 brain/scripts/check_chapter_gate.py --state <STATE> --stage fact`**：仍有「已合规但未放行」的章即 exit 1 硬停，全部放行才允许回 C1 派下一章。审阅在已运行的同一 fact-editor 实例内进行（单服务器增量编辑器模型），**不每章新开端口**。 | 跑脚本写 STATE |
| C2b | 全部章节 PASS 后 | **先逐章用 `state_writer.py mark-compliance --stage fact --chapter <chID> --evidence "<脚本 PASS 依据>"` 落合规凭证**，再跑 `check_phase_gate.py --from FACT --to WRITE`：质量前置（全章合规 + 全章 `fact_reviewed` + `skill_readiness.write`）未齐 → **硬停**，向用户报告缺项清单，不得派发③；质量前置齐但缺 `write_decision`（用户批准）→ 进入 C2c **停下来等用户批准，不自动 `transition`** | 跑脚本 |
| C2c | 质量前置齐、待用户批准 | **搜集→撰写用户批准门（硬 gate，S-03 计划内强制 2/4）**：向用户回报搜集完成——全部章节事实包合规、编辑器地址（`STATE.tools.fact_editor.url`，复用 C2' 已起的同一实例，不新起服务）——并**显式等待用户「批准进入撰写 / 暂不」信号**；未收到放行前**不得派发③、不得 `transition`**。收到放行后用 `state_writer.py set-write-decision --status approved --evidence "<用户放行时间 + 依据>"` 写 `write_decision=approved`（同步 `checkpoint=FACT_CONFIRMED`），再跑 `check_phase_gate.py --from FACT --to WRITE` → 通过后 `state_writer.py transition --from FACT --to WRITE --evidence "<依据>"` | 跑脚本写 STATE |
| C8-F | 全部章节全合规 | FACT 阶段完成，`phase` 已通过 `FACT → WRITE` 转移为 `WRITE` | 写 `STATE.json` |

#### WRITE 阶段（③）—— 内容撰写 · 逐章循环（章数 N=框架实际 `## chN` 块数）

仅当 FACT 阶段整体完成、C2b 通过（write 就绪）才进入。章序取「第一个缺合规 DRAFT 的章」。本阶段**只派发③**，不碰②/④。

| # | 触发 | 动作 | 读 / 写 |
|---|---|---|---|
| C3 | 章选定 | 派发③报告撰写 → 收 `RETURN_FILE` → `跑 --stage draft --return-file <路径>`（C-01..C-10 全量） | 跑脚本 |
| C3' | 本章底稿 PASS（首章 DRAFT 落盘即调起） | **收尾副作用钩子**：读 `{skill_root}/write/post_actions.json`（`trigger=phase_end_WRITE`），执行其 `command`：`python3 -u {skill_root}/brain/scripts/launch_tool.py --tool draft --case {case_id} --json`。launcher 让 server 从 8791 顺延探测（不杀占用进程）、从启动首行解析实际端口、深自检（health + `/api/files` + `/api/file`，排除僵尸态）、写 `STATE.tools.draft_editor={running,url,port,pid,tool,health:"deep_ok",...}`。读 JSON 的 `url` 回报用户、`health=="deep_ok"` 作成功凭证；可写编辑器健康则复用、不健康才重启。此动作**不阻塞**后续 gate，也不阻塞 C4/C5 走向。③ sub-agent 不自起（见 `cross_skill_contracts.md` §七）。 | 跑脚本 + 写 STATE |
| C4 | 底稿 `FAIL` | 退回③重做该章，携带：违规编号 + 本节决策史 + 「只修正这几项」；`compliance_fail +1`；`attempts.draft +1` | 写 `STATE.json` |
| C5 | 底稿 `PASS` | 跑脚本带 `--write-ledger` —— **台账由脚本自动合入**，你只看输出的「合入 N 条 · 冲突 M」；有冲突则随派发④交审核，**不裁决**；**另做一次语义抽检**（脚本不覆盖）：grep 本章底稿正文叙事段（跳过表格行与「数据溯源」块）中的"未公开/未见公开/未单独/未披露/公示未列/无实值/未单列/资料承袭/公开到……层面/数据缺失故判断止于"，命中处逐条判——撰写者交代检索边界或披露程度（如"公开披露到道路节点层面""街道办层级未单独披露""公示未列上述指标""无实值""由片区级资料承袭"）即要求③删改后重跑合规；读者判断所需的口径/可信度警示（如"口径不同不可直接换算""样本代表性有限"）保留。**豁免按位置界定、不按语义**：仅表格 `[*]`、表注、数据来源行与数据溯源块里的同类词属数据属性客观标注、不计入；叙事正文句中的同类表述一律治理，不得以"数据属性"为由放过 | 跑脚本 |
| C5g | C5 合入后、进下一章前 | **章间用户审阅门（硬 gate，仅影响 WRITE 阶段章间流转）**：向用户回报本章 `draft-editor` 地址（`STATE.tools.draft_editor.url`，**复用 C3' 已起的同一实例，不新起服务**）或本章 `DRAFT_{chID}_v{N}.md` 要点摘要，并**显式等待用户「审阅通过 / 放行」信号**；**未收到放行前不得派发下一章**。收到放行后用 `state_writer.py mark-reviewed --chapter <chID> --evidence "<用户放行时间 + 依据>"` 写 `write_reviewed=true` **并强制带证据**——禁止只改布尔、禁止用 `reviewed_at`/`style_revised` 等替代字段。之后**跑 `python3 brain/scripts/check_chapter_gate.py --state <STATE> --stage draft`**：仍有「已合规但未放行」的章即 exit 1 硬停，全部放行才允许派下一章。审阅在已运行的同一 draft-editor 实例内进行（单服务器增量编辑器模型），**不每章新开端口**。 | 跑脚本写 STATE |
| C8-W | 全章 `draft_compliance_pass==true` **且** 全章 `write_reviewed==true` 且证据非空 | **先跑 `check_phase_gate.py --from WRITE --to REVIEW`**（会核对全章质量前置 + `skill_readiness.audit` + checkpoint 合法性）；质量前置未齐（含 `write_reviewed==false` 或缺证据）→ 硬停，按缺项清单补记，不得推进；质量前置齐但缺 `review_decision`（用户批准）→ 进入 C8-R **停下来等用户批准，不自动 `transition`** | 跑脚本 |
| C8-R | 质量前置齐、待用户批准 | **撰写→审核用户批准门（硬 gate，S-03 计划内强制 3/4）**：向用户回报撰写完成——全部章节底稿合规、逐章审阅已放行、编辑器地址（`STATE.tools.draft_editor.url`，复用 C3' 已起的同一实例，不新起服务）——并**显式等待用户「批准进入审核 / 暂不」信号**；未收到放行前**不得派发④、不得 `transition`**。收到放行后用 `state_writer.py set-review-decision --status approved --evidence "<用户放行时间 + 依据>"` 写 `review_decision=approved`（同步 `checkpoint=WRITE_CONFIRMED`），再跑 `check_phase_gate.py --from WRITE --to REVIEW` → 通过后 `state_writer.py transition --from WRITE --to REVIEW --evidence "<依据>"` | 跑脚本写 STATE |

#### REVIEW 阶段（④）—— 审核输出 · 逐章循环（章数 N=框架实际 `## chN` 块数）

仅当 WRITE 阶段整体完成后进入。章序取「第一个未 review-pass 的章」。

| # | 触发 | 动作 | 读 / 写 |
|---|---|---|---|
| C6 | 章选定 | 派发④审核输出（入参含台账路径）→ 收 `RETURN_FILE` → 校验（编号可追溯 / 判定有依据 / 跨章比对已做） | 跑脚本 |
| C6' | 首章 REVIEW 落盘（每次调用都拿新实例） | **收尾副作用钩子**：读 `{skill_root}/audit/post_actions.json`，对 `trigger=="phase_end_REVIEW"` 的 `launch_service` 动作**直接执行其 `command`**：`python3 -u {skill_root}/brain/scripts/launch_tool.py --tool review --case {case_id} --json`（2026-12-13 四工具调起机制统一，旧 `launch_reviewer.py` 退役）。只替换 `{skill_root}` / `{case_id}`；launcher 自己从 `STATE.framework_version` 取框架版本、不传单值 review 版本（终稿版本逐章分叉，由 viewer 扫目录与各 REVIEW「审核对象」声明定位）。launcher 按 `health.tool=="review"` + `health.case` 精确终止本案例旧 viewer（不误杀其它案例/其它工具）、起新实例、从启动首行解析**实际端口**（8792 占用则顺延，**不得写死 8792**）、做**深自检**（health + `/api/files` + `/api/file` 抽查，兼容裸列表与 dict 两种 files 形态；**health 200 不等于可用**——僵尸态 `/api/files` 全报 "execution attempt 已关闭"），原子写 `STATE.tools.audit_editor={running,url,port,pid,tool,health:"deep_ok",checked_files,...}`。读 JSON 的 `url` 回报用户，读 `health=="deep_ok"` 作为**调起成功凭证**（非 deep_ok 即失败，不得回报地址）。**幂等语义 = 每次调用都得到一个深自检通过的新实例**（只读 viewer 每次重启，不复用）。此动作**不阻塞**后续 gate，也不阻塞 C7/C8 走向。 | 跑脚本 + 写 STATE |
| C7 | 审核 `fail` 且为**轻量**（仅 L1 原则不符、且 `REWORK_ADVICE.route=write` / `scope=patch` / `target=被审章` / `blocker=false`） | **自动定向退回③重做该章**（按 `state_machine.md` `REVIEW → WRITE` 转移：目标章 = `target`，非回退整个 WRITE 阶段、不回退 FACT），把编号问题清单 + 本节决策史交③重做；`attempts.draft +1`；**不计入** `compliance_fail`（属正常重做）；重做后该章回到本 REVIEW 阶段重新审核 | 写 `STATE.json` |
| C7' | 审核 `fail` 且为**严重**（含 L2a/L2b 要件 `blocker=true`，或 `route∈{collect,framework}`，或 `scope=rewrite`，或 `target≠被审章`） | 读 `REWORK_ADVICE`（结构化，不读正文）→ 向用户呈现 fail 要件 + ④建议(route/scope/target) + 允许 override → **等用户裁定** → 写 `STATE.chapters[chN].rework={status:approved,route,scope,target,decided_at}` → 按 `route` 派发：write 退③ / collect 退②（REVIEW→FACT 须用户裁决后）/ framework 走 B7′；对应 `attempts +1`；重做后该章回本 REVIEW 阶段重新审核 | 写 `STATE.json` |
| C8 | 审核 `pass` | 用 `state_writer.py mark-review-pass --chapter <chID> --evidence "<RETURN 判定 + 时间>"` 写本章 `review="pass"` 凭证（禁手工改）；还有下一章 → 取下一章（回 C6）；否则**进入 D0 导出裁决门**（用 `state_writer.py set-export --status pending_decision --evidence "<已呈现全章结果>"` 写状态，**不自动 `phase → EXPORT`**） | 跑脚本写 STATE |

**每个动作末尾执行一次卡死检测**（见 §5）。

> **C4 与 C7 的区别**：C4 是大脑判的「没按标准做」；C7 是审核 skill 判的「做得不合格」。前者退回携带**违规编号**，后者退回携带**问题清单**。两者都退回③（仅该章），都不由大脑动手改。
> **回退语义澄清（重要）**：C7/C7' 的回退是**章级定向回退**——仅把 fail 的目标章退回③（或按 `route` 退②）重做并重新审核，不重启整个 WRITE 阶段、不重跑其他已 `done` 的章、更不回退 FACT 阶段（除非 `route=collect` 且用户显式裁决）。**目标章 = `REWORK_ADVICE.target`，可 ≠ 被审章**（跨章根因时，例：审 ch3 发现 ch1 数据错 → `target=ch1`）。这与旧版 `REVIEW → FACT`（每审完一章就自动回退②去搜集下一章、把 ②、③ 按章交错）有本质区别：旧版已删除；本期新增的 `REVIEW→FACT` 是**受控重引**，前置条件写死"仅用户显式裁决后"，大脑永不自动触发。

---

### 阶段 EXPORT / DONE

| # | 触发 | 动作 | 读 / 写 |
|---|---|---|---|
| D0 | 全部章节审核 pass（C8 末章） | **导出裁决门（硬 gate）**：把 `export_decision.status` 置 `pending_decision` → 向用户回报 `review-viewer` 地址（`STATE.tools.audit_editor.url`，复用 C6' 已起的实例）与**全章状态 / 问题计数**（只报索引级信息，**不读正文**）。**复用地址前若用户反馈内容打不开**：先跑 `python3 -u {skill_root}/brain/scripts/launch_tool.py --tool review --case {case_id} --check-only --json`；输出 `healthy=false`（多因 health 200 但 `/api/files` 全报 "execution attempt 已关闭" 的僵尸态）则**重跑 C6' 调起**拿新 `url` / `health="deep_ok"` 再回报，**不得拿旧僵尸地址让用户重试** → **显式等待用户裁决**：① 导出 ② 暂不导出 ③ 先退回某章 redo → 写 `export_decision={status, decided_at, note}`；仅①时写 `checkpoint=EXPORT_CONFIRMED`。**未收到放行前不得派发④最终章、不得 `phase → EXPORT`、不得产出导出物** | 写 `STATE.json` |
| D1 | `export_decision.status == "approved"`（经 `state_writer.py set-export --status approved --evidence "<用户裁决>"` 写入，同时置 `checkpoint=EXPORT_CONFIRMED`） | 先跑 `check_phase_gate.py --from REVIEW --to EXPORT` 硬 gate（会核对全章 `review=="pass"` + 导出批准 + checkpoint 合法性；未过则按缺项硬停上报）→ 通过后才用 `state_writer.py transition --from REVIEW --to EXPORT --evidence "<依据>"` 转移、派发④并标记「最终章」，由④执行 `export_report.py` 产出导出物 | 跑脚本 |
| D2 | 回传 | 校验导出物**存在**（`05_导出/` 下有文件）+ 审核判定有依据 | 跑脚本 |
| D3 | 校验通过 | 先跑 `check_phase_gate.py --from EXPORT --to DONE`，再用 `state_writer.py transition --from EXPORT --to DONE --evidence "<D2 校验通过>"` 转移；随后 `state_writer.py set-checkpoint --value EXPORT_DONE --evidence "<导出物已验收>"`（**终态标记，非等待门**） | 跑脚本 |
| D4 | D3 完成、`05_导出/REPORT_v1.md` 已落盘 | **Word 排版增值门（可选，不阻塞交付）**：向用户询问是否把 md 转成 Word 并按默认参数排版输出（回报参数摘要，见 `export_docx_settings.md`；**不读正文**）→ ① 需要 → 写 `docx_conversion.status=approved`、**brain 自跑 `brain/scripts/export_docx.py`**（不派发 sub-agent、不写 RETURN）、验收 docx 存在且非空 → `status=done`；② 不需要 → `declined`；③ 暂不决定 → `pending_decision`（§7.1 第 9 项恢复）。**不改 `phase`、不重开 `EXPORT`、不改 checkpoint、不覆盖 md** | 跑脚本 + 写 `STATE.json` |
| D5 | D4 已处理完毕（**不论转 Word 与否、成功或拒绝**） | **项目收尾询问（每次必问，条件 checkpoint）**：主动问用户「是否结束项目并进入归档与复盘？」→ 同意 → `state_writer.py set-archive-decision --status approved --evidence "<用户裁决>"`（同时置 `checkpoint=ARCHIVE_CONFIRMED`）→ D6；暂不 → `deferred`，保持 `phase=DONE` / `checkpoint=EXPORT_DONE`，不算未完成，日后可再问。形态与恢复见 `archive_retro_contracts.md` §一/§四、§7.1 第 10 项 | 写 `STATE.json` |
| D6 | `archive_decision.status == "approved"` | **归档 + 复盘生成（brain 自跑，不派发 sub-agent）**：① `brain/scripts/retro_extract.py --case {case_id}` 生成 `06_复盘/ISSUES_ALL.{md,json}` 全量留底；② 由 D6' 钩子经统一 launcher 自动调起复盘编辑器（**不手工直跑 server.py**），供用户勾选哪些进经验，导出 `lessons/L00N_{case_id}.md`（人主动勾 0 条允许；闸门全部判重导致 0 条则 API 返 400、**不生成空文件**，须人工介入）——导出瞬间自动过 `archive_retro_contracts.md` §2.4.1 三道机械闸门：去项目 ID / 本案编号（来源只去漂移行号、留字段锚点）、修 `clip()` 硬截标题、同批与跨既有 L00N 相似度 ≥ 0.72 去重（命中默认剔除、文件头留痕；人工坚持保留须写 `dedupOverride` 理由）。brain 须核对 `/api/export` 返回的 `report(dropped/warnings/cleaned)`，**条数复核以剔除后为准**，并把剔除 / 截断修复情况回报用户；是否升为经验仍由人按 §2.4 四道人工闸门把关，脚本不替人做语义提炼；③ `brain/scripts/archive_project.py --case {case_id} --json` 按统一固定模板生成 `archive/ARCHIVE_{PROJECT_ID}.md` 并 upsert `archive/INDEX.md`；④ `state_writer.py mark-archived --archive-file <绝对路径> --issues-file <绝对路径> [--lessons-file <绝对路径>] --evidence "<生成依据>"` 写凭证 | 跑脚本 + 写 `STATE.json` |
| D6' | D6① `retro_extract.py` 生成 `ISSUES_ALL.json` 后（勾选前，自动） | **收尾副作用钩子（与 B6'/C2'/C3'/C6' 同构，2026-12-26 补入）**：读 `{skill_root}/brain/post_actions.json`（`trigger=phase_end_RETRO`），执行其 `command`：`python3 -u {skill_root}/brain/scripts/launch_tool.py --tool retro --case {case_id} --json`。launcher 让 server 从 8793 顺延探测（不杀占用进程，若被 ④ 顺延占用则继续顺延）、从启动首行解析实际端口、深自检（health 含 `tool:"retro"` + `/api/files` + `/api/file` 抽查候选项，排除僵尸态）、原子写 `STATE.tools.retro_editor={running,url,port,pid,tool,readonly:false,health:"deep_ok",...}`。读 JSON 的 `url` 回报用户、`health=="deep_ok"` 作调起成功凭证（非 deep_ok 不回报地址）；可写编辑器健康则复用、不打断用户未保存勾选。此动作**不阻塞** D6 勾选与后续归档；用户主动提出调起不是前提（见 `cross_skill_contracts.md` §七） | 跑脚本 + 写 STATE |
| D7 | D6 凭证齐备 | 先跑 `check_phase_gate.py --state <STATE> --from DONE --to ARCHIVE`（缺任一凭证即硬停，不多项合并放行）→ 通过后 `state_writer.py transition --from DONE --to ARCHIVE --evidence "<D5 用户裁决 + 门控 PASS>"` → `state_writer.py set-checkpoint --value ARCHIVE_DONE --evidence "<归档记录与复盘索引已生成>"`。**终态 phase=ARCHIVE，不重开 EXPORT、不改 md/docx 产物** | 跑脚本 |

**D0 三档裁决的流向**：① `approved` → D1；② `deferred` → 保持 `REVIEW` phase 原地等待，不推进、不重派；③ `rework` → **不进 EXPORT**，按 `REWORK_ADVICE`（或用户指名的目标章）走 C7' 定向退回③/②重做并重审，全部重新 pass 后**回到 D0 重新裁决**（上一轮批准不自动继承）。

**职责边界（重要）**：**导出时机与是否导出的决策权全在大脑 + 用户**；④ 只保留「生成导出物」的技术执行，且必须收到大脑的「最终章」标记才允许跑 `export_report.py`。把「问用户」写进 ④ 是错的——sub-agent 一次性、执行完即销毁，没有独立于返回值的通信能力（`dispatch_protocol.md` §3.1b），阻塞等待会留下无人恢复的残局。本门与 C5g、C7' 同属「等用户信号」类 checkpoint，恢复见 §7.1 第 8 项。

### D4 导出后 Word 排版增值门（可选，不是新的强制 checkpoint）

**触发**：D3 已完成（`phase=DONE`、`checkpoint=EXPORT_DONE`、md 导出物存在）。此时**交付已经完成**，D4 只是追加一个可选产物。

**大脑做什么**（只读索引、不读正文）：
1. 向用户回报 md 路径 + 一句话询问「是否需要转成 Word 并按默认排版参数输出？」并附**默认参数摘要**（字体 `SimSun`、正文 10.5pt / 章标题 16pt / 节标题 14pt、1.5 倍行距、首行缩进 2 字符、普通页边距 2.54cm、网格线表格；完整 20 键见 `export_docx_settings.md` §一）与「可指定参数覆盖」的提示。
2. 用户答「需要」→ 写 `docx_conversion={status:"approved", decided_at, settings_source, artifact:null}` → **brain 直接调用 `brain/scripts/export_docx.py`**（不派发 sub-agent、不写 RETURN），入参三项：md 路径、排版参数（按 `export_docx_settings.md` §二 合并优先级解析；用户覆盖值作调用参数传入）、封面信息（项目名 / 地址，取自 `00_定义/PROJECT_DEFINITION.md` 或显式传入）。
3. 脚本返回后**只验 docx 存在且非空**（脚本只回退出码与产物相对路径、不回正文；不跑 `compliance_check.py --stage review`——不是章节审核、不写 RETURN），通过则写 `status=done` + `artifact=05_导出/REPORT_v1.docx`。
4. 用户答「不需要」→ `status=declined`，**什么都不做**；答「暂不决定 / 无回应」→ `status=pending_decision`，按 §7.1 第 9 项恢复，不得自动转换、不得反复追问。

**为什么不是第 5 处 S-03 强制 checkpoint**：S-03 已于 2026-12-19 经 S-24 定为「框架产出后 + 搜集→撰写 + 撰写→审核 + 导出前（四处强制）」。若把 D4 设成「每次必停必问」，等于再加一处计划内强制 checkpoint，**必须重走 S-24 审批**。本设计把它定为**可选增值**：不回答、拒绝、中断都不影响 md 交付完成，`phase` 与 checkpoint 一概不动，人工介入点全表因此不新增「必走」项。若将来要改为必走，走 S-24。

**D5 与 D4 的区别（2026-12-11 裁决）**：D5「是否结束项目并进入归档与复盘」是**每次必问**，但它不是 S-03 强制 checkpoint——答「否 / 暂不」的项目仍停在 `DONE`、交付不受影响；只有用户明确同意才写 `ARCHIVE_CONFIRMED` 并进入 `ARCHIVE`。因此 S-03 仍是四处强制（2026-12-19 起），无需重走 S-24。D5 无条件发生在 D4 之后：用户转了 Word、拒绝转 Word、转换失败都照问一次，不因 D4 的答复而跳过。

**三条硬边界**：
- **全程无 sub-agent 派发**：D4 由 brain 询问用户并自跑脚本，④ 完全不参与、不接收转换派发单。任务 8 的「最终章导出需 D1 标记 + 判定 pass」双前提**不因此改变**。生成类脚本须遵守「只读产物、只回布尔 / 相对路径 / 错误码、不回灌正文」纪律（见 `export_docx_settings.md` §五）。
- **产物并存、不覆盖**：输出 `05_导出/REPORT_v1.docx`，同名已存在按 S-18 递增版本号，**绝不改写 `REPORT_v1.md`**。**不写 `04_回传/RETURN_*`、不新增第 10 字段**——脚本只回退出码与产物相对路径，大脑据此写 STATE 并验 docx 存在且非空；D1 最终章的 C-13 / `ARTIFACTS_EXTRA` 契约不受影响。
- **失败不静默**：`python-docx` 缺失或转换失败 → 脚本非零退出 + 明确原因，由大脑向用户报告，`status` 保持 `approved` 以便 §7.1 恢复重试；不得降级成"复制 md 改后缀"、不得删除源 md。

**与 S-22 的口径关系（2026-11-19 已消除）**：`standard_schema.md` S-22 默认值已按 S-24 由 `docx` 改为 `md`，与 ④ 的 `REPORT_v1.md` 基准交付物一致，原 G12 口径差**关闭**。选项域 `docx` 保留——若某项目 `EXEC_STANDARD.md` 定档 `S-22=docx`，由用户在 D4 选择转换以满足，转换仍由 brain 自跑脚本、不改 phase。

**归档阶段已落地（2026-12-11）**：原待办「D4 前移到归档之前、DONE 才是真终态」经用户裁决调整为——D4 保持在 `DONE` 之后且仍可选；D5 无条件询问收尾，用户同意后 `DONE → ARCHIVE`。`DONE` 语义固定为**交付完成**，`ARCHIVE` 为**收尾归档完成**，两者不再争「真终态」。统一模板、字段与读侧规则见 `archive_retro_contracts.md`；本文件 D5–D7 与状态机三件套均已按此实现。

**脚本状态（2026-11-10 更新）**：`brain/scripts/export_docx.py` **已实现并验收通过**（`TASKS.md` 任务 10 `[窗口: brain] [已完成]`，43/43 夹具验证，依赖 `python-docx`）。D4 可正常触发；仅当脚本非零退出（依赖缺失 / 转换失败）时，大脑仍须向用户如实报告失败原因、保持 `status=approved` 以便 §7.1 第 9 项恢复重试，**不得伪造产物或降级成复制 md 改后缀**。

---

## 5. 卡死检测（具体计数器）

`STATE.json` 为此需要以下字段（**本文件新增，schema 见 `state_machine.md`**）：

```json
{
  "id": "ch3",
  "attempts": { "fact": 1, "draft": 2, "review": 1 },
  "stall": 0,
  "compliance_fail": 0
}
```

| 计数器 | 含义 | 加一条件 | 阈值 | 触发后 |
|---|---|---|---|---|
| `attempts.{环节}` | 该环节派发次数 | 每派发一次 | > S-16（默认 8） | 报告用户请求决策 |
| `stall` | 连续无进展次数 | 本次回传 `SUMMARY` 与前次**实质相同** | ≥ S-15（默认 3） | **强制中断**，报告用户 |
| `compliance_fail` | 累计合规失败 | 每次 `FAIL` | > S-17（默认 2） | **升级人工**，不得自行放行 |

**关于「无进展」的判定**：大脑不读正文，因此**不用内容哈希**。判据是回传摘要——摘要本身就在上下文里，可比对，且不破「不读正文」的禁令。
（可选增强：由脚本加 `--stall-detect` 读文件算哈希只回布尔值。当前版本未实现，标记为待办。）

**中断后的恢复**：向用户报告信号 + 有效进度 → 询问方向 → 从断点续做。断点信息来自 `STATE.json`，**不是你的记忆**。

---

## 6. 上下文增量账（每个动作加多少）

| 动作 | 增量 | 量级 | 是否累积 |
|---|---|---|---|
| 加载 `SKILL.md` | 行为规范 | ~4 KB | 常数，一次 |
| 立项对话 | 7 维度问答 | ~2 KB | 常数，一次 |
| 读骨架 + 映射表 | 24 条目 | ~6 KB | **只在此刻**，之后不引用 |
| 派发 prompt | 只含路径 | < 1 KB × 次数 | 常数/次 |
| **回传摘要**（脚本输出） | 单行、≤ S-09 上限，**由脚本机械截断并压平** | 唯一真实增长源 | 累积，但有硬上限 |
| 脚本输出 | `pass/fail` + 编号 | < 0.2 KB | 常数/次 |
| `STATE.json` | 每章 8 字段 | ~1.5 KB（N 章，N=框架实际章节数） | 随章节**线性但极缓** |
| **产物正文** | — | **0** | **硬禁令** |

**结论**：跑到最后一章时，新增的只有 N-1 份摘要 + N 章索引（N=框架实际章节数）。装载量不随报告体量增长。

---

## 7. 跨会话恢复

用户说「继续 XX 项目」→ brain skill 加载 → 按顺序读取：

1. `STATE.json` —— phase、各章状态、版本三元组、**计数器**
2. `00_定义/EXEC_STANDARD.md` —— 本项目标准取值
3. `00_定义/STANDARD_CHANGELOG.md` —— 变更史
4. `CROSS_CHAPTER_LEDGER.json` —— 跨章锚点

**不读**任何事实包 / 底稿 / 审核正文。判断进度，`STATE.json` 足够。
恢复后直接进入 `STATE.json.phase` 对应的阶段动作清单，**不重新立项**。

### 7.1 每轮开工的未消费产物扫描（应对 A1 中断）

> 背景：A1 同步阻塞下，大脑不是常驻进程，无消息推送、无文件监听、无定时器；中断那一轮 = 信号通道永久消失（见 `dispatch_protocol.md` §3.1）。两次真实中断（中海锦城花园_20261105：框架 v1.0 仅丢 RETURN_FILE 返回值；ch2 事实包收尾动作串未走完）都是**主控自行扫磁盘**才发现残局，不是系统自愈。本小节把"扫磁盘"变成每轮开工的常态动作。

**每轮开工、读 `STATE.json` 之后，先做未消费产物扫描**：

1. **扫描范围**：`01_框架/` `02_事实包/` `03_底稿/` `04_审核/` `04_回传/`。挑出 **mtime 晚于 `STATE.updated`** 且**未被 C2 / C3 / C6 验收消费**的文件。
2. **半成品判据**（只看文件头与结构，**不读正文**，遵守「大脑不读正文」原则）：
   - 事实包头 `覆盖率: 0/N` 或头/实不一致 → 待 `--fix-coverage`；
   - 事实包字符数 > 12000 → 待压缩（X-08）；
   - 有主产物、无对应 `RETURN_{环节}_{章ID}_v{N}.md` → 待补回传；
   - 有 RETURN 且 `STATUS=done`、但 `STATE` 该章仍 `pending` → 待补跑契约校验，**不重派环节**。
3. **恢复优先级**：先补跑校验 / 补写回传等轻量动作，再考虑退回重做。**严禁因返回值丢失就重派整个环节**——产物已落盘时重派是最大浪费，也违背 S-18 append-only 精神。
4. **明确「落盘 ≠ 交付完成」**：交付完成 = 主产物自检通过 + RETURN 文件 `STATUS=done` + 大脑契约校验 PASS + `STATE` 已推进，**四者齐备缺一不可**。任何一项未到，都只是"收尾动作串没走完"，按本小节补跑，不重派。
5. **阶段级用户批准待决恢复（搜集→撰写 C2c / 撰写→审核 C8-R，2026-12-19 新增）**：`STATE.write_decision.status == "pending_decision"`（C2c 已呈现搜集成果、等待「是否进入撰写」答复期间中断）→ 恢复后**回到 C2c 等待用户信号**，不自动 `transition`、不派发③、不新起服务（复用 `STATE.tools.fact_editor.url`）；`STATE.review_decision.status == "pending_decision"`（C8-R 已呈现撰写成果、等待「是否进入审核」答复期间中断）→ 恢复后**回到 C8-R 等待用户信号**，不自动 `transition`、不派发④、不新起服务（复用 `STATE.tools.draft_editor.url`）。若 `write_decision.status == "approved"` 但 `phase` 仍是 `FACT` → C2c 已批准、`transition` 尚未执行，恢复后先跑 `check_phase_gate.py --from FACT --to WRITE` 再转移；`review_decision.status == "approved"` 但 `phase` 仍是 `WRITE` → 同理先跑 `--from WRITE --to REVIEW` 再转移。与第 6–10 项同构，均属「等用户信号」类 checkpoint。
6. **阶段内章间审阅门恢复（FACT C2g / WRITE C5g）**：撰写侧——`03_底稿/DRAFT_{chID}` 已落盘且 `STATE` 该章 `draft` 非空、但 `write_reviewed == false` → 该章已通过 C5 合入、尚在「等待用户审阅放行」状态；恢复后**回到 C5g 等待用户信号**，不重派③、不新起编辑器（复用 `STATE.tools.draft_editor.url`），与 `chapters[chN].write_reviewed` 字段互为续做依据。搜集侧——`02_事实包/FACT_{chID}` 已落盘且 `STATE` 该章 `compliance_pass == true`、但 `fact_reviewed == false` → 该章已通过 C2 合规、尚在「等待用户审阅放行」状态；恢复后**回到 C2g 等待用户信号**，不重派②、不新起编辑器（复用 `STATE.tools.fact_editor.url`），与 `chapters[chN].fact_reviewed` 字段互为续做依据。
7. **REVIEW 重路由待裁决恢复**：`STATE.chapters[chN].rework.status == "pending_decision"`（C7' 已向用户呈现 ④ 建议、等待用户裁定期间中断）→ 恢复后**回到 C7' 等待用户信号**，不重派环节、不新起服务、不重读正文（建议已从 RETURN / STATE 取得）。与第 6 项同构，均属「等用户信号」类 checkpoint。
8. **导出裁决待决恢复**：`STATE.export_decision.status == "pending_decision"`（D0 已呈现全章审核结果、等待「是否导出」答复期间中断）→ 恢复后**回到 D0 等待用户信号**，不重派④、不重读正文、**不自动导出**。`review-viewer` 默认复用 `STATE.tools.audit_editor.url`、**不主动重启**；但**复用前先跑 `launch_tool.py --tool review --case {case_id} --check-only --json`**：`healthy=false`（health 200 但 `/api/files` 全报 "execution attempt 已关闭" 的僵尸态）则**重跑 C6' 调起**拿新 `url` / `health="deep_ok"` 再回报用户，**不用旧僵尸地址**（此检查是 D0 复用地址的硬前置，不属「新起服务」）。若 `status == "approved"` 但 `phase` 仍是 `REVIEW` → 说明 D1 尚未执行，恢复后先跑 `check_phase_gate.py --from REVIEW --to EXPORT` 再进 D1；若 `05_导出/` 下已有导出物但 `phase` 未到 `DONE` → 属 D2 未消费，补跑校验即可，**不重派④**（与第 3 项「不因返回值丢失重派环节」同理）。与第 6、7 项同构，均属「等用户信号」类 checkpoint。
9. **Word 排版增值待决恢复**：`STATE.docx_conversion.status == "pending_decision"`（D4 已询问、等用户答复期间中断）→ 恢复后**回到 D4 等待用户信号**，不自动转换、不反复追问；`status == "approved"` 但 `artifact == null` → 转换脚本未消费，恢复后**按原参数重跑一次 `brain/scripts/export_docx.py`**（不派发 sub-agent、不写 RETURN），不重跑 D1 的 md 导出。与第 6–8 项同构，但**不改变 `phase`**（此时已是 `DONE`）。
10. **归档收尾待决 / 未消费恢复**：`STATE.archive_decision.status == "pending_decision"`（D5 已问、等用户答复期间中断）→ 恢复后**回到 D5 等待用户信号**，不自动归档、不反复追问；`status == "approved"` 但归档记录/留底凭证为空 → D6 未消费，恢复后按 D6 顺序补跑（先 `retro_extract.py`、再由 D6' 经统一 launcher 自动调起复盘编辑器、再视勾选导出经验、后 `archive_project.py`），**不重跑 D1–D4、不重派任何 sub-agent**；凭证齐备但 `phase` 仍是 `DONE` → D7 未消费，补跑 `check_phase_gate.py --from DONE --to ARCHIVE` 后由 `state_writer.py transition` 转移并写 `ARCHIVE_DONE`。用户答「暂不归档」（`deferred`）属**正常的停在 DONE**，不是未完成，恢复后仍停在 `DONE`、不主动重问。归档记录与复盘文件形态见 `archive_retro_contracts.md`。

---

## 8. 已知缺口（显式标记，未擅自填补）

| # | 缺口 | 影响 | 建议 |
|---|---|---|---|
| G1 | 脚本无 `--stall-detect`，无进展判定目前靠人工比对摘要 | 卡死检测依赖大脑自觉 | 后续给 `compliance_check.py` 加该参数，只回布尔 |
| G2 | `STATE.json` 的读写目前全靠大脑手写，脚本不校验其结构 | 手写可能写错字段 | 后续加 `state_validate.py` |
| G3 | 形态 B 下**没有任何信号**——你写完派发单就停止存在，只能等用户下一句话唤醒 | 降级路径的推进完全依赖用户 | 已知且无法在 skill 内解决。缓解：在派发单末尾写明「完成后请回来告诉我 XX 完成」，把唤醒动作变成一句话成本 |
| G4 | 立项对话的 7 维度提问顺序未固化 | 不同项目问法可能漂移 | 属标准层内容，待骨架扩充时纳入 |
| G5 | `check_framework_fields.py` 的 F-13 按「S-xx 在 `EXEC_STANDARD.md` 中**首次出现**的行」取取值列比对 | 标准文档正文（如头部说明「变更须经 S-24 人工审批」）里的编号引用会被误当成取值行 → **假阳性**。2026-10-21 中海锦城项目首次暴露，用户裁定本次豁免、不回改标准 | 校验器改为**先定位表格行**（`\| S-xx \|` 起始）再取列比对；未修前，F-13 命中 S-xx 时须人工确认是否为假阳性 |
| **G10** | **导出前没有定义人工观察点** | 审核判 pass 但附建议项（如字数超 3.7%、缺来源年份）时，模拟里临时记为「随章状态、导出前回看」，但 runbook 没写死这一动作 → 无人负责在导出前统一处理 | **2026-11-10 已按用户裁决落地为 D0 导出裁决门，本缺口关闭**：D1 前先回报 viewer 地址与全章问题计数，由用户裁决导出 / 暂不导出 / 先退回某章 redo；原「需定一档」的第三档（导出前统一处理）即为落地形态 |
| **G11** | **没人验收④审核 skill 的判定质量** | C-xx 只验「④有没有按标准做」，不验「④判得对不对」。若④误判 pass，整链一路绿灯到导出，用户最后才发现 | 可考虑：S-21 抽检结果要求写入 REVIEW 并由你比对「抽检点数 == S-21 取值」（目前只机判存在性，未机判数值）；**2026-11-10 部分缓解**：原「新增导出前人工观察点（与 G10 合并处理）」已由 D0 落地，用户可在裁决前看 viewer 问题分布；但「④ 判得对不对」仍无独立验收，**本条保留为已知缺口**；**2026-11-19 执行口径**：D0 前由用户对照 `EXEC_STANDARD.md` 的 S-21 取值与 REVIEW 产物记录的抽检点数/对象（当前脚本只机判存在性，点数一致性与抽检对象是否覆盖关键数据点须人工验收），不以「④ 写了抽检」等同于「抽检合格」 |
| **G12** | ~~S-22 默认 `docx` 与 ④ 实际只出 `REPORT_v1.md` 的口径差~~ | ~~标准层写「最终交付格式 docx」，实现层只产 md；换窗口/换机后可能按旧标准期待 docx~~ | **2026-11-19 已关闭**：用户按 S-24 裁决将 S-22 默认值 `docx`→`md`（选项域 `docx/md` 保留），旧值留痕于 `standard_schema.md` S-24 注；md 为基准交付物、docx 由 D4 用户裁决后 brain 自跑脚本产出。既有案例 EXEC_STANDARD 不追溯（G5 F-13 按各案例自身文件比对） |
