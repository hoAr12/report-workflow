# framework/SKILL.md 变更记录（append-only）

## 2026-11-06 · framework 窗口
- 文件：framework/SKILL.md
- 摘要：编辑器调起责任由主 agent 下沉到框架设计 sub-agent，与回传信号解耦；新增端口探测与锚定核对
- 影响范围：
  - §3.7 整段重写：标题去「自动」→「3.7 收尾 · 调起框架审阅 / 编辑器（本环节自己执行）」；执行主体改为框架设计 sub-agent 在 F 步收尾自行执行，与「主 agent 是否收到 RETURN_FILE」解耦；新增端口探测（默认 8789，占用按顺序换 8791/8792… 经 `--port` 传入）、锚定核对（启动后核对 `/api/file` 返回的 projectId/frameworkVersion/standardVersion 与本环节三元组一致，不符即换端口重启、严禁回报）、退化路径（无 Bash 不启动但仍落 EDITOR_LAUNCH.json 并回报命令）。
  - §五 F 步：流程改为「自检 → 调起编辑器并核对锚定 → 落 EDITOR_LAUNCH.json → 写 RETURN 文件 → 只回一行 RETURN_FILE:」；新增产物 `01_框架/EDITOR_LAUNCH.json`（结构化、禁止含正文，字段 case_dir/project_id/framework_version/standard_version/port/url/command/anchor/verified/launched_at），并须在 RETURN 的 ARTIFACTS_EXTRA 逐行声明，否则 C-13 判违规。
  - §七 编辑器小节：端口表述改为「默认 8789，占用时顺序换端口」；删除「收尾阶段由主 agent 后台自动调起」，改为「由框架设计 sub-agent 在 F 步自行调起，并核对锚定」；启动命令示例补 `--case {本项目案例根目录} --port {端口}`。
  - 全文「自动调起 / 后台自动启动」编辑器语境残留已清除，统一为「本环节自行调起」；保留 §四「必须回主 agent 交用户确认」与 dispatch 语境下的「主 agent」表述（非启动责任）。
  - 边界：未改 brain/ 下任何文件、未改 framework/scripts/ 下任何脚本、未改 cases/ 下任何产物、未改 EXEC_STANDARD.md / STATE.json / 契约字段（RETURN 八字段、FRAMEWORK_v{N.M}.md 命名、三元组格式、禁止清单），不触发 S-24。

## 2026-11-06 · framework 窗口（能力清单同步）
- 文件：framework/SKILL.md（§3.7 末行「编辑器能力」、§七「能力清单」）
- 摘要：同步编辑器可读性增强到文档能力清单——标准取值落地表新增「标准内涵」列（前端字典 S-01..S-24，仅展示、不写回 md）；必含数据项新增撰写格式提示（全局面板 + 每节就地说明 + 新增合规模板，文案对齐 validateDI 与 F-14）
- 影响范围：仅文档能力描述文字；未改流程/端口/责任主体，未改 index.html / server.py / 校验脚本 / 契约字段；不触发 S-24。（注：本会话早前已登记 2026-11-06 00:28「编辑器调起责任下沉 + 端口探测 + 锚定核对」SKILL.md 修订，此处不重复追加。）

## 2026-11-08 · framework 窗口（编辑器章级增删 / 重排能力）
- 文件：framework/scripts/framework-editor/server.py + static/index.html（功能实现，2026-11-08 已完成并通过 7 场景单元测试）；framework/SKILL.md（本文档，本条目追加）
- 摘要：框架审阅 / 编辑器新增**章级增删 / 重排 / 级联重编号**能力，弥补原「只能改二、三级标题、不能动一级章节」缺口
- 能力要点：
  - 每章新增 `↑/↓/删除章` 控件；工具栏「＋ 新增章」按钮（生成含 7 个空字段的新章，保存后落盘）
  - 删除或重排章后，章 `## chN` 与节 `### N.M` 自动级联重编号（两条序列化路径：保真主路径 + normalize 路径均支持）
  - 章标题文字可编辑：每章标题为输入框，仅锁定 `## chN` 前缀、其后标题文字可改并保存写回（按用户 2026-11-08 决策放开，原非编辑框）
  - 保存前 diff 弹窗新增「新增章 / 删除章 / 章顺序调整」行
  - 合规校验：非 6 章亮红提示但**不阻存**（默认标准 6 章，用户手动增删保存后以最新版为准，对齐用户决策）
