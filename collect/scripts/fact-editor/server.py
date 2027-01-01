#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
事实包审阅/编辑器 —— 后端服务（Python 标准库，无任何第三方依赖）

端口默认 8790（可用 --port 覆盖）；不传 --port 时占用则顺序顺延取空闲端口（不杀占用进程），显式传 --port 才清理本端口旧实例。--case 必填，不得依赖历史默认值。
版本默认取目录内版本号最大者（--framework-version / --fact-version 可显式覆盖）。提供：
  GET  /                    静态首页
  GET  /api/files           列出 6 个 fact 文件（name / mtime / readonly / coverage）
  GET  /api/file?name=chN   解析为结构化 JSON（items + meta）
  POST /api/save            应用编辑、备份、mtime 冲突检测、九字段白名单、写盘、跑合规
  GET  /api/diff?name=chN   预览（可选，前端亦可在本地算 diff）

解析层兼容 4 种写法：
  1) 多行块（ch1/ch3）：DP- 独占一行，其后逐行 `字段: 值`，块间空行分隔
  2) 单行管道（ch2/ch4/ch6）：`DP- | 指标:… | 形态:… | …`
  3) 管道 + 缩写字段名（ch2）：`来源:` / `采集:`
  4) 无结构化数据（ch5）：全是 P7 引用文本，无 DP 块

写回层核心原则：未编辑节点原样回写（逐字节一致）；编辑节点采用「片段内定点替换」，
仅把改动字段的值在其原始 segment 内替换，其余字节（分隔符、字段名写法、尾部空白）原样保留，
从而做到 diff 最小、回写幂等。新增字段（如来源链接）追加到行尾/块尾，按规范名回写。

