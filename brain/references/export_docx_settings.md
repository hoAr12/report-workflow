# Word 排版输出规格（D4 可选增值门）

> 建立日期：2026-11-10 · 归属：brain 契约侧（供大脑询问与自跑脚本、供 brain 自有脚本实现时作为唯一规格源）
> **来源**：Web 版 report-wizard 的导出设置，逐行读取实际代码核实，非推测。
> - `DEFAULT_EXPORT_SETTINGS`：Web 版 report-wizard 的 `documents/server.py` L33–55（正式版）；`server-test.py` L262–284（测试版，取值相同）
> - 合并优先级：`server.py` L1664–1702（`/api/export`，L1675 为唯一合并入口）
> - docx 生成：`server.py` L2025–2113（`_html_export_docx`）、L2207–2296（`_md_to_docx_content`）
> - 可选项域：`documents/report-wizard/step5.html` L107–156（设置表单）、L188–215（`getSettings()`）；`report-wizard-test/step5.html` 同构
>
> **定位**：本文件是「把 `05_导出/REPORT_v1.md` 转成 Word 并按默认参数排版」的参数与行为规格。
> **不是**新的强制 checkpoint、不改 `phase`、不改 S-22 取值、**不派发 sub-agent、不涉及 RETURN 字段**。见 `execution_runbook.md` D4。

---

## 一、默认参数（20 键，与 Web 版逐值对齐）

### 1. 封面与项目信息

| 键 | 默认值 | 单位 / 说明 |
|---|---|---|
| `coverTitle` | `房地产市场调研报告` | 封面主标题文字 |
| `org` | `''`（空） | 机构名，非空时才在封面渲染 |
| `sizeCoverTitle` | `24` | pt，封面主标题字号（Web 版范围 16–36） |
| `sizeProjectTitle` | `18` | pt，项目名字号（12–28） |
| `sizeOrg` | `13` | pt，机构名字号（10–20） |
| `sizeAddr` | `12` | pt，地址字号（10–20） |
| `sizeDate` | `11` | pt，日期字号（9–16） |

### 2. 字体与字号

| 键 | 默认值 | 可选域 / 说明 |
|---|---|---|
| `fontName` | `SimSun` | 宋体 / 黑体 `SimHei` / 楷体 `KaiTi` / 仿宋 `FangSong` / 微软雅黑 `Microsoft YaHei` |
| `sizeH1` | `16` | pt，章标题（12–22） |
| `sizeH2` | `14` | pt，节标题（10–18） |
| `sizeBody` | `10.5` | pt，正文 = 五号（9–14） |
| `sizeTable` | `9` | pt，表格文字（7–12） |
| `tableStyle` | `Table Grid` | 网格线 / `Light Shading` / `Medium Shading 1` / `Light List` / `No Spacing` |

### 3. 段落与页面

| 键 | 默认值 | 可选域 / 说明 |
|---|---|---|
| `spacing` | `1.5` | 行距倍数：1.0 / 1.15 / **1.5** / 1.8 / 2.0 |
| `indent` | `2` | 首行缩进字符数：0 / 1 / **2** / 3 / 4；实现换算 `Cm(indent * 0.37)`（2 → 0.74 cm） |
| `before` | `0` | pt，段前间距：0 / 6 / 12 / 18 |
| `after` | `6` | pt，段后间距：0 / **6** / 12 / 18 |
| `margin` | `normal` | `narrow` 1.91 cm / **normal** 2.54 cm / `wide` 3.18 cm（四边等值） |

### 4. 颜色

| 键 | 默认值 | 说明 |
|---|---|---|
| `colorH1` | `#1a1a2e` | 章标题颜色（后端 `DEFAULT_EXPORT_SETTINGS` 取值） |
| `colorBody` | `#2d3436` | 正文颜色（同上） |

> ⚠️ **前后端不一致，Skill 版一律取后端 hex 值**：`step5.html` L153–154 把颜色输入默认值写成 `var(--text-primary)`（CSS 变量字面量，不是合法颜色值）。后端 L52–53 才是真实默认。移植时**不要照抄前端字面量**，否则 `_hex_to_rgb` 拿不到有效 RGB。

