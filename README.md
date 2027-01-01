# 房地产市调报告生成工作流 · Skills

<div align="center">

**一个「大脑」+ 四个执行 skill，把房地产市调报告从立项到归档，变成一条可机验、不失控的流水线。**

![python](https://img.shields.io/badge/Python-3-3776AB?logo=python&logoColor=white)
![platform](https://img.shields.io/badge/platform-macOS%20%7C%20Windows%20%7C%20Linux-lightgrey)
![deps](https://img.shields.io/badge/deps-仅标准库·零第三方-green)
![key](https://img.shields.io/badge/API_key-无需-orange)

</div>

---

## 这是什么

一套面向 **房地产市调报告** 的多 skill 工作流：**1 个「大脑」**（`report-brain`）+ **4 个零记忆执行 skill**（框架设计 / 数据搜集 / 报告撰写 / 审核输出），外加一份内置的领域规则源。大脑负责立项立法、订立执行标准、逐章派发与验收；四个执行 skill 各自只干一件事、跑完即销毁。

## 亮点

| 亮点 | 说明 |
|---|---|
| 🧠 **多 agent 协同编排** | 大脑统一下达、逐章派发、验收；四个执行体零记忆，接口契约由大脑统一管理 |
| 🚧 **状态机驱动的硬约束门** | `STATE` 是唯一凭证，**4 处用户批准门** + 逐章放行门全部脚本级 fail-closed，杜绝「质量达标就自动往下走」 |
| ✅ **机器可验的质量硬闸** | 合规脚本逐条机判（来源锚定、覆盖率、字数上限、越界字段…），不达标即阻断，不靠自觉 |
| 🖥 **产物即审的本地编辑器** | 框架 / 事实包 / 底稿 / 审核 / 复盘 5 个编辑器，阶段产物落盘即自动调起，深自检 + 幂等复用 |
| 📚 **经验自动沉淀** | 归档复盘把本项目教训升格为跨项目经验，经降噪 / 去重 / 提炼后逐份积累，越用越准 |
| 📦 **零依赖 · 自包含 · 跨平台** | 纯 Python 标准库、内置领域规则源、无 API key；macOS / Windows / Linux 同一份代码 |

## 架构总览

```
                  ┌──────────────────────────────────────┐
                  │           report-brain（大脑）           │
                  │    立项立法 · 订立标准 · 逐章派发 · 验收    │
                  └──────────────────────────────────────┘
                       │ 派发               ▲ 验收（STATE 凭证）
          ┌────────────┼─────────────┬─────┴──────────┐
          ▼            ▼             ▼                ▼
     ① 框架设计      ② 数据搜集     ③ 报告撰写       ④ 审核输出
    (framework)    (collect)      (write)        (audit)
          └────────────┴─ 阶段产物落盘 ─┴─ 自动调起本地审阅编辑器 ─┘
                                     ↓
                            归档复盘（经验升格为跨项目经验）
```

一条项目走完 7 个阶段：**立项 → 框架 → 搜集 → 撰写 → 审核 → 导出 → 归档**，每个阶段结束由「用户批准门」放行。

## 目录结构

```
report-workflow/
├── brain/        # 大脑：SKILL.md + references/（规格源）+ scripts/（状态机 / 门控 / 统一调起器）
├── framework/    # ① 框架设计
├── collect/      # ② 数据搜集
├── write/        # ③ 报告撰写
├── audit/        # ④ 审核输出
├── _shared/      # 领域规则源（只读）：章节专项原则 + 写作底线
└── README.md
```

---

## 快速安装

### WorkBuddy（原生平台，完整支持）

> 这套 skill 为 WorkBuddy 原生设计，完整链路（大脑派发 4 个执行 skill、状态机门控、本地编辑器自动调起）均已验证。

**方式一 · 一句话安装（推荐，零终端、零预装）**

在 WorkBuddy 新建窗口，发这一句即可，agent 会自动下载、安装并自检：

```
从 https://github.com/hoAr12/report-workflow 下载这个仓库，把里面的 brain、framework、collect、write、audit、_shared 六个目录复制到用户级 skills 目录（~/.workbuddy/skills/），然后运行 brain/scripts/check_skill_ready.py --skill-root ~/.workbuddy/skills 自检并报告结果。
```

**方式二 · 手动安装**

macOS / Linux：

```bash
git clone https://github.com/hoAr12/report-workflow.git
mkdir -p ~/.workbuddy/skills
cp -R report-workflow/{brain,framework,collect,write,audit,_shared} ~/.workbuddy/skills/
python3 ~/.workbuddy/skills/brain/scripts/check_skill_ready.py --skill-root ~/.workbuddy/skills
```

Windows（PowerShell）：

```powershell
git clone https://github.com/hoAr12/report-workflow.git
$dst = "$env:USERPROFILE\.workbuddy\skills"
foreach ($d in 'brain','framework','collect','write','audit','_shared') {
  Copy-Item -Recurse -Force ".\report-workflow\$d" "$dst\$d"
}
python "$dst\brain\scripts\check_skill_ready.py" --skill-root $dst
```

### Codex（兼容加载）

五个 skill 均带标准 `name` + `description` frontmatter，Codex 可识别。把文件夹放进 skills 目录即可：

```bash
mkdir -p ~/.agents/skills
cp -R report-workflow/{brain,framework,collect,write,audit,_shared} ~/.agents/skills/
```

> 旧路径 `~/.codex/skills` 仍兼容（legacy），但官方已迁移到 `~/.agents/skills`。
>
> **兼容边界**：本套 skill 的**完整多 skill 编排**（大脑把四个执行 skill 当作 sub-agent 逐个派发、验收）依赖平台的 sub-agent 机制，WorkBuddy 已原生支持并验证。Codex 采用兼容的 SKILL.md 标准，可加载 `report-brain` 并运行其 Python 脚本（状态机 / 门控 / 合规脚本均为跨平台 stdlib），但「大脑派发执行 skill」的完整链路在 Codex 上建议先跑小项目验证。

---

## 启动与调用

| 平台 | 调用方式 |
|---|---|
| **WorkBuddy** | 新窗口发：`加载 report-brain，启动新项目。`（续做：`加载 report-brain，续做 cases/{项目ID}`） |
| **Codex** | CLI 里 `$report-brain` 显式调用，或 `/skills` 选择，或直接描述市调任务触发 |

启动后大脑会自检环境，按「物业类型 / 体量 / 阶段 / 基准日期 / 立场 / 读者」等维度分轮追问，再进入立项。

---

## 依赖与环境

- **Python 3**（仅标准库，无需 pip 装任何包；脚本由工作平台 agent 调用，平台自带 Python 环境即可）
- 五个本地编辑器默认端口 8789–8793，占用自动顺延、不杀占用进程
- **无需任何 API key / token**，仓库内不含凭据
- 跨平台：端口探测用 `socket`、进程终止按 `os.name` 自动分派（Windows `taskkill` / macOS·Linux `os.kill`）

## 关键机制速览

| 机制 | 现行值 |
|---|---|
| 用户批准门 | 4 处（框架确认 / 搜集→撰写 / 撰写→审核 / 导出前），脚本硬拦 |
| 章间门 | 每章停等用户放行，`check_chapter_gate.py` fail-closed |
| checkpoint | 8 个合法值（`INIT_COMPLETE` … `ARCHIVE_DONE`） |
| 完成凭证 | `STATE` 唯一凭证，只能由 `state_writer.py` 写入并强制留证据 |

---

## 边界

- 本仓库只含 skill 与规则源，**不含**历史案例 / 跨项目经验 / 归档索引——新机器是「零经验」起点，经验随项目逐份生成。
- 领域规则源 `_shared/` 为只读资产，附原仓库 `LICENSE`。
- 建议先在目标平台跑通一个小项目（立项 → 框架 → 人工确认）再上真实项目。
