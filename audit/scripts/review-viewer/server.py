#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
④ 只读审阅器（review-viewer）—— 后端服务（Python 标准库，零第三方依赖）

定位：**viewer，不是 editor**。供人类在浏览器里看清 ④ 审出的问题，不修改 REVIEW 裁决、
不替代 EXPORT_DONE 人工 checkpoint、不向流水线回写任何文件。

默认端口 8792（避开 framework-editor 8789 / fact-editor 8790 / draft-editor 8791）。
启动前探测占用，已占用不得复用，按 8793、8794… 顺延取首个空闲端口；实际端口启动时打印。

架构同构于 fact-editor / draft-editor 的「零依赖 stdlib + 端口探测 + GET /api/file 锚定核对」。
**写回路安全三件套的差异说明**：`.backups/` + mtime 409 + 保存即跑合规，三者都是「编辑器保存」
回路的安全措施；本服务没有任何写回路，故不适用。替代为只读三件套：
  1) 文件名白名单（正则 + 目录归属校验）防目录穿越；
  2) 仅注册 GET，任何 POST/PUT/DELETE 返回 405；
  3) 服务进程不写任何文件（无备份、无缓存、无日志落盘）。

REVIEW 产物格式由 audit/SKILL.md §四 定义（六段结构 + 三层 7 列问题表格 + §六 重做建议机判字段），
本服务按该契约解析；**不读取、不模仿 cases/ 下历史 REVIEW 产物当格式来源**。

API（全部只读）：
  GET /                        静态页
  GET /api/health              {readonly:true, port, case, injected anchor}
  GET /api/files               REVIEW_*.md 列表（含 verdict / 问题数 / 阻断数 / anchorMatch）
  GET /api/file?name=...       REVIEW 结构化模型（含锚定核对 + 三层问题 + 跨章比对摘要 + 重做建议）
  GET /api/draft?name=...      关联 DRAFT 的分节正文（供对照定位，只读）