---

## 二、合并优先级（与 Web 版 `settings = {**DEFAULT_EXPORT_SETTINGS, **saved, **request_settings}` 同构）

**右侧覆盖左侧**，即：

```
① D4 调用参数 / 用户在答复里显式给出的键值覆盖（export-time params，最高）
    ↓ 被覆盖
② 案例级 00_定义/EXPORT_SETTINGS.json（saved settings，可选；文件不存在则跳过本层）
    ↓ 被覆盖
③ 本文件 §一 的 20 键内置默认（DEFAULT_EXPORT_SETTINGS 移植值，最低）
```

- 大脑在 D4 询问时**默认只报参数摘要，不逐项问用户**；用户如需覆盖，在答复里给键值，由大脑作为**脚本调用参数**传入（不经过派发单）。
- 未知键一律忽略，不得让未知键覆盖默认值；缺键回落到下一层。
- 参数来源记入 `STATE.docx_conversion.settings_source`（`default` / `case_settings` / `call_params` / `mixed`），便于跨会话复盘。

---

## 三、转换行为规格（`brain/scripts/export_docx.py` 实现时逐条对齐）

### 1. 封面页

5 个空段落 → 居中 `coverTitle`（`sizeCoverTitle` pt、加粗、`colorH1`）→ 若 `org` 非空则居中渲染（`sizeOrg` pt）→ 居中项目名（`sizeProjectTitle` pt）→ 居中地址（`sizeAddr` pt）→ 居中日期（`sizeDate` pt，格式 `YYYY年MM月DD日`）→ **分页符**。

- 项目名 / 地址来源：`00_定义/PROJECT_DEFINITION.md`，或由大脑作为调用参数显式传入；**不得从正文推测**。
- Web 版由 `/api/export` 的 `title` / `addr` 请求参数提供（`server.py` L1669–1670）；Skill 版无 UI，故改由文件/调用参数提供——这是**载体差异，不是规格差异**。

### 2. 样式落地

- `Normal` 样式：`fontName` 必须**同时设置拉丁字体与 `w:eastAsia` 中文字体**（`rFonts.set(qn('w:eastAsia'), name)`，见 `server.py` L2039–2045），否则中文回退成默认字体；并设 `sizeBody`、`colorBody`、`line_spacing=spacing`、`space_before=before`、`space_after=after`、`first_line_indent=Cm(indent*0.37)`。
- `Heading 1` / `Heading 2`：同样设中文字体、字号 `sizeH1` / `sizeH2`、`colorH1`、加粗。
- 页边距：按 §一 `margin` 映射，四边等值。

### 3. ⚠️ 标题层级映射：**不可照抄 Web 版**

Web 版 `_md_to_docx_content`（L2207+）处理的是**单节内容**：章标题由 `framework` 循环单独 `add_heading(level=1)` 生成（L2099），md 里只出现 `##`（节）与 `###`（三级标题）。
而 `export_report.py`（L139 / L169 / L172，仍由 ④ 在 D1 最终章执行）产出的是**合并全稿**：

```
# {项目ID} · 市场调查报告        ← 报告总标题
## chN {章标题}                  ← 章（来自框架 heading 原文）
### {三级标题}                   ← 节
正文 / |表格|
```

因此 Skill 版映射必须重新定义为：

| md 行 | Word 处理 |
|---|---|
| `# ` 报告总标题 | **跳过**（封面已含项目名，避免重复）；若保留则居中用 `sizeCoverTitle`，不得当章标题 |
| `## ` 章标题 | **Heading 1**（`sizeH1`） |
| `### ` 节标题 | **Heading 2**（`sizeH2`） |
| `\|...\|` 表格块 | Word 表，`tableStyle`，首行加粗，`sizeTable`；`\|---\|` 分隔行跳过 |
| `---` / `***` / `___` | 跳过 |
| 空行 | 跳过 |
| 其余 | 正文段落（Normal 样式），支持 `**粗体**` 等内联格式 |

