# collect skill CHANGELOG

## 事实包编辑器参数化（--case/--port/--framework-version/--fact-version） · 2026-11-06T19:36:00+0800 · 窗口=collect

- 文件：`collect/scripts/fact-editor/server.py` + `collect/SKILL.md`
- 摘要：消除 `server.py` 写死的项目（`公园壹号_20261025`）与端口（`8790`），改为命令行参数派生，避免主控为每个项目复制整份脚本改 7 处常量。
- 改动点（server.py）：
  - 新增 `import argparse`；顶部路径块改参数派生：`--case`（默认 `公园壹号_20261025`）、`--port`（默认 `8790`，int）、`--framework-version`（默认 `v1.2`）、`--fact-version`（默认 `v2`）。
  - 由 `CASE_ID` 派生 `FACT_DIR` / `FRAMEWORK` / `RETURN_DIR` / `PORT`；原写死的 `公园壹号_20261025` 仅保留为 `--case` 默认值以兼容历史调用。
  - 顺带消除第 8 处写死：`run_compliance()` 内 `--project-id "公园壹号_20261025"` 改为 `CASE_ID`（否则 `--case` 改了合规校验仍用旧项目）。
  - docstring「端口固定 8790」改为「端口默认 8790（可用 --port 覆盖）」。
- 改动点（SKILL.md）：§3.6 启动命令改为带 `--case <CASE_ID> --port <空闲端口>`；端口提示改为默认 `8790` + `--port` 指定；回报文案端口改为占位 `<PORT>`；§六 编辑器启动行同步。
- 影响范围：② 收尾编辑器启动（任何项目可直接 `--case` 指向目标项目、`--port` 避免同机串台）。
- 验证：① 指定 `--case 中海锦城花园_20261105 --port 8793 --fact-version v1` → 首页 200、`/api/files` 返回 6 章（ch1–ch6，dp_count 正常）、`/api/file` 解析正常；② 不传参 → 回退 `8790` + 公园壹号 v2，`/api/files` 返回 6 章。
- 边界：未引入第三方依赖（仅标准库 argparse）；旧默认（case=`公园壹号_20261025` / port=`8790`）保留；未动其他 skill 与 `cases/` 下任何产物。
