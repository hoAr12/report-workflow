#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
底稿审阅 / 编辑器 —— 后端服务（Python 标准库，无任何第三方依赖）

端口默认 8791（避开 framework-editor 8789 / fact-editor 8790）。提供对「③ 报告撰写 skill」
产物 DRAFT_{章ID}_v{N}.md 的可视化审阅与人工编辑，作为撰写环节 checkpoint 的审阅载体。

每个 DRAFT_{章ID}_v{N}.md = 单章底稿（章上下文来自文件名，文件内无 ## chN 章块）。
文件内结构：
  首行  锚定四元组 PROJECT_ID=… ; FRAMEWORK_VERSION=… ; STANDARD_VERSION=… ; FACT_VERSION=…
  其下  章定位 blockquote（可选）
  其后  ### N.M 名称 分节，每节含 正文 + 覆盖率 + 本节判据 + 本节关键数字

解析 / 写回契约严格对齐 draft_schema.md 与 check_draft_fields.py：
  - 锚定四元组（含 FACT_VERSION）必须首行（C-01 / C-01b）
  - ### N.M 逐字=框架（C-03，按章比对）
  - 覆盖率 M/N、判据≥5 字、关键数字结构化（C-04/06/12）
  - DP 引用须能在 FACT 中检索到（断链检测）

锚定核对（硬性）：启动后 GET /api/file 返回 projectId/frameworkVersion/standardVersion 与
注入四元组（--case / --framework-version / --standard-version / --fact-version）的逐项一致性 anchorMatch。
注意：FACT_VERSION 不参与 anchorMatch 身份核对（属数据版本维度）；断链对照的事实包版本按优先级解析：
命令行 --fact-version > 底稿声明 FACT_VERSION（锚定四元组第 4 项）> 目录内最新 FACT 版本（兜底安全网）。
端口跨项目复用是串台唯一风险，这是编辑器侧唯一的防串台手段。

写回原则（照搬 fact-editor 已验证范式）：
  - 未改动的节：用原始字节原样回写（字符串精确替换，diff 最小、幂等）
  - 改动节：仅重写该节内部 4 个可编辑字段（正文/覆盖率/判据/关键数字），其余字节保留
  - normalize=1（默认关闭）：把全文件各节重写为规范字段顺序（覆盖率→判据→关键数字），
    不改取值、不删节、不动三元组

安全三件套：
  - 保存前自动备份至 03_底稿/.backups/
  - mtime 冲突 → 409 拒绝（绝不覆盖外部已改的文件）
  - 保存即跑 check_draft_fields.py + brain/scripts/compliance_check.py --stage draft 形式校验
"""

import os
import re
import sys
import json
import socket
import shutil
import subprocess
import datetime
import argparse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse, parse_qs

# ----------------------------------------------------------------------------
# 路径
# ----------------------------------------------------------------------------
HERE = os.path.dirname(os.path.abspath(__file__))
# write/scripts/draft-editor -> 上三级到项目根（与 framework/fact editor 同构）
PROJECT_ROOT = os.path.abspath(os.path.join(HERE, "..", "..", ".."))
COMPLIANCE = os.path.join(PROJECT_ROOT, "brain", "scripts", "compliance_check.py")
LOCAL_CHECK = os.path.join(PROJECT_ROOT, "write", "scripts", "check_draft_fields.py")

PORT = 8791
DRAFT_VERSION_DEFAULT = ""   # 空 = 未显式传 --draft-version 时按章扫目录取版本号语义最大者（R2）

# ----------------------------------------------------------------------------
# 版本号语义比较（跨 skill 统一规则：点分数字段逐位数值比较）
#   v1.10 > v1.9；v2 > v1.10；禁止字典序/字符串 max()
#   与 brain 参考实现逐字一致（2026-11-19 五份 version_key 已统一，不再照抄 collect）。
# ----------------------------------------------------------------------------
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
    name_re 须含一个捕获组取其版本串（如 r'FRAMEWORK_(v[0-9.]+)\\.md'）。"""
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


# ----------------------------------------------------------------------------
# 正则
# ----------------------------------------------------------------------------
ANCHOR_RE = re.compile(
    r'PROJECT_ID\s*=\s*([^;\n]+).*?'
    r'FRAMEWORK_VERSION\s*=\s*([^;\n]+).*?'
    r'STANDARD_VERSION\s*=\s*([^;\n]+)'
    r'(?:.*?FACT_VERSION\s*=\s*([^;\n]+))?', re.DOTALL)
