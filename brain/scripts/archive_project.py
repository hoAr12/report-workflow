#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""归档记录生成器（brain 自跑，不派发 sub-agent）。

按 brain/references/archive_retro_contracts.md §2.1/§2.2 的固定模板生成：
  archive/ARCHIVE_{PROJECT_ID}.md   单项目基本信息索引（不搬动 cases/ 任何文件）
  archive/INDEX.md                  全局索引，按 PROJECT_ID 幂等 upsert

纪律：只读 STATE / 决策索引 / 产物路径，不读正文；原子写 + 覆盖前备份；
      只回路径 / 计数 / 警告，不写 STATE（凭证由 state_writer.py 写）。
用法：
  python3 brain/scripts/archive_project.py --case {案例目录名} --json
  python3 brain/scripts/archive_project.py --case /abs/path --archive-dir /tmp/arch --dry-run --json
"""
import os
import re
import sys
import json
import glob
import shutil
import argparse
from datetime import datetime

HERE = os.path.dirname(os.path.abspath(__file__))
PROJECT_ROOT = os.path.abspath(os.path.join(HERE, "..", ".."))
DEFAULT_ARCHIVE_DIR = os.path.join(PROJECT_ROOT, "archive")

INDEX_HEADER = (
    "| 项目ID | 交付完成日期 | 归档日期 | 章节数 | 导出物 | 归档记录 | 经验正文 | 纳入经验条数 |\n"
    "|---|---|---|---|---|---|---|---|\n"
)


def now_iso():
    return datetime.now().astimezone().isoformat(timespec="seconds")


def load_state(path):
    with open(path, "r", encoding="utf-8") as f:
        st = json.load(f)
    if not isinstance(st, dict):
        raise ValueError("STATE 根节点不是对象")
    return st


def atomic_write(path, text, backup=False):
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    if backup and os.path.isfile(path):
        bdir = os.path.join(os.path.dirname(os.path.abspath(path)), ".backups")
        os.makedirs(bdir, exist_ok=True)
        stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
        shutil.copy2(path, os.path.join(bdir, "%s.bak-%s" % (os.path.basename(path), stamp)))
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        f.write(text)
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, path)


def rel(path, root=PROJECT_ROOT):
    try:
        return os.path.relpath(path, root).replace(os.sep, "/")
    except ValueError:
        return os.path.abspath(path)


def project_type(case_dir, warnings):
    p = os.path.join(case_dir, "00_定义", "PROJECT_DEFINITION.md")
    if not os.path.isfile(p):
        warnings.append("缺少 00_定义/PROJECT_DEFINITION.md，项目类型记「未定义」")
        return "未定义"
    with open(p, "r", encoding="utf-8") as f:
        for line in f:
            if re.search(r"\|\s*D1\s*\|\s*物业类型\s*\|", line):
                cell = line.split("|")[3].strip().strip("*").strip()
                if cell:
                    return cell.split("——")[0].strip().strip("*").strip()
    warnings.append("PROJECT_DEFINITION.md 中未找到 D1 物业类型，记「未定义」")
    return "未定义"


def done_at(state):
    for tr in reversed(state.get("phase_transitions") or []):
        if isinstance(tr, dict) and tr.get("to") == "DONE":
            return tr.get("at") or "未记录"
    return "未记录"


def first_sentence(text):
    s = str(text or "").strip()
    if not s:
        return "（无注记）"
    return re.split(r"[。；;\n]", s)[0][:80]


def final_versions(state):
    fv = ((state.get("review") or {}).get("summary") or {}).get("final_versions") or {}
    if not fv:
        return "未记录"
    return " · ".join("%s=%s" % (k, fv[k]) for k in sorted(fv, key=lambda x: int(re.sub(r"\D", "", x) or 0)))


def artifacts(case_dir, warnings):
    d = os.path.join(case_dir, "05_导出")
    found = sorted(glob.glob(os.path.join(d, "REPORT_v*.md")) + glob.glob(os.path.join(d, "REPORT_v*.docx")))
    found = [p for p in found if not os.path.basename(p).startswith("~$")]
    if not found:
        warnings.append("05_导出/ 下未找到 REPORT_v*.md / .docx")
        return ["未生成"]
    return [rel(p) for p in found]


def rework_count(state):
    n = 0
    for tr in state.get("phase_transitions") or []:
        if isinstance(tr, dict) and tr.get("from") == "REVIEW" and tr.get("to") in ("WRITE", "FACT", "FRAMEWORK"):
            n += 1
    return n


def lessons_info(case_id):
    p = os.path.join(PROJECT_ROOT, "lessons", "L00N_%s.md" % case_id)
    # 同项目第二次归档可能是 L002/L003，按文件名后缀匹配全部
    cands = sorted(glob.glob(os.path.join(PROJECT_ROOT, "lessons", "L[0-9][0-9][0-9]_%s.md" % case_id)))
    if not cands:
        return "未生成", 0
    p = cands[-1]
    with open(p, "r", encoding="utf-8") as f:
        n = sum(1 for line in f if line.startswith("## "))
    return rel(p), n


def build_record(state, case_id, case_dir, generated_at, warnings, arts, lessons_path, lessons_n):
    ptype = project_type(case_dir, warnings)
    issues_path = os.path.join(case_dir, "06_复盘", "ISSUES_ALL.md")
    sel_path = os.path.join(case_dir, "06_复盘", "SELECTIONS.json")
    dec = state.get("export_decision") or {}
    docx = state.get("docx_conversion") or {}
    chapters = len(state.get("chapters") or [])
    lines = [
        "# 归档记录 · %s" % case_id,
        "",
        "> 由 brain/scripts/archive_project.py 生成；只记索引，不记正文。",
        "",
        "## 1 基本信息",
        "- 项目ID：%s" % case_id,
        "- 立项日期：%s" % (state.get("created_at") or "未记录"),
        "- 标准冻结日期：%s" % (state.get("frozen_at") or "未记录"),
        "- 交付完成日期：%s" % done_at(state),
        "- 归档日期：%s" % generated_at,
        "- 项目类型：%s" % ptype,
        "- 章节数：%d" % chapters,
        "- 框架版本 / 标准版本：%s / %s" % (state.get("framework_version") or "未记录",
                                        state.get("standard_version") or "未记录"),
        "- 终稿版本映射：%s" % final_versions(state),
    ]
    lines += ["- 导出物：%s" % a for a in arts]
    lines += [
        "",
        "## 2 关键决策索引（只给路径 + 一句话，不抄正文）",
        "- 导出裁决：%s ｜ %s ｜ 来源 STATE.json#export_decision" % (dec.get("status") or "none", first_sentence(dec.get("note"))),
        "- Word 转换裁决：%s ｜ %s ｜ 来源 STATE.json#docx_conversion" % (docx.get("status") or "none", docx.get("artifact") or "无产物"),
        "- 文风 / 口径规则：cases/%s/03_底稿/WRITING_STYLE_DECISIONS.md（只列路径，不列取值）" % case_id,
        "- 返工记录：受控回退 %d 次 ｜ cases/%s/03_底稿/chN_DECISIONS.md" % (rework_count(state), case_id),
        "",
        "## 3 复盘索引",
        "- 全量问题留底：%s" % (rel(issues_path) if os.path.isfile(issues_path) else "未生成"),
        "- 经验正文：%s" % lessons_path,
        "- 复盘编辑器勾选：%s" % (rel(sel_path) if os.path.isfile(sel_path) else "未生成"),
        "",
        "## 4 恢复指引",
        "- 项目全貌：cases/%s/STATE.json" % case_id,
        "- 定义与标准：cases/%s/00_定义/" % case_id,
        "- 交付物：cases/%s/05_导出/" % case_id,
        "- 复盘：cases/%s/06_复盘/ + lessons/" % case_id,
        "",
    ]
    return "\n".join(lines)


def upsert_index(index_path, row, project_id, warnings):
    if not os.path.isfile(index_path):
        text = INDEX_HEADER + row + "\n"
    else:
        with open(index_path, "r", encoding="utf-8") as f:
            lines = f.read().splitlines()
        kept = [ln for ln in lines if not (ln.startswith("| ") and ln.split("|")[1].strip() == project_id)]
        if len(kept) < 2:
            warnings.append("INDEX.md 内容异常，已按固定表头重建")
            kept = INDEX_HEADER.rstrip("\n").split("\n")
        # 表头固定：若首两行与契约不一致，以契约为准重建表头，保留数据行
        if kept[0] != INDEX_HEADER.splitlines()[0] or kept[1] != INDEX_HEADER.splitlines()[1]:
            data = [ln for ln in kept[2:] if ln.startswith("| ")]
            kept = INDEX_HEADER.rstrip("\n").split("\n") + data
        kept.append(row)
        text = "\n".join(kept) + "\n"
    atomic_write(index_path, text, backup=True)


def main():
    ap = argparse.ArgumentParser(description="归档记录生成器（只写 archive/ 索引，不改 STATE）")
    ap.add_argument("--case", required=True, help="案例目录名（cases/ 下）或绝对路径")
    ap.add_argument("--state", help="STATE.json 路径（默认 {case}/STATE.json）")
    ap.add_argument("--archive-dir", help="归档目录（默认项目根 archive/；测试可指向临时目录）")
    ap.add_argument("--dry-run", action="store_true", help="只校验并回报，不落盘")
    ap.add_argument("--json", action="store_true", help="以 JSON 回报")
    args = ap.parse_args()

    case_dir = (os.path.abspath(args.case) if os.path.isdir(args.case)
                else os.path.join(PROJECT_ROOT, "cases", args.case))
    state_path = args.state or os.path.join(case_dir, "STATE.json")
    if not os.path.isfile(state_path):
        print("ERROR: STATE 不存在: %s" % state_path, file=sys.stderr)
        return 2
    state = load_state(state_path)
    case_id = str(state.get("PROJECT_ID") or state.get("project_id") or os.path.basename(case_dir))
    archive_dir = os.path.abspath(args.archive_dir) if args.archive_dir else DEFAULT_ARCHIVE_DIR
    rec_path = os.path.join(archive_dir, "ARCHIVE_%s.md" % case_id)
    idx_path = os.path.join(archive_dir, "INDEX.md")
    warnings = []
    generated_at = now_iso()
    arts = artifacts(case_dir, warnings)
    lessons_path, lessons_n = lessons_info(case_id)
    record = build_record(state, case_id, case_dir, generated_at, warnings,
                          arts, lessons_path, lessons_n)
    row = "| %s | %s | %s | %d | %s | %s | %s | %d |" % (
        case_id, done_at(state), generated_at, len(state.get("chapters") or []),
        "、".join(arts), "archive/ARCHIVE_%s.md" % case_id, lessons_path, lessons_n,
    )
    if not args.dry_run:
        atomic_write(rec_path, record, backup=True)
        upsert_index(idx_path, row, case_id, warnings)
    result = {
        "ok": True, "case": case_id, "dryRun": bool(args.dry_run),
        "archiveFile": rec_path, "indexFile": idx_path,
        "lessonsFile": lessons_path if lessons_path != "未生成" else None,
        "reusableCount": lessons_n, "warnings": warnings,
    }
    print(json.dumps(result, ensure_ascii=False) if args.json else
          "归档记录: %s\n全局索引: %s\n警告 %d 条" % (rec_path, idx_path, len(warnings)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