可选的 normalize 开关（normalize=1）：开启后把所有数据点重写为「规范九字段格式」——
规范全称（如 来源(Tier) / 采集日期）+ 固定字段顺序 + 管道排版，原文件排版（多行块、缩写字段名）
会被统一改写。此开关默认关闭（保持原布局），用于回写期主动统一格式。
"""

import os
import argparse
import re
import json
import shutil
import subprocess
import socket
import sys
import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse, parse_qs

# ----------------------------------------------------------------------------
# 版本号语义比较（跨 skill 统一规则：点分数字段逐位数值比较）
#   v1.10 > v1.9；v2 > v1.10；禁止字典序/字符串 max()
#   与 brain 参考实现逐字一致（2026-11-19 五份 version_key 已统一）。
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
# 路径
# ----------------------------------------------------------------------------
HERE = os.path.dirname(os.path.abspath(__file__))
# collect/scripts/fact-editor -> 上三级到项目根
PROJECT_ROOT = os.path.abspath(os.path.join(HERE, "..", "..", ".."))     # .../报告生成工作流 Skill 优化
_ap = argparse.ArgumentParser(description="事实包审阅/编辑器")
_ap.add_argument("--case", required=True,
                 help="必填：项目目录名，位于 <PROJECT_ROOT>/cases/<case>（不得依赖历史默认值）")
_ap.add_argument("--port", type=int, default=None,
                 help="监听端口；不传则从 8790 起顺延取空闲端口（不杀占用进程）；显式传入则清理本端口旧实例")
_ap.add_argument("--framework-version", default=None,
                 help="框架文件名后缀 FRAMEWORK_<version>.md；默认扫描 01_框架/ 取版本号语义最大者")
_ap.add_argument("--fact-version", default=None,
                 help="事实包文件名后缀 FACT_chN_<version>.md；默认扫描 02_事实包/ 取版本号语义最大者")
_args = _ap.parse_args()
CASE_ID = _args.case
FACT_DIR = os.path.join(PROJECT_ROOT, "cases", CASE_ID, "02_事实包")
BACKUP_DIR = os.path.join(FACT_DIR, ".backups")
COMPLIANCE = os.path.join(PROJECT_ROOT, "brain", "scripts", "compliance_check.py")
FRAMEWORK_DIR = os.path.join(PROJECT_ROOT, "cases", CASE_ID, "01_框架")
# 默认读最新版：显式传参优先，否则只读文件名扫目录取版本号语义最大者；目录无匹配时回退 None 由调用方报错。
FRAMEWORK_VERSION = _args.framework_version or scan_latest_version(
    FRAMEWORK_DIR, r"^FRAMEWORK_(v[0-9]+(?:\.[0-9]+)*)\.md$")
FACT_VERSION = _args.fact_version or scan_latest_version(
    FACT_DIR, r"^FACT_ch[0-9]+_(v[0-9]+(?:\.[0-9]+)*)\.md$")
FRAMEWORK = os.path.join(FRAMEWORK_DIR, "FRAMEWORK_%s.md" % FRAMEWORK_VERSION)
RETURN_DIR = os.path.join(PROJECT_ROOT, "cases", CASE_ID, "04_回传")
DEFAULT_PORT = 8790
PORT = _args.port if _args.port is not None else DEFAULT_PORT  # 显式传入优先；未传则以 8790 为顺延起点

ALL_CHAPTERS = ["ch1", "ch2", "ch3", "ch4", "ch5", "ch6"]

# 九字段（规范全称，UI 列序）
CANONICAL = ["指标", "形态", "值", "单位", "口径", "来源(Tier)", "采集日期", "档位", "来源链接"]
# 别名 → 规范名
ALIAS = {
    "指标": "指标", "形态": "形态", "值": "值", "单位": "单位", "口径": "口径",
    "来源(Tier)": "来源(Tier)", "来源": "来源(Tier)",
    "采集日期": "采集日期", "采集": "采集日期",
    "档位": "档位", "来源链接": "来源链接", "链接": "来源链接",
}
ID_PREFIXES = ("DP", "A", "补充")
# 时序拆分（路径 A）：DP-ID 允许 5 段（父前缀 + 子序，如 DP-ch1-1-01-01）
# 第 3 捕获组恒为「节」，第 4 组为（父）序，第 5 组为可选子序
PIPE_ID_RE = re.compile(r"^(DP|A|补充)-ch(\d+)-(\d+)-(\d+)(?:-(\d+))?\s*\|")
BLOCK_ID_RE = re.compile(r"^(DP|A|补充)-ch(\d+)-(\d+)-(\d+)(?:-(\d+))?\s*$")
COVERAGE_RE = re.compile(r"覆盖率\s*[:：]\s*(\d+)\s*/\s*(\d+)")
VALID_FIELD_NAMES = set(ALIAS.keys())
# 允许作为「附加行」保留的非九字段标签（如 影响:/说明:/注:）
ALLOWED_EXTRA = {"影响", "说明", "注", "数据点形态说明", "章节"}


# ----------------------------------------------------------------------------
# 解析
# ----------------------------------------------------------------------------
def _canon(name):
    return ALIAS.get(name.strip(), None)


def _split_colon(seg):
    """解析 `字段: 值` 片段。返回 (name, colon, value, trailing_ws)。
    colon 为 ': ' 或 ':'；trailing_ws 为值后残余空白（回写时原样保留）。"""
    i = seg.find(":")
    if i < 0:
        return (seg.strip(), ":", "", "")
    name = seg[:i].strip()
    after = seg[i:]                       # 以 ':' 开头
    if after.startswith(": "):
        colon = ": "
        rest = after[2:]
    else:
        colon = ":"
        rest = after[1:]
    stripped = rest.rstrip()
    ws = rest[len(stripped):]
    return (name, colon, stripped, ws)


def _make_dp_node(id_line, layout):
    if layout == "pipe":
        node_id = id_line.split("|", 1)[0].strip()
    else:
        node_id = id_line.strip()
    prefix = node_id.split("-")[0]
    node = {
        "kind": "dp",
        "id": node_id,
        "prefix": prefix,
        "layout": layout,
        "fields": {},
        "field_names": {},
        "field_order": [],
        "colon_style": {},
        "extra": [],
        "raw_lines": [id_line.rstrip("\n")],
        "edited": False,
        "_changed": set(),
        "_changed_extra": set(),
        # pipe 专属
        "segs": None,
        "sep": " | ",
        "field_seg_index": {},
        "seg_ws": {},
        "extra_seg_index": {},
        "extra_colon": {},
        "extra_ws": {},
        # block 专属
        "field_line_index": {},
        "extra_line_index": {},
    }
    if layout == "pipe":
        sep = " | " if " | " in id_line else "|"
        node["sep"] = sep
        segs = id_line.split(sep)
        node["segs"] = segs
        fsi = {}
        fld = []
        fnames = {}
        cstyle = {}
        sws = {}
        esi = {}
        ecolon = {}
        ews = {}
        for i, seg in enumerate(segs):
            if i == 0:
                continue
            if ":" in seg:
                nm, colon, val, ws = _split_colon(seg)
                canon = _canon(nm)
                if canon is None:
                    if nm:
                        node["extra"].append([nm, val])
                        esi[nm] = i
                        ecolon[nm] = colon
                        ews[nm] = ws
                else:
                    fsi[canon] = i
                    fld.append(canon)
                    fnames[canon] = nm
                    cstyle[canon] = colon
                    sws[canon] = ws
                    node["fields"][canon] = val
            elif seg.strip():
                nm = seg.strip()
                node["extra"].append([nm, ""])
                esi[nm] = i
        node["field_seg_index"] = fsi
        node["field_order"] = fld
        node["field_names"] = fnames
        node["colon_style"] = cstyle
        node["seg_ws"] = sws
        node["extra_seg_index"] = esi
        node["extra_colon"] = ecolon
        node["extra_ws"] = ews
    # block 的后续字段行由 _append_field 填充
    return node


def _append_field(node, line):
    node["raw_lines"].append(line.rstrip("\n"))
    idx = len(node["raw_lines"]) - 1
    if ":" in line:
        nm, colon, val, ws = _split_colon(line)
        canon = _canon(nm)
        if canon is None:
            if nm:
                node["extra"].append([nm, val])
                node["extra_line_index"][nm] = idx
                node["extra_colon"][nm] = colon
            return
        node["field_order"].append(canon)
        node["field_names"][canon] = nm
        node["colon_style"][canon] = colon
        node["fields"][canon] = val
        node["field_line_index"][canon] = idx
    # 块内非字段行（少见）：已落入 raw_lines，无需登记字段


def parse_md(text):
    """返回 FileModel：{items:[...], trailing_newline:bool}。"""
    trailing = text.endswith("\n")
    if trailing:
        lines = text.split("\n")[:-1]
    else:
        lines = text.split("\n")

    items = []
    header = []
    in_header = True
    cur = None

    def flush_header():
        nonlocal in_header
        if header:
            items.append({"kind": "raw", "lines": list(header)})
        header.clear()
        in_header = False

    for line in lines:
        pipe_m = PIPE_ID_RE.match(line)
        block_m = BLOCK_ID_RE.match(line)
        is_dp = bool(pipe_m or block_m)
        if in_header:
            if is_dp:
                flush_header()
            else:
                header.append(line)
                continue
        # body
        if pipe_m:
            cur = None
            items.append(_make_dp_node(line, "pipe"))
        elif block_m:
            cur = None
            nd = _make_dp_node(line, "block")
            items.append(nd)
            cur = nd
        elif cur is not None and line.strip() == "":
            cur = None
            items.append({"kind": "raw", "lines": [line]})
        elif cur is not None and line.lstrip().startswith("#"):
            cur = None
            items.append({"kind": "raw", "lines": [line], "heading": True})
        elif cur is not None:
            _append_field(cur, line)
        else:
            items.append({"kind": "raw", "lines": [line],
                          "heading": line.lstrip().startswith("#")})

    # 文件全程无 DP（如 ch5）：收尾时把 header 落盘
    if in_header and header:
        items.append({"kind": "raw", "lines": list(header)})

    return {"items": items, "trailing_newline": trailing}


# ----------------------------------------------------------------------------
# 写回
# ----------------------------------------------------------------------------
def _node_text_normalized(n):
    """normalize=1：把所有数据点重写为规范九字段格式（全称 + 固定顺序 + 管道排版）。
    仅用于回写期主动统一，会改变原文件排版（多行块→管道、缩写字段名→全称）；默认关闭。"""
    parts = [n["id"]]
    for canon in CANONICAL:
        nm = canon                      # 规范全称
        val = n["fields"].get(canon, "")
        parts.append("%s: %s" % (nm, val))
    segs = " | ".join(parts)
    extras = []
    for nm, vl in n.get("extra", []):
        extras.append("%s: %s" % (nm, vl))
    if extras:
        segs = segs + "\n" + "\n".join(extras)
    return segs


def _node_text(n, normalize=False):
    if n["kind"] == "raw":
        return "\n".join(n["lines"])
    if normalize:
        return _node_text_normalized(n)
    if not n.get("edited"):
        return "\n".join(n["raw_lines"])
    changed = n.get("_changed", set())
    if n["layout"] == "pipe":
        segs = list(n["segs"])
        # 替换已改动且原本存在的字段片段
        for canon in changed:
            idx = n["field_seg_index"].get(canon)
            if idx is not None:
                nm = n["field_names"][canon]
                colon = n["colon_style"][canon]
                val = n["fields"][canon]
                ws = n["seg_ws"].get(canon, "")
                segs[idx] = nm + colon + val + ws
        # 新增字段（原本不在片段中）→ 追加到行尾
        for canon in n["field_order"]:
            if canon not in n["field_seg_index"]:
                nm = n["field_names"].get(canon, canon)
                segs.append(nm + ": " + n["fields"].get(canon, ""))
        # 附加行（extra）
        for nm in n.get("_changed_extra", set()):
            idx = n["extra_seg_index"].get(nm)
            if idx is not None:
                colon = n.get("extra_colon", {}).get(nm, ": ")
                vl = dict(n["extra"]).get(nm, "")
                ws = n.get("extra_ws", {}).get(nm, "")
                segs[idx] = nm + colon + vl + ws
        for nm, vl in n["extra"]:
            if nm not in n["extra_seg_index"]:
                segs.append(nm + ": " + vl)
        return n["sep"].join(segs)
    # block
    lines = list(n["raw_lines"])
    for canon in changed:
        idx = n["field_line_index"].get(canon)
        if idx is not None:
            nm = n["field_names"][canon]
            colon = n["colon_style"].get(canon, ": ")
            lines[idx] = nm + colon + n["fields"][canon]
    for canon in n["field_order"]:
        if canon not in n["field_line_index"]:
            nm = n["field_names"].get(canon, canon)
            lines.append(nm + ": " + n["fields"].get(canon, ""))
    for nm in n.get("_changed_extra", set()):
        idx = n["extra_line_index"].get(nm)
        if idx is not None:
            colon = n.get("extra_colon", {}).get(nm, ": ")
            lines[idx] = nm + colon + dict(n["extra"]).get(nm, "")
    for nm, vl in n["extra"]:
        if nm not in n["extra_line_index"]:
            lines.append(nm + ": " + vl)
    return "\n".join(lines)


def serialize(model, normalize=False):
    out = "\n".join(_node_text(n, normalize) for n in model["items"])
    if model["trailing_newline"]:
        out += "\n"
    return out


def _recompute_coverage(items):
    n = m = 0
    for it in items:
        if it.get("kind") == "dp" and it.get("prefix") == "DP":
            n += 1
            val = it["fields"].get("值", "")
            lad = it["fields"].get("档位", "")
            if not val.strip().startswith("[*]") and lad.strip() != "[*]":
                m += 1
    return m, n


def _apply_coverage(items, m, n):
    for it in items:
        if it.get("kind") != "raw":
            continue
        new_lines = []
        changed = False
        for ln in it["lines"]:
            mm = COVERAGE_RE.search(ln)
            if mm:
                new_ln = COVERAGE_RE.sub("覆盖率: %d/%d" % (m, n), ln)
                changed = (new_ln != ln)
                new_lines.append(new_ln)
            else:
                new_lines.append(ln)
        if changed:
            it["lines"] = new_lines


# ----------------------------------------------------------------------------
# 合规检查
# ----------------------------------------------------------------------------
def run_compliance(name):
    fact = os.path.join(FACT_DIR, "FACT_%s_%s.md" % (name, FACT_VERSION))
    ret = os.path.join(RETURN_DIR, "RETURN_搜集_%s_%s.md" % (name, FACT_VERSION))
    if not os.path.exists(ret):
        ret = "/tmp/_ret_%s.md" % name
    try:
        p = subprocess.run(
            [sys.executable, COMPLIANCE, "--stage", "fact",
             "--file", fact, "--framework", FRAMEWORK,
             "--project-id", CASE_ID,
             "--framework-version", FRAMEWORK_VERSION, "--standard-version", "v1",
             "--return-file", ret,
             "--required-inputs", "EXEC_STANDARD.md,PROJECT_DEFINITION.md,FRAMEWORK_%s.md" % FRAMEWORK_VERSION,
             "--max-summary", "200"],
            capture_output=True, text=True, timeout=60)
        return {"exit": p.returncode, "stdout": p.stdout, "stderr": p.stderr}
    except Exception as e:  # noqa
        return {"exit": -1, "stdout": "", "stderr": str(e)}


# ----------------------------------------------------------------------------
# 文件读取/校验
# ----------------------------------------------------------------------------
def fact_path(name):
    return os.path.join(FACT_DIR, "FACT_%s_%s.md" % (name, FACT_VERSION))


def read_fact(name):
    with open(fact_path(name), "r", encoding="utf-8") as f:
        return f.read()


def get_coverage_from_text(text):
    m = COVERAGE_RE.search(text)
    return m.group(0) if m else None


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

    def do_GET(self):
        up = urlparse(self.path)
        if up.path in ("/", "/index.html"):
            self._send_file(os.path.join(HERE, "static", "index.html"),
                            "text/html; charset=utf-8")
            return
        if up.path == "/api/health":
            # 统一 launcher 深自检用：tool/case/readonly/port 精确识别本实例，防串台误杀。
            self._send(200, {"tool": "fact", "readonly": False,
                             "port": self.server.server_port,
                             "pid": os.getpid(),
                             "case": os.path.basename(os.path.normpath(CASE_ID)),
                             "files": sum(1 for c in ALL_CHAPTERS
                                          if os.path.exists(fact_path(c)))})
            return
        if up.path == "/api/files":
            out = []
            for c in ALL_CHAPTERS:
                p = fact_path(c)
                if not os.path.exists(p):
                    continue
                st = os.stat(p)
                text = read_fact(c)
                model = parse_md(text)
                dp_count = sum(1 for it in model["items"]
                               if it.get("kind") == "dp")
                out.append({
                    "name": c,
                    "mtime": st.st_mtime,
                    "readonly": dp_count == 0,
                    "coverage": get_coverage_from_text(text),
                    "dp_count": dp_count,
                })
            self._send(200, out)
            return
        if up.path == "/api/file":
            qs = parse_qs(up.query)
            name = qs.get("name", [""])[0]
            if name not in ALL_CHAPTERS or not os.path.exists(fact_path(name)):
                self._send(404, {"error": "no such file"})
                return
            text = read_fact(name)
            model = parse_md(text)
            layouts = [it["layout"] for it in model["items"]
                       if it.get("kind") == "dp"]
            default_layout = "pipe" if layouts and layouts[0] == "pipe" else "block"
            items = []
            for it in model["items"]:
                if it["kind"] == "raw":
                    items.append({
                        "kind": "raw",
                        "heading": it.get("heading", False),
                        "text": "\n".join(it["lines"]),
                    })
                else:
                    items.append({
                        "kind": "dp",
                        "id": it["id"],
                        "prefix": it["prefix"],
                        "layout": it["layout"],
                        "fields": it["fields"],
                        "extra": it["extra"],
                        "field_order": it["field_order"],
                        "field_names": it["field_names"],
                    })
            self._send(200, {
                "name": name,
                "mtime": os.stat(fact_path(name)).st_mtime,
                "items": items,
                "coverage": get_coverage_from_text(text),
                "default_layout": default_layout,
                "canonical": CANONICAL,
            })
            return
        self._send(404, {"error": "not found"})

    def do_POST(self):
        up = urlparse(self.path)
        if up.path != "/api/save":
            self._send(404, {"error": "not found"})
            return
        length = int(self.headers.get("Content-Length", 0))
        raw = self.rfile.read(length).decode("utf-8")
        try:
            payload = json.loads(raw)
        except Exception as e:  # noqa
            self._send(400, {"ok": False, "error": "bad json: %s" % e})
            return

        name = payload.get("name")
        client_mtime = payload.get("mtime")
        updates = payload.get("updates", [])
        adds = payload.get("adds", [])
        deletes = payload.get("deletes", [])
        update_coverage = bool(payload.get("updateCoverage", False))
        normalize = bool(payload.get("normalize", False))

        if name not in ALL_CHAPTERS or not os.path.exists(fact_path(name)):
            self._send(404, {"ok": False, "error": "no such file"})
            return

        p = fact_path(name)
        disk_mtime = os.stat(p).st_mtime
        if client_mtime is not None and abs(disk_mtime - float(client_mtime)) > 0.5:
            self._send(409, {"ok": False, "error": "文件已被外部修改，请重新加载后再保存",
                              "disk_mtime": disk_mtime})
            return

        text = read_fact(name)
        model = parse_md(text)

        idmap = {}
        for it in model["items"]:
            if it.get("kind") == "dp":
                idmap[it["id"]] = it

        # 删除
        if deletes:
            delset = set(deletes)
            model["items"] = [it for it in model["items"]
                              if not (it.get("kind") == "dp" and it["id"] in delset)]

        # 应用更新
        whitelist_errs = []
        for u in updates:
            nd = idmap.get(u["id"])
            if nd is None:
                continue
            # 九字段更新
            for canon, val in (u.get("fields") or {}).items():
                if canon not in CANONICAL:
                    whitelist_errs.append("%s: 非法字段 %s" % (u["id"], canon))
                    continue
                # 新增字段（原文不存在）需登记到 field_order / field_names
                if canon not in nd["field_order"]:
                    nd["field_order"].append(canon)
                    nd["field_names"].setdefault(canon, canon)
                if nd["fields"].get(canon) != val:
                    nd["_changed"].add(canon)
                    nd["fields"][canon] = val
                    nd["edited"] = True
                else:
                    nd["fields"][canon] = val
            # 附加行（影响/说明/注等）更新
            for ex in u.get("extra", []):
                nm = ex.get("name")
                vl = ex.get("value", "")
                found = False
                for pair in nd["extra"]:
                    if pair[0] == nm:
                        if pair[1] != vl:
                            pair[1] = vl
                            nd["_changed_extra"].add(nm)
                            nd["edited"] = True
                        found = True
                        break
                if not found:
                    if nm in VALID_FIELD_NAMES or nm in ALLOWED_EXTRA:
                        nd["extra"].append([nm, vl])
                        nd["edited"] = True
                    else:
                        whitelist_errs.append("%s: 越界附加字段 %s" % (u["id"], nm))

        # 新增 DP
        inserted_after = {}
        for a in adds:
            node = _make_dp_node(a["id"], a.get("layout", "pipe"))
            node["prefix"] = a["id"].split("-")[0]
            node["field_order"] = a.get("field_order", list(CANONICAL))
            node["field_names"] = a.get("field_names",
                                        {c: c for c in CANONICAL})
            node["fields"] = a.get("fields", {})
            node["extra"] = a.get("extra", [])
            node["edited"] = True
            for canon in node["fields"]:
                if canon not in CANONICAL:
                    whitelist_errs.append("%s: 非法字段 %s" % (a["id"], canon))
            # 若指定 after_id（时序拆分场景），插在原 DP 之后，保证落盘顺序连续
            after_id = a.get("after_id")
            if after_id:
                idx = next((i for i, it in enumerate(model["items"])
                            if it.get("id") == after_id), None)
                if idx is not None:
                    model["items"].insert(
                        idx + 1 + inserted_after.get(after_id, 0), node)
                    inserted_after[after_id] = inserted_after.get(after_id, 0) + 1
                    continue
            model["items"].append(node)

        if whitelist_errs:
            self._send(422, {"ok": False, "error": "九字段白名单校验未通过",
                              "details": whitelist_errs})
            return

        # 覆盖率
        m, n = _recompute_coverage(model["items"])
        if update_coverage:
            _apply_coverage(model["items"], m, n)

        new_text = serialize(model, normalize=normalize)

        # 备份
        os.makedirs(BACKUP_DIR, exist_ok=True)
        ts = datetime.datetime.now().strftime("%Y%m%d-%H%M%S")
        bak = os.path.join(BACKUP_DIR, "FACT_%s_%s.md.bak-%s" % (name, FACT_VERSION, ts))
        shutil.copy2(p, bak)

        # 写盘
        try:
            with open(p, "w", encoding="utf-8") as f:
                f.write(new_text)
        except Exception as e:  # noqa
            self._send(500, {"ok": False, "error": "写盘失败，原文件未动：%s" % e})
            return

        comp = run_compliance(name)
        self._send(200, {
            "ok": True,
            "backup": bak,
            "coverage": "覆盖率: %d/%d" % (m, n),
            "normalized": normalize,
            "compliance": {
                "exit": comp["exit"],
                "passed": comp["exit"] == 0,
                "output": (comp["stdout"] + comp["stderr"]).strip(),
            },
        })


def _port_in_use(port):
    """端口是否被占用（socket bind 探测，跨平台；Windows 无 lsof）。"""
    s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        s.bind(("127.0.0.1", port))
        return False
    except OSError:
        return True
    finally:
        try:
            s.close()
        except OSError:
            pass


def pick_free_port():
    """未显式传 --port 时：从 8790 起顺序探测，取第一个空闲端口；不杀任何占用进程。

    探测 socket 设 SO_REUSEADDR，避免上次实例关闭后的 TIME_WAIT 被误判为占用
    （对齐 framework-editor / audit-review-viewer 的同类顺延实现）。
    """
    p = DEFAULT_PORT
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
    return DEFAULT_PORT


def main():
    if _args.port is not None:
        # 显式传 --port：保留原行为——清理本端口上的旧实例（仅针对自己的旧实例）。
        # Windows 无 lsof/kill，跳过清理直接 bind（launcher 正常不传 --port）。
        port = _args.port
        if os.name != "nt":
            try:
                out = subprocess.run(["lsof", "-ti:%d" % port],
                                     capture_output=True, text=True)
                for pid in out.stdout.strip().split():
                    subprocess.run(["kill", "-9", pid])
                for _ in range(30):  # kill -9 异步，轮询等端口真正释放
                    if not _port_in_use(port):
                        break
                    import time
                    time.sleep(0.1)
            except Exception:  # noqa
                pass
    else:
        # 未显式传：探测顺延，绝不杀占用进程
        port = pick_free_port()
    server = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    print("Fact-editor running on http://127.0.0.1:%d" % port)
    print("Fact dir:", FACT_DIR)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        server.shutdown()


if __name__ == "__main__":
    main()