SECTION_TITLE_RE = re.compile(r'^#{3}\s+(\d+)\.(\d+)\s+(.+?)\s*$')
COVERAGE_RE = re.compile(r'覆盖率\s*[:：]\s*(\d+)\s*/\s*(\d+)')
VERDICT_RE = re.compile(r'判据\s*[:：]\s*(.+)')
KEYNUM_HEAD_RE = re.compile(r'^\s*本节关键数字\s*[:：]\s*$')
TRACE_HEAD_RE = re.compile(r'^\s*数据溯源\s*[:：]\s*$')
MISSING_DATA_RE = re.compile(r'\[\*\]')
EMOJI_RANGES = [
    (0x1F300, 0x1F9FF), (0x2600, 0x26FF), (0x2700, 0x27BF),
    (0x231A, 0x231B), (0x23E9, 0x23F3), (0x23F8, 0x23FA),
    (0x24C2, 0x24C2), (0x25AA, 0x25AB), (0x25B6, 0x25B6),
    (0x25C0, 0x25C0), (0x25FB, 0x25FE), (0x2614, 0x2615),
    (0x2617, 0x2617), (0x2619, 0x2619), (0x261A, 0x261F),
    (0x2620, 0x2623), (0x2624, 0x2625), (0x2626, 0x2626),
    (0x262A, 0x262F), (0x2638, 0x263A), (0x2640, 0x2653),
    (0x265F, 0x2660), (0x2661, 0x2665), (0x2668, 0x2668),
    (0x2669, 0x267F), (0x2690, 0x269C), (0x26A0, 0x2B55),
    (0x2B50, 0x2B55), (0x3030, 0x303D), (0x3297, 0x3299), (0xFE0F, 0xFE0F),
]
FORBIDDEN_TAGS = ['【核心观点】', '【论据支撑】', '【结论摘要】']
RHETORICAL_PATTERNS = [
    r'难道[^？\n]*[吗么]？', r'[是否]真的[^？\n]*[吗么]？', r'[不没]是[吗么]？',
    r'怎么[能会]够[^？\n]*？', r'[难莫]道[^？\n]*[吗么]？',
]
DP_ID_RE = re.compile(r'(DP|A|补充)-ch(\d+)-(\d+)-(\d+)(?:-(\d+))?')
CH_RE = re.compile(r'(ch\d+)')


def _count_emoji(text):
    return sum(1 for ch in text
               if any(s <= ord(ch) <= e for s, e in EMOJI_RANGES))


# ----------------------------------------------------------------------------
# 参数
# ----------------------------------------------------------------------------
def parse_args():
    ap = argparse.ArgumentParser(description="底稿审阅 / 编辑器")
    ap.add_argument("--case", default="",
                    help="案例目录名（位于 <PROJECT_ROOT>/cases/<case>）或绝对路径")
    ap.add_argument("--port", type=int, default=PORT, help="监听端口（默认 8791，占用时顺序换端口）")
    ap.add_argument("--framework-version", default="",
                    help="框架文件名后缀 FRAMEWORK_<version>.md（默认运行时扫描 01_框架/ 取版本号语义最大者）")
    ap.add_argument("--draft-version", default=DRAFT_VERSION_DEFAULT,
                    help="底稿全局版本 DRAFT_{章ID}_<version>.md；不传则按章取目录内版本号语义最大者（可被 --draft-versions 覆盖）")
    ap.add_argument("--draft-versions", default="",
                    help="逐章版本映射，格式 'ch1=v3,ch2=v2,...'；显式指定的版本缺失即跳过该章并报错，禁止回退旧稿；未列出的章沿用 --draft-version，未传则按章取最新")
    ap.add_argument("--fact-version", default="",
                    help="事实包文件名后缀 FACT_{章ID}_<version>.md（不传时按底稿声明 FACT_VERSION > 目录内最新解析，与 draft-version 独立）")
    ap.add_argument("--standard-version", default="v1",
                    help="标准版本号（注入三元组 STANDARD_VERSION）")
    return ap.parse_args()


ARGS = parse_args()
CASE_ID = ARGS.case
# --case 既可为目录名也可为绝对路径
if os.path.isdir(ARGS.case):
    CASE_DIR = os.path.abspath(ARGS.case)
else:
    CASE_DIR = os.path.join(PROJECT_ROOT, "cases", ARGS.case)
