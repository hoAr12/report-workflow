#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""章间门（阶段内部逐章派发前置硬 gate）

背景（2026-12-19 用户裁决）：章间流转升级为硬约束。
  - 搜集阶段（FACT）：每章事实包合规后，须经用户审阅放行（fact_reviewed=true）
    才派发下一章。
  - 撰写阶段（WRITE）：每章底稿合规后，须经用户审阅放行（write_reviewed=true）
    才派发下一章。

语义：大脑在「派发下一章 sub-agent」之前**必须**跑本脚本（fail-closed，不依赖
长程记忆 / 软纪律）。缺项即 exit 1 硬停，打印缺项清单 + 处置指引。

校验规则：
  - --stage fact  : 不存在「compliance_pass==true 但 fact_reviewed!=true」的章
                    （即：有章已搜集完但用户尚未放行 → 不得派发下一章搜集）。
  - --stage draft : 不存在「draft_compliance_pass==true 但 write_reviewed!=true」的章
                    （即：有章已撰写完但用户尚未放行 → 不得派发下一章撰写）。

与 check_phase_gate.py 的分工：
  - check_phase_gate.py  管「阶段边界」转移（FACT→WRITE、WRITE→REVIEW 等）。
  - check_chapter_gate.py 管「阶段内部」逐章派发前的章间门。
  二者互补：章间门是**即时拦截**（派发下一章前），阶段门是**事后兜底**
  （stage_completion.py 在阶段边界也会校验全章 fact_reviewed / write_reviewed）。

用法：
  python3 check_chapter_gate.py --state /path/STATE.json --stage fact
  python3 check_chapter_gate.py --state /path/STATE.json --stage draft
"""
import os
import sys
import json
import argparse


def _label(c, i):
    if isinstance(c, dict):
        for k in ("id", "chId"):
            v = c.get(k)
            if isinstance(v, str) and v:
                return v
    return "chapters[%d]" % i


def main():
    ap = argparse.ArgumentParser(description="章间门（逐章派发前置硬 gate）")
    ap.add_argument("--state", required=True, help="STATE.json 绝对路径")
    ap.add_argument("--stage", required=True, choices=("fact", "draft"),
                    help="fact=搜集阶段章间门 / draft=撰写阶段章间门")
    args = ap.parse_args()

    if not os.path.isfile(args.state):
        print("CHAPTER GATE FAIL: STATE.json 不存在: %s" % args.state)
        sys.exit(1)

    with open(args.state, "r", encoding="utf-8") as f:
        state = json.load(f)

    if not isinstance(state, dict):
        print("CHAPTER GATE FAIL: STATE 根节点不是对象")
        sys.exit(1)

    is_fact = args.stage == "fact"
    stage_name = "搜集" if is_fact else "撰写"
    done_field = "compliance_pass" if is_fact else "draft_compliance_pass"
    review_field = "fact_reviewed" if is_fact else "write_reviewed"
    evid_field = "fact_reviewed_evidence" if is_fact else "write_reviewed_evidence"
    mark_cmd = "mark-fact-reviewed" if is_fact else "mark-reviewed"
    wait_step = "C2g" if is_fact else "C5g"

    chapters = state.get("chapters")
    chapters = chapters if isinstance(chapters, list) else []

    blocked = []
    for i, c in enumerate(chapters):
        if not isinstance(c, dict):
            continue
        if c.get(done_field) is True and c.get(review_field) is not True:
            blocked.append((_label(c, i), c.get(review_field), c.get(evid_field)))

    if blocked:
        print("CHAPTER GATE FAIL: %s阶段存在「已合规但未放行」的章，不得派发下一章（%d 章）"
              % (stage_name, len(blocked)))
        for cid, rf, ev in blocked:
            print("  - %s.%s = %r（证据=%r）" % (cid, review_field, rf, ev))
        print("处置：回到 %s 章间用户审阅门，向用户回报本章审阅载体地址并显式等待"
              "「审阅通过 / 放行」信号；未收到放行前不得派发下一章。收到放行后用 "
              "`state_writer.py %s --chapter <chID> --evidence \"<用户放行时间 + 依据>\"` "
              "落凭证后重试本 gate。" % (wait_step, mark_cmd))
        sys.exit(1)

    print("CHAPTER GATE PASS: %s阶段无未放行的已合规章，可派发下一章" % stage_name)
    sys.exit(0)


if __name__ == "__main__":
    main()
