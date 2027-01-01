#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
复盘候选项提炼器（brain 自有脚本，零第三方依赖）

定位：**只做结构提取，不做语义抽象**。2026-12-26 用户裁决收紧候选项口径：
  「如果是由机器自助裁决的就不用放了，只放由用户明确提出并确实有后续改动行为的候选项。」

因此本脚本只输出同时满足两个条件的事件：
  1) 用户明确提出：留痕里出现用户指令 / 裁决 / 澄清 / 确认 / 批准 / 主动改动等明确标记；
  2) 确实有后续改动行为：能指向实际落盘的产物、版本升版、STATE 门控落盘或共享机制代码改动，
     不是仅提出想法或仅由执行体/审核按标准自助裁决。

明确排除（不再进入候选项池）：
  - RETURN_*.md 的 ISSUES: / REWORK_ADVICE: 行（执行体自检、审核发现与机器按标准自动裁决）；
  - STATE.json 中无用户标记的字段项（规则段、卡点、台账、遗留缺口等）；
  - 纯流程性「继续 / 确认放行」而无具体改动诉求的推进动作。

来源（只读）：
  1) --user-log <path>（可多次）——主会话工作日志，逐行识别「用户明确提出 → 后续改动」；
  2) cases/{case}/03_底稿/*_DECISIONS.md —— 含用户标记的 ## vN / ### Dxx 块 + 产物证据；
  3) cases/{case}/04_回传/RETURN_*.md —— 仅 SUMMARY 含「经用户确认写入」且 ARTIFACT 存在的条目；
  4) cases/{case}/STATE.json —— 含用户显式批准的 *_decision.note，且存在对应门控/产物证据。

输出（写入 cases/{case}/06_复盘/）：
  ISSUES_ALL.md   —— 用户驱动候选项全量留底（重跑整体重写，旧版由调用方备份）
  ISSUES_ALL.json —— 同数据的机读形态，供 retro-editor 读取

不改 STATE.json、不改任何 skill、不改 lessons/。

用法：
  python3 retro_extract.py --case <案例目录名或绝对路径> [--user-log <工作日志>] [--out-dir <输出目录>]
"""

import os
import re
import sys
import json
import glob
import argparse
import difflib
from datetime import datetime

HERE = os.path.dirname(os.path.abspath(__file__))
PROJECT_ROOT = os.path.abspath(os.path.join(HERE, "..", ".."))

DEFAULTS = {
    "可复用": "可复用",
    "仅本案": "仅本案",
    "待验证": "待验证",
}

KIND_DEFAULT = {
    "规则": "可复用",
    "卡点": "可复用",
    "裁决": "可复用",
    "定制": "仅本案",
    "机制": "仅本案",
}

APPLIES_ALL = ("framework", "collect", "write", "audit")

# 用户明确提出的可机械识别标记
USER_MARK = re.compile(
    r"用户(显式|明确|主动|提出|要求|指令|裁决|澄清|确认|批准|选择|审阅后要求|进一步|放行|「|『)"
    r"|用户[^，。；;]{0,16}(?:主动|要求|裁决|指令|澄清|确认|批准|选择|提出|写入)"
    r"|经用户确认|用户\s*\d{1,2}:\d{2}"
)

# 用户具体改动诉求（区分「提出改动要求」与「例行继续/放行」）
INTENT = re.compile(
    r"改为|改成|替换|细分|删除|删\s*ch|放宽|突出|至少|不必|不修|不动|只修|仅\s*\d+\s*条"
    r"|改写|转成|导出|归档|改造|写入|按.{0,20}现状|批准|选择|独立小节|独立三级"
    r"|纳入经验|需要知道|增加|补充|出现|不翻案|实时更新|采纳"
)

# 纯流程推进（逐章继续、阶段放行、门控确认）排除
FLOW_SKIP = re.compile(
    r"继续(?:第|搜集|撰写|审阅)|用户放行|确认框架|可以开始撰写|可以进入审阅阶段"
    r"|用户指令「继续」|另行批准进入审核|显式放行后才落|须用户在大脑"
)

# 纯提问（不是改动裁决）
QUESTION = re.compile(r"(?:吗|是否可以|要不要|如何修改|根因在哪里|为什么)[？?]?$|[？?]$")

# 确实产生后续改动行为的可机械识别标记（产物 / 版本 / 门控 / 共享代码）
CHANGE_MARK = re.compile(
    r"(?:FRAMEWORK|FACT|DRAFT|REVIEW|RETURN)_[A-Za-z0-9_]*v\d+(?:\.\d+)*(?:\.md)?"
    r"|REPORT_v\d+\.(?:md|docx)"
    r"|ARCHIVE_[A-Za-z0-9_]+\.md"
    r"|(?:SELECTIONS|ISSUES_ALL|EXEC_STANDARD|PROJECT_DEFINITION|STANDARD_CHANGELOG)\.(?:md|json)"
    r"|GATE PASS|checkpoint=|state_writer\.py|\.bak-\d+|lessons/"
    r"|\d+\s*处(?:替换|改动|差异|命中)|逐(?:字|行)|机制改造|共享|编辑器策略|编辑器"
)

# 用户话语引号原话
QUOTE_RE = re.compile(r"[「『\"“]([^」』\"”]{4,90})[」』\"”]")

KIND_RULES = (
    ("定制", ("竞品", "删 ch6", "第六章", "ch4 标题", "小区", "本项目", "项目名", "独立三级", "每个竞品")),
    ("机制", ("编辑器", "进程", "沙箱", "端口", "复盘", "机制改造", "启动", "钩子", "转换脚本", "Word", "文档")),
    ("规则", ("字数上限", "分论点", "时序跨度", "2021-2026Q3", "至少", "不必", "放宽", "500 字", "口径", "按 v1.4 现状")),
    ("裁决", ("批准", "放行", "选择", "归档", "仅 23 条", "裁决")),
)


def parse_args():
    ap = argparse.ArgumentParser(description="用户驱动复盘候选项提炼器（只提取不抽象）")
    ap.add_argument("--case", required=True, help="案例目录名（cases/ 下）或绝对路径")
    ap.add_argument("--user-log", action="append", default=[], help="主会话工作日志路径，可多次")
    ap.add_argument("--out-dir", default="", help="输出目录，默认 cases/{case}/06_复盘")
    return ap.parse_args()


def load_json(path):
    with open(path, "r", encoding="utf-8") as f:
        return json.load(f)


def md_line_of(text, needle):
    for i, line in enumerate(text.splitlines(), 1):
        if needle in line:
            return i
    return 0


def clip(s, limit=160):
    s = re.sub(r"\s+", " ", str(s or "")).strip()
    return s if len(s) <= limit else s[:limit] + "…"


def norm_applies(values):
    if not isinstance(values, (list, tuple)):
        return []
    return sorted({str(x) for x in values if x in APPLIES_ALL})


def infer_applies(kind, title, source):
    t = (str(title or "") + " " + str(source or "")).lower()
    if kind in ("机制", "定制"):
        return []
    if "框架" in t or "结构" in t or "章标题" in t:
        return ["framework"]
    if "口径" in t or "来源" in t or "事实" in t:
        return ["collect", "write", "audit"]
    if "文风" in t or "撰写" in t or "分论点" in t or "底稿" in t:
        return ["write", "audit"]
    if "审核" in t or "返工" in t or "导出" in t:
        return ["audit"]
    return ["write", "audit"]


def infer_kind(text):
    t = str(text or "").lower()
    for kind, keys in KIND_RULES:
        if any(k.lower() in t for k in keys):
            return kind
    return "裁决"


def evidence_of(text):
    return list(dict.fromkeys(m.group(0) for m in CHANGE_MARK.finditer(str(text or ""))))[:6]


def user_quote(text):
    m = QUOTE_RE.search(str(text or ""))
    return m.group(1).strip() if m else ""


def add(items, kind, title, raw, source, note="", applies=None, suggest=None):
    items.append({
        "id": "I-%03d" % (len(items) + 1),
        "kind": kind,
        "suggest": suggest or KIND_DEFAULT.get(kind, "待验证"),
        "title": clip(title, 80),
        "raw": clip(raw, 500),
        "source": clip(source, 200),
        "note": clip(note, 200),
        "applies": norm_applies(applies if applies is not None else infer_applies(kind, title, source)),
    })


def dedup(items):
    """同事件从多来源命中时只保留信息量最大（raw 最长）的一条。"""
    kept = []
    for it in sorted(items, key=lambda x: -len(x["raw"])):
        dup = None
        for k in kept:
            r = difflib.SequenceMatcher(None, it["raw"][:260], k["raw"][:260]).ratio()
            if r >= 0.62:
                dup = k
                break
        if dup:
            # 合并来源锚点，保留更完整的证据描述
            if it["source"] not in dup["source"]:
                dup["source"] = clip(dup["source"] + "；" + it["source"], 200)
            dup["id"] = "I-%03d" % len(kept)
        else:
            kept.append(dict(it))
    for i, it in enumerate(kept, 1):
        it["id"] = "I-%03d" % i
    return kept


def clean_title(s):
    s = re.sub(r"[（(][^）)]*[）)]", "", str(s or ""))
    s = re.split(r"[：:①]", s, maxsplit=1)[0]
    if "`" in s or ".md" in s:
        s = s.split("，", 1)[0]
    return clip(s.strip("，。；;：:「『」』 "), 76)


def intent_title(brief):
    """从一行工作日志中抽取「用户明确提出的具体改动诉求」，非诉求/纯流程返回 None。"""
    # 1) 用户裁决/选择/指令/要求/澄清 后紧跟的引号原话
    for m in re.finditer(
        r"用户(?:选择|裁决|指令|要求|澄清|批准|确认写入|主动保存确认)[^「『]{0,12}[「『]([^」』]{4,90})[」』]",
        brief,
    ):
        q = m.group(1).strip()
        if INTENT.search(q) and not QUESTION.search(q):
            return clean_title(q)
    # 2) 任意引号原话（须含具体改动诉求、非疑问句）
    for q in QUOTE_RE.findall(brief):
        q = q.strip()
        if INTENT.search(q) and not QUESTION.search(q) and "落地约定" not in q:
            return clean_title(q)
    # 3) 逐个 USER_MARK 找「用户...到句末」含诉求的短语
    for um in USER_MARK.finditer(brief):
        tail = re.split(r"[→；;。]", brief[um.start():], maxsplit=1)[0]
        t = re.sub(r"^用户(?:审阅后)?(?:进一步)?(?:显式)?(?:主动)?", "", tail)
        if INTENT.search(t) and not FLOW_SKIP.search(t) and not QUESTION.search(t):
            return clean_title(t)
    return None


def extract_user_logs(log_paths, items):
    """解析主会话工作日志：- HH:MM 用户明确提出具体诉求 → 后续产物/版本/门控。"""
    for path in log_paths:
        if not os.path.isfile(path):
            print("WARN: 工作日志不存在：%s" % path, file=sys.stderr)
            continue
        name = os.path.basename(path)
        for lineno, line in enumerate(open(path, "r", encoding="utf-8").read().splitlines(), 1):
            if not line.startswith("- ") or not USER_MARK.search(line):
                continue
            ev = evidence_of(line)
            if not ev:
                continue
            body = line[2:].strip()
            tm = re.match(r"^(\d{1,2}:\d{2})\s+", body)
            brief = body[tm.end():] if tm else body
            if FLOW_SKIP.search(brief) and not intent_title(brief):
                continue
            title = intent_title(brief)
            if not title:
                continue
            kind = infer_kind(title)
            add(items, kind, title, brief,
                "%s#L%d（工作日志）" % (name, lineno),
                note="后续改动证据：" + "、".join(ev),
                suggest="待验证" if kind == "机制" else None)


def extract_decisions(case_dir, items):
    """决策史中含用户标记的 ## vN / ### Dxx 块，且块内有明确产物落点。"""
    for path in sorted(glob.glob(os.path.join(case_dir, "03_底稿", "*_DECISIONS.md"))):
        name = os.path.basename(path)
        text = open(path, "r", encoding="utf-8").read()
        blocks = re.split(r"(?m)^(?=##\s+[vV]\d+|###\s+D[\d-]+)", text)
        for b in blocks:
            first, _, rest = b.partition("\n")
            if not USER_MARK.search(first):
                continue
            ev = evidence_of(rest)
            if not ev:
                continue
            q = user_quote(first)
            title = q or clip(re.sub(r"^#+\s*", "", first), 76)
            raw = "；".join(l.strip().lstrip("- ") for l in rest.splitlines()
                           if l.strip().startswith(("- **依据**", "- **路由**", "- **产物**", "- 处置：", "- 现象：", "- **保留项")))
            raw = raw or clip(rest, 400)
            add(items, infer_kind(first + " " + raw), title,
                first.strip() + "｜" + raw,
                "%s#L%d（决策史）" % (name, md_line_of(text, first.strip())),
                note="后续改动证据：" + "、".join(ev))


def extract_confirmed_returns(case_dir, items):
    """仅抽「经用户确认写入」且 ARTIFACT 存在的回传单（编辑器保存同步），不抽 ISSUES 行。"""
    for path in sorted(glob.glob(os.path.join(case_dir, "04_回传", "RETURN_*.md"))):
        name = os.path.basename(path)
        text = open(path, "r", encoding="utf-8").read()
        summary = ""
        artifact = ""
        for line in text.splitlines():
            if line.startswith("SUMMARY:"):
                summary = line.split(":", 1)[1].strip()
            elif line.startswith("ARTIFACT:"):
                artifact = line.split(":", 1)[1].strip()
        if not USER_MARK.search(summary):
            continue
        ap = os.path.join(case_dir, artifact) if artifact else ""
        if not artifact or not os.path.isfile(ap):
            continue
        q = user_quote(summary)
        title = q or clip(summary, 70)
        add(items, infer_kind(summary), title, summary,
            "%s#L%d（用户确认写入回传）" % (name, md_line_of(text, "SUMMARY:")),
            note="后续改动证据：" + artifact)


def extract_state_decisions(state_path, items):
    """STATE 中含用户显式批准且存在门控/产物证据的裁决。"""
    state = load_json(state_path)
    text = open(state_path, "r", encoding="utf-8").read()
    for key in ("write_decision", "review_decision", "export_decision", "docx_conversion", "archive_decision"):
        node = state.get(key) or {}
        note = str(node.get("note") or "")
        artifact = str(node.get("artifact") or "")
        if not note or not USER_MARK.search(note):
            continue
        ev = evidence_of(note)
        if not ev:
            continue
        q = user_quote(note)
        title = q or clip(note.split("；")[0], 70)
        add(items, infer_kind(key + " " + note), title, note,
            "STATE.json#%s (L%d)" % (key, md_line_of(text, '"%s"' % key)),
            note="后续改动证据：" + "、".join(list(dict.fromkeys(ev))[:6]))
    return state


def attach_sources(items, aux):
    """把决策史 / 回传单 / STATE 的用户锚点作为佐证合并到已有条目，不新增候选项。"""
    for a in aux:
        a_ev = set(evidence_of(a["raw"] + " " + a["note"]))
        matches = [it for it in items
                   if a_ev & set(evidence_of(it["raw"] + " " + it["note"]))]
        if len(matches) == 1:
            m = matches[0]
            if a["source"] not in m["source"]:
                m["source"] = clip(m["source"] + "；佐证：" + a["source"], 200)


def render_md(case_id, items, state):
    lines = [
        "# 用户驱动复盘候选项 · %s" % case_id,
        "",
        "> 由 `brain/scripts/retro_extract.py` 自动生成，**只做结构提取，不做语义抽象**。",
        "> 口径（2026-12-26 用户裁决）：只收「用户明确提出 + 确实有后续改动行为」的事项；",
        "> 机器自助裁决（`ISSUES:` / `REWORK_ADVICE:` 自检与按标准自动降级等）一律不进候选项池。",
        "> 是否上升为经验、标「纳入经验 / 仅本案 / 待验证 / 不纳入」由人在 retro-editor 判断。",
        "",
        "- 生成时间：%s" % datetime.now().astimezone().isoformat(timespec="seconds"),
        "- 候选项：%d 条" % len(items),
        "- 阶段：%s / checkpoint：%s" % (state.get("phase", "?"), state.get("checkpoint", "?")),
        "",
        "按类别统计：" + "、".join(
            "%s %d" % (k, sum(1 for x in items if x["kind"] == k))
            for k in sorted({x["kind"] for x in items})),
        "",
        "---",
        "",
    ]
    for it in items:
        lines.extend([
            "### %s · [%s] 建议 %s · %s" % (it["id"], it["kind"], it["suggest"], it["title"]),
            "",
            "- 用户指令来源：`%s`" % it["source"],
            "- 建议适用环节：%s" % ("/".join(it.get("applies") or []) or "未指定（编辑器可改）"),
            "- 原始记录：%s" % it["raw"],
            "- 备注：%s" % (it["note"] or "—"),
            "",
        ])
    return "\n".join(lines) + "\n"


def main():
    args = parse_args()
    case = args.case
    case_dir = (os.path.abspath(case) if os.path.isdir(case)
                else os.path.join(PROJECT_ROOT, "cases", case))
    if not os.path.isdir(case_dir):
        print("ERROR: 案例目录不存在：%s" % case_dir, file=sys.stderr)
        return 2
    case_id = os.path.basename(os.path.normpath(case_dir))
    state_path = os.path.join(case_dir, "STATE.json")
    if not os.path.isfile(state_path):
        print("ERROR: 缺少 STATE.json：%s" % state_path, file=sys.stderr)
        return 2

    out_dir = os.path.abspath(args.out_dir) if args.out_dir else os.path.join(case_dir, "06_复盘")
    os.makedirs(out_dir, exist_ok=True)

    items = []
    extract_user_logs(args.user_log, items)
    aux = []
    extract_decisions(case_dir, aux)
    extract_confirmed_returns(case_dir, aux)
    state = extract_state_decisions(state_path, aux)
    if items:
        # 有主会话工作日志时，case 内留痕只作来源佐证，不重复生成候选项
        attach_sources(items, aux)
    else:
        items = aux
    items = dedup(items)

    md_path = os.path.join(out_dir, "ISSUES_ALL.md")
    json_path = os.path.join(out_dir, "ISSUES_ALL.json")
    with open(md_path, "w", encoding="utf-8") as f:
        f.write(render_md(case_id, items, state))
    with open(json_path, "w", encoding="utf-8") as f:
        json.dump({
            "case": case_id,
            "generated_at": datetime.now().astimezone().isoformat(timespec="seconds"),
            "phase": state.get("phase"),
            "checkpoint": state.get("checkpoint"),
            "scope": "user-driven-with-change-only",
            "items": items,
        }, f, ensure_ascii=False, indent=2)

    print("OK: %d 用户驱动候选项 → %s / %s" % (len(items), md_path, json_path))
    return 0


if __name__ == "__main__":
    sys.exit(main())
