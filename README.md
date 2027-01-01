# 房地产市调报告生成工作流（skill 分发版）

一套自包含的多 skill 工作流：**1 个大脑 + 4 个执行 skill + 1 份领域规则源**。
大脑（`report-brain`）加载在主 agent 上，负责立项、订立执行标准、派发与验收；四个执行 skill 是零记忆一次性执行体，由大脑逐章派发。

本仓库是「换机测试用」的干净分发副本，**不含**历史案例数据、`cases/`、`.bak-*` 备份、工作区记忆文件与任何本机绝对路径。

## 一、目录结构

```
report-workflow-skills-dist/
├── brain/        # 大脑 report-brain：SKILL.md + references/（规格源）+ scripts/（脚本）+ post_actions.json
├── framework/    # ① 框架设计 report-framework-designer
├── collect/      # ② 数据搜集
├── write/        # ③ 报告撰写
├── audit/        # ④ 审核输出
├── _shared/      # 领域规则源（只读）：references/（含 section_rules/ 六份）+ scripts/ + LICENSE
├── .gitignore
└── README.md
```

`brain/` 是唯一契约源：`brain/references/` 下 `state_machine.md`、`execution_runbook.md`、`cross_skill_contracts.md`、`standard_schema.md`、`dispatch_protocol.md`、`archive_retro_contracts.md` 为规格源；`brain/scripts/` 下为机判脚本与统一调起器 `launch_tool.py`。

## 二、依赖

- Python 3（仅标准库，无第三方包）。五个 skill 的自检脚本、状态机脚本、五个本地审阅/编辑器均为 stdlib。
- 五个编辑器默认端口 8789–8793，占用时顺序顺延、不杀占用进程；浏览器打开回报的 URL 即可。
- 无需 API key / token；仓库内不含任何凭据。

## 三、换机安装

### 3.1 一句话安装（推荐：零终端、零预装）

**前提：本仓库已设为 Public**（私有仓库无法匿名下载，见 §六）。

新电脑上打开 WorkBuddy 新建窗口，发下面这一句即可。agent 会自动下载仓库、把六个目录装进用户级 skills 目录并自检——全程无需在系统终端敲命令，也无需预装 Python（WorkBuddy 自带 Python 环境）：

```
从 https://github.com/hoAr12/report-workflow 下载这个仓库，把里面的 brain、framework、collect、write、audit、_shared 六个目录复制到用户级 skills 目录（~/.workbuddy/skills/），然后运行 brain/scripts/check_skill_ready.py --skill-root ~/.workbuddy/skills 自检并报告结果。
```

自检输出「全部就绪」后，**新开一个窗口**发 `加载 report-brain，启动新项目。`。若 fork 了本仓库，把 URL 换成你自己的。

### 3.2 手动安装（备选：需在系统终端操作）

`git clone` 后的目录名等于 GitHub 仓库名，用变量承接，避免写死路径：

```bash
REPO="你的仓库名"          # 改成 GitHub 上实际的仓库名（引号内，不要用尖括号）
DIST="$HOME/$REPO"
mkdir -p ~/.workbuddy/skills
cp -R "$DIST/brain" "$DIST/framework" "$DIST/collect" \
      "$DIST/write" "$DIST/audit" "$DIST/_shared" \
      ~/.workbuddy/skills/
python3 ~/.workbuddy/skills/brain/scripts/check_skill_ready.py --skill-root ~/.workbuddy/skills
```

要点：

1. **拷实体目录，不要用软链**（宿主是否跟随软链未实测）。
2. 五个目录 + `_shared` 必须**平级**放在同一层，该层即 `SKILL_ROOT`。
3. 放完后**新开一个任务窗口**才生效。
4. `check_skill_ready` 应输出「全部就绪」（硬标准：目录 + SKILL.md + 非空 scripts/ + 非空 references/）。
5. **macOS 不预装 `python3`**：先跑 `python3 --version` 确认；报「需要安装开发者工具」时执行 `xcode-select --install`，或安装 Python.org 版本。全部脚本只用标准库，无需 pip 装包。
6. **`cp -R` 到已存在的同名目录是「合并」不是「替换」**（macOS 实测：旧文件会残留）。若目标里已有旧版同名 skill 目录，先移走，或改用逐目录覆盖：
   ```bash
   for d in brain framework collect write audit _shared; do
     rsync -a --delete "$DIST/$d/" "$HOME/.workbuddy/skills/$d/"
   done
   ```