DRAFT_DIR = os.path.join(CASE_DIR, "03_底稿")
FACT_DIR = os.path.join(CASE_DIR, "02_事实包")
# framework 版本：显式传参优先；未传则运行时扫描 01_框架/ 取版本号语义最大者（默认读最新版）
FRAMEWORK_VERSION = ARGS.framework_version or scan_latest_version(
    os.path.join(CASE_DIR, "01_框架"), r'FRAMEWORK_(v[0-9.]+)\.md') or "v1.0"
DRAFT_VERSION = ARGS.draft_version
STANDARD_VERSION = ARGS.standard_version


def parse_version_map(spec):
    """解析 --draft-versions 的 'ch1=v3,ch2=v2' 形式；返回 (映射, 错误列表)。
    与 audit/scripts/export_report.py 的实现逐字一致，保持跨脚本同一语义。"""
    mapping, errors = {}, []
    if not spec or not spec.strip():
        return mapping, errors
    for raw in spec.split(","):
        item = raw.strip()
        if not item:
            continue
        if "=" not in item:
            errors.append("--draft-versions 项格式错误（缺少 =）：%s" % item)
            continue
        ch, ver = item.split("=", 1)
        ch, ver = ch.strip(), ver.strip()
        if not re.match(r'^ch\d+$', ch):
            errors.append("--draft-versions 章ID格式错误：%s" % ch)
            continue
        if not re.match(r'^v\d+(?:\.\d+)?$', ver):
            errors.append("--draft-versions 版本格式错误：%s=%s" % (ch, ver))
            continue
        if ch in mapping:
            errors.append("--draft-versions 章ID重复指定：%s" % ch)
            continue
        mapping[ch] = ver
    return mapping, errors


DRAFT_VERSION_MAP, VERSION_MAP_ERRORS = parse_version_map(ARGS.draft_versions)
FRAMEWORK = os.path.join(CASE_DIR, "01_框架", "FRAMEWORK_%s.md" % FRAMEWORK_VERSION)
BACKUP_DIR = os.path.join(DRAFT_DIR, ".backups")
PORT = ARGS.port

# 注入三元组（与 SKILL §六 锚定核对对应）
INJECTED = {
    "projectId": CASE_ID,
    "frameworkVersion": FRAMEWORK_VERSION,
    "standardVersion": STANDARD_VERSION,
}


# ----------------------------------------------------------------------------
# 端口探测（顺序换端口，不 kill、不复用）
# ----------------------------------------------------------------------------
def find_free_port(start):
    p = start
    for _ in range(20):
        s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        try:
            # 与 review-viewer 同修正：探测 socket 设 SO_REUSEADDR，避免把
            # 上次实例关闭后的 TIME_WAIT 端口误判为「仍占用」而持续漂移。
            # 真正 LISTEN 的端口 bind 仍失败，不复用纪律不变。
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


# ----------------------------------------------------------------------------
# 解析
# ----------------------------------------------------------------------------
def list_draft_files():
    """列出 tab：每章只取一份底稿。

    版本优先级（2026-12-02 统一，见 brain/references/version_rules.md R2/R6）：
      --draft-versions 显式映射（缺失即报错，禁止回退）
        > 显式 --draft-version（全局锁定）
        > 该章目录内版本号语义最大者（默认；mtime 仅同版本兜底）
    """
    if not os.path.isdir(DRAFT_DIR):
        return []
    by_chapter = {}
    for fn in sorted(os.listdir(DRAFT_DIR)):
        m = re.match(r'^DRAFT_(ch\d+)_(v[0-9.]+)\.md$', fn)
        if m:
            by_chapter.setdefault(m.group(1), []).append((m.group(2), fn))

    out, seen_chapters = [], set()
    for ch in sorted(by_chapter):
        cands = by_chapter[ch]
        if ch in DRAFT_VERSION_MAP:
            want = DRAFT_VERSION_MAP[ch]
            matched = [fn for ver, fn in cands if ver == want]
            if not matched:
                continue   # 循环末统一报错，不静默拿旧稿冒充终稿
            fn = matched[0]
        elif DRAFT_VERSION:
            matched = [fn for ver, fn in cands if ver == DRAFT_VERSION]
            if not matched:
                continue   # 显式全局版本缺失：旧行为跳过，不回退
            fn = matched[0]
        else:
            # 默认：按版本号语义比较取最大（v1.10 > v1.9），mtime 仅同版本兜底
            fn = max(cands, key=lambda pair: (version_key(pair[0]),
                                              os.stat(os.path.join(DRAFT_DIR, pair[1])).st_mtime))[1]
        p = os.path.join(DRAFT_DIR, fn)
        model = parse_file(p, fn)
        seen_chapters.add(ch)
        out.append({
            "name": fn,
            "chapterId": model["chapterId"],
            "mtime": os.stat(p).st_mtime,
            "readonly": False,
            "anchorMatch": model["anchorMatch"],
            "secCount": len(model["sections"]),
        })
    # 显式映射的章若未出现在列表，记录缺失（不静默拿旧稿冒充终稿）
    for ch, ver in sorted(DRAFT_VERSION_MAP.items()):
        if ch not in seen_chapters:
            VERSION_MAP_ERRORS.append(
                "%s 指定版本 %s，但 DRAFT_%s_%s.md 不存在；禁止回退旧稿" % (ch, ver, ch, ver))
    return out