- 影响范围：仅扩展编辑器章级操作与文档能力描述；未改流程/端口/责任主体、未改 check_framework_fields.py / compliance_check.py / 契约字段（FRAMEWORK_v{N.M}.md 命名、三元组、禁止清单）；不触发 S-24。

## 2026-11-08 · framework 窗口（章标题文字可编辑）
- 文件：framework/scripts/framework-editor/server.py + static/index.html（在「章级增删/重排」之上追加）；framework/SKILL.md / CHANGELOG.md（本条目同步）
- 摘要：放开**章标题文字编辑**——之前按决策「章标题随结构自动变动、不手编」，用户实测后要求可编辑；现每章标题为输入框，仅锁定 `## chN` 前缀（契约 C-03 机器键），其后标题文字可改并保存写回
- 能力要点：
  - 前端：现有章与新增章的标题均渲染为 `<input>`（新增章默认可改名「新章节」）；改动即写入 `chapterTitles` 字典（chId→新文字，仅存差异），脏检查 / diff（新增「章标题改名」行）/ 保存均接通
  - 后端：`_emit_chapter_title` 新增 `edited_title` 参数；`serialize` / `_serialize_canonical` 新增 `chapter_titles` 透传；未改名时原样回写（保持幂等）；改名时仅替换 `chN` 后的文字、前缀不动；`_unpack` 解析 `chapterTitles`、`_handle_save` / `_handle_diff` 已接通
  - 验证：单元测试（幂等 md5 不变 + 非 normalize / normalize 两条路径改名均 `## chN` 前缀锁定、其余章不变）+ 实况 API 改名→回读→还原全链路 PASS
- 影响范围：仅增章标题编辑能力；未改章增删/重排逻辑、未改流程/端口/契约/校验脚本；不触发 S-24。

## 2026-11-09 · framework 窗口（章节数动态化 · TASKS.md 任务 3）
- 文件：framework/SKILL.md、framework/scripts/check_framework_fields.py（真 bug 修复）、framework/references/dispatch_template.md、framework/scripts/framework-editor/static/index.html、框架设计skill-开场prompt.md / 模拟执行prompt.md / 设计背景.md
- 摘要：落实「章节数动态化」——框架**默认 6 章**（用户可在框架阶段增删/重排），实际章节数以产物 `## chN` 块数为准，下游各环节不得写死 6；全文"6 章/六章"作为硬数量处统一改为"全部章节（N=实际章数，默认 6）/ 各章"，保留 `section_rules/` 固定"六份"指参考文档不改
- 真 bug 修复（check_framework_fields.py）：删除 `EXPECTED_CHAPTERS = ['ch1'..'ch6']` 硬编码；F-02 期望章列表改为 `_resolve_expected_chapters()` 从被校验文件本身解析 `## chN` 块（取 1..max 连续区间，可检测缺章/跳号），并新增 `--ch-count N` / `--chapters ch1,ch2,...` 入参由调用方（大脑 STATE.json）显式传入；docstring「六章齐全」→「全部章节齐全」
- 验证：① `py_compile` 通过；② 构造 5 章框架样本默认解析不再误报"缺章 ch6"；③ `--ch-count 6` 校验 5 章样本正确报"缺章 ch6"（入参覆盖生效）；④ 原 6 章文件默认解析无误报；⑤ `grep` 确认 framework/ 无 EXPECTED_CHAPTERS / range(1,7) 硬编码，SKILL.md 无"六章"章数残留
- 影响范围：仅改章节数量措辞与脚本常量；未改 RETURN 契约、C-xx/S-xx 编号、框架产物字段结构（8 字段、三级标题）、standard_schema.md 原文、brain/；不触发 S-24。

