#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
复盘编辑器（retro-editor）—— brain 自有可视化工具（Python 标准库，零第三方依赖）

定位：**全量留底 + 人工勾选升经验**。形态同构于 audit 的 review-viewer，
但对象从 REVIEW 问题改为复盘候选项，且**有受控写回路**：
  - 左：全量候选项（retro_extract.py 提炼的 ISSUES_ALL.json），一条不删地留底
  - 右：人勾选「纳入经验 / 仅本案 / 待验证」，按四个决策维度把原始留痕改写成易读信息卡
        （问题与成因 / 普适性判断 / 触发条件与例外 / 可复用做法与代价）
  - 导出：只把勾选为「纳入经验」的条目写成 lessons/L00N_{case}.md（人读四维、零标签代号编码），
          机器消费索引另存 lessons/.index/L00N_{case}.json

默认端口 8793（避开 framework 8789 / fact 8790 / draft 8791 / review 8792；
若因 ④ 链式顺延占用则从 8793 继续顺延），未显式传 --port 时探测占用顺延，
不杀任何进程；由 brain D6' 钩子经统一 launcher `brain/scripts/launch_tool.py --tool retro` 自动调起。

写回路安全（编辑器保存三件套，与 fact/draft editor 同构）：
  1) 备份：导出前若目标已存在，复制到 lessons/.backups/ 带时间戳；
  2) 原子写：先写 .tmp 再 os.replace；
  3) 校验：只写白名单字段、条目 ID 必须存在于全量清单、经验表述长度上限；
  4) 升格闸门：导出前去项目信息 / 修机械截断 / 同批与跨既有 L00N 去重，
     命中默认剔除，人工写明 dedupOverride 理由才保留；结果随 API 返回 report。
另：不读 DRAFT/REVIEW 正文与导出物，只读索引、候选项 JSON 与既有 L00N 的「经验：」行。

API：
  GET  /                      静态页
  GET  /api/health            {tool:"retro", port, case, sourceFile, selectionsFile, readonly:false}
  GET  /api/files             候选项索引列表（裸列表，供统一 launcher 深自检）
  GET  /api/file?name=<id>    单条候选项详情（供统一 launcher 深自检抽查）
  GET  /api/issues            全量候选项 + 当前勾选状态（合并 selections）
  GET  /api/case              案例信息（phase/checkpoint/生成时间）
  POST /api/selections        保存勾选与经验表述 → cases/{case}/06_复盘/SELECTIONS.json
  POST /api/export            导出 lessons/L00N_{case}.md（只含「纳入经验」条目），
                              返回路径、条数与闸门 report（dropped/warnings/cleaned）
  POST /api/reset             清空勾选（不删全量底稿，不动已导出经验文件）

用法：
  python3 brain/scripts/retro-editor/server.py --case <案例目录名或绝对路径> [--port 8793] [--json]
