#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""STATE 完成标记的唯一写入器（强制 evidence + 原子写入）。

原则（2026-11-30 用户裁决）：STATE 是阶段完成的唯一凭证；凭证不在即未完成。
因此所有"完成标记"必须经本脚本写入，且**强制附 evidence**（来源脚本 /
RETURN 判定 / 用户放行时间），禁止手工编辑 STATE 添加标记。

子命令：
  mark-reviewed    --chapter chN --evidence "..."   写 chapters[].write_reviewed=true（C5g）
                   --all                            一次放行全部章节（须逐章依据充分）
  mark-fact-reviewed --chapter chN --evidence "..." 写 chapters[].fact_reviewed=true（C2g）
                   --all                            一次放行全部章节（须逐章依据充分）
  mark-compliance  --stage fact|draft --chapter chN --evidence "..."
                                                    写合规凭证 + 证据
  mark-review-pass --chapter chN --evidence "..."   写 chapters[].review="pass"（C8）
  set-export       --status approved|deferred|rework|none --evidence "..."
                                                    写 export_decision；approved 时
                                                    同步 checkpoint=EXPORT_CONFIRMED
  set-write-decision --status approved|deferred|pending_decision|none --evidence "..."
                                                    写 write_decision（FACT→WRITE 用户批准门）；
                                                    approved 时同步 checkpoint=FACT_CONFIRMED
  set-review-decision --status approved|deferred|pending_decision|none --evidence "..."
                                                    写 review_decision（WRITE→REVIEW 用户批准门）；
                                                    approved 时同步 checkpoint=WRITE_CONFIRMED
  set-checkpoint   --value <合法值> --evidence "..." 单独调整 checkpoint（受合法值校验）
  set-archive-decision --status approved|deferred|pending_decision|none --evidence "..."
                                                    写归档收尾裁决；approved 时同步
                                                    checkpoint=ARCHIVE_CONFIRMED
  mark-archived    --archive-file <path> --issues-file <path> [--lessons-file <path>]
                   --evidence "..."                   写归档记录与复盘留底凭证（校验文件存在）
  transition       --from X --to Y --evidence "..." **先跑 check_phase_gate.py**，
                                                    通过后才写 phase（禁止绕过门控）

通用约束：
  - --evidence 必填且非空；写明依据（哪个脚本 PASS / 哪条 RETURN 判定 / 用户何时放行）
  - 临时文件 + os.replace 原子写入，防半写
  - 自动维护 updated 时间戳
  - 不写正文、不写摘要，只写索引级字段与证据