def _split_trace(body_lines):
    """从 body 行序列抽取「数据溯源:」块；返回 (trace_lines, clean_body_lines)。
    溯源块：以 '数据溯源:' 开头，其后连续的 '- ' 行为溯源条目，遇首个空行或
    非 '- ' 非空行结束。抽出的 trace 不进叙事正文，供机器断链检测与可追溯。"""
    trace = []
    clean = []
    in_trace = False
    for ln in body_lines:
        if TRACE_HEAD_RE.match(ln):
            in_trace = True
            continue
        if in_trace:
            if ln.strip().startswith("- "):
                # 保留 "- " 前缀，使可溯源块与原始文件/序列化格式一致，保证 round-trip 不丢块。
                trace.append(ln.strip())
            else:
                in_trace = False
                clean.append(ln)
        else:
            clean.append(ln)
    return trace, clean


def parse_file(path, name):
    with open(path, "r", encoding="utf-8") as f:
        text = f.read()
    mtime = os.stat(path).st_mtime
    lines = text.split("\n")

    # 首行三元组
    anchor = ""
    pid = fw = std = ""
    m = ANCHOR_RE.search(text)
    factv_decl = ""
    if m:
        g = m.groups()
        pid = (g[0] or "").strip()
        fw = (g[1] or "").strip()
        std = (g[2] or "").strip()
        factv_decl = (g[3] or "").strip()
    factv_resolved = _resolve_fact_version(name, factv_decl)
    if lines and lines[0].strip().startswith("PROJECT_ID"):
        anchor = lines[0].rstrip()

    anchor_match = bool(
        pid == INJECTED["projectId"]
        and fw == INJECTED["frameworkVersion"]
        and std == INJECTED["standardVersion"]
    )

    # 章定位等头部：first ### 之前
    first_sec = None
    for i, line in enumerate(lines):
        if line.startswith("### "):
            first_sec = i
            break
    head_raw = "\n".join(lines[:first_sec]) if first_sec is not None else text

    # 章节分块
    sec_blocks = []
    if first_sec is not None:
        cur = None
        for line in lines[first_sec:]:
            if line.startswith("### "):
                if cur is not None:
                    sec_blocks.append(cur)
                cur = [line]
            else:
                if cur is None:
                    cur = [line]
                else:
                    cur.append(line)
        if cur is not None:
            sec_blocks.append(cur)

    sections = []
    for block in sec_blocks:
        title_line = block[0]
        sm = SECTION_TITLE_RE.match(title_line)
        if not sm:
            # 非标准标题行，跳过（保真：不解析）
            continue
        sec_id = "%s.%s" % (sm.group(1), sm.group(2))
        title = sm.group(3).strip()
        rest = block[1:]
        footer_idx = len(rest)
        for j, line in enumerate(rest):
            if line.strip().startswith("覆盖率"):
                footer_idx = j
                break
        body_lines = rest[:footer_idx]
        footer_lines = rest[footer_idx:]
        # 抽取数据溯源块（位于 body 内、覆盖率之前），不混入叙事正文
        trace_lines, body_lines = _split_trace(body_lines)
        body = "\n".join(body_lines)
        trace = "\n".join(trace_lines)

        cov = None
        cm = COVERAGE_RE.search("\n".join(footer_lines))
        if cm:
            cov = "%s/%s" % (cm.group(1), cm.group(2))
        verdict = ""
        vm = VERDICT_RE.search("\n".join(footer_lines))
        if vm:
            verdict = vm.group(1).strip()

        keynums = []
        in_kn = False
        for line in footer_lines:
            if KEYNUM_HEAD_RE.match(line):
                in_kn = True
                continue
            if in_kn:
                if line.strip().startswith("- "):
                    # 保留 "- " 前缀，使关键数字块与原始文件/序列化格式一致，保证 round-trip 不丢块（同 _split_trace 对溯源块的处理）。
                    keynums.append(line.strip())
                elif line.strip() == "":
                    continue
                else:
                    # 关键数字块结束（遇到非 - 非空行，理论上不会，因 footer 在节尾）
                    in_kn = False

        # 原始字节（用于未改节原样回写）
        raw = "\n".join(block)

        # 即时校验（在后端算一次，前端再叠加 DP 断链）
        title_match = _title_match(title_line, sec_id)
        cov_ok = _cov_ok(cov)
        verdict_ok = len(verdict.strip()) >= 5
        # 关键数字即时校验：仅校验「已填写行的格式」（key/value/unit/caliber 四件齐全）。
        # 空块不判失败——权威机判 C-12 只查「全文件级存在性」（check_draft_fields.py）
        # 或「回传文件 KEY_NUMBERS 字段」（compliance_check.py），均不要求逐节必填。
        # 逐节空块仅作软提示（前端 na 灰态），避免与权威 PASS 矛盾的误红。
        kn_ok = all(
            all(_kn_has(kn_line, k) for k in ("key", "value", "unit", "caliber"))
            for kn_line in keynums
        ) if keynums else True
        # 数据溯源块即时校验：每条非空行须含 DP 编号且含「来源=」
        trace_ok = all(
            (re.search(r'DP-ch\d+-\d+-\d+', t) and "来源=" in t)
            for t in trace.split("\n") if t.strip()
        )

        sections.append({
            "secId": sec_id,
            "title": title,
            "titleLine": title_line,
            "body": body,
            "trace": trace,
            "coverage": cov or "",
            "verdict": verdict,
            "keynums": "\n".join(keynums),
            "raw": raw,
            "titleMatch": title_match,
            "covOk": cov_ok,
            "verdictOk": verdict_ok,
            "keynumsOk": kn_ok,
            "traceOk": trace_ok,
            "dpBroken": [],
        })

    # DP 断链（对照 FACT）
    fact_path = os.path.join(FACT_DIR, "FACT_%s_%s.md" % (_chapter_of(name), factv_resolved))
    fact_ids = set()
    if os.path.exists(fact_path):
        with open(fact_path, "r", encoding="utf-8") as f:
            fact_text = f.read()
        fact_ids = set(m.group(0) for m in DP_ID_RE.finditer(fact_text))
    own_ch = _chapter_of(name)
    for sec in sections:
        text_all = sec["body"] + "\n" + sec.get("trace", "")
        refs = set(re.findall(r'DP-ch\d+-\d+-\d+', text_all))
        broken = []
        for r in sorted(refs):
            if r in fact_ids:
                continue
            # 跨章 P7→DP-chX-* 引用（X≠本章）对照源章 FACT，不误报断链
            mr = re.match(r'DP-(ch\d+)-', r)
            rch = mr.group(1) if mr else ''
            if rch and rch != own_ch and re.search(r'P7\s*→\s*' + re.escape(r), text_all):
                sv = _latest_fact_version(rch)
                sp = os.path.join(FACT_DIR, "FACT_%s_%s.md" % (rch, sv)) if sv else ""
                if sp and os.path.exists(sp):
                    with open(sp, "r", encoding="utf-8") as f:
                        if r in set(m.group(0) for m in DP_ID_RE.finditer(f.read())):
                            continue
                else:
                    continue
            broken.append(r)
        sec["dpBroken"] = sorted(broken)

    chapter_id = _chapter_of(name)
    return {
        "name": name,
        "anchor": anchor,
        "projectId": pid,
        "frameworkVersion": fw,
        "standardVersion": std,
        "anchorMatch": anchor_match,
        "mtime": mtime,
        "head": head_raw,
        "chapterId": chapter_id,
        "factVersion": factv_resolved,
        "sections": sections,
    }