> 若照抄 Web 版映射，章会变成 Heading 2、节变成加粗正文，**全篇层级整体下沉一级**。

### 4. 产物与命名

- 路径：`05_导出/REPORT_v1.docx`，与 `REPORT_v1.md` **并存，绝不覆盖 md**。
- 已存在同名 docx 时按 S-18（append-only、禁止删除）**递增版本号**（`REPORT_v2.docx` …），不覆盖旧版。
- **brain 自跑脚本、无派发、无 RETURN**：脚本只回退出码与产物相对路径（不回正文）；大脑据退出码写 `STATE.docx_conversion.status` 并验 docx 存在且非空。**不写 `04_回传/RETURN_*`、不跑 `compliance_check.py --stage review`**（不是章节审核），D1 最终章的 C-13 / `ARTIFACTS_EXTRA` 契约不受影响。
- 不重复跑 C-09：源 md 已由 `export_report.py` L186–194 预检通过。

### 5. 依赖与失败

- 依赖 `python-docx`（`from docx import Document`、`Pt` / `Cm` / `RGBColor` / `WD_ALIGN_PARAGRAPH` / `qn`）。
- **依赖缺失必须显式报错**：脚本非零退出 + 明确原因，由大脑向用户报告；**不得静默降级**成"复制 md 改后缀"或跳过。
- 转换失败不得删除/改写源 md，`docx_conversion.status` 保持 `approved` 以便 §7.1 恢复后重试。

---

## 四、与 S-22 的口径差（显式标记，本轮不改标准）

`standard_schema.md` L58 的 **S-22 导出格式**默认仍为 `docx`，但 ④ 的 `export_report.py` 实际只产出 `REPORT_v1.md`（上一轮已登记的 low 缺口）。本轮的处理：

- **md = 基准交付物**（D1/D2/D3 完成即交付完成，`phase=DONE`）。
- **docx = D4 可选增值产物**，由用户在导出完成后决定是否追加；不产出 docx 不影响交付完成。
- **本轮不改 S-22 取值、不动 `standard_schema.md`**：变更恒定/可变条目的默认值属标准变更，须用户显式裁决并留痕。
- 若某项目 `EXEC_STANDARD.md` 把 S-22 定档为 `docx`，用户可在 D4 选择转换以满足该定档；大脑不自动替用户决定。

---

## 五、决策归属（与 D0 同构）

| 事项 | 归属 |
|---|---|
| 是否询问、何时询问、呈现什么 | **大脑 D4** |
| 是否转 Word、参数是否覆盖 | **用户** |
| 实际执行转换、落盘 docx | **brain 自有脚本 `brain/scripts/export_docx.py`**（D4 直接调用，不派发 sub-agent） |
| 决策权 / 等待用户 / 写 `STATE.json` | **全在 brain**（本次转换不产生任何 sub-agent 派发单） |

**为什么不再派发 ④**：`export_docx.py` 是纯确定性格式转换、零质量判定，与 `compliance_check.py` 同构——脚本内部读 md 生成 docx，brain 只调用、只拿退出码与路径，**正文从不进入 brain 上下文**，不违反 `brain/SKILL.md` L98 / L239 的「不读正文」硬禁令；且转换发生在交付完成之后，本就脱离 ④ 的生命周期。④ 因此回归「审核 + D1 合并导出」，不再承接交付后处理。

**生成类脚本纪律（必须守住）**：`brain/scripts/` 下的生成类脚本**只允许读产物、只回布尔 / 相对路径 / 错误码，绝不把正文回灌 brain 上下文**。硬禁令约束的是「正文不进上下文」，不是「brain 不能跑生成类脚本」；此条须显式写明，防止换窗口后误读。

详见 `execution_runbook.md` D4、`dispatch_protocol.md` §五④、`TASKS.md` 任务 10（脚本实现，**2026-11-10 已落地并通过 43/43 夹具验证**）。