**Windows 安装（PowerShell）**：前置装好 Python 3（勾选 Add python.exe to PATH）：

```powershell
$REPO = "你的仓库名"
$DIST = "$env:USERPROFILE\$REPO"
$dst = "$env:USERPROFILE\.workbuddy\skills"
New-Item -ItemType Directory -Force -Path $dst | Out-Null
foreach ($d in 'brain','framework','collect','write','audit','_shared') {
  Copy-Item -Recurse -Force "$DIST\$d" "$dst\$d"
}
python "$dst\brain\scripts\check_skill_ready.py" --skill-root $dst
```

注意 `.workbuddy` 是隐藏目录，文件管理器需开启「显示隐藏的项目」；放好后新开会话生效。

**跨平台（2027-01-02 起已适配）**：五个编辑器与统一调起器的端口探测用 `socket`、合规检查用 `sys.executable`、进程终止按 `os.name` 自动分派（Windows 走 `taskkill`、macOS/Linux 走 `os.kill`）。**同一份代码 macOS / Windows / Linux 通用，无需手动适配。**

领域规则源路径 = `{RULES_ROOT}`，默认 `{SKILL_ROOT}/_shared/`，本仓库已内置，换机无需额外配置。
若要把规则源放到别处，在首次加载时把实际路径写入 `STATE.json.rules_root`。

## 四、启动与验证

新窗口第一条消息，最简：

```
加载 report-brain，启动新项目。
```

大脑会自己跑 A1.5 就绪校验、读 runbook、按 7 维度分轮追问。若宿主没按名字匹配到，用路径版：

```
读取并加载 ~/.workbuddy/skills/brain/SKILL.md，启动新项目。
```

建议先做一次加载自检，问一句：

```
你的 skill_root 和 rules_root 分别是什么？四个兄弟 skill 是否齐全？
```

然后跑一个小项目，先过「立项 → 框架 → 人工确认」，别一上来上真项目。续做在途项目用：

```
加载 report-brain，续做 cases/{项目ID}
```

## 五、现行口径速查（避免与旧文档冲突）

| 项 | 现行值 |
|---|---|
| 阶段级用户批准门 | 4 处（B6 框架确认、C2c 搜集→撰写、C8-R 撰写→审核、D0 导出前裁决），全部脚本硬拦 |
| checkpoint 合法值 | 8 个（`INIT_COMPLETE` / `FRAMEWORK_CONFIRMED` / `FACT_CONFIRMED` / `WRITE_CONFIRMED` / `EXPORT_CONFIRMED` / `EXPORT_DONE` / `ARCHIVE_CONFIRMED` / `ARCHIVE_DONE`） |
| 阶段批准凭证 | `FACT→WRITE` 须 `write_decision.status=="approved"`；`WRITE→REVIEW` 须 `review_decision.status=="approved"` |
| 章间门 | 每章停等用户放行：`check_chapter_gate.py --stage fact` + `mark-fact-reviewed`；`--stage draft` + `mark-reviewed` |
| 编辑器自动调起 | 5 个工具统一走 `brain/scripts/launch_tool.py --tool {framework\|fact\|draft\|review\|retro} --case {id} --json`，钩子 B6'/C2'/C3'/C6'/D6' 自动执行，不需用户提出 |
| STATE 纪律 | phase / checkpoint / 完成凭证只能由 `brain/scripts/state_writer.py` 写，且强制 `--evidence`；大脑不得手改 |
| 执行粒度 | 逐章循环，同阶段内严禁同轮并行多章 |

## 六、边界与注意

- 本仓库只含 skill 文件与规则源；**不含** `cases/` 历史案例、`lessons/` 跨项目经验、`archive/` 归档索引与 `.workbuddy/memory/`。新机器上是「零经验」起点，经验文档随项目逐份生成。
- 规则源 `_shared/` 为只读资产，附带原仓库 `LICENSE`；五个 skill 内对规则源的引用遵守「改副本不改源」纪律。
- 五个编辑器是本地 HTTP 服务，仅在阶段收尾时由钩子调起，`STATE.tools.<键>` 记录运行态；不写完成凭证。
- 「一句话安装」（§三 3.1）依赖仓库 Public；私有仓库需先在目标机配置 git 凭据（PAT/SSH）再走 §三 3.2 手动安装。测试期建议保持 Public。
