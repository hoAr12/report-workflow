#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
collect skill 事实包字段自检脚本（X-01..X-12）

用法:
  python3 check_fact_fields.py --file <fact.md> \
      [--expect-pid <PROJECT_ID>] [--expect-fw <v1.2>] [--expect-std <v1>] \
      [--legacy]

退出码:
  0 = 通过（无 FAIL）
  1 = 存在 FAIL

设计要点（与 TASK_collect契约升级 对齐）:
  - --legacy 模式：所有问题降级为 WARN，退出码恒为 0（供 6 个历史事实包过渡）。
  - 非 legacy 模式：X-01（越界字段白名单）为 FAIL；其余 X-02..X-12 当前为 WARN 级，
    待「事实包编辑器」治理历史文件后，可将对应严重度上调为 FAIL（脚本已预留 severity 参数）。
  - 文本模式结尾固定打印 `SELFCHECK_EXIT=<0|1>`；`--json` 模式输出
    `{"pass":bool,"issues":[...],"warnings":[...]}`（对齐 framework/write 的跨 skill 输出契约，
    见 brain/references/cross_skill_contracts.md §三）。退出码两种模式一致：0=pass / 1=fail。
"""

import argparse
import re
import sys
import json

WHITELIST = ['指标', '形态', '值', '单位', '口径', '来源(Tier)', '采集日期', '档位', '来源链接']
LEGACY_ALIAS = {'来源', '采集'}  # 历史缩写，legacy 下接受
FORBIDDEN = ['影响', '说明', '注', '分析']

ID_RE = re.compile(r'^(DP-ch|A-ch|补充-ch)[^\s|]*')
TRIPLE_RE = re.compile(
    r'PROJECT_ID\s*=\s*([^\s;]+)\s*;?\s*FRAMEWORK_VERSION\s*=\s*([^\s;]+)\s*;?\s*STANDARD_VERSION\s*=\s*([^\s;]+)'
)
COVERAGE_RE = re.compile(r'覆盖率\s*[:：]\s*(\d+)\s*/\s*(\d+)')
FORM_RE = re.compile(
    r'^\[(D|A)\]'
    r'(\[(数·(单点|时序)|文·(政策|趋势)|案)(\·[^]]*)?\])?$'
)
FORM_SUPPLEMENT = '[补充·不计入N]'
SECTION_RE = re.compile(r'^##\s+')


def parse_blocks(lines):
    """返回 [(block_id, [body_lines])]，兼容行式(ch1-3,5)与管道式(ch4,6)。"""
    blocks = []
    cur_id = None
    buf = []
    for ln in lines:
        m = ID_RE.match(ln)
        if m:
            if cur_id is not None:
                blocks.append((cur_id, buf))
            cur_id = m.group(0)
            buf = [ln]
        elif cur_id is not None:
            stripped = ln.strip()
            if stripped == '' or stripped == '---' or ln.startswith('## '):
                blocks.append((cur_id, buf))
                cur_id = None
                buf = []
            else:
                buf.append(ln)
    if cur_id is not None:
        blocks.append((cur_id, buf))
    return blocks


def extract_fields(block_lines):
    """从 block 行中抽取 字段名->值（兼容管道式单行）。"""
    fields = {}
    segments = []
    for ln in block_lines:
        if '|' in ln:
            segments.extend(p.strip() for p in ln.split('|'))
        else:
            segments.append(ln.strip())
    for seg in segments:
        if not seg:
            continue
        m = re.match(r'^([^:：]+?)\s*[:：]\s*(.*)$', seg)
        if m:
            label = m.group(1).strip()
            val = m.group(2).strip()
            # 跳过块 ID 行（如 DP-ch4-1-01，无冒号）
            fields[label] = val
    return fields


def compute_coverage(dp_blocks):
    """返回 (M, N, missing_ids)。N = DP-ch 块数；M = N − 值字段含 [*] 的块数。
    仅『值』字段计入缺失（口径等其他字段的 [*] 不计），与契约覆盖率定义一致。"""
    N = len(dp_blocks)
    missing = []
    for bid, blk in dp_blocks:
        fld = extract_fields(blk)
        if '[*]' in fld.get('值', ''):
            missing.append(bid)
    return N - len(missing), N, missing


def main():
    ap = argparse.ArgumentParser(description='collect skill 事实包字段自检（X-01..X-12）')
    ap.add_argument('--file', required=True, help='事实包 markdown 路径')
    ap.add_argument('--expect-pid', default=None, help='期望 PROJECT_ID')
    ap.add_argument('--expect-fw', default=None, help='期望 FRAMEWORK_VERSION')
    ap.add_argument('--expect-std', default=None, help='期望 STANDARD_VERSION')
    ap.add_argument('--legacy', action='store_true',
                    help='历史文件兼容模式：所有问题降级为 WARN，退出码恒 0')
    ap.add_argument('--fix-coverage', action='store_true',
                    help='将文件头 覆盖率: M/N 覆盖为脚本自动解析值（默认仅告警不写回）')
    ap.add_argument('--json', action='store_true',
                    help='输出结构化 JSON：{"pass":bool,"issues":[...],"warnings":[...]}（对齐 framework/write 契约）')
    args = ap.parse_args()

    with open(args.file, encoding='utf-8') as f:
        raw = f.read()
    lines = raw.split('\n')

    fails = []
    warns = []

    def emit(rule, lineno, msg, severity):
        if severity == 'FAIL':
            fails.append((rule, lineno, msg))
        else:
            warns.append((rule, lineno, msg))

    # ---------- X-01 / X-09 : 越界字段白名单（影响/说明/注/分析 等） ----------
    forbidden_hits = []
    for i, line in enumerate(lines, 1):
        m = re.match(r'^\s*(影响|说明|注|分析)\s*[:：]', line)
        if m:
            forbidden_hits.append((i, m.group(1)))
    for i, lab in forbidden_hits:
        emit('X-01', i, '越界字段「%s」不在九字段白名单（违反事实包不含解释性文字）' % lab,
             'FAIL' if not args.legacy else 'WARN')
    if forbidden_hits:
        emit('X-09', forbidden_hits[0][0],
             'DP/文件含解释性字段 %d 处（与 X-01 同源，见明细）' % len(forbidden_hits), 'WARN')

    # ---------- 解析 DP/A/补充 块 ----------
    blocks = parse_blocks(lines)
    dp_blocks = [(bid, blk) for bid, blk in blocks if bid.startswith('DP-ch')]
    M_calc, N_calc, missing_ids = compute_coverage(dp_blocks)

    # ---------- X-02 : 每条 DP 含九字段（缺 来源链接 → WARN） ----------
    missing_link = 0
    for bid, blk in dp_blocks:
        fld = extract_fields(blk)
        if '来源链接' not in fld:
            missing_link += 1
    if missing_link:
        emit('X-02', 0, '%d 个 DP 缺「来源链接」字段（历史文件兼容：WARN）' % missing_link, 'WARN')

    # ---------- X-03 : DP-ID 格式合规且唯一 ----------
    all_ids = [bid for bid, _ in blocks]
    for d in set(x for x in all_ids if all_ids.count(x) > 1):
        emit('X-03', 0, 'DP-ID 重复：%s' % d, 'WARN')
    for bid, _ in blocks:
        if not re.match(r'^(DP|A|补充)-ch\d+(-\d+)*$', bid):
            emit('X-03', 0, 'DP-ID 格式不合规：%s' % bid, 'WARN')

    # ---------- X-04 : 覆盖率 M/N 自洽（M<=N） ----------
    cm = COVERAGE_RE.search(raw)
    if not cm:
        emit('X-04', 0, '文件头缺少 覆盖率: M/N', 'WARN')
    else:
        mn, nn = int(cm.group(1)), int(cm.group(2))
        if mn > nn:
            emit('X-04', 0, '覆盖率 M>N：%d/%d' % (mn, nn), 'WARN')

    # ---------- X-05 : M<N 时正文须有 [*] ----------
    if cm and int(cm.group(1)) < int(cm.group(2)):
        if '[*]' not in raw:
            emit('X-05', 0, '覆盖率 %s/%s 但正文未出现 [*] 标记' % (cm.group(1), cm.group(2)), 'WARN')

    # ---------- X-12 : 覆盖率自算 vs 文件头自报（契约：以脚本为准，禁止手填） ----------
    if cm:
        m_hdr, n_hdr = int(cm.group(1)), int(cm.group(2))
        if (m_hdr, n_hdr) != (M_calc, N_calc):
            emit('X-12', 0, '覆盖率头自报 %d/%d 与脚本实算 %d/%d 不一致（以脚本为准；可加 --fix-coverage 覆盖头）'
                 % (m_hdr, n_hdr, M_calc, N_calc), 'WARN')

    # ---------- X-06 : [案] 节须有案例属性矩阵表 ----------
    has_case = '[案]' in raw
    has_table = '|' in raw and re.search(r'^\s*\|.+\|.+\|', raw, re.M) is not None
    if has_case and not has_table:
        emit('X-06', 0, '含 [案] 类型但未见案例属性矩阵表（历史文件兼容：WARN）', 'WARN')

    # ---------- X-07 : 来源链接格式 + 全期同源启发式高风险提示 ----------
    hetero_seen = set()  # 按(口径,链接)去重，每组全期同源仅提示一次
    for bid, blk in dp_blocks:
        fld = extract_fields(blk)
        if '来源链接' not in fld:
            continue
        val = fld['来源链接']
        # 时序 DP 的 来源链接 可能用 ；，、 并列多条（逐期对应），逐项校验
        parts = re.split(r'[；;，,、]', val)
        bad = []
        link_parts = []
        for p in parts:
            p = p.strip()
            if not p:
                continue
            if p.startswith('http://') or p.startswith('https://') or re.match(r'^\s*无\s*·', p):
                link_parts.append(p)
            else:
                bad.append(p[:40])
        if bad:
            emit('X-07', 0, '%s 来源链接格式非法：%s' % (bid, '；'.join(bad)), 'WARN')
        # 全期同源 启发式（软纪律→硬提示）：标"全期同源"却未必真正逐期核实
        kou = fld.get('口径', '')
        if '全期同源' in kou:
            if re.match(r'^\s*无\s*·', val.strip()):
                emit('X-07', 0, '%s 标「全期同源」却填「无·」链接，矛盾：同源须有确认含各期的真源页面' % bid, 'WARN')
            elif len(link_parts) <= 1:
                # 单链 → 高风险：全期同源 须确认真源含各期，提示人工抽验
                # 跨度从 指标+值+口径 抽取年份（口径常注明"含2021–2025"，为组级属性）；算不出则标注
                ytext = fld.get('指标', '') + fld.get('值', '') + kou
                years = [int(y) for y in re.findall(r'(?:19|20)\d{2}', ytext)]
                span = (max(years) - min(years)) if years else 0
                series = re.sub(r'[（(]\d{4}[）)]', '', fld.get('指标', ''))  # 剥年份括号得序列名
                key = (series, val.strip())  # 按(序列名,链接)去重，同序列仅提示一次
                if key not in hetero_seen:
                    hetero_seen.add(key)
                    span_msg = ('跨 %d 年' % span) if span >= 1 else '组级跨度未在口径标注'
                    emit('X-07', 0, '%s 标「全期同源」但仅单链（%s），建议人工抽验真源页面是否真含各期数据（同组已归并提示）' % (bid, span_msg), 'WARN')

    # ---------- X-08 : 体积上限 ----------
    nchars = len(raw)
    if nchars > 12000:
        emit('X-08', 0, '事实包 %d 字符，超过单章硬上限 12000' % nchars, 'WARN')
    # 单节独占 <= 30%
    sec_max = int(12000 * 0.3)
    cur = []
    for ln in lines:
        if SECTION_RE.match(ln):
            if len('\n'.join(cur)) > sec_max:
                emit('X-08', 0, '单节数据块 %d 字符，超过单章硬上限 30%%（%d）' % (len('\n'.join(cur)), sec_max), 'WARN')
            cur = []
        else:
            cur.append(ln)
    if len('\n'.join(cur)) > sec_max:
        emit('X-08', 0, '单节数据块 %d 字符，超过单章硬上限 30%%（%d）' % (len('\n'.join(cur)), sec_max), 'WARN')

    # ---------- X-10 : 首行三元组 ----------
    if len(lines) >= 1:
        head = '\n'.join(lines[:3])
        tm = TRIPLE_RE.search(head)
        if not tm:
            emit('X-10', 1, '首行三元组缺失或格式不符', 'WARN')
        else:
            pid, fw, std = tm.group(1), tm.group(2), tm.group(3)
            if args.expect_pid and pid != args.expect_pid:
                emit('X-10', 1, 'PROJECT_ID 不符：期望 %s 实为 %s' % (args.expect_pid, pid), 'WARN')
            if args.expect_fw and fw != args.expect_fw:
                emit('X-10', 1, 'FRAMEWORK_VERSION 不符：期望 %s 实为 %s' % (args.expect_fw, fw), 'WARN')
            if args.expect_std and std != args.expect_std:
                emit('X-10', 1, 'STANDARD_VERSION 不符：期望 %s 实为 %s' % (args.expect_std, std), 'WARN')
    else:
        emit('X-10', 1, '文件不足一行，首行三元组缺失', 'WARN')

    # ---------- X-11 : 形态标签合法 ----------
    for bid, blk in dp_blocks:
        fld = extract_fields(blk)
        if '形态' in fld:
            val = fld['形态'].strip()
            if val != FORM_SUPPLEMENT and not FORM_RE.match(val):
                emit('X-11', 0, '%s 形态标签非法：%s' % (bid, val), 'WARN')

    # ---------- --fix-coverage : 覆盖文件头 覆盖率（默认关闭，非破坏） ----------
    if args.fix_coverage:
        new_line = '覆盖率: %d/%d' % (M_calc, N_calc)
        if cm:
            raw = COVERAGE_RE.sub(new_line, raw, count=1)
        else:
            lines2 = raw.split('\n')
            at = 0
            for i, l in enumerate(lines2[:3]):
                if TRIPLE_RE.search(l):
                    at = i + 1
                    break
            lines2.insert(at, new_line)
            raw = '\n'.join(lines2)
        with open(args.file, 'w', encoding='utf-8') as f:
            f.write(raw)
        print('[INFO] 覆盖率头已覆盖为 %s（%s）' % (new_line, args.file))

    # ---------- 输出 ----------
    exit_code = 1 if fails else 0
    if args.json:
        issues = [{'rule': r, 'line': ln, 'msg': msg} for r, ln, msg in fails]
        warnings = [{'rule': r, 'line': ln, 'msg': msg} for r, ln, msg in warns]
        print(json.dumps({'pass': not fails, 'issues': issues,
                          'warnings': warnings}, ensure_ascii=False))
    else:
        for r, ln, msg in warns:
            print('[WARN] %s (L%s): %s' % (r, ln if ln else '-', msg))
        for r, ln, msg in fails:
            print('[FAIL] %s (L%s): %s' % (r, ln if ln else '-', msg))
        print('SELFCHECK_EXIT=%d' % exit_code)
    sys.exit(exit_code)


if __name__ == '__main__':
    main()
