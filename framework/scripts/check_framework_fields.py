#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
check_framework_fields.py — 框架产物（FRAMEWORK_v{N.M}.md）的字段完整性自检器

定位：**本地自检，不改 brain/ 下任何文件**，也不替代 brain/scripts/compliance_check.py。

分工：
  compliance_check.py --stage framework   验「契约」：C-01/C-02/C-07/C-08/C-09/C-10/C-11/C-13
  本脚本                                  验「规格」：全部章节齐全、每节 9 字段、字数自洽、占比闭合、
                                           标准取值落地表的落点可寻址、禁用清单

为什么要补这一层：framework 阶段 C-03/C-04/C-05/C-06 均不生效（只对 fact / draft 生效），
所以「每节规格字段完整」这一条原先只能靠大脑人工看。本脚本把它变成可跑的检查。

设计约束（务必保持）：
  - 只读 md，按 `## chN` 分块、按 `### N.M` 切节、节内按 `- 字段名:` 取值。
    这套约定与 compliance_check.py 的 C-03 分块方式一致，**不得引入需要维护第二份文件的格式**。
  - 输出刻意简短：只回 pass/fail + 违规编号 + 一行统计，不回显正文。

用法：
  python3 scripts/check_framework_fields.py \\
    --file cases/{PID}/01_框架/FRAMEWORK_v1.0.md \\
    --expect-pid {PID} --expect-fw v1.0 --expect-std v1 \\
    [--standard 00_定义/EXEC_STANDARD.md]