def _chapter_of(name):
    m = CH_RE.search(name)
    return m.group(1) if m else ""


def _latest_fact_version(chapter):
    """目录内最新 FACT 版本（兜底安全网：即使底稿漏声明 FACT_VERSION 也读最新事实包，而非同名旧版）。
    按版本号语义比较取最大（v1.10 > v1.9），禁止字符串 max()；目录无 FACT 时返回空串（按缺失处理，
    不再伪装成某个底稿版本）。"""
    return scan_latest_version(FACT_DIR, r'FACT_%s_(v[0-9.]+)\.md' % re.escape(chapter)) or ""


FACT_VER_RE = re.compile(r'FACT_VERSION\s*=\s*([^;\n]+)')


def _extract_declared_fact_version(path):
    """从底稿首行锚定四元组提取声明的 FACT_VERSION（无则返回 ''）。"""
    try:
        with open(path, 'r', encoding='utf-8') as f:
            head = f.read(2048)
    except OSError:
        return ''
    m = FACT_VER_RE.search(head)
    return m.group(1).strip() if m else ''


def _resolve_fact_version(name, declared):
    """fact 版本解析优先级：命令行 --fact-version > 底稿声明 FACT_VERSION（须对应文件存在）> 目录最新 FACT 版本。
    声明值仅当对应 FACT 文件确实存在才采纳——否则回退最新，避免「声明了错误版本」导致全量断链误报。"""
    chapter = _chapter_of(name)
    if ARGS.fact_version:
        return ARGS.fact_version
    if declared:
        cand = os.path.join(FACT_DIR, "FACT_%s_%s.md" % (chapter, declared))
        if os.path.exists(cand):
            return declared
    return _latest_fact_version(chapter)