## 2026-11-20 · framework 窗口（编辑器补齐节级删除）
- 文件：framework/scripts/framework-editor/server.py、framework/scripts/framework-editor/static/index.html
- 摘要：此前编辑器只能删章、删必含数据项，节无删除通道；本次补齐「删除节」——仅标记、保存后生效，节号按实际保留顺序连续重编号，节内必含数据项随节一并移除
- 能力要点：
  - 后端：新增 `sectionDeletes`（`[{ch,sec}]`）通道；`serialize` / `_serialize_canonical` 两条路径均支持，非 normalize 路径以 `sec_seq` 生成连续节号、仅在节号变化时重排输出（无删节逐字节幂等）；`_unpack` 解析并透传，`_handle_save` / `_handle_diff` 已接通；数据项编辑/删除键仍用原 `secId`，不受重编号影响
  - 前端：`pendingSectionDeletes`（"ch|sec"）状态 + 切换文件复位 + 脏检查；节头新增「删除节」按钮（只读版本不显示）；渲染跳过已删节、节数统计同步；`buildPayload` / `buildDiff` / `doSave` 全接通，diff 新增「删除节」行
  - 验证：7 项单测全过（幂等 md5 一致、单节/跨章多节删除、与数据项编辑共存、章重排级联、normalize 路径、文件级区块保留）+ JS 语法检查 + 实况 API 删节→回读→还原全链路 PASS
- 影响范围：仅增节级删除能力；未改章增删/重排/标题编辑与数据项增删逻辑、未改流程/端口/契约/校验脚本/C-xx/S-xx/F-xx 编号；不触发 S-24。提示：删节后章字数与分节之和不再自洽，F-05 会亮红提示但不阻存，需人工同步章字数 / 字数总览。
- 文档同步（同日追加）：`framework/SKILL.md` §七编辑器「能力清单」新增「节级删除」条目（按钮位置 / 生效时机 / 节号前移 / F-05 提示）；并把 normalize 条「不删节」精确为「不自行删节（仅响应用户显式『删除节』操作）」，与本次 normalize 路径同步支持 sectionDeletes 的实际行为对齐。仅文档措辞，未改能力或契约。

## 2026-11-24 · framework 窗口（真 bug 修复 · 保存无反应）
- 文件：framework/scripts/framework-editor/static/index.html（仅 2 行）
- 现象：用户在编辑器修改后点「确认写入」无任何反应——网络日志显示**根本没有发出 POST /api/save**，说明前端在 fetch 前就抛异常。
- 根因：`buildPayload()` 中 `const chapterDeletes = [...chapterDeletes];` 触发 **TDZ（暂时性死区）**——局部变量在自己初始化表达式里引用了同名外层变量，抛 `ReferenceError: Cannot access 'chapterDeletes' before initialization`。该 bug 在 2026-11-20 加章级删除时引入；此前验证只做了 py_compile / JS 语法检查 / 后端 API 单测，**未做浏览器端真实点击链路测试**才漏掉。
- 修复：局部变量改名 `chapterDeletesOut` 并在 payload 里显式 `chapterDeletes:chapterDeletesOut`，打破遮蔽；未改 payload 契约、未改后端、未改其它逻辑。
- 验证：新增 `/tmp/fw_ui_click_test.js`（Node vm 加载真实 index.html 脚本 + mock DOM/fetch），模拟"改字段 + 删节 → 确认写入"完整链路：① 脚本加载无异常 ② `buildPayload()` 无异常且 `sectionDeletes` 正确输出 ③ `doSave()` 确实发出 `/api/save`、payload 内容正确 —— ALL PASS。diff 确认修复前后仅 2 行差异。
- 影响范围：仅前端脚本一处变量遮蔽；用户需**强刷浏览器**（Cmd/Ctrl+Shift+R）清除缓存后生效。不触发 S-24。