"""
import os
import sys
import json
import argparse
import tempfile
import subprocess
from datetime import datetime

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from stage_completion import CHECKPOINT_VALUES  # noqa: E402

EVIDENCE_SUFFIX = {
    "write_reviewed": "write_reviewed_evidence",
    "fact_reviewed": "fact_reviewed_evidence",
    "compliance_pass": "compliance_evidence",
    "draft_compliance_pass": "draft_compliance_evidence",
    "review": "review_evidence",
}


def now_iso():
    return datetime.now().astimezone().isoformat(timespec="seconds")


def load_state(path):
    with open(path, "r", encoding="utf-8") as f:
        st = json.load(f)
    if not isinstance(st, dict):
        raise ValueError("STATE 根节点不是对象")
    return st


def atomic_write(path, state):
    state["updated"] = now_iso()
    d = os.path.dirname(os.path.abspath(path))
    fd, tmp = tempfile.mkstemp(prefix=".STATE-", suffix=".json", dir=d)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(state, f, ensure_ascii=False, indent=2)
            f.write("\n")
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, path)
    except Exception:
        if os.path.exists(tmp):
            os.unlink(tmp)
        raise


def find_chapter(state, chapter_id):
    cs = state.get("chapters")
    if not isinstance(cs, list):
        return None
    for c in cs:
        if isinstance(c, dict) and (c.get("id") == chapter_id or c.get("chId") == chapter_id):
            return c
    return None


def require_evidence(args):
    e = (args.evidence or "").strip()
    if not e:
        raise ValueError("--evidence 必填且非空（来源脚本 / RETURN 判定 / 用户放行时间）")
    return e


def cmd_mark_reviewed(args, state, evidence):
    targets = []
    if args.all:
        targets = [c for c in state.get("chapters", []) if isinstance(c, dict)]
        if not targets:
            raise ValueError("chapters 为空，无可放行章节")
    else:
        c = find_chapter(state, args.chapter)
        if c is None:
            raise ValueError("找不到章节 %s（按 id / chId 匹配）" % args.chapter)
        targets = [c]
    ts = now_iso()
    for c in targets:
        c["write_reviewed"] = True
        c[EVIDENCE_SUFFIX["write_reviewed"]] = evidence
        c["write_reviewed_at"] = ts
    print("已放行 %d 章：%s" % (len(targets), evidence))


def cmd_mark_fact_reviewed(args, state, evidence):
    """写搜集阶段章间用户审阅放行（C2g）：chapters[].fact_reviewed=true + 证据。"""
    targets = []
    if args.all:
        targets = [c for c in state.get("chapters", []) if isinstance(c, dict)]
        if not targets:
            raise ValueError("chapters 为空，无可放行章节")
    else:
        c = find_chapter(state, args.chapter)
        if c is None:
            raise ValueError("找不到章节 %s（按 id / chId 匹配）" % args.chapter)
        targets = [c]
    ts = now_iso()
    for c in targets:
        c["fact_reviewed"] = True
        c[EVIDENCE_SUFFIX["fact_reviewed"]] = evidence
        c["fact_reviewed_at"] = ts
    print("已放行 %d 章（搜集）：%s" % (len(targets), evidence))


def cmd_mark_compliance(args, state, evidence):
    c = find_chapter(state, args.chapter)
    if c is None:
        raise ValueError("找不到章节 %s" % args.chapter)
    field = "compliance_pass" if args.stage == "fact" else "draft_compliance_pass"
    c[field] = True
    c[EVIDENCE_SUFFIX[field]] = evidence
    print("已标记 %s.%s=true（%s）" % (args.chapter, field, evidence))


def cmd_mark_review_pass(args, state, evidence):
    c = find_chapter(state, args.chapter)
    if c is None:
        raise ValueError("找不到章节 %s" % args.chapter)
    c["review"] = "pass"
    c[EVIDENCE_SUFFIX["review"]] = evidence
    c.setdefault("attempts", {})["review"] = c.get("attempts", {}).get("review", 0) + 1
    print("已标记 %s.review='pass'（%s）" % (args.chapter, evidence))


def cmd_set_export(args, state, evidence):
    st = args.status
    if st not in ("none", "pending_decision", "approved", "deferred", "rework"):
        raise ValueError("非法 export status: %s" % st)
    state["export_decision"] = {
        "status": st,
        "decided_at": now_iso(),
        "note": evidence,
    }
    if st == "approved":
        state["checkpoint"] = "EXPORT_CONFIRMED"
    print("已写 export_decision.status=%s（%s）" % (st, evidence))


def cmd_set_write_decision(args, state, evidence):
    st = args.status
    if st not in ("none", "pending_decision", "approved", "deferred"):
        raise ValueError("非法 write status: %s" % st)
    state["write_decision"] = {
        "status": st,
        "decided_at": now_iso(),
        "note": evidence,
    }
    if st == "approved":
        state["checkpoint"] = "FACT_CONFIRMED"
    print("已写 write_decision.status=%s（%s）" % (st, evidence))


def cmd_set_review_decision(args, state, evidence):
    st = args.status
    if st not in ("none", "pending_decision", "approved", "deferred"):
        raise ValueError("非法 review status: %s" % st)
    state["review_decision"] = {
        "status": st,
        "decided_at": now_iso(),
        "note": evidence,
    }
    if st == "approved":
        state["checkpoint"] = "WRITE_CONFIRMED"
    print("已写 review_decision.status=%s（%s）" % (st, evidence))


def cmd_set_checkpoint(args, state, evidence):
    if args.value not in CHECKPOINT_VALUES:
        raise ValueError("非法 checkpoint %r（合法：%s）" %
                         (args.value, " · ".join(CHECKPOINT_VALUES)))
    state["checkpoint"] = args.value
    state["checkpoint_evidence"] = evidence
    print("已写 checkpoint=%s（%s）" % (args.value, evidence))


def cmd_set_archive_decision(args, state, evidence):
    st = args.status
    if st not in ("none", "pending_decision", "approved", "deferred"):
        raise ValueError("非法 archive status: %s" % st)
    state["archive_decision"] = {
        "status": st,
        "decided_at": now_iso(),
        "note": evidence,
    }
    if st == "approved":
        state["checkpoint"] = "ARCHIVE_CONFIRMED"
    print("已写 archive_decision.status=%s（%s）" % (st, evidence))


def cmd_mark_archived(args, state, evidence):
    for label, path in (("归档记录", args.archive_file), ("复盘全量留底", args.issues_file),
                        ("经验正文", args.lessons_file)):
        if path and not os.path.isfile(path):
            raise ValueError("%s文件不存在：%s" % (label, path))
    state["archive_record"] = {
        "status": "generated",
        "file": args.archive_file,
        "generated_at": now_iso(),
        "evidence": evidence,
    }
    state["retrospective"] = {
        "status": "exported" if args.lessons_file else "draft",
        "issues_file": args.issues_file,
        "lessons_file": args.lessons_file,
        "evidence": evidence,
    }
    print("已写归档记录与复盘留底凭证（%s）" % evidence)


def cmd_transition(args, state, evidence):
    # 强制先跑门控；门控不通过则拒绝写 phase（不提供 --force 绕过）
    gate = os.path.join(HERE, "check_phase_gate.py")
    proc = subprocess.run(
        [sys.executable, gate, "--state", args.state, "--from", args.frm, "--to", args.to],
        capture_output=True, text=True,
    )
    sys.stdout.write(proc.stdout)
    sys.stderr.write(proc.stderr)
    if proc.returncode != 0:
        raise RuntimeError("门控未通过，拒绝写 phase（证据未落盘）")
    transitions = state.setdefault("phase_transitions", [])
    transitions.append({
        "from": args.frm,
        "to": args.to,
        "at": now_iso(),
        "evidence": evidence,
        "gate": "PASS",
    })
    state["phase"] = args.to
    state["phase_entered_at"] = now_iso()
    print("已转移 phase: %s -> %s（%s）" % (args.frm, args.to, evidence))


def build_parser():
    ap = argparse.ArgumentParser(description="STATE 完成标记写入器（强制 evidence）")
    ap.add_argument("--state", required=True, help="STATE.json 绝对路径")
    sub = ap.add_subparsers(dest="cmd", required=True)

    p = sub.add_parser("mark-reviewed", help="写章间用户审阅放行（撰写 C5g）")
    p.add_argument("--chapter", help="章 ID（id / chId）")
    p.add_argument("--all", action="store_true", help="放行全部章节")
    p.add_argument("--evidence", required=True)

    p = sub.add_parser("mark-fact-reviewed", help="写章间用户审阅放行（搜集 C2g）")
    p.add_argument("--chapter", help="章 ID（id / chId）")
    p.add_argument("--all", action="store_true", help="放行全部章节")
    p.add_argument("--evidence", required=True)

    p = sub.add_parser("mark-compliance", help="写事实包/底稿合规凭证")
    p.add_argument("--stage", choices=("fact", "draft"), required=True)
    p.add_argument("--chapter", required=True)
    p.add_argument("--evidence", required=True)

    p = sub.add_parser("mark-review-pass", help="写审核 pass 凭证")
    p.add_argument("--chapter", required=True)
    p.add_argument("--evidence", required=True)

    p = sub.add_parser("set-export", help="写导出裁决")
    p.add_argument("--status", required=True,
                   choices=("none", "pending_decision", "approved", "deferred", "rework"))
    p.add_argument("--evidence", required=True)

    p = sub.add_parser("set-write-decision", help="写搜集→撰写用户批准裁决（FACT→WRITE）")
    p.add_argument("--status", required=True,
                   choices=("none", "pending_decision", "approved", "deferred"))
    p.add_argument("--evidence", required=True)

    p = sub.add_parser("set-review-decision", help="写撰写→审核用户批准裁决（WRITE→REVIEW）")
    p.add_argument("--status", required=True,
                   choices=("none", "pending_decision", "approved", "deferred"))
    p.add_argument("--evidence", required=True)

    p = sub.add_parser("set-checkpoint", help="写 checkpoint（受合法值校验）")
    p.add_argument("--value", required=True)
    p.add_argument("--evidence", required=True)

    p = sub.add_parser("set-archive-decision", help="写归档收尾裁决（D5）")
    p.add_argument("--status", required=True,
                   choices=("none", "pending_decision", "approved", "deferred"))
    p.add_argument("--evidence", required=True)

    p = sub.add_parser("mark-archived", help="写归档记录 + 复盘留底凭证（校验文件存在）")
    p.add_argument("--archive-file", required=True)
    p.add_argument("--issues-file", required=True)
    p.add_argument("--lessons-file", default=None)
    p.add_argument("--evidence", required=True)

    p = sub.add_parser("transition", help="跑门控通过后写 phase")
    p.add_argument("--from", dest="frm", required=True)
    p.add_argument("--to", required=True)
    p.add_argument("--evidence", required=True)

    return ap


def main():
    args = build_parser().parse_args()
    if not os.path.isfile(args.state):
        print("STATE 不存在: %s" % args.state)
        sys.exit(1)
    try:
        evidence = require_evidence(args)
        state = load_state(args.state)
        handlers = {
            "mark-reviewed": cmd_mark_reviewed,
            "mark-fact-reviewed": cmd_mark_fact_reviewed,
            "mark-compliance": cmd_mark_compliance,
            "mark-review-pass": cmd_mark_review_pass,
            "set-export": cmd_set_export,
            "set-write-decision": cmd_set_write_decision,
            "set-review-decision": cmd_set_review_decision,
            "set-checkpoint": cmd_set_checkpoint,
            "set-archive-decision": cmd_set_archive_decision,
            "mark-archived": cmd_mark_archived,
            "transition": cmd_transition,
        }
        handlers[args.cmd](args, state, evidence)
        atomic_write(args.state, state)
        print("STATE 已原子写入: %s" % args.state)
    except Exception as exc:
        print("WRITE FAIL: %s: %s" % (type(exc).__name__, exc))
        sys.exit(1)


if __name__ == "__main__":
    main()