def _title_match(title_line, sec_id):
    if not os.path.exists(FRAMEWORK):
        return None
    with open(FRAMEWORK, "r", encoding="utf-8") as f:
        fw_text = f.read()
    # 按章比对；三级标题逐字一致 = 比较 `### ` 之后的完整标题（含 N.M 编号）
    chapter = _chapter_of_secid(sec_id)
    blocks = re.split(r'^##\s+', fw_text, flags=re.MULTILINE)[1:]
    fw_titles = None
    for block in blocks:
        mm = re.match(r'(ch\d+)', block.strip())
        if mm and mm.group(1) == chapter:
            fw_titles = set(re.findall(r'^#{3}\s+(.+?)\s*$', block, re.MULTILINE))
            break
    if fw_titles is None:
        fw_titles = set(re.findall(r'^#{3}\s+(.+?)\s*$', fw_text, re.MULTILINE))
    if not fw_titles:
        return None
    # DRAFT 标题完整文本（含 N.M 编号），与框架逐字比对（C-03）
    title_text = title_line[4:].strip() if title_line.startswith("### ") else title_line.strip()
    return title_text in fw_titles


def _chapter_of_secid(sec_id):
    return "ch" + sec_id.split(".")[0]


def _cov_ok(cov):
    if not cov:
        return False
    m = re.match(r'(\d+)/(\d+)', cov)
    if not m:
        return False
    return int(m.group(1)) <= int(m.group(2))


def _kn_has(kn_line, key):
    return re.search(r'%s\s*=' % re.escape(key), kn_line) is not None


# ----------------------------------------------------------------------------
# 写回
# ----------------------------------------------------------------------------
def serialize(original_text, sections, edits):
    """edits: {secId: {body, coverage, verdict, keynums}} 仅含改动节。
    仅改动节定点替换（未改节字节原样保留，diff 最小、幂等）。
    normalize 由 _serialize_normalize 单独处理。"""
    text = original_text
    # 从后往前替换，避免偏移影响前文
    for sec in reversed(sections):
        e = edits.get(sec["secId"])
        if not e:
            continue
        new_block = _rebuild_section(sec, e)
        text = text.replace(sec["raw"], new_block, 1)
    return text


def _rebuild_section(sec, e):
    body = e["body"]
    cov = e["coverage"]
    verdict = e["verdict"]
    kn = e["keynums"]
    trace = e.get("trace", "")
    parts = [sec["titleLine"], body.rstrip("\n")]
    if trace.strip():
        parts += ["", "数据溯源:", trace.rstrip("\n")]
    parts += ["", "覆盖率: " + cov, "本节判据: " + verdict, "本节关键数字:"]
    if kn.strip():
        parts.append(kn.rstrip("\n"))
    parts.append("")
    return "\n".join(parts)