"""

import os
import re
import sys
import json
import socket
import argparse
import glob
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse, parse_qs

HERE = os.path.dirname(os.path.abspath(__file__))
# review-viewer -> scripts -> audit -> 与 cases/ 平级的工作区根
PROJECT_ROOT = os.path.abspath(os.path.join(HERE, "..", "..", ".."))
DEFAULT_PORT = 8792

# ---------------------------------------------------------------------------
# 版本号语义比较（跨 skill 统一规则 R1，规格源 = brain/scripts/compliance_check.py）
#   v1.10 > v1.9；v2 > v1.10；禁止字典序/字符串 max()
#   version_key() 与任务 11 brain 参考实现逐字一致（v1.10→(1,10)、v2→(2,)）；
#   见 brain/references/version_rules.md。本块须定义在下方路径推导之前。
# ---------------------------------------------------------------------------
def version_key(version):
    """版本号 → 可比较元组（R1，跨 skill 唯一实现，逐字对齐 brain 参考实现）。

    'v1.10' -> (1, 10) ; 'v2' -> (2,) ; 'v1.2' -> (1, 2)
    优先匹配带 v/V 前缀的版本段（兼容文件名 'FRAMEWORK_v1.10.md'），
    无前缀时退回纯数字段；无匹配返回 ()，绝不抛异常。
    禁止字符串 max()（v1.10 会输给 v1.9）。详见 brain/references/version_rules.md。
    """
    s = str(version or '')
    m = re.search(r'[vV](\d+(?:\.\d+)*)', s) or re.search(r'(\d+(?:\.\d+)*)', s)
    if not m:
        return ()
    return tuple(int(x) for x in m.group(1).split('.'))


def scan_latest_version(directory, name_re):
    """只读文件名扫目录，取版本号语义最大者；无匹配返回 None。
    name_re 须含一个捕获组取其版本串。"""
    if not os.path.isdir(directory):
        return None
    best, best_key = None, None
    for fname in os.listdir(directory):
        m = re.match(name_re, fname)
        if not m:
            continue
        try:
            key = version_key(m.group(1))
        except (ValueError, AttributeError):
            continue
        if best_key is None or key > best_key:
            best, best_key = m.group(1), key
    return best


# ---------------------------------------------------------------------------
# 参数
# ---------------------------------------------------------------------------

def parse_args():
    ap = argparse.ArgumentParser(description="④ 只读审阅器（review-viewer）")
    ap.add_argument("--case", default="",
                    help="案例目录名（位于 <PROJECT_ROOT>/cases/<case>）或绝对路径")
    ap.add_argument("--port", type=int, default=DEFAULT_PORT,
                    help="监听端口（默认 8792；占用时顺序顺延，不复用）")
    ap.add_argument("--framework-version", default=None,
                    help="注入锚定：FRAMEWORK_VERSION；默认扫描 01_框架/ 取版本号语义最大者，显式传参优先")
    ap.add_argument("--review-version", default=None,
                    help="REVIEW 文件名版本后缀 REVIEW_{章ID}_<version>.md；默认扫描 04_审核/ 取版本号语义最大者，显式传参优先")
    ap.add_argument("--standard-version", default="v1",
                    help="注入锚定：STANDARD_VERSION")
    return ap.parse_args()


ARGS = parse_args()
CASE_ID = os.path.basename(os.path.normpath(ARGS.case)) if ARGS.case else ""
CASE_DIR = (os.path.abspath(ARGS.case) if os.path.isdir(ARGS.case)
            else os.path.join(PROJECT_ROOT, "cases", ARGS.case))
REVIEW_DIR = os.path.join(CASE_DIR, "04_审核")
DRAFT_DIR = os.path.join(CASE_DIR, "03_底稿")
EXPORT_DIR = os.path.join(CASE_DIR, "05_导出")
FRAMEWORK_DIR = os.path.join(CASE_DIR, "01_框架")
# 默认读最新版：显式传参优先，否则只读文件名扫目录取版本号语义最大者；
# 目录无匹配时回退 None（viewer 仍启动，锚定核对会报不匹配，由用户/大脑显式传参纠正）。
FRAMEWORK_VERSION = ARGS.framework_version or scan_latest_version(
    FRAMEWORK_DIR, r"^FRAMEWORK_(v[0-9]+(?:\.[0-9]+)*)\.md$")
REVIEW_VERSION = ARGS.review_version or scan_latest_version(
    REVIEW_DIR, r"^REVIEW_ch[0-9]+_(v[0-9]+(?:\.[0-9]+)*)\.md$")
STANDARD_VERSION = ARGS.standard_version
PORT = ARGS.port

INJECTED = {
    "projectId": CASE_ID,
    "frameworkVersion": FRAMEWORK_VERSION,
    "standardVersion": STANDARD_VERSION,
}

# ---------------------------------------------------------------------------
# 正则 / 常量
# ---------------------------------------------------------------------------

ANCHOR_RE = re.compile(
    r'PROJECT_ID\s*=\s*([^;\n]+).*?'
    r'FRAMEWORK_VERSION\s*=\s*([^;\n]+).*?'
    r'STANDARD_VERSION\s*=\s*([^;\n]+)'
    r'(?:.*?FACT_VERSION\s*=\s*([^;\n]+))?', re.DOTALL)

# 文件名白名单：禁止路径分隔符，防目录穿越
REVIEW_NAME_RE = re.compile(r'^REVIEW_ch\d+_v[^/\\]+\.md$')
DRAFT_NAME_RE = re.compile(r'^DRAFT_ch\d+_v[^/\\]+\.md$')
DRAFT_VER_RE = re.compile(r'^DRAFT_ch\d+_(v[0-9]+(?:\.[0-9]+)*)\.md$')
CHAPTER_RE = re.compile(r'(ch\d+)')
SECTION_RE = re.compile(r'^##\s+(.+?)\s*$')
LEVEL_RE = re.compile(r'^###\s+Level-(1|2a|2b)\b')
SEC_TITLE_RE = re.compile(r'^###\s+(\d+)\.(\d+)\s+(.+?)\s*$')
VERDICT_RE = re.compile(r'^判定\s*[:：]\s*(pass|fail)\b', re.IGNORECASE | re.MULTILINE)
TARGET_RE = re.compile(r'^审核对象\s*[:：]\s*(.+)$', re.MULTILINE)
BASIS_RE = re.compile(r'^判定依据\s*[:：]\s*(.+)$', re.MULTILINE)
EXPORT_RE = re.compile(r'^导出物\s*[:：]\s*(.+)$', re.MULTILINE)
RETURN_RE = re.compile(r'^回传文件\s*[:：]\s*(.+)$', re.MULTILINE)
CROSS_HEAD_RE = re.compile(r'^(台账冲突|章间矛盾|待回填锚点)\s*[:：]\s*(.*)$')
ADVICE_LINE_RE = re.compile(r'^REWORK_ADVICE\s*[:：]\s*(.+)$', re.MULTILINE)
ADVICE_FIELDS = ("route", "scope", "target", "blocker", "rationale")
# 展示层：判定依据首句结论（首句以。！？或分号结束，取到首个句末标点）
BASIS_SUMMARY_RE = re.compile(r'^(.{8,120}?[。！？；])')
# 复审表格标题行（如「上版六项修正状态（复审专用）」）
REVISION_HEAD_RE = re.compile(r'^#{3,4}\s*(上版.{0,12}修正状态|.{0,10}修正状态.{0,8}复审).*$')
# 编号指代：DP-ch1-2-01-04 / D5-01 / D-17 / S-20 / CALIBER-01 / ISSUE-L2a-01
FACT_DIR = os.path.join(CASE_DIR, "02_事实包")
DP_ID_RE = re.compile(r'^DP-(ch\d+(?:-\d+)+)\s*$')
DP_FIELD_RE = re.compile(r'^(指标|值|单位|口径|来源\(Tier\)|采集日期)\s*[:：]\s*(.+)$')
LINE_REF_RE = re.compile(r'第\s*(\d+)\s*行')

LEVEL_LABELS = {
    "1": "Level-1 原则类",
    "2a": "Level-2a 事实与观点类",
    "2b": "Level-2b 一致性类",
}
CROSS_KEYS = {
    "台账冲突": "ledgerConflicts",
    "章间矛盾": "interChapter",
    "待回填锚点": "pendingAnchors",
}
SEVERITY_ORDER = {"阻断": 0, "需修正": 1, "提示": 2}


def find_free_port(start):
    """端口探测：占用则顺延，绝不复用已 LISTEN 的端口。

    与 fact-editor / draft-editor 范式的一处必要修正：探测 socket 显式设置
    SO_REUSEADDR。裸 socket 不设该选项时，上一次实例关闭后处于 TIME_WAIT 的端口
    bind 会失败，被误判为「仍被占用」，导致每次重启端口持续漂移（8793→8794→…）。
    真正处于 LISTEN 的端口 bind 依然失败（SO_REUSEADDR 不允许多进程同时 LISTEN
    同一地址，除非 SO_REUSEPORT），因此「不复用已占用端口」的纪律不受影响。
    """
    p = start
    for _ in range(20):
        s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        try:
            s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            s.bind(("127.0.0.1", p))
            return p
        except OSError:
            p += 1
        finally:
            try:
                s.close()
            except OSError:
                pass
    return start


def safe_path(name, pattern, directory):
    """白名单 + 目录归属双校验；不合规返回 None。"""
    if not name or not pattern.match(name):
        return None
    p = os.path.abspath(os.path.join(directory, name))
    if os.path.commonpath([p, os.path.abspath(directory)]) != os.path.abspath(directory):
        return None
    return p if os.path.isfile(p) else None


# ---------------------------------------------------------------------------
# REVIEW 解析（按 SKILL.md §四 六段契约）
# ---------------------------------------------------------------------------

def _split_sections(text):
    """按 '## ' 切成六段，返回 {段关键词: 段正文}；未识别的段忽略。"""
    out = {}
    cur_key, buf = None, []
    for line in text.split("\n"):
        m = SECTION_RE.match(line)
        if m:
            if cur_key is not None:
                out[cur_key] = "\n".join(buf)
            title = m.group(1)
            cur_key = None
            for kw in ("判定", "问题清单", "跨章比对", "导出物", "回传索引", "重做建议"):
                if kw in title:
                    cur_key = kw
                    break
            buf = []
        elif cur_key is not None:
            buf.append(line)
    if cur_key is not None:
        out[cur_key] = "\n".join(buf)
    return out


def _table_rows(block):
    """解析 Markdown 表格行，返回单元格数组列表（跳过表头与分隔行）。"""
    rows = []
    for line in block.split("\n"):
        s = line.strip()
        if not s.startswith("|"):
            continue
        cells = [c.strip() for c in s.strip("|").split("|")]
        joined = "".join(cells)
        if not joined or all(set(c) <= set("-: ") for c in cells if c):
            continue  # 分隔行 |---|---|
        if cells[0] in ("编号", "—", "-") or "编号" in cells[0]:
            continue  # 表头
        if cells[0] in ("无", "无（无问题）", "N/A"):
            continue  # 无问题占位行
        while len(cells) < 7:
            cells.append("")
        rows.append(cells[:7])
    return rows


def _parse_issues(block):
    """问题清单段：按 ### Level-1 / 2a / 2b 分三层，表格 7 列。

    2a 段名沿用历史「幻觉类」以保证既有 REVIEW 可解析；本标签仅用于展示，
    实际承载数值层（幻觉）与观点层（结论 ↔ 事实一致性）两类 ISSUE。
    """
    issues = []
    cur_level = "other"
    buckets = {}
    for line in block.split("\n"):
        lm = LEVEL_RE.match(line)
        if lm:
            cur_level = lm.group(1)
            buckets.setdefault(cur_level, [])
            continue
        buckets.setdefault(cur_level, []).append(line)
    for level, lines in buckets.items():
        for cells in _table_rows("\n".join(lines)):
            issues.append({
                "level": level,
                "levelLabel": LEVEL_LABELS.get(level, "未分类"),
                "id": cells[0],
                "location": cells[1],
                "type": cells[2],
                "severity": cells[3] or "需修正",
                "basis": cells[4],
                "note": cells[5],
                "excerpt": cells[6],
            })
    return issues


NO_CONFLICT_NOTE_RE = re.compile(r'^无\s*[。.，,；;]')


def _parse_cross(block):
    """解析 §三 跨章比对，返回 (items, notes)。

    items: 真实冲突 / 矛盾 / 待回填项，前端计数只算这些。
    notes: 「无。」开头的核对说明（历史产物的核对流水账），前端默认折叠、
           不计入冲突数。新产物按 SKILL 可读性纪律只写「无」，notes 自然为空。
    """
    items = {v: [] for v in CROSS_KEYS.values()}
    notes = {v: [] for v in CROSS_KEYS.values()}
    cur = None
    for line in (block or "").split("\n"):
        s = line.strip()
        m = CROSS_HEAD_RE.match(s)
        if m:
            cur = CROSS_KEYS[m.group(1)]
            rest = m.group(2).strip()
            if rest and rest not in ("无", "无。", "-"):
                val = rest.lstrip("- ").strip()
                (notes if NO_CONFLICT_NOTE_RE.match(val) else items)[cur].append(val)
            continue
        if cur and s.startswith("- "):
            val = s[2:].strip()
            if val and val not in ("无", "无。", "-"):
                (notes if NO_CONFLICT_NOTE_RE.match(val) else items)[cur].append(val)
    return items, notes


def _parse_rework_advice(block):
    """解析 §六 重做建议：REWORK_ADVICE: route=..; scope=..; target=..; blocker=..; rationale=..

    只读展示用，不做强校验：历史产物无此段时返回 present=False，前端显示「未解析到」。
    分号只在「后跟已知 key=」时切分，避免 rationale 内的中文分号把依据截断。
    """
    out = {"present": False, "isNone": False, "complete": False, "raw": "",
           "route": "", "scope": "", "target": "", "blocker": "", "rationale": ""}
    m = ADVICE_LINE_RE.search(block or "")
    if not m:
        return out
    raw = m.group(1).strip()
    out["present"] = True
    out["raw"] = raw
    if raw in ("无", "无。", "-", "N/A", "无（非最终章）"):
        out["isNone"] = True
        return out
    parts = re.split(r'[;；]\s*(?=(?:route|scope|target|blocker|rationale)\s*=)',
                     raw, flags=re.IGNORECASE)
    for part in parts:
        if "=" not in part:
            continue
        k, v = part.split("=", 1)
        k = k.strip().lower()
        if k in ADVICE_FIELDS:
            out[k] = v.strip()
    out["complete"] = all(out[k] for k in ADVICE_FIELDS)
    return out


def _parse_draft_sections(path):
    """DRAFT 按 ### N.M 分节，取叙事正文（机器字段不进片段）。"""
    try:
        with open(path, "r", encoding="utf-8") as f:
            lines = f.read().split("\n")
    except OSError:
        return {}
    sections, cur_id, buf = {}, None, []
    for line in lines:
        m = SEC_TITLE_RE.match(line)
        if m:
            if cur_id:
                sections[cur_id] = {"title": sections[cur_id]["title"],
                                    "body": "\n".join(buf).strip()}
            cur_id = "%s.%s" % (m.group(1), m.group(2))
            sections[cur_id] = {"title": m.group(3), "body": ""}
            buf = []
            continue
        if cur_id is None:
            continue
        if re.match(r'^\s*(覆盖率|本节判据|本节关键数字|数据溯源)\s*[:：]', line):
            continue
        if line.strip().startswith("- DP-") or line.strip().startswith("- key="):
            continue
        buf.append(line)
    if cur_id:
        sections[cur_id]["body"] = "\n".join(buf).strip()
    return sections


