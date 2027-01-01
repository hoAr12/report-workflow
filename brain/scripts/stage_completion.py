#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""阶段完成凭证的唯一定义与机判（STATE 是阶段完成的唯一凭证）。

设计原则（2026-11-30 用户裁决）：
  STATE 是阶段完成的**唯一凭证**。凭证在且合法 ⇒ 允许推进；
  凭证缺失或非法 ⇒ 禁止推进，**无论"实际上做没做"**。

本模块是"阶段完成"的**唯一定义处**：
  - `evaluate(state, stage)` 返回 (是否完成, 缺项清单)
  - `check_phase_gate.py` 与 `state_writer.py` 都调用它，不各自实现判定
  - 严格按 state_machine.md schema 的规范字段名检查；**不兼容野生字段**
    （历史项目用 chId / draft_status 等属状态漂移，单独补记，不让脚本迁就）

stage 取"目标 phase"：WRITE / REVIEW / EXPORT / DONE / ARCHIVE。
（进入 WRITE = FACT 完成；进入 REVIEW = WRITE 完成；进入 EXPORT = REVIEW 完成；
  进入 ARCHIVE = DONE 之后用户同意收尾，归档记录与复盘留底均已生成。）

凭证清单：
  进入 WRITE : skill_readiness.write==true + 全章 compliance_pass==true
               + 全章 fact_reviewed==true + 全章 fact_reviewed_evidence 非空
               + write_decision.status=="approved"（FACT→WRITE 用户批准门）
  进入 REVIEW: skill_readiness.audit==true + 全章 draft_compliance_pass==true
               + 全章 write_reviewed==true + 全章 write_reviewed_evidence 非空
               + review_decision.status=="approved"（WRITE→REVIEW 用户批准门）
  进入 EXPORT: 全章 review=="pass" + export_decision.status=="approved"
  进入 DONE  : export_decision.status=="approved"（EXPORT_DONE 是转移**后**写入的
               终态标记，不能当前置；导出物存在性由 D2 脚本另验）
  进入 ARCHIVE: archive_decision.status=="approved" + archive_record.status=="generated"
               且 file/evidence 非空 + retrospective.issues_file 非空且 evidence 非空
               （ARCHIVE_DONE 是转移**后**写入的终态标记，不能当前置）

