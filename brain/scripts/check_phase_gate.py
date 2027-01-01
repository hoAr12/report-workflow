#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
阶段转移闸门（STATE 是阶段完成的唯一凭证）

读 STATE.json，按 state_machine.md §三 合法转移表校验"进入目标 phase 的前置条件"。
"阶段完成"的唯一定义不在本脚本，而在 stage_completion.py 的 evaluate()——
本脚本只负责调用它 + 打印缺项 + 给处置指引，避免两处各写一套判定。

机判前置（凭证清单）：
  - FACT  -> WRITE   全章事实包合规 + 全章 fact_reviewed==true（附证据）
                     + skill_readiness.write == true
                     + write_decision.status == "approved"（用户批准进入撰写）
  - WRITE -> REVIEW  全章底稿合规 + 全章 write_reviewed==true（附证据）
                     + skill_readiness.audit == true
                     + review_decision.status == "approved"（用户批准进入审核）
  - REVIEW -> EXPORT 全章 review=="pass" + export_decision.status=="approved"
                     （D0 导出裁决门；全部 pass 只是质量前置，不是交付授权）
  - DONE   -> ARCHIVE 用户同意收尾 + 归档记录已生成 + 复盘全量留底已生成（各带 evidence）
  - 所有转移：checkpoint 必须属于合法取值表（禁 FACT_COMPLETE 等自造值）

未满足条件 => 打印缺项清单 + exit 1（硬停，不依赖长程记忆 / 软纪律）。
满足 => exit 0。缺失字段按"未满足"处理（fail-closed）。

禁止主控直接改 phase：所有转移必须跑本闸门，再由 state_writer.py transition 落盘。
禁止绕过门控写"完成"标记：标记只能由 state_writer.py 写入且强制 evidence。

用法：
  python3 check_phase_gate.py --state /path/STATE.json --from FACT --to WRITE
"""
import os
import sys
import json
import argparse

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from stage_completion import evaluate, CHECKPOINT_VALUES  # noqa: E402

# 合法转移表（与 state_machine.md §三 逐条对齐）；不在表内一律拒绝
ALLOWED_TRANSITIONS = {
    ("INIT", "FRAMEWORK"),
    ("FRAMEWORK", "FACT"),
    ("FACT", "WRITE"),
    ("WRITE", "REVIEW"),
    ("REVIEW", "WRITE"),
    ("REVIEW", "FACT"),
    ("REVIEW", "FRAMEWORK"),
    ("REVIEW", "EXPORT"),
    ("EXPORT", "DONE"),
    ("DONE", "ARCHIVE"),
}

# 目标 phase -> 完成凭证的 stage 名；未列入者只做 checkpoint 合法性检查
STAGE_BY_TARGET = {
    "FRAMEWORK": "FRAMEWORK",  # 初始化阶段，尚无 checkpoint，仅走人工门
    "WRITE": "WRITE",
    "REVIEW": "REVIEW",
    "EXPORT": "EXPORT",
    "DONE": "DONE",
    "ARCHIVE": "ARCHIVE",
}


def main():
    ap = argparse.ArgumentParser(description="阶段转移闸门")
    ap.add_argument("--state", required=True, help="STATE.json 绝对路径")
    ap.add_argument("--from", dest="frm", required=True, help="当前 phase")
    ap.add_argument("--to", dest="to", required=True, help="目标 phase")
    args = ap.parse_args()

    if not os.path.isfile(args.state):
        print("GATE FAIL: STATE.json 不存在: %s" % args.state)
        sys.exit(1)

    with open(args.state, "r", encoding="utf-8") as f:
        state = json.load(f)

    key = (args.frm, args.to)
    if key not in ALLOWED_TRANSITIONS:
        print("GATE FAIL: 非法转移 %s -> %s（不在 state_machine.md §三 合法转移表内）"
              % (args.frm, args.to))
        sys.exit(1)

    stage = STAGE_BY_TARGET.get(args.to)
    ok, missing = evaluate(state, stage) if stage else evaluate(state, None)

    if not ok:
        print("GATE FAIL: %s -> %s（完成凭证缺失 %d 项）" %
              (args.frm, args.to, len(missing)))
        for m in missing:
            print("  - %s" % m)
        if key == ("DONE", "ARCHIVE"):
            print("处置：不得进入 ARCHIVE。用户须在 D5 显式同意收尾（archive_decision=approved），"
                  "再由 archive_project.py 生成归档记录、retro_extract.py 生成全量留底，"
                  "用 state_writer.py mark-archived --evidence 落凭证后重试；经验正文允许 0 条。")
        elif key == ("FACT", "WRITE"):
            print("处置：不得进入 WRITE。事实包合规 + 逐章审阅放行（fact_reviewed）+ "
                  "write 就绪只是质量前置，还须用户显式批准进入撰写：brain 停下来向用户"
                  "报告搜集成果，取得放行后写 STATE.write_decision.status='approved'、"
                  "checkpoint='FACT_CONFIRMED' 再重试；切勿自动推进。"
                  "若缺 fact_reviewed，先回到 C2g 章间审阅门逐章 mark-fact-reviewed。")
        elif key == ("WRITE", "REVIEW"):
            print("处置：不得进入 REVIEW。底稿合规 + 逐章审阅放行只是质量前置，"
                  "还须用户显式批准进入审核：brain 停下来向用户报告撰写成果，"
                  "取得放行后写 STATE.review_decision.status='approved'、"
                  "checkpoint='WRITE_CONFIRMED' 再重试；切勿自动推进。")
        elif key == ("REVIEW", "EXPORT"):
            print("处置：不得进入 EXPORT，更不得派发④『最终章』或产出导出物。"
                  "导出时机由用户在大脑 D0 裁决门决定：先回报 review-viewer 地址与全章审核结果，"
                  "取得显式放行后写 STATE.export_decision.status='approved'、"
                  "checkpoint='EXPORT_CONFIRMED' 再重试；切勿擅自推进。")
        else:
            print("处置：不得进入 %s。缺项即视为该阶段未完成——"
                  "先补齐凭证（由 state_writer.py 带 evidence 写入），"
                  "再跑本闸门；严禁主控直接改 phase 绕过凭证。" % args.to)
        sys.exit(1)

    suffix = "" if stage else "（无额外机判前置，仍有人工门）"
    print("GATE PASS: %s -> %s（完成凭证齐备%s）" % (args.frm, args.to, suffix))
    sys.exit(0)


if __name__ == "__main__":
    main()