def _split_basis(text):
    """把「判定依据」拆成首句结论 + 剩余核对过程，供前端默认折叠过程。

    REVIEW 产物常在判定依据里写满逐条核对流水账（上千字），首屏全量展示会淹没结论。
    这里只做无损拆分：summary = 首个句末标点前的短句；detail = 原文整段（不丢字）。
    若无合适首句则 summary 取前 60 字 + 省略号，detail 仍为完整原文。
    """
    raw = (text or "").strip()
    if not raw:
        return "", ""
    m = BASIS_SUMMARY_RE.match(raw)
    if m and len(m.group(1).strip()) >= 8:
        return m.group(1).strip(), raw
    return (raw[:60] + "…" if len(raw) > 60 else raw), raw


def _parse_revision_table(judge_block):
    """从判定段里识别「上版…修正状态」复审表格，返回行数组。

    历史产物把复审表格写在判定段（### 标题 + 四列表格），既有 _split_sections 把它
    归进「判定」后 BASIS_RE 只取一行，表格内容整体丢失。这里单独抽出，供前端独立卡片展示。
    """
    rows, cur = [], None
    for line in (judge_block or "").split("\n"):
        if REVISION_HEAD_RE.match(line.strip()):
            cur = []
            continue
        if cur is not None:
            if line.strip().startswith("|"):
                cells = [c.strip() for c in line.strip().strip("|").split("|")]
                joined = "".join(cells)
                if not joined or all(set(c) <= set("-: ") for c in cells if c):
                    continue
                if "编号" in cells[0] and "状态" in "".join(cells):
                    continue  # 表头
                cur.append(cells[:4])
            elif cur and not line.strip():
                continue
            elif cur:
                rows = cur
                cur = None
    if cur:
        rows = cur
    return rows