"""

import os
import re
import sys
import json
import shutil
import socket
import argparse
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse, parse_qs

HERE = os.path.dirname(os.path.abspath(__file__))
PROJECT_ROOT = os.path.abspath(os.path.join(HERE, "..", "..", ".."))
DEFAULT_PORT = 8793
MAX_TEXT = 3200
DECISIONS = ("纳入经验", "仅本案", "待验证", "不纳入")
APPLIES_ALL = ("framework", "collect", "write", "audit")


def norm_applies(values):
    """适用环节白名单：只收 APPLIES_ALL 内值、去重、按固定序排；空=未指定。"""
    if not isinstance(values, (list, tuple)):
        return []
    return [x for x in APPLIES_ALL if x in values]


def parse_args():
    ap = argparse.ArgumentParser(description="复盘编辑器（retro-editor）")
    ap.add_argument("--case", required=True, help="案例目录名（cases/ 下）或绝对路径")
    ap.add_argument("--port", type=int, default=0,
                    help="监听端口（默认 8793 起顺延；显式传则清理该端口旧实例）")
    ap.add_argument("--json", action="store_true", help="启动时以 JSON 打印解析出的配置")
    return ap.parse_args()


ARGS = parse_args()
CASE_ID = os.path.basename(os.path.normpath(ARGS.case))
CASE_DIR = (os.path.abspath(ARGS.case) if os.path.isdir(ARGS.case)
            else os.path.join(PROJECT_ROOT, "cases", ARGS.case))
REVIEW_DIR = os.path.join(CASE_DIR, "06_复盘")
ISSUES_JSON = os.path.join(REVIEW_DIR, "ISSUES_ALL.json")
SELECTIONS_JSON = os.path.join(REVIEW_DIR, "SELECTIONS.json")
LESSONS_DIR = os.path.join(PROJECT_ROOT, "lessons")
BACKUPS_DIR = os.path.join(LESSONS_DIR, ".backups")


def find_free_port(start):
    """从 start 起探测空闲端口；SO_REUSEADDR 避免 TIME_WAIT 误判。"""
    p = start
    while p < start + 100:
        s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        try:
            s.bind(("127.0.0.1", p))
            s.close()
            return p
        except OSError:
            s.close()
            p += 1
    raise RuntimeError("无可用端口（%d–%d）" % (start, start + 99))


def load_json(path, default):
    if not os.path.isfile(path):
        return default
    try:
        with open(path, "r", encoding="utf-8") as f:
            return json.load(f)
    except (ValueError, OSError):
        return default


def atomic_write(path, text):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        f.write(text)
    os.replace(tmp, path)


def lesson_path_for_case():
    """本项目已有 L00N_{case}.md 则复用（重导覆盖前先备份），否则取下一个序号。"""
    os.makedirs(LESSONS_DIR, exist_ok=True)
    existing = None
    max_n = 0
    for fn in os.listdir(LESSONS_DIR):
        m = re.match(r"^L(\d{3})_(.+)\.md$", fn)
        if not m:
            continue
        max_n = max(max_n, int(m.group(1)))
        if m.group(2) == CASE_ID:
            existing = os.path.join(LESSONS_DIR, fn)
    return existing or os.path.join(LESSONS_DIR, "L%03d_%s.md" % (max_n + 1, CASE_ID))


def read_body(handler):
    length = int(handler.headers.get("Content-Length", "0") or 0)
    if length <= 0 or length > 2 * 1024 * 1024:
        return {}
    raw = handler.rfile.read(length).decode("utf-8", "replace")
    try:
        return json.loads(raw)
    except ValueError:
        return {}


# ---------- 经验升格闸门（唯一规格源：brain/references/archive_retro_contracts.md §2.4） ----------
# extract 层忠实留底、不改原文；降噪 / 截断修复 / 去重只发生在升格为经验的导出闸门。
# 脚本只做机械可判定的处理与拦截；语义提炼仍由人在编辑器改写，避免自动摘要删掉限定条件。

LINE_ANCHOR_RE = re.compile(r"\s*\(L\d+\)")
LOCAL_CODE_RE = re.compile(r"(?<![A-Za-z0-9])(?:STYLE|CALIBER|S|K|C|F|X|R)-\d{1,3}(?![A-Za-z0-9])", re.I)
TRUNC_MARKS = ("…", "...")
DEDUP_THRESHOLD = 0.72

# 判断「该不该纳入经验」所需的四个信息维度（2026-12-26 用户裁决）。
# 三段式（背景/出现位置/后续方案）仅为用户举例，不是固定模板；四维才是决策信息集：
#   问题与成因 / 普适性判断 / 触发条件与例外 / 可复用做法与代价。
# 勾选「纳入经验」四维必填（会成为后续项目必读硬约束）；其他处置只需前两维即可判断。
# 标题与四维正文均不得出现标签、代号、编码、路径锚点；机器消费字段另存 .index 侧文件。
DIMENSIONS = ("问题与成因", "普适性判断", "触发条件与例外", "可复用做法与代价")
DIMS_FOR_TRIAGE = DIMENSIONS[:2]
DIM_RE = re.compile(r"(?m)^\s*(" + "|".join(DIMENSIONS) + r")[：:]\s*(.*)$")
CODE_NOISE_PATTERNS = (
    ("内部编号", re.compile(
        r"(?<![A-Za-z0-9])(?:"
        r"ISSUE-[A-Za-z]\d*[A-Za-z]?-\d+"
        r"|DP-[A-Za-z]+\d+(?:-\d+)+"
        r"|(?:STYLE|CALIBER|[A-Z])-\d{1,4}[A-Za-z]?(?:-\d{1,4}[A-Za-z]?)*"
        r"|[A-Z]\d[A-Za-z]?-\d+"
        r")(?![A-Za-z0-9])", re.I)),
    ("来源锚点", re.compile(r"#[A-Za-z0-9_.]+|\(L\d+\)|#L\d+")),
    ("文件/路径", re.compile(r"[A-Za-z0-9_\u4e00-\u9fff\-]+(?:_v\d+)?\.(?:md|json|py|html)\b", re.I)),
    ("英文环节代号", re.compile(r"(?<![A-Za-z])(?:framework|collect|write|audit)(?![A-Za-z])", re.I)),
    ("占位与档位标记", re.compile(r"\[\*\]|Tier\s*\d|\bP\d\b|\bpass\s*=\s*(?:true|false)\b|\bissues\s*=\s*\[\]", re.I)),
)


def compose_dims(p):
    """前端四维输入 → customText（单一字段，向后兼容保存与去重；只写已填维度）。"""
    p = p or {}
    return "\n".join("%s：%s" % (k, str(p.get(k, "") or "").strip())
                     for k in DIMENSIONS if str(p.get(k, "") or "").strip())


def parse_dims(text):
    """解析已填维度；段外有正文、重复维度或空值一律判为无效格式。"""
    s = str(text or "").strip()
    marks = list(DIM_RE.finditer(s))
    if not marks or s[:marks[0].start()].strip():
        return None
    out = {}
    for mm in marks:
        k, v = mm.group(1), mm.group(2).strip()
        if k in out or not v:
            return None
        out[k] = v
    return out


def missing_dims(parsed, required):
    parsed = parsed or {}
    return [k for k in required if not parsed.get(k)]


def plain_noise_hits(text):
    """检测人读正文里的机器标签/代号/编码，返回可读的命中说明列表。"""
    s = str(text or "")
    hits = []
    for label, pat in CODE_NOISE_PATTERNS:
        for m in pat.finditer(s):
            item = "%s「%s」" % (label, m.group(0))
            if item not in hits:
                hits.append(item)
    return hits


def machine_index_path(lesson_md_path):
    """机器消费索引与经验正文同生命周期，落在 lessons/.index/，不进人读正文。"""
    d = os.path.join(LESSONS_DIR, ".index")
    os.makedirs(d, exist_ok=True)
    return os.path.join(d, os.path.basename(lesson_md_path).rsplit(".", 1)[0] + ".json")


def clean_local_codes(s):
    """标题 / 经验正文降噪：去项目 ID、本案内部规则编号，压缩空白。来源行不走此函数。"""
    s = str(s or "").replace(CASE_ID, "")
    s = LOCAL_CODE_RE.sub("", s)
    s = re.sub(r"[ \t]{2,}", " ", s)
    return s.strip(" ·；;，,。 ")


def clean_source(src):
    """来源只去会漂移的行号锚点，保留字段路径——追溯需要本案原始编号。"""
    return LINE_ANCHOR_RE.sub("", str(src or "")).strip()


def norm_for_dedup(s):
    s = clean_local_codes(s)
    return re.sub(r"[\W_]+", "", s, flags=re.UNICODE).lower()


def prior_lesson_texts(exclude_path=None):
    """读既有正式经验正文的「经验：」行做跨项目去重；SAMPLE_* 不是读侧输入，跳过。"""
    out = []
    if not os.path.isdir(LESSONS_DIR):
        return out
    for fn in sorted(os.listdir(LESSONS_DIR)):
        if not re.match(r"^L\d{3}_.+\.md$", fn):
            continue
        path = os.path.join(LESSONS_DIR, fn)
        if exclude_path and os.path.abspath(path) == os.path.abspath(exclude_path):
            continue
        try:
            text = open(path, "r", encoding="utf-8").read()
        except OSError:
            continue
        for block in re.split(r"(?m)^##\s+", text)[1:]:
            head, _, body = block.partition("\n")
            m = re.search(r"(?m)^-\s*经验[：:]\s*(.+)$", body)
            if m:
                out.append((fn, head.strip()[:60], m.group(1).strip()))
    return out


def detect_duplicates(entries, exclude_path=None):
    """同批 + 跨既有 L00N 去重。命中默认剔除；人工写明 dedupOverride 理由才保留。"""
    from difflib import SequenceMatcher
    dup, prior, seen = [], prior_lesson_texts(exclude_path), []
    for e in entries:
        if str(e.get("dedupOverride") or "").strip():
            continue
        a = norm_for_dedup(e.get("text") or e.get("title") or "")
        if not a:
            continue
        hit = next((x for x in seen if SequenceMatcher(None, a, x[1]).ratio() >= DEDUP_THRESHOLD), None)
        if hit:
            dup.append({"id": e.get("id"), "reason": "同批重复 %s" % hit[0], "with": hit[0]})
            continue
        hitp = next((x for x in prior if SequenceMatcher(None, a, norm_for_dedup(x[2])).ratio() >= DEDUP_THRESHOLD), None)
        if hitp:
            dup.append({"id": e.get("id"), "reason": "已存在于 %s" % hitp[0], "with": hitp[0]})
            continue
        seen.append((e.get("id"), a))
    return dup


def export_markdown(picked, case_meta, exclude_path=None):
    """只把 decision=纳入经验 的条目写成四维人读经验；机器索引随 report 另存。"""
    kept = [p for p in picked if p.get("decision") == "纳入经验"]
    kept.sort(key=lambda x: x.get("id", ""))
    report = {"dropped": [], "warnings": [], "cleaned": [],
              "needSummary": [], "needPlain": [], "missingDims": {}}
    entries = []
    for p in kept:
        iid = p.get("id", "I-???")
        raw_title = str(p.get("customTitle") or p.get("title") or "").strip()
        custom_title = str(p.get("customTitle") or "").strip()
        custom_text = str(p.get("customText") or "").strip()
        raw_text = str(p.get("raw") or "").strip()
        # 纳入经验 = 后续所有项目的必读硬约束，四维决策信息必须齐备；缺维或照搬原文不导出。
        dims = parse_dims(custom_text)
        miss = missing_dims(dims, DIMENSIONS) if dims is not None else list(DIMENSIONS)
        if not dims or miss or (raw_text and clean_local_codes(custom_text) == clean_local_codes(raw_text)):
            report["needSummary"].append(iid)
            if miss:
                report["missingDims"][iid] = miss
            continue
        # 人读零噪声：标题与四维正文不得含标签、代号、编码、路径锚点。
        noise = plain_noise_hits(custom_title)
        for k in DIMENSIONS:
            noise.extend(plain_noise_hits(dims[k]))
        noise = list(dict.fromkeys(noise))
        if noise:
            report["needPlain"].append({"id": iid, "hits": noise[:6]})
            continue
        title = clean_local_codes(custom_title)[:120] if custom_title else ""
        if not title:
            title = clean_local_codes(re.split(r"[。；;]", dims[DIMENSIONS[0]], 1)[0])[:80]
            report["warnings"].append("%s 未填标题，已按问题与成因首句生成" % iid)
        text = compose_dims(dims)[:MAX_TEXT]
        if title != raw_title or text != custom_text:
            report["cleaned"].append(iid)
        entries.append({
            "id": iid, "kind": p.get("kind", "?"),
            "applies": norm_applies(p.get("applies")),
            "source": clean_source(p.get("source", "?")),
            "title": title, "text": text, "dims": dims,
            "dedupOverride": p.get("dedupOverride", ""),
        })

    dropped = detect_duplicates(entries, exclude_path)
    drop_ids = {d["id"] for d in dropped}
    report["dropped"] = dropped
    kept_entries = [e for e in entries if e["id"] not in drop_ids]

    # 机器索引（条目 ID / 适用环节 / 来源 / 类别 / 去重）与人读正文彻底分离。
    report["machineIndex"] = {
        "case": CASE_ID,
        "generatedAt": datetime.now().astimezone().isoformat(timespec="seconds"),
        "phase": case_meta.get("phase"), "checkpoint": case_meta.get("checkpoint"),
        "totalCandidates": len(picked), "dropped": dropped,
        "entries": [
            {"id": e["id"], "title": e["title"], "kind": e["kind"],
             "applies": e["applies"], "source": e["source"],
             "text": e["text"], "dedupOverride": e["dedupOverride"]}
            for e in kept_entries
        ],
    }

    lines = [
        "# 复盘经验 · %s" % CASE_ID,
        "",
        "> 每条经验回答四个判断与复用维度：问题与成因 / 普适性判断 / 触发条件与例外 / 可复用做法与代价；不写标签、代号、编码与来源路径。",
        "> 全量候选项留底在 cases/%s/06_复盘/ISSUES_ALL.md；供流程按环节过滤的机器索引另存于 lessons/.index/。" % CASE_ID,
        "",
        "---",
        "",
    ]
    for e in kept_entries:
        lines.extend(["## %s" % e["title"], ""])
        for k in DIMENSIONS:
            lines.append("- %s：%s" % (k, e["dims"][k]))
        lines.append("")
    return "\n".join(lines) + "\n", len(kept_entries), report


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
            self._send(200, {"tool": "retro", "readonly": False,
                             "port": self.server.server_port,
                             "pid": os.getpid(),
                             "case": CASE_ID, "caseDir": CASE_DIR,
                             "sourceFile": ISSUES_JSON, "selectionsFile": SELECTIONS_JSON,
                             "issuesExist": os.path.isfile(ISSUES_JSON),
                             "selectionsExist": os.path.isfile(SELECTIONS_JSON)})
            return
        if up.path == "/api/files":
            # 与 framework/fact/draft 同形（裸列表），供 launch_tool.py 深自检
            data = load_json(ISSUES_JSON, {"items": []})
            self._send(200, [{"name": it.get("id", ""), "title": it.get("title", "")}
                             for it in data.get("items", []) if isinstance(it, dict)])
            return
        if up.path == "/api/file":
            name = (parse_qs(up.query).get("name") or [""])[0]
            data = load_json(ISSUES_JSON, {"items": []})
            hit = next((it for it in data.get("items", [])
                        if isinstance(it, dict) and it.get("id") == name), None)
            if hit is None:
                self._send(404, {"error": "not found: %s" % name})
            else:
                self._send(200, hit)
            return
        if up.path == "/api/issues":
            data = load_json(ISSUES_JSON, {"items": [], "case": CASE_ID})
            sel = load_json(SELECTIONS_JSON, {})
            picked = {s.get("id"): s for s in sel.get("items", [])}
            merged = []
            for it in data.get("items", []):
                s = picked.get(it["id"], {})
                merged.append({
                    "id": it["id"], "kind": it["kind"], "suggest": it["suggest"],
                    "title": it["title"], "raw": it["raw"], "source": it["source"],
                    "note": it.get("note", ""),
                    "applies": norm_applies(s.get("applies", it.get("applies", []))),
                    "decision": s.get("decision", it["suggest"] if it["suggest"] != "可复用" else "待验证"),
                    "customTitle": s.get("customTitle", ""),
                    "customText": s.get("customText", ""),
                    "dedupOverride": s.get("dedupOverride", ""),
                })
            self._send(200, {"case": data.get("case", CASE_ID),
                             "generatedAt": data.get("generated_at", ""),
                             "items": merged})
            return
        if up.path == "/api/case":
            data = load_json(ISSUES_JSON, {})
            self._send(200, {"case": CASE_ID, "phase": data.get("phase"),
                             "checkpoint": data.get("checkpoint"),
                             "generatedAt": data.get("generated_at", "")})
            return
        self._send(404, {"error": "not found"})

    def do_POST(self):
        up = urlparse(self.path)
        if up.path == "/api/selections":
            body = read_body(self)
            incoming = body.get("items")
            if not isinstance(incoming, list):
                self._send(400, {"error": "items 必须是数组"})
                return
            data = load_json(ISSUES_JSON, {"items": []})
            valid_ids = {x["id"] for x in data.get("items", [])}
            clean = []
            for s in incoming:
                if not isinstance(s, dict) or s.get("id") not in valid_ids:
                    continue
                decision = s.get("decision")
                if decision not in DECISIONS:
                    decision = "待验证"
                clean.append({
                    "id": s["id"], "decision": decision,
                    "applies": norm_applies(s.get("applies")),
                    "customTitle": str(s.get("customTitle") or "")[:120],
                    "customText": str(s.get("customText") or "")[:MAX_TEXT],
                    "dedupOverride": str(s.get("dedupOverride") or "")[:200],
                })
            atomic_write(SELECTIONS_JSON, json.dumps({
                "case": CASE_ID, "updated_at": datetime.now().astimezone().isoformat(timespec="seconds"),
                "items": clean,
            }, ensure_ascii=False, indent=2))
            self._send(200, {"ok": True, "saved": len(clean), "path": SELECTIONS_JSON})
            return
        if up.path == "/api/export":
            body = read_body(self)
            picked = body.get("items", [])
            if not isinstance(picked, list) or not picked:
                self._send(400, {"error": "无条目可导出"})
                return
            data = load_json(ISSUES_JSON, {})
            # 白名单校验：ID 必须存在于全量底稿，且去重；kind/source/raw 以底稿为准，
            # 只接受人工改写字段 customTitle/customText/applies（applies 经白名单过滤），
            # 防止前端伪造条目或来源。
            canon = {x["id"]: x for x in data.get("items", [])}
            clean, seen = [], set()
            for p in picked:
                if not isinstance(p, dict):
                    continue
                iid = p.get("id")
                if iid not in canon or iid in seen:
                    continue
                seen.add(iid)
                base = canon[iid]
                clean.append({
                    "id": iid, "decision": p.get("decision", base.get("suggest", "待验证")),
                    "applies": norm_applies(p.get("applies", base.get("applies", []))),
                    "kind": base.get("kind", "?"), "title": base.get("title", ""),
                    "source": base.get("source", ""), "raw": base.get("raw", ""),
                    "customTitle": str(p.get("customTitle") or "")[:120],
                    "customText": str(p.get("customText") or "")[:MAX_TEXT],
                    "dedupOverride": str(p.get("dedupOverride") or "")[:200],
                })
            if not clean:
                self._send(400, {"error": "无有效条目可导出（ID 必须存在于全量底稿）"})
                return
            out = lesson_path_for_case()
            text, n, report = export_markdown(clean, data, exclude_path=out)
            if report.get("needSummary") or report.get("needPlain"):
                msgs = []
                if report["needSummary"]:
                    detail = "、".join("%s（缺 %s）" % (iid, "/".join(report["missingDims"].get(iid, [])))
                                      if report["missingDims"].get(iid) else iid
                                      for iid in report["needSummary"])
                    msgs.append("以下条目未填齐四维决策信息（问题与成因 / 普适性判断 / 触发条件与例外 / 可复用做法与代价）或照搬原始记录：%s"
                                % detail)
                if report["needPlain"]:
                    msgs.append("以下条目仍含标签/代号/编码，请改写为大白话：%s"
                                % "；".join("%s（%s）" % (x["id"], "、".join(x["hits"]))
                                            for x in report["needPlain"]))
                self._send(400, {"error": "；".join(msgs) + "。均未导出，请修改后再试", "report": report})
                return
            if n == 0:
                self._send(400, {"error": "未勾选任何「纳入经验」条目（或全部被去重闸门剔除），不生成空文件",
                                 "report": report})
                return
            stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
            if os.path.isfile(out):
                os.makedirs(BACKUPS_DIR, exist_ok=True)
                shutil.copy2(out, os.path.join(BACKUPS_DIR, "%s.bak-%s" % (os.path.basename(out), stamp)))
            atomic_write(out, text)
            idx_path = machine_index_path(out)
            if os.path.isfile(idx_path):
                os.makedirs(BACKUPS_DIR, exist_ok=True)
                shutil.copy2(idx_path, os.path.join(BACKUPS_DIR,
                             "%s.bak-%s" % (os.path.basename(idx_path), stamp)))
            atomic_write(idx_path, json.dumps(report["machineIndex"], ensure_ascii=False, indent=2))
            report["machineIndexPath"] = idx_path
            self._send(200, {"ok": True, "exported": n, "path": out, "report": report})
            return

        if up.path == "/api/reset":
            if os.path.isfile(SELECTIONS_JSON):
                os.remove(SELECTIONS_JSON)
            self._send(200, {"ok": True, "message": "勾选已清空，全量底稿与已导出经验文件未动"})
            return
        self._send(405, {"error": "未知操作"})

    def do_PUT(self):
        self._send(405, {"error": "使用 POST"})

    def do_DELETE(self):
        self._send(405, {"error": "使用 POST /api/reset"})

    def log_message(self, fmt, *args):
        sys.stderr.write("[retro-editor] %s\n" % (fmt % args))


def main():
    if not os.path.isfile(ISSUES_JSON):
        print("ERROR: 缺少全量底稿 %s，请先跑 retro_extract.py" % ISSUES_JSON, file=sys.stderr)
        return 2
    start = ARGS.port if ARGS.port else DEFAULT_PORT
    port = ARGS.port if ARGS.port else find_free_port(start)
    if ARGS.json:
        print(json.dumps({"case": CASE_ID, "port": port, "issues": ISSUES_JSON,
                          "selections": SELECTIONS_JSON}, ensure_ascii=False))
    print("retro-editor: http://127.0.0.1:%d" % port)
    print("Case:", CASE_DIR)
    srv = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        srv.server_close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