退出码：0 = pass, 1 = fail, 2 = 用法/文件错误
"""

import argparse
import json
import os
import re
import sys

# ---- 沿用 compliance_check.py 的禁用检测常量，保持判定一致（勿另起一套）----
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
    (0x2B50, 0x2B55), (0x3030, 0x3030), (0x303D, 0x303D),
    (0x3297, 0x3299), (0xFE0F, 0xFE0F),
]
FORBIDDEN_TAGS = ['【核心观点】', '【论据支撑】', '【结论摘要】']
RHETORICAL_PATTERNS = [
    r'难道[^？\n]*[吗么]？',
    r'[是否]真的[^？\n]*[吗么]？',
    r'[不没]是[吗么]？',
    r'怎么[能会]够[^？\n]*？',
    r'[难莫]道[^？\n]*[吗么]？',
]

# ---- Schema 常量（与 references/framework_schema.md 保持一致）----
CHAPTER_FIELDS = ['章字数', '占比', '本章定位', '适用专项原则',
                  '来源默认', '章级禁止项', '节序列逻辑']
SECTION_FIELDS = ['字数', '本节要回答的问题', '必含数据项', '禁止项',
                  '图表需求', '来源要求', '本节判据', '分析方法', '上游依赖']
# 章数不再硬编码：唯一来源为被校验框架文件本身的 ## chN 块
# （或调用方通过 --ch-count N / --chapters ch1,ch2,... 显式传入实际章号）
# 单节字数：只卡上限，下限降级为「建议值」（写短不再作为合规门槛，须在决策史注明理由）。
# S-20 分档（强制 / 仅告警）决定「超上限」是报错还是仅告警；档位取框架《字数总览》的「字数校验强度」字段。
SECTION_WORD_CEIL = 1300
SECTION_WORD_FLOOR = 700
# 《必含数据项》标签约定（与 references/framework_schema.md §四 字段 #3 保持一致）
DATA_TYPE_TAGS = ['数·单点', '数·时序', '文·政策', '文·趋势', '案']
DATA_WINDOW_RE = re.compile(r'·\d{4}-\d{4}|·近\d+年')

ANCHOR_RE = re.compile(
    r'PROJECT_ID\s*=\s*([^;\n]+).*?'
    r'FRAMEWORK_VERSION\s*=\s*([^;\n]+).*?'
    r'STANDARD_VERSION\s*=\s*([^;\n]+)', re.DOTALL)
CH_RE = re.compile(r'^(ch\d+)')
FIELD_RE_TMPL = r'^-\s+%s\s*[:：]\s*(.*?)\s*$'
SEC_NUM_RE = re.compile(r'^(\d+)\.(\d+)\s')
NUM_RE = re.compile(r'\d[\d,]*')


def count_emoji(text):
    return sum(1 for ch in text
               if any(s <= ord(ch) <= e for s, e in EMOJI_RANGES))


def parse_int(text):
    """从 '1000（上限 1100）' / '5,000' 中取第一个整数。"""
    m = NUM_RE.search(text or '')
    return int(m.group(0).replace(',', '')) if m else None


def parse_pct(text):
    m = re.search(r'(-?\d+(?:\.\d+)?)\s*%', text or '')
    return float(m.group(1)) if m else None


def get_field(lines, name):
    """取 `- 字段名: 值`；支持多行取值（后续以 `  - ` 缩进的项目一并归入）。"""
    rx = re.compile(FIELD_RE_TMPL % re.escape(name))
    for i, line in enumerate(lines):
        m = rx.match(line)
        if m:
            vals = [m.group(1)]
            for nxt in lines[i + 1:]:
                if nxt.startswith('  - '):
                    vals.append(nxt.strip().lstrip('- ').strip())
                else:
                    break
            return '\n'.join(v for v in vals if v)
    return None


def resolve_s20_force(blocks):
    """S-20 字数校验强度档位：默认「强制」（保守）；框架《字数总览》写「仅告警」则降为仅告警档。

    F-08 用它决定「超上限」是报错（强制）还是仅告警（仅告警）。
    """
    for t, l in blocks:
        if '字数总览' in t:
            v = get_field(l, '字数校验强度') or ''
            return '仅告警' not in v
    return True


def split_blocks(text):
    """按 `## ` 分块 → [(title, lines)]；`## ` 之前的文本归入 ('<HEAD>', lines)。

    与 compliance_check.py 的 C-03 分块方式一致（同样按 `^##\\s+` 切）。
    """
    blocks = []
    cur_title, cur_lines = '<HEAD>', []
    for line in text.splitlines():
        if line.startswith('## '):
            blocks.append((cur_title, cur_lines))
            cur_title, cur_lines = line[3:].strip(), []
        else:
            cur_lines.append(line)
    blocks.append((cur_title, cur_lines))
    return blocks


def split_sections(lines):
    """在章块内按 `### ` 切节 → [(title, lines)]。"""
    secs = []
    cur_title, cur_lines = None, []
    for line in lines:
        if line.startswith('### '):
            if cur_title is not None:
                secs.append((cur_title, cur_lines))
            cur_title, cur_lines = line[4:].strip(), []
        elif cur_title is not None:
            cur_lines.append(line)
    if cur_title is not None:
        secs.append((cur_title, cur_lines))
    return secs


def table_rows(lines):
    """取区块内的表格正文行（去掉表头与分隔行）→ [[cell, ...], ...]。"""
    out = []
    for ln in lines:
        s = ln.strip()
        if not s.startswith('|'):
            continue
        if re.match(r'^\|[\s:\-|]+\|$', s):
            continue
        out.append([c.strip() for c in s.strip('|').split('|')])
    return out


def _resolve_expected_chapters(args, ch_blocks):
    """章数唯一来源：框架文件本身的 ## chN 块；调用方可显式覆盖。

    - --chapters 显式列表优先（如 ch1,ch2,ch3）
    - --ch-count N 其次（由大脑从 STATE.json.chapters 传入）
    - 默认：从被校验文件解析实际章号，取 1..max 连续区间（可检测缺章/跳号）
    """
    if args.chapters:
        return [c.strip() for c in args.chapters.split(',') if c.strip()]
    if getattr(args, 'ch_count', 0) and args.ch_count > 0:
        return ['ch%d' % i for i in range(1, args.ch_count + 1)]
    nums = []
    for t, _ in ch_blocks:
        m = CH_RE.match(t)
        if m:
            try:
                nums.append(int(m.group(1)[2:]))
            except (ValueError, IndexError):
                pass
    if not nums:
        return []
    return ['ch%d' % i for i in range(1, max(nums) + 1)]


def main():
    ap = argparse.ArgumentParser(description='框架产物字段完整性自检器')
    ap.add_argument('--file', required=True, help='FRAMEWORK_v{N.M}.md 路径')
    ap.add_argument('--expect-pid', default='', help='期望的 PROJECT_ID')
    ap.add_argument('--expect-fw', default='', help='期望的 FRAMEWORK_VERSION')
    ap.add_argument('--expect-std', default='', help='期望的 STANDARD_VERSION')
    ap.add_argument('--ch-count', type=int, default=0,
                    help='框架实际章数 N（由调用方从 STATE.json / 框架文件传入）；0 表示自动从被校验文件解析 ## chN 块')
    ap.add_argument('--chapters', default='',
                    help='显式章号列表，逗号分隔，如 ch1,ch2,ch3（覆盖 --ch-count 与文件解析）')
    ap.add_argument('--standard', default='',
                    help='EXEC_STANDARD.md 路径；提供时额外校验落地表取值（F-13）')
    ap.add_argument('--json', action='store_true', help='机读输出')
    args = ap.parse_args()

    if not os.path.exists(args.file):
        sys.stderr.write('文件不存在：%s\n' % args.file)
        return 2
    with open(args.file, 'r', encoding='utf-8') as f:
        content = f.read()

    issues = []
    warnings = []
    blocks = split_blocks(content)
    ch_blocks = [(t, l) for t, l in blocks if CH_RE.match(t)]
    s20_force = resolve_s20_force(blocks)

    # ---- F-01 三元组：必须在首行，且全文唯一出现 ----
    m = ANCHOR_RE.search(content)
    first_line = content.splitlines()[0] if content else ''
    if not m:
        issues.append('F-01  产物未声明锚定三元组')
    else:
        if not re.match(r'^\s*PROJECT_ID\s*=', first_line):
            issues.append('F-01  三元组未写在首行（C-01 只读首行取三元组，靠后书写会被拒绝）')
        occurrences = len(re.findall(r'PROJECT_ID\s*=', content))
        if occurrences > 1:
            issues.append('F-01  产物内共 %d 处 PROJECT_ID；版本记录区不得重复书写三元组' % occurrences)
        pid, fw, std = (x.strip() for x in m.groups())
        if args.expect_pid and pid != args.expect_pid:
            issues.append('F-01  PROJECT_ID 不一致：产物 %s / 期望 %s' % (pid, args.expect_pid))
        if args.expect_fw and fw != args.expect_fw:
            issues.append('F-01  FRAMEWORK_VERSION 不一致：产物 %s / 期望 %s' % (fw, args.expect_fw))
        if args.expect_std and std != args.expect_std:
            issues.append('F-01  STANDARD_VERSION 不一致：产物 %s / 期望 %s' % (std, args.expect_std))

    # ---- F-02 全部章节齐全，顺序与编号唯一 ----
    got = [CH_RE.match(t).group(1) for t, _ in ch_blocks]
    expected_ch = _resolve_expected_chapters(args, ch_blocks)
    missing_ch = [c for c in expected_ch if c not in got]
    if missing_ch:
        issues.append('F-02  缺章：%s' % '、'.join(missing_ch))
    if len(set(got)) != len(got):
        issues.append('F-02  章编号重复：%s' % '、'.join(sorted(got)))
    if got and got != sorted(got):
        issues.append('F-02  章顺序被打乱：%s' % '、'.join(got))

    total_collected = 0
    pct_sum = 0.0
    sec_count = 0
    complete_sec = 0
    sec_nums = set()

    for title, blines in ch_blocks:
        ch_id = CH_RE.match(title).group(1)
        ch_num = ch_id[2:]

        # ---- F-11 章级字段齐全 ----
        miss_cf = [f for f in CHAPTER_FIELDS if get_field(blines, f) is None]
        if miss_cf:
            issues.append('F-11  %s 缺章级字段：%s' % (ch_id, '、'.join(miss_cf)))

        ch_words = parse_int(get_field(blines, '章字数') or '')
        ch_pct = parse_pct(get_field(blines, '占比') or '')
        if ch_pct is not None:
            pct_sum += ch_pct

        secs = split_sections(blines)
        if not secs:
            issues.append('F-03  %s 下没有任何三级标题' % ch_id)

        # ---- F-03 节号：属于本章、从 1 连续递增、不重复 ----
        nums = []
        for stitle, _ in secs:
            m2 = SEC_NUM_RE.match(stitle)
            if not m2:
                issues.append('F-03  %s 下三级标题不可解析：%s' % (ch_id, stitle[:24]))
                continue
            if m2.group(1) != ch_num:
                issues.append('F-03  节号 %s 不属于 %s' % (m2.group(0).strip(), ch_id))
            nums.append(int(m2.group(2)))
        if nums and nums != list(range(1, len(nums) + 1)):
            issues.append('F-03  %s 节号不连续或重复：%s' % (ch_id, nums))

        sum_sec_words = 0
        for stitle, slines in secs:
            sec_count += 1
            m3 = SEC_NUM_RE.match(stitle)
            if m3:
                sec_nums.add(m3.group(0).strip())

            # ---- F-04 每节 9 个固定字段 ----
            miss_sf = [f for f in SECTION_FIELDS if get_field(slines, f) is None]
            if miss_sf:
                issues.append('F-04  节「%s」缺字段：%s' % (stitle[:24], '、'.join(miss_sf)))
            else:
                complete_sec += 1

            # ---- F-08 字数：只卡上限，下限降级为建议值；超上限按 S-20 分档（强制=报错，仅告警=告警）----
            w_raw = get_field(slines, '字数') or ''
            w = parse_int(w_raw)
            if w is None:
                issues.append('F-08  节「%s」字数不可解析' % stitle[:24])
            else:
                sum_sec_words += w
                if w > SECTION_WORD_CEIL:
                    if s20_force:
                        issues.append('F-08  节「%s」目标字数 %d 超过上限 %d（S-20=强制）'
                                      % (stitle[:24], w, SECTION_WORD_CEIL))
                    else:
                        warnings.append('F-08  节「%s」目标字数 %d 超过上限 %d（S-20=仅告警，不阻断）'
                                        % (stitle[:24], w, SECTION_WORD_CEIL))
                elif w < SECTION_WORD_FLOOR:
                    warnings.append('F-08  节「%s」目标字数 %d 低于建议下限 %d（写短须在决策史注明理由，不阻断）'
                                    % (stitle[:24], w, SECTION_WORD_FLOOR))

            # ---- F-14 必含数据项标签：每条须 [D]/[A]/[?]；[D] 须含类型、数·时序须含窗口、[D]含"至少"须标 ≥N ----
            di_rx = re.compile(FIELD_RE_TMPL % re.escape('必含数据项'))
            in_di = False
            for dline in slines:
                if di_rx.match(dline):
                    in_di = True
                    continue
                if in_di:
                    if dline.startswith('  - '):
                        item = dline.strip()[2:].strip()
                        mtag = re.match(r'^\[([DA\?])\]', item)
                        if not mtag:
                            issues.append('F-14  节「%s」必含数据项「%s」缺 [D]/[A]/[?] 标记'
                                          % (stitle[:24], item[:30]))
                        else:
                            tag = mtag.group(1)
                            if tag == 'D':
                                if not any(t in item for t in DATA_TYPE_TAGS):
                                    issues.append('F-14  节「%s」数据项「%s」缺采集类型标签'
                                                  % (stitle[:24], item[:30]))
                                if '数·时序' in item and not DATA_WINDOW_RE.search(item):
                                    issues.append('F-14  节「%s」时序项「%s」缺窗口标注'
                                                  % (stitle[:24], item[:30]))
                                if '至少' in item and '≥' not in item:
                                    issues.append('F-14  节「%s」数据项「%s」含「至少」但未标 ≥N'
                                                  % (stitle[:24], item[:30]))
                            elif tag == '?':
                                if len(item) < 8:
                                    issues.append('F-14  节「%s」[?] 项未附理由' % stitle[:24])
                        continue
                    else:
                        in_di = False

            # ---- F-16 节体内禁止 #### 第四层标题（破坏 §1.2 标签行约定）----
            for sline in slines:
                if sline.startswith('#### '):
                    issues.append('F-16  节「%s」出现 #### 第四层标题（破坏 §1.2 标签行约定）'
                                  % stitle[:24])

        # ---- F-05 章字数 = 本章各节之和 ----
        if ch_words is not None and ch_words != sum_sec_words:
            issues.append('F-05  %s 章字数 %d 与分节之和 %d 不一致'
                          % (ch_id, ch_words, sum_sec_words))
        if ch_words is not None:
            total_collected += ch_words

    # ---- F-06 文件级总字数 = 各章之和 ----
    declared_total = None
    has_overview = False
    for t, l in blocks:
        if CH_RE.match(t) or t == '<HEAD>':
            continue
        if '字数总览' in t:
            has_overview = True
            declared_total = parse_int(get_field(l, '总字数目标') or '')
    if not has_overview:
        issues.append('F-06  缺少文件级《字数总览》区块（靠纪律：必须存在）')
    elif declared_total is None:
        issues.append('F-06  《字数总览》未写「总字数目标」')
    elif declared_total != total_collected:
        issues.append('F-06  总字数目标 %s 与各章之和 %s 不一致'
                      % ('{:,}'.format(declared_total), '{:,}'.format(total_collected)))

    # ---- F-07 章级占比之和 ≈ 100% ----
    if pct_sum and abs(pct_sum - 100.0) > 0.5:
        issues.append('F-07  各章占比之和 %.1f%%，未闭合到 100%%（±0.5 容差）' % pct_sum)

    # ---- F-09 落地表存在，且落点节号可寻址 ----
    land_block = None
    for t, l in blocks:
        if '标准取值落地' in t:
            land_block = l
            break
    n_valid = 0
    if land_block is None:
        issues.append('F-09  缺少《标准取值落地表》区块')
    else:
        rows = [r for r in table_rows(land_block) if r and r[0].startswith('S-')]
        n_valid = len(rows)
        if n_valid == 0:
            issues.append('F-09  落地表未识别到任何 S-xx 行（首列须为标准编号）')
        for row in rows:
            if len(row) < 3:
                issues.append('F-09  %s 行缺「落点」列' % row[0])
                continue
            for ref in re.findall(r'\d+\.\d+', row[2]):
                if not any(n.startswith(ref + ' ') or n == ref for n in sec_nums):
                    issues.append('F-09  %s 的落点 %s 在框架中不存在' % (row[0], ref))

    # ---- F-13 落地表取值与 EXEC_STANDARD 一致（可选） ----
    n_mismatch = 0
    if args.standard and land_block:
        if not os.path.exists(args.standard):
            issues.append('F-13  指定的执行标准文件不存在：%s' % args.standard)
        else:
            with open(args.standard, 'r', encoding='utf-8') as f:
                std_text = f.read()

            def _clean(s):
                return re.sub(r'[*`\s]', '', s or '')

            # 标准编号可能在正文中被引用（如「变更须经 S-24 人工审批」），
            # 首匹配会命中引用行而非取值行。优先取表格行形态的定义。
            std_rows = {}
            for m in re.finditer(r'^\|\s*(S-\d+)\s*\|([^\n]*)', std_text, re.M):
                std_rows.setdefault(m.group(1), m.group(2))

            mismatches = []
            for row in table_rows(land_block):
                if len(row) < 3 or not row[0].startswith('S-'):
                    continue
                code, value = row[0], row[1]
                if code in std_rows:
                    target = _clean(std_rows[code])
                else:
                    hit = re.search(r'\b%s\b[^\n]*' % re.escape(code), std_text)
                    target = _clean(hit.group(0)) if hit else None
                if target is None:
                    mismatches.append('%s 未在标准中找到' % code)
                elif value and _clean(value) not in target:
                    mismatches.append('%s 取值「%s」与标准不一致' % (code, value))
            n_mismatch = len(mismatches)
            if mismatches:
                issues.append('F-13  ' + '；'.join(mismatches[:3]))

    # ---- F-10 禁用清单 ----
    n_emoji = count_emoji(content)
    if n_emoji:
        issues.append('F-10  C-09a 出现 emoji/图形符号 %d 个' % n_emoji)
    for p in RHETORICAL_PATTERNS:
        hits = re.findall(p, content)
        if hits:
            issues.append('F-10  C-09b 出现反问句 %d 处' % len(hits))
            break
    tag_hits = sum(content.count(t) for t in FORBIDDEN_TAGS)
    if tag_hits:
        issues.append('F-10  C-09c 出现三段式标签 %d 处' % tag_hits)
    # 非章节区块（含文件头、附录、版本记录）不得出现 ###，
    # 否则某章底稿取不到 section 时 C-03 会回落全稿比对而被污染
    for t, l in blocks:
        if CH_RE.match(t):
            continue
        stray = sum(1 for ln in l if ln.startswith('### '))
        if stray:
            issues.append('F-10  非章区块「%s」含 ### 标题 %d 处（会污染 C-03 全稿比对）'
                          % (t[:16], stray))

    # ---- F-15 禁止预生成 search_keywords（检索词须由②数据搜集自行从原句派生）----
    if 'search_keywords' in content:
        issues.append('F-15  产物出现 search_keywords（检索词须由②自行派生，禁止预生成）')

    coverage = '%d/%d' % (complete_sec, sec_count) if sec_count else '0/0'
    ok = not issues
    stats = {
        'chapters': len(got),
        'sections': sec_count,
        'total_words': total_collected,
        'standard_rows': n_valid,
        'standard_mismatch': n_mismatch,
    }

    if args.json:
        print(json.dumps({'pass': ok, 'issues': issues, 'warnings': warnings,
                          'stats': stats, 'coverage': coverage}, ensure_ascii=False))
    else:
        print('COVERAGE: 规格字段完整率 %s' % coverage)
        print('STATS: 章 %d · 节 %d · 合计 %s 字 · 落地表 %d 行'
              % (stats['chapters'], stats['sections'],
                 '{:,}'.format(total_collected), stats['standard_rows']))
        print('PASS' if ok else 'FAIL')
        for it in issues:
            print(it)
        for wmsg in warnings:
            print('WARN ' + wmsg)
    return 0 if ok else 1


if __name__ == '__main__':
    sys.exit(main())