def _build_code_glossary():
    """把产物里的编号指代翻译成人话，构建 {code: {label, detail}} 映射。

    数据源（全部只读）：02_事实包/FACT_ch*.md 的 DP 块（指标/值/口径/来源）、
    04_审核/*_DECISIONS.md 的 Dxx 行。viewer 不读 DRAFT 正文当格式来源，只读编号定义。
    真实案例里 D5-01/ISSUE-L2a-02/DP-ch2-3-07/CALIBER-01/D-17/S-20 混排，
    其中 DP 与 D 编号可从 FACT / DECISIONS 精确还原指标名；其余保留原编号但在前端标注「内部编号」。
    """
    glossary = {}
    if os.path.isdir(FACT_DIR):
        for fp in sorted(glob.glob(os.path.join(FACT_DIR, "FACT_ch*.md"))):
            cur = None
            fields = {}
            with open(fp, "r", encoding="utf-8", errors="replace") as f:
                for line in f:
                    s = line.strip()
                    m = DP_ID_RE.match(s)
                    if m:
                        if cur:
                            glossary[cur] = _glossary_entry(cur, fields)
                        cur, fields = "DP-" + m.group(1), {}
                        continue
                    fm = DP_FIELD_RE.match(s)
                    if fm and cur:
                        fields[fm.group(1)] = fm.group(2).strip()
            if cur:
                glossary[cur] = _glossary_entry(cur, fields)
    # 决策编号：DECISIONS 里形如「D-17 xxx」或「D5-01 xxx」的行
    if os.path.isdir(REVIEW_DIR):
        for fp in sorted(glob.glob(os.path.join(REVIEW_DIR, "*DECISIONS*.md"))):
            with open(fp, "r", encoding="utf-8", errors="replace") as f:
                for line in f:
                    m = re.match(r'^\s*(D-?\d+(?:-\d+)?|CALIBER-\d+)\s*[:：\s]\s*(.+)$', line.strip())
                    if m:
                        code, label = m.group(1), m.group(2).strip()[:80]
                        glossary.setdefault(code, {"label": label, "detail": ""})
    return glossary