def _serialize_normalize(original_text, head, sections, edits):
    """整文件按节规范化重建（仅 normalize=1 时调用）。"""
    out = head
    if out and not out.endswith("\n"):
        out += "\n"
    for sec in sections:
        e = edits.get(sec["secId"])
        body = e["body"] if e else sec["body"]
        cov = e["coverage"] if e else sec["coverage"]
        verdict = e["verdict"] if e else sec["verdict"]
        kn = e["keynums"] if e else sec["keynums"]
        trace = e["trace"] if (e and "trace" in e) else sec.get("trace", "")
        parts = [sec["titleLine"], body.rstrip("\n")]
        if trace.strip():
            parts += ["", "数据溯源:", trace.rstrip("\n")]
        parts += ["", "覆盖率: " + cov, "本节判据: " + verdict, "本节关键数字:"]
        if kn.strip():
            parts.append(kn.rstrip("\n"))
        parts.append("")
        out += "\n".join(parts)
    if not out.endswith("\n"):
        out += "\n"
    return out


# ----------------------------------------------------------------------------
# 合规检查
# ----------------------------------------------------------------------------
def run_checks(name, path):
    res = {"lcheck": None, "ccheck": None}
    try:
        cmd = [sys.executable, LOCAL_CHECK, "--file", path]
        if os.path.exists(FRAMEWORK):
            cmd += ["--framework", FRAMEWORK]
        factv = _resolve_fact_version(name, _extract_declared_fact_version(path))
        fact_path = os.path.join(FACT_DIR, "FACT_%s_%s.md" % (_chapter_of(name), factv))
        if os.path.exists(fact_path):
            cmd += ["--fact", fact_path]
        cmd += ["--json"]
        p = subprocess.run(cmd, capture_output=True, text=True, timeout=60)
        try:
            res["lcheck"] = {"pass": p.returncode == 0, "issues": json.loads(p.stdout).get("issues", [])}
        except Exception:
            res["lcheck"] = {"pass": p.returncode == 0, "issues": p.stdout.strip().splitlines()}
    except Exception as e:  # noqa
        res["lcheck"] = {"pass": None, "issues": ["本地自检运行失败：%s" % e]}

    try:
        cmd = [sys.executable, COMPLIANCE, "--stage", "draft",
               "--file", path, "--project-id", CASE_ID or "x",
               "--framework-version", FRAMEWORK_VERSION,
               "--standard-version", STANDARD_VERSION]
        if os.path.exists(FRAMEWORK):
            cmd += ["--framework", FRAMEWORK]
        p = subprocess.run(cmd, capture_output=True, text=True, timeout=60)
        res["ccheck"] = {"exit": p.returncode, "passed": p.returncode == 0,
                         "output": (p.stdout + p.stderr).strip()}
    except Exception as e:  # noqa
        res["ccheck"] = {"exit": -1, "passed": False, "output": str(e)}
    return res