## 2026-11-24 17:27 [窗口: 框架设计] 编辑器合规校验 FAIL(exit 1) 双层根因修复（server.py）
- 现象：框架编辑器每次保存后提示「合规校验：FAIL(exit 1)」，但 `规格自检 F-01~F-16` 是 PASS、框架写盘成功。
- 根因①（跨项目串台）：`run_checks()` 推真实回传路径时用 `FRAMEWORK_v1.0.md → RETURN_框架_v1.0.md`，而实际命名是 `RETURN_框架_v1.md`（只带主版本号）→ 永远找不到真实回传，退回 `/tmp/_fw_validate_<框架名>.md` 合成文件；该合成路径只按框架文件名命名、且原逻辑「文件存在就不重写」，导致上一个项目（锦江里商业）的 ANCHOR 残留被本次（重庆佛罗伦萨小镇）复用，C-01 报「回传 PROJECT_ID 不一致」。
- 根因②（S-09 写死）：修复①改用真实回传后暴露 C-07「摘要 243 字 > 200 字」——编辑器把 `--max-summary` 写死 200，但本项目 `EXEC_STANDARD.md` 的 S-09=300，违反 `brain/references/cross_skill_contracts.md` §四「S-09 可变、不得写死具体字数」。
- 修复：① 回传文件名推导改取主版本号（`v1.0 → v1`）；合成文件改为每次按当前派发**重写**（不再复用旧内容）。② 新增 `_read_s09(std_path)` 从项目 EXEC_STANDARD.md 解析 S-09 并注入 `--max-summary`，读不到则不传该参数（由 compliance_check.py 用自身默认值）。两处均在 `framework/scripts/framework-editor/server.py`。
- 验证：py_compile 通过；单测 ①S-09 读出 300 / 读不到返回 None ②重庆案例 run_checks：fcheck PASS + ccheck PASS(exit 0) ③A/B 两项目同框架名先后跑，合成文件 ANCHOR 随项目重写、两次 ccheck 均 PASS；真起服务后 `GET /api/validate?name=FRAMEWORK_v1.0.md`（不写盘）端到端：fcheck PASS / ccheck exit 0 PASS。
- 影响范围：仅编辑器内形式校验的取参与回传定位；未改 brain/compliance_check.py、未改 C-xx/S-xx/F-xx 编号与契约、未改框架产物与回传文件本身、未改前端。服务已重启于 8791。不触发 S-24。

## 2026-11-24 17:48 [窗口: 框架设计] 编辑器新增「节标题文字可编辑」
- 背景：用户反馈章标题已可编辑、节标题仍只读。对齐章标题既有口径——仅改 `### N.M` 之后的标题文字，前缀键锁定（契约 C-04）。
- 后端 `framework/scripts/framework-editor/server.py`：新增 `sectionTitles` 通道（key `"chId|secId"` → 新文字，仅存差异）；`serialize` / `_serialize_section` / `_serialize_canonical` 与 `_unpack` / save / diff 全链路接通；两条序列化路径（默认保真 + normalize）均支持；无改名时逐字节原样回写保持幂等；与删节、章重排级联兼容（改名跟随新节号）。
- 前端 `framework/scripts/framework-editor/static/index.html`：节标题由只读 `<span>` 改为 `<input class="sectitle-input">`（点击不误触发折叠）；脏检查 / 复位 / diff（新增「节标题改名」行）/ payload / doSave 脏判定全接通；新增输入框样式。
- 验证：① py_compile ② 后端 6 项单测（幂等、非 normalize 改名、normalize 改名、改名+删节级联、改名+章重排级联、diff 仅目标行变化）全 PASS ③ JS 语法检查 ④ **Node vm 真实脚本 + mock DOM 点击链路**（改节标题 + 改字段 + 删节 → 确认写入）确认 buildPayload 输出 sectionTitles、doSave 发出 `/api/save`、payload 正确 ⑤ 隔离副本实况 API：改名→回读→核对落盘行 `### 1.1 新节标题A`（前缀锁定）→还原，全 PASS。
- 影响范围：仅编辑器节标题编辑能力；未改节/章编号规则、字段结构、C-xx/S-xx/F-xx 编号、契约、校验脚本与 brain/。服务已重启于 8791。不触发 S-24。