def _glossary_entry(code, fields):
    label = fields.get("指标", "")
    detail_parts = []
    for k in ("值", "单位", "口径", "来源(Tier)"):
        if fields.get(k):
            detail_parts.append("%s=%s" % (k, fields[k]))
    return {"label": label or code, "detail": " ; ".join(detail_parts)}


def _excerpt_by_line(draft_path, line_no, span=2):
    """按「第 N 行」取 DRAFT 原始上下文（含行号标注），解决节号定位对不上的问题。"""
    try:
        with open(draft_path, "r", encoding="utf-8") as f:
            lines = f.read().split("\n")
    except OSError:
        return ""
    n = int(line_no)
    if n < 1 or n > len(lines):
        return ""
    lo, hi = max(1, n - span), min(len(lines), n + span)
    return "\n".join("%d| %s" % (i, lines[i - 1].strip())
                     for i in range(lo, hi + 1) if lines[i - 1].strip())


def _resolve_draft_path(chapter, declared):
    """优先用 REVIEW「审核对象」声明的文件名；否则取该章版本号语义最大的 DRAFT。

    跨 skill 统一规则第 5 条：版本号不同时以版本号语义为准（v1.10 > v1.9），
    mtime 仅在版本号相同时兜底（手工覆盖场景）。禁止字典序 / 纯 mtime 选新。
    """
    if declared:
        name = os.path.basename(declared.strip())
        p = safe_path(name, DRAFT_NAME_RE, DRAFT_DIR)
        if p:
            return p
    candidates = []
    for p in glob.glob(os.path.join(DRAFT_DIR, "DRAFT_%s_*.md" % chapter)):
        m = DRAFT_VER_RE.match(os.path.basename(p))
        if m:
            key = (version_key(m.group(1)), os.stat(p).st_mtime)
        else:
            # 版本串不符合语义规范的文件：版本号排最低，mtime 兜底（不抢正常版本）
            key = ((0,), os.stat(p).st_mtime)
        candidates.append((key, p))
    if not candidates:
        return None
    return max(candidates, key=lambda c: c[0])[1]