# ----------------------------------------------------------------------------
# HTTP
# ----------------------------------------------------------------------------
class Handler(BaseHTTPRequestHandler):
    def _send(self, code, obj, ctype="application/json; charset=utf-8"):
        body = json.dumps(obj, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Access-Control-Allow-Origin", "*")
        self.end_headers()
        self.wfile.write(body)

    def _send_file(self, path, ctype):
        with open(path, "rb") as f:
            body = f.read()
        self.send_response(200)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _draft_path(self, name):
        return os.path.join(self.server.draft_dir, name)

    def do_GET(self):
        up = urlparse(self.path)
        if up.path in ("/", "/index.html"):
            self._send_file(os.path.join(HERE, "static", "index.html"),
                            "text/html; charset=utf-8")
            return
        if up.path == "/api/health":
            # 统一 launcher 深自检用：tool/case/readonly/port 精确识别本实例，防串台误杀。
            self._send(200, {"tool": "draft", "readonly": False,
                             "port": self.server.server_port,
                             "pid": os.getpid(),
                             "case": os.path.basename(os.path.normpath(CASE_ID)),
                             "files": len(list_draft_files())})
            return
        if up.path == "/api/files":
            self._send(200, list_draft_files())
            return
        if up.path == "/api/file":
            qs = parse_qs(up.query)
            name = qs.get("name", [""])[0]
            p = self._draft_path(name)
            if not name or not os.path.exists(p):
                self._send(404, {"error": "no such file"})
                return
            model = parse_file(p, name)
            self._send(200, model)
            return
        if up.path == "/api/validate":
            qs = parse_qs(up.query)
            name = qs.get("name", [""])[0]
            p = self._draft_path(name)
            if not name or not os.path.exists(p):
                self._send(404, {"error": "no such file"})
                return
            res = run_checks(name, p)
            self._send(200, res)
            return
        self._send(404, {"error": "not found"})

    def do_POST(self):
        up = urlparse(self.path)
        length = int(self.headers.get("Content-Length", 0))
        raw = self.rfile.read(length).decode("utf-8")
        try:
            payload = json.loads(raw)
        except Exception as e:  # noqa
            self._send(400, {"ok": False, "error": "bad json: %s" % e})
            return

        if up.path == "/api/save":
            self._handle_save(payload)
        elif up.path == "/api/diff":
            self._handle_diff(payload)
        else:
            self._send(404, {"ok": False, "error": "not found"})

    def _handle_diff(self, payload):
        name = payload.get("name")
        p = self._draft_path(name)
        if not name or not os.path.exists(p):
            self._send(404, {"error": "no such file"})
            return
        with open(p, "r", encoding="utf-8") as f:
            orig = f.read()
        model = parse_file(p, name)
        edits, normalize = _unpack(payload)
        new = serialize(orig, model["sections"], edits)
        if normalize:
            new = _serialize_normalize(orig, model["head"], model["sections"], edits)
        import difflib
        diff = list(difflib.unified_diff(orig.split("\n"), new.split("\n"), lineterm=""))
        self._send(200, {"diff": diff, "newText": new})

    def _handle_save(self, payload):
        name = payload.get("name")
        client_mtime = payload.get("mtime")
        p = self._draft_path(name)
        if not name or not os.path.exists(p):
            self._send(404, {"ok": False, "error": "no such file"})
            return
        disk_mtime = os.stat(p).st_mtime
        if client_mtime is not None and abs(disk_mtime - float(client_mtime)) > 0.5:
            self._send(409, {"ok": False,
                             "error": "文件已被外部修改，请重新加载后再保存",
                             "disk_mtime": disk_mtime})
            return

        edits, normalize = _unpack(payload)
        if not edits and not normalize:
            self._send(400, {"ok": False, "error": "没有改动"})
            return

        with open(p, "r", encoding="utf-8") as f:
            original = f.read()
        model = parse_file(p, name)

        if normalize:
            new_text = _serialize_normalize(original, model["head"], model["sections"], edits)
        else:
            new_text = serialize(original, model["sections"], edits)

        # 备份
        os.makedirs(BACKUP_DIR, exist_ok=True)
        ts = datetime.datetime.now().strftime("%Y%m%d-%H%M%S")
        bak = os.path.join(BACKUP_DIR, "%s.bak-%s" % (name, ts))
        shutil.copy2(p, bak)

        try:
            with open(p, "w", encoding="utf-8") as f:
                f.write(new_text)
        except Exception as e:  # noqa
            self._send(500, {"ok": False, "error": "写盘失败，原文件未动：%s" % e})
            return

        m = parse_file(p, name)
        checks = run_checks(name, p)
        self._send(200, {
            "ok": True, "backup": bak,
            "anchorMatch": m["anchorMatch"],
            "normalized": normalize,
            "checks": checks,
        })


def _unpack(payload):
    edits = {}
    for s in payload.get("sections", []):
        if s.get("changed"):
            edits[s["secId"]] = {
                "body": s.get("body", ""),
                "trace": s.get("trace", ""),
                "coverage": s.get("coverage", ""),
                "verdict": s.get("verdict", ""),
                "keynums": s.get("keynums", ""),
            }
    normalize = bool(payload.get("normalize", False))
    return edits, normalize


def main():
    if not os.path.isdir(DRAFT_DIR):
        print("错误：未找到 03_底稿 目录：%s" % DRAFT_DIR)
        print("请通过 --case 指定包含 03_底稿/ 的案例根目录。")
        sys.exit(2)

    port = find_free_port(PORT)
    server = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    server.draft_dir = DRAFT_DIR
    print("Draft-editor running on http://127.0.0.1:%d" % port)
    print("Draft dir:", DRAFT_DIR)
    print("Injected anchor:", INJECTED)
    if DRAFT_VERSION_MAP:
        print("Draft version map:", DRAFT_VERSION_MAP,
              "(未列出的章：%s)" % (DRAFT_VERSION or "按章取目录语义最新"))
    # 先跑一次列表解析以触发显式版本缺失诊断；缺失即拒绝启动，禁止拿旧稿冒充终稿
    list_draft_files()
    if VERSION_MAP_ERRORS:
        for err in VERSION_MAP_ERRORS:
            print("错误：%s" % err)
        sys.exit(2)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        server.shutdown()


if __name__ == "__main__":
    main()