所有转移额外检查 checkpoint 必须属于合法取值表（禁止 FACT_COMPLETE 等自造值）。
"""
import sys

# 与 state_machine.md §三 的 checkpoint 取值表逐字一致
CHECKPOINT_VALUES = (
    "INIT_COMPLETE",
    "FRAMEWORK_CONFIRMED",
    "FACT_CONFIRMED",
    "WRITE_CONFIRMED",
    "EXPORT_CONFIRMED",
    "EXPORT_DONE",
    "ARCHIVE_CONFIRMED",
    "ARCHIVE_DONE",
)

# 凭证字段（规范名，禁止替代表达）——与 state_machine.md schema 对齐
EVIDENCE_FIELDS = {
    "fact_compliance": "compliance_pass",
    "fact_review": "fact_reviewed",
    "fact_review_evidence": "fact_reviewed_evidence",
    "draft_compliance": "draft_compliance_pass",
    "user_review": "write_reviewed",
    "user_review_evidence": "write_reviewed_evidence",
    "review_pass": "review",
}


def _chapters(state):
    cs = state.get("chapters")
    return cs if isinstance(cs, list) else []


def _chapter_label(ch, index):
    """仅用于缺项报文定位，不参与凭证判定（不因 chId 存在就视为合规）。"""
    if isinstance(ch, dict):
        for k in ("id", "chId"):
            v = ch.get(k)
            if isinstance(v, str) and v:
                return v
    return "chapters[%d]" % index


def _chapters_nonempty(state, label, missing):
    cs = _chapters(state)
    if not cs:
        missing.append("%s：chapters 为空或非法（无任何章节凭证）" % label)
    return cs


def _all_true(state, field, label, missing):
    """全章某字段必须严格 == True（缺字段 / false / 非 bool 均判缺）。"""
    for i, ch in enumerate(_chapters_nonempty(state, label, missing)):
        cid = _chapter_label(ch, i)
        if not isinstance(ch, dict) or ch.get(field) is not True:
            missing.append("%s.%s = %r（期望 true）" %
                           (cid, field, ch.get(field) if isinstance(ch, dict) else None))


def _all_pass(state, field, label, missing):
    """全章审核结果必须严格 == 'pass'。"""
    for i, ch in enumerate(_chapters_nonempty(state, label, missing)):
        cid = _chapter_label(ch, i)
        if not isinstance(ch, dict) or ch.get(field) != "pass":
            missing.append("%s.%s = %r（期望 'pass'）" %
                           (cid, field, ch.get(field) if isinstance(ch, dict) else None))


def _all_evidence(state, field, label, missing):
    """全章证据字段必须是非空字符串（完成标记必须带证据）。"""
    for i, ch in enumerate(_chapters_nonempty(state, label, missing)):
        cid = _chapter_label(ch, i)
        v = ch.get(field) if isinstance(ch, dict) else None
        if not isinstance(v, str) or not v.strip():
            missing.append("%s.%s = %r（必填：来源脚本 / RETURN 判定 / 用户放行时间）" %
                           (cid, field, v))


def _require_nonempty(state, path, missing):
    """字符串字段必须存在且非空（归档文件与 evidence 凭证）。"""
    cur = state
    for part in path.split("."):
        if not isinstance(cur, dict) or part not in cur:
            missing.append("%s = 缺失（期望非空字符串）" % path)
            return
        cur = cur[part]
    if not isinstance(cur, str) or not cur.strip():
        missing.append("%s = %r（期望非空字符串）" % (path, cur))


def _require(state, path, expected, missing):
    cur = state
    for part in path.split("."):
        if not isinstance(cur, dict) or part not in cur:
            missing.append("%s = 缺失（期望 %r）" % (path, expected))
            return
        cur = cur[part]
    if cur != expected or (isinstance(expected, bool) and type(cur) is not bool):
        missing.append("%s = %r（期望 %r）" % (path, cur, expected))


def evaluate(state, stage):
    """判断进入目标阶段所需的完成凭证是否齐备。

    返回 (completed: bool, missing: list[str])。缺项清单可直接给用户看。
    """
    if not isinstance(state, dict):
        return False, ["STATE 根节点不是对象"]

    missing = []

    # checkpoint 合法性：除 INIT→FRAMEWORK（此时 checkpoint 尚未落盘）外，
    # 所有受门控转移都检查，杜绝 FACT_COMPLETE 一类自造值
    if stage != "FRAMEWORK":
        ck = state.get("checkpoint")
        if ck not in CHECKPOINT_VALUES:
            missing.append("checkpoint = %r（非法；合法取值：%s）" %
                           (ck, " · ".join(CHECKPOINT_VALUES)))

    if stage == "WRITE":
        _require(state, "skill_readiness.write", True, missing)
        _all_true(state, EVIDENCE_FIELDS["fact_compliance"], "事实包合规", missing)
        _all_true(state, EVIDENCE_FIELDS["fact_review"], "章间用户审阅放行（搜集）", missing)
        _all_evidence(state, EVIDENCE_FIELDS["fact_review_evidence"],
                      "章间审阅放行证据（搜集）", missing)
        _require(state, "write_decision.status", "approved", missing)

    elif stage == "REVIEW":
        _require(state, "skill_readiness.audit", True, missing)
        _all_true(state, EVIDENCE_FIELDS["draft_compliance"], "底稿合规", missing)
        _all_true(state, EVIDENCE_FIELDS["user_review"], "章间用户审阅放行", missing)
        _all_evidence(state, EVIDENCE_FIELDS["user_review_evidence"],
                      "章间审阅放行证据", missing)
        _require(state, "review_decision.status", "approved", missing)

    elif stage == "EXPORT":
        _all_pass(state, EVIDENCE_FIELDS["review_pass"], "全章审核 pass", missing)
        _require(state, "export_decision.status", "approved", missing)

    elif stage == "DONE":
        # EXPORT_DONE 是转移**之后**由 D3 写入的终态标记，不能作为转移前置（循环论证）。
        # 前置凭证 = 导出已获用户批准；导出物存在性由 D2 脚本另验。
        _require(state, "export_decision.status", "approved", missing)

    elif stage == "ARCHIVE":
        # ARCHIVE_DONE 是转移**之后**写入的终态标记，不能作为转移前置。
        # 归档前必须：用户同意收尾 + 归档记录已生成且留痕 + 复盘全量留底已生成且留痕。
        # 经验正文允许 0 条（用户未勾选），不列为凭证。
        _require(state, "archive_decision.status", "approved", missing)
        _require(state, "archive_record.status", "generated", missing)
        _require_nonempty(state, "archive_record.file", missing)
        _require_nonempty(state, "archive_record.evidence", missing)
        _require_nonempty(state, "retrospective.issues_file", missing)
        _require_nonempty(state, "retrospective.evidence", missing)

    else:
        # 无凭证定义的阶段（如 INIT→FRAMEWORK）仍受 checkpoint 合法性约束，
        # 其余前置由 runbook 的人工门负责。
        pass

    return (not missing), missing


if __name__ == "__main__":
    # 直接调用：python3 stage_completion.py --state X --stage WRITE
    import argparse
    import json
    import os

    ap = argparse.ArgumentParser(description="阶段完成凭证机判")
    ap.add_argument("--state", required=True)
    ap.add_argument("--stage", required=True,
                    help="目标 phase：WRITE / REVIEW / EXPORT / DONE / ARCHIVE")
    args = ap.parse_args()
    if not os.path.isfile(args.state):
        print("COMPLETION FAIL: STATE 不存在: %s" % args.state)
        sys.exit(1)
    with open(args.state, "r", encoding="utf-8") as f:
        obj = json.load(f)
    ok, miss = evaluate(obj, args.stage)
    if ok:
        print("COMPLETION PASS: %s 阶段凭证齐备" % args.stage)
        sys.exit(0)
    print("COMPLETION FAIL: %s 阶段凭证缺失 %d 项" % (args.stage, len(miss)))
    for m in miss:
        print("  - %s" % m)
    sys.exit(1)