def parse_review(path, name):
    with open(path, "r", encoding="utf-8") as f:
        text = f.read()

    pid = fw = std = ""
    m = ANCHOR_RE.search(text)
    if m:
        pid = (m.group(1) or "").strip()
        fw = (m.group(2) or "").strip()
        std = (m.group(3) or "").strip()
    anchor_match = (pid == INJECTED["projectId"]
                    and fw == INJECTED["frameworkVersion"]
                    and std == INJECTED["standardVersion"])

    secs = _split_sections(text)
    advice = _parse_rework_advice(secs.get("重做建议", ""))
    vm = VERDICT_RE.search(secs.get("判定", ""))
    verdict = vm.group(1).lower() if vm else "unknown"
    tm = TARGET_RE.search(secs.get("判定", ""))
    bm = BASIS_RE.search(secs.get("判定", ""))
    em = EXPORT_RE.search(secs.get("导出物", ""))
    rm = RETURN_RE.search(secs.get("回传索引", ""))

    chapter = CHAPTER_RE.search(name)
    chapter = chapter.group(1) if chapter else ""
    issues = _parse_issues(secs.get("问题清单", ""))
    draft_path = _resolve_draft_path(chapter, tm.group(1) if tm else "")
    draft_sections = _parse_draft_sections(draft_path) if draft_path else {}

    # 底稿片段回查：优先按「第 N 行」取原始上下文（真实 REVIEW 用行号定位），
    # 其次按「位置」节号回查分节正文，最后才标注无片段。
    for it in issues:
        if it["excerpt"]:
            it["excerptSource"] = "written"
            continue
        lm = LINE_REF_RE.search(it["location"]) or LINE_REF_RE.search(it["basis"] or "")
        if lm and draft_path:
            excerpt = _excerpt_by_line(draft_path, lm.group(1))
            if excerpt:
                it["excerpt"] = excerpt
                it["excerptSource"] = "line"
                continue
        loc = re.search(r'(\d+)\.(\d+)', it["location"])
        if loc and loc.group(0) in draft_sections:
            body = draft_sections[loc.group(0)]["body"]
            it["excerpt"] = (body[:220] + "…") if len(body) > 220 else body
            it["excerptSource"] = "auto"
        else:
            it["excerptSource"] = "none"

    levels = {k: 0 for k in LEVEL_LABELS}
    severities = {k: 0 for k in SEVERITY_ORDER}
    for it in issues:
        if it["level"] in levels:
            levels[it["level"]] += 1
        if it["severity"] in severities:
            severities[it["severity"]] += 1

    export_val = em.group(1).strip() if em else ""
    title_m = re.search(r'^#\s+(.+)$', text, re.MULTILINE)
    basis_full = bm.group(1).strip() if bm else ""
    basis_summary, basis_detail = _split_basis(basis_full)
    revision_table = _parse_revision_table(secs.get("判定", ""))
    glossary = _build_code_glossary()
    cross_items, cross_notes = _parse_cross(secs.get("跨章比对", ""))

    return {
        "name": name,
        "readonly": True,
        "chapterId": chapter,
        "title": title_m.group(1).strip() if title_m else name,
        "anchor": (text.split("\n")[0].strip()
                   if text.split("\n") and text.split("\n")[0].strip().startswith("PROJECT_ID")
                   else ""),
        "projectId": pid,
        "frameworkVersion": fw,
        "standardVersion": std,
        "anchorMatch": anchor_match,
        "injected": INJECTED,
        "mtime": os.stat(path).st_mtime,
        "verdict": verdict,
        "verdictBasis": basis_full,
        "verdictSummary": basis_summary,
        "verdictDetail": basis_detail,
        "basisHasProcess": len(basis_detail) > len(basis_summary) + 12,
        "revisionTable": revision_table,
        "codeGlossary": glossary,
        "target": tm.group(1).strip() if tm else "",
        "issues": issues,
        "counts": {"levels": levels, "severities": severities,
                   "total": len(issues)},
        "crossChapter": cross_items,
        "crossChapterNotes": cross_notes,
        "export": "" if (not export_val or export_val.startswith("无")) else export_val,
        "exportExists": bool(export_val and not export_val.startswith("无")
                             and os.path.isfile(os.path.join(CASE_DIR, export_val))),
        "returnIndex": rm.group(1).strip() if rm else "",
        "reworkAdvice": advice,
        "draftFile": os.path.basename(draft_path) if draft_path else "",
        "draftSections": {k: {"title": v["title"], "body": v["body"][:1200]}
                          for k, v in draft_sections.items()},
        "sectionsPresent": sorted(secs.keys()),
        "raw": text,
    }


def list_review_files():
    if not os.path.isdir(REVIEW_DIR):
        return []
    out = []
    for fn in sorted(os.listdir(REVIEW_DIR)):
        if not REVIEW_NAME_RE.match(fn):
            continue
        p = os.path.join(REVIEW_DIR, fn)
        try:
            model = parse_review(p, fn)
        except (OSError, UnicodeDecodeError) as e:  # noqa
            out.append({"name": fn, "error": str(e)})
            continue
        out.append({
            "name": fn,
            "chapterId": model["chapterId"],
            "verdict": model["verdict"],
            "anchorMatch": model["anchorMatch"],
            "issueCount": model["counts"]["total"],
            "blockingCount": model["counts"]["severities"].get("阻断", 0),
            "versionMatch": fn.endswith("_%s.md" % REVIEW_VERSION),
            "mtime": model["mtime"],
        })
    return out


# ---------------------------------------------------------------------------
# HTTP（只读：不注册任何写回路）
# ---------------------------------------------------------------------------

class Handler(BaseHTTPRequestHandler):
    def _send(self, code, obj):
        body = json.dumps(obj, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("Access-Control-Allow-Origin", "*")
        self.end_headers()
        self.wfile.write(body)

    def _send_file(self, path, ctype):
        with open(path, "rb") as f:
            body = f.read()
        self.send_response(200)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        up = urlparse(self.path)
        if up.path in ("/", "/index.html"):
            self._send_file(os.path.join(HERE, "static", "index.html"),
                            "text/html; charset=utf-8")
            return
        if up.path == "/api/health":
            # tool 字段供统一 launcher 精确识别本工具实例，防串台误杀。
            self._send(200, {"tool": "review", "readonly": True,
                             "port": self.server.server_port,
                             "pid": os.getpid(),
                             "case": CASE_ID, "injected": INJECTED,
                             "reviewVersion": REVIEW_VERSION})
            return
        if up.path == "/api/files":
            self._send(200, {"readonly": True, "injected": INJECTED,
                             "reviewDir": REVIEW_DIR, "files": list_review_files()})
            return
        if up.path == "/api/file":
            name = parse_qs(up.query).get("name", [""])[0]
            p = safe_path(name, REVIEW_NAME_RE, REVIEW_DIR)
            if not p:
                self._send(404, {"error": "文件名不合规或不存在（只读白名单）"})
                return
            self._send(200, parse_review(p, name))
            return
        if up.path == "/api/draft":
            name = parse_qs(up.query).get("name", [""])[0]
            p = safe_path(name, DRAFT_NAME_RE, DRAFT_DIR)
            if not p:
                self._send(404, {"error": "文件名不合规或不存在（只读白名单）"})
                return
            self._send(200, {"name": name, "readonly": True,
                             "sections": _parse_draft_sections(p)})
            return
        self._send(404, {"error": "not found"})

    def _reject_write(self):
        self._send(405, {"error": "只读查看器：不提供任何写回路，REVIEW 裁决不可在此修改",
                         "readonly": True})

    def do_POST(self):
        self._reject_write()

    def do_PUT(self):
        self._reject_write()

    def do_DELETE(self):
        self._reject_write()

    def log_message(self, fmt, *args):
        sys.stderr.write("[review-viewer] %s\n" % (fmt % args))


def main():
    if not os.path.isdir(REVIEW_DIR):
        print("提示：未找到 04_审核 目录：%s（审阅器仍启动，等待首章 REVIEW 落盘）" % REVIEW_DIR)
    port = find_free_port(PORT)
    server = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    print("Review-viewer (READ ONLY) running on http://127.0.0.1:%d" % port)
    print("Case:", CASE_DIR)
    print("Injected anchor:", INJECTED)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        server.shutdown()


if __name__ == "__main__":
    main()
