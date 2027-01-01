#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
check_draft_fields.py —— ③ 报告撰写 skill 的本地自检（写 RETURN 前先跑）

设计意图：与 brain/scripts/compliance_check.py --stage draft 互补、不冲突。
compliance 是大脑 gate 的兜底；本脚本是撰写 sub-agent 在写 RETURN 前的快速本地预检，
聚焦 draft 关注的本地项，**不回显正文**（避免污染上下文）。

覆盖：
  - C-01  锚定四元组（PROJECT_ID/FRAMEWORK_VERSION/STANDARD_VERSION/FACT_VERSION）存在且首行（轻量；正判在 compliance）
  - C-01b 若声明 FACT_VERSION，则对应 FACT_{章}_{v}.md 须存在（硬）；未声明则软提示（编辑器回退最新 FACT 版本）
  - C-03  三级标题与框架逐字一致（按章比对，非全稿）
  - C-04  覆盖率字段存在且 M <= N
  - C-05  覆盖率未满时正文须用 [*] 标记缺失（S-10 档位链）
  - C-06  判据字段存在且 >= 5 字
  - C-09  禁止行为（emoji / 反问句 / 三段式标签）
  - C-12  关键数字结构化（key= ; value= ; unit= ; caliber= 四件齐全）
  - DP     DP 引用断链检测（对照 FACT；--fact 提供时启用，可选但推荐）

用法：
  python3 check_draft_fields.py --file DRAFT_ch1_v1.md
  python3 check_draft_fields.py --file DRAFT_ch1_v1.md --framework FRAMEWORK_v1.0.md --fact FACT_ch1_v1.md
  python3 check_draft_fields.py --file DRAFT_ch1_v1.md --json

退出码：0 = 全部 pass；1 = 有 fail；2 = 用法/文件错误。
"""

import argparse
import glob
import json
import os
import re
import sys

# ---- emoji 精确区间（与 compliance_check.py 保持一致）----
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
    (0x2B50, 0x2B55), (0x3030, 0x303D), (0x3297, 0x3299),
    (0xFE0F, 0xFE0F),
]

FORBIDDEN_TAGS = ['【核心观点】', '【论据支撑】', '【结论摘要】']
RHETORICAL_PATTERNS = [
    r'难道[^？\n]*[吗么]？',
    r'[是否]真的[^？\n]*[吗么]？',
    r'[不没]是[吗么]？',
    r'怎么[能会]够[^？\n]*？',
    r'[难莫]道[^？\n]*[吗么]？',
]

ANCHOR_RE = re.compile(
    r'PROJECT_ID\s*=\s*([^;\n]+).*?'
    r'FRAMEWORK_VERSION\s*=\s*([^;\n]+).*?'
    r'STANDARD_VERSION\s*=\s*([^;\n]+)'
    r'(?:.*?FACT_VERSION\s*=\s*([^;\n]+))?', re.DOTALL)
FACT_VER_RE = re.compile(r'FACT_VERSION\s*=\s*([^;\n]+)')
COVERAGE_RE = re.compile(r'覆盖率\s*[:：]\s*(\d+)\s*/\s*(\d+)')
VERDICT_RE = re.compile(r'判据\s*[:：]\s*(.+)')
SECTION_RE = re.compile(r'^#{3}\s+(\d+)\.(\d+)\s+(.+?)\s*$', re.MULTILINE)
MISSING_DATA_RE = re.compile(r'\[\*\]')
DP_ID_RE = re.compile(r'(DP|A|补充)-ch(\d+)-(\d+)-(\d+)(?:-(\d+))?')
CH_RE = re.compile(r'(ch\d+)')


def _count_emoji(text):
    return sum(1 for ch in text
               if any(s <= ord(ch) <= e for s, e in EMOJI_RANGES))


def infer_chapter(path):
    m = CH_RE.search(os.path.basename(path))
    return m.group(1) if m else ''


def framework_titles_for_section(fw_text, section):
    """按章分块提取框架三级标题（与 compliance_check.py 同逻辑）。"""
    if not section:
        return None
    blocks = re.split(r'^##\s+', fw_text, flags=re.MULTILINE)[1:]
    for block in blocks:
        m = re.match(r'(ch\d+)', block.strip())
        if m and m.group(1) == section:
            return set(re.findall(r'^#{3}\s+(.+?)\s*$', block, re.MULTILINE))
    return None


def framework_titles_all(fw_text):
    return set(re.findall(r'^#{3}\s+(.+?)\s*$', fw_text, re.MULTILINE))


def parse_keynum_block(content):
    """提取每个『本节关键数字:』之后的 - key=... 行，返回列表 of dict。"""
    out = []
    # 按节切分：找到『本节关键数字:』后，取随后的 - 行直到下一个 覆盖率/本节判据/###/文件尾
    lines = content.split('\n')
    i = 0
    n = len(lines)
    while i < n:
        if re.match(r'^\s*本节关键数字\s*[:：]\s*$', lines[i]):
            j = i + 1
            while j < n:
                nxt = lines[j]
                if re.match(r'^\s*覆盖率\s*[:：]', nxt):
                    break
                if re.match(r'^\s*本节判据\s*[:：]', nxt):
                    break
                if re.match(r'^#{3}\s+', nxt):
                    break
                if nxt.strip().startswith('- '):
                    raw = nxt.strip()[2:].strip()
                    item = {}
                    for part in re.split(r'[;；]', raw):
                        if '=' in part:
                            k, v = part.split('=', 1)
                            item[k.strip().lower()] = v.strip()
                    out.append(item)
                j += 1
            i = j
        else:
            i += 1
    return out


def load_fact_ids(fact_path):
    with open(fact_path, 'r', encoding='utf-8') as f:
        text = f.read()
    return set(m.group(0) for m in DP_ID_RE.finditer(text))


def prose_dp_violations(content):
    """返回每节叙事正文中残留的 DP 编号（应移至「数据溯源」块）。
    排除：数据来源行、数据溯源块、- 起始的关键数字行。仅查 3 段式 DP-chN-N-NN。"""
    violations = {}  # 节标题 -> [dp...]
    lines = content.split('\n')
    cur_sec = None
    in_trace = False
    in_kn = False
    for ln in lines:
        if re.match(r'^#{3}\s+', ln):
            cur_sec = ln.strip()
            in_trace = False
            in_kn = False
            continue
        if ln.strip().startswith('数据来源'):
            continue
        if re.match(r'^\s*数据溯源\s*[:：]', ln):
            in_trace = True
            continue
        if re.match(r'^\s*本节关键数字\s*[:：]', ln):
            in_kn = True
            continue
        if in_trace or in_kn:
            if ln.strip().startswith('- ') or ln.strip() == '':
                continue
            in_trace = False
            in_kn = False
        found = re.findall(r'DP-ch\d+-\d+-\d+', ln)
        if found and cur_sec:
            violations.setdefault(cur_sec, [])
            violations[cur_sec].extend(found)
    return violations


STANDARD_CODE_RE = re.compile(r'(?:S-\d+|C-\d+)')
PROC_META_PATTERNS = [r'取数撰写', r'本章依据框架', r'依据\s*FACT.*撰写']

# ---- C-17 语言完整性（软提示，对应 write/references/writing_style.md §二·补 语-1~3）----
LABEL_WORDS = ('城市级', '区域级', '社区级', '板块级', '商圈级', '市级', '区级', '镇级',
               '国家级', '省级', '甲级', '乙级')
BARE_LABEL_RE = re.compile(r'[，,]\s*(' + '|'.join(LABEL_WORDS) + r')\s*[，,；;。]')
FIELD_SUBJ_RE = re.compile(
    r'(?:^|[。；\n])\s*(?:建筑面积|占地面积|建面|占地|总体量|体量|总建筑面积|可租赁面积|出租率|租金|'
    r'售价|均价|客单价|日均客流|年客流|容积率|车位|开业时间|开业年份|竣工时间|总户数|商铺数|铺位数)'
    r'\s*(?:约|达|为|共|超|近|逾)?\s*[\d一二三四五六七八九十两]')
NORM_PUNCT_RE = re.compile(r'[\s，。；;：:、（）()\[\]【】“”"\'\-—…·]')


def _norm_phrase(s):
    return NORM_PUNCT_RE.sub('', s.replace('㎡', '平方米'))


def _short_title(title):
    return re.sub(r'^#{3}\s*', '', title).strip() or '（章首/导语区）'


def parse_fact_values(fact_text):
    """解析 FACT 的 DP 值字段：{DP-id: 值串}。"""
    vals = {}
    cur = None
    for ln in fact_text.split('\n'):
        m = re.match(r'^\s*(DP-ch\d+-\d+-\d+(?:-\d+)?)\s*$', ln)
        if m:
            cur = m.group(1)
            continue
        if cur:
            mv = re.match(r'^\s*值\s*[:：]\s*(.*)$', ln)
            if mv:
                v = mv.group(1).strip()
                if v and v not in ('—', '[*]'):
                    vals[cur] = v
            elif ln.strip() == '':
                cur = None
    return vals


def section_prose_chunks(content):
    """按 ### 节切分叙事正文（排除数据来源行 / 数据溯源块 / 本节关键数字块 / 首行锚定）。"""
    chunks = []
    cur_title = '（章首/导语区）'
    buf = []
    in_blk = False
    for ln in content.split('\n'):
        if re.match(r'^#{3}\s+', ln):
            chunks.append((cur_title, '\n'.join(buf)))
            cur_title = ln.strip()
            buf = []
            in_blk = False
            continue
        if ln.strip().startswith('数据来源') or ln.startswith('PROJECT_ID'):
            continue
        if re.match(r'^\s*(数据溯源|本节关键数字)\s*[:：]', ln):
            in_blk = True
            continue
        if in_blk:
            if ln.strip().startswith('- ') or ln.strip() == '':
                continue
            in_blk = False
        buf.append(ln)
    chunks.append((cur_title, '\n'.join(buf)))
    return chunks


def language_integrity_warnings(content, fact_values):
    """C-17a 裸标签 / C-17b 字段平摊 / C-17c 以字段数值起句疑缺主语（全部为软提示）。"""
    warnings = []
    for title, prose in section_prose_chunks(content):
        if not prose.strip():
            continue
        st = _short_title(title)
        bare = sorted(set(m.group(1) for m in BARE_LABEL_RE.finditer(prose)))
        if bare:
            warnings.append(
                'C-17a 节「%s」疑有裸标签独立成句：%s——层级/类型标签须进完整判断'
                '（如"属城市级商业项目"），不得夹在逗号串里（语-3）' % (st, '、'.join(bare)))
        subj = sorted(set(m.group(0).strip('。；\n ') for m in FIELD_SUBJ_RE.finditer(prose)))
        if subj:
            warnings.append(
                'C-17c 节「%s」疑以字段数值起句、缺主语：%s——补主语与谓语'
                '（"项目建筑面积约…"），不要把字段值当句子（语-1）'
                % (st, '、'.join(x[:18] for x in subj[:3])))
        if fact_values:
            pnorm = _norm_phrase(prose)
            for dp, v in fact_values.items():
                parts = [p for p in (_norm_phrase(x) for x in re.split(r'[；;]', v)) if len(p) >= 8]
                if len(parts) < 2:
                    continue
                hits = [p for p in parts if p in pnorm]
                if len(hits) >= 2:
                    ratio = sum(len(p) for p in hits) / float(sum(len(p) for p in parts))
                    if ratio >= 0.35:
                        warnings.append(
                            'C-17b 节「%s」疑将 %s 的字段串平铺照抄（%d/%d 个字段逐字出现，占 %.0f%%）'
                            '——还原为"主体+谓语+含义"的句子（语-2）'
                            % (st, dp, len(hits), len(parts), ratio * 100))
    return warnings


def prose_standard_code_violations(content):
    """返回每节（含章节开头导语区）叙事正文中残留的 S-/C- 内部编码（原则 15）。
    排除：数据来源行、数据溯源块、本节关键数字块、锚定三元组首行。
    编码是机器/流程信号，对读者无意义；标准内涵应改用自然语言表述。"""
    violations = {}  # 节标题 -> [code...]
    lines = content.split('\n')
    cur_sec = '（章节开头/导语区）'
    in_trace = False
    in_kn = False
    for ln in lines:
        if re.match(r'^#{3}\s+', ln):
            cur_sec = ln.strip()
            in_trace = False
            in_kn = False
            continue
        if ln.strip().startswith('数据来源') or ln.startswith('PROJECT_ID'):
            continue
        if re.match(r'^\s*数据溯源\s*[:：]', ln):
            in_trace = True
            continue
        if re.match(r'^\s*本节关键数字\s*[:：]', ln):
            in_kn = True
            continue
        if in_trace or in_kn:
            if ln.strip().startswith('- ') or ln.strip() == '':
                continue
            in_trace = False
            in_kn = False
        found = STANDARD_CODE_RE.findall(ln)
        if found:
            violations.setdefault(cur_sec, [])
            violations[cur_sec].extend(found)
    return violations


def main():
    ap = argparse.ArgumentParser(description='底稿本地自检（撰写环节）')
    ap.add_argument('--file', required=True, help='DRAFT_{章ID}_v{N}.md 路径')
    ap.add_argument('--framework', help='FRAMEWORK_v{N.M}.md 路径（C-03 按章比对）')
    ap.add_argument('--fact', help='FACT_{章ID}_v{N}.md 路径（DP 断链检测，可选）')
    ap.add_argument('--section', default='', help='章 ID（默认从文件名推断）')
    ap.add_argument('--json', action='store_true', help='输出 JSON')
    args = ap.parse_args()

    if not os.path.exists(args.file):
        sys.stderr.write('文件不存在：%s\n' % args.file)
        return 2

    with open(args.file, 'r', encoding='utf-8') as f:
        content = f.read()

    issues = []
    notes = []  # 跳过项（非失败，仅提示；选项未提供/文件缺失导致无法核验）
    warnings = []  # 软提示（不计入硬失败；属新格式建议项，过渡期不阻塞旧底稿）
    section = args.section or infer_chapter(args.file)

    # C-01（轻量首行检查）
    first = content.split('\n')[0].strip() if content else ''
    if not ANCHOR_RE.search(content):
        issues.append('C-01  未声明锚定四元组（PROJECT_ID/FRAMEWORK_VERSION/STANDARD_VERSION/FACT_VERSION）')
    elif not first.startswith('PROJECT_ID'):
        issues.append('C-01  锚定四元组未写在首行（应在全文第一行）')

    # C-01b 锚定四元组须含 FACT_VERSION，且对应 FACT 文件须存在
    fam = FACT_VER_RE.search(content)
    if fam:
        declared_fv = fam.group(1).strip()
        chapter = infer_chapter(args.file)
        # 推断 FACT 目录：底稿在 03_底稿，事实包在同级 02_事实包
        fact_dir = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(args.file))), '02_事实包')
        fact_file = os.path.join(fact_dir, 'FACT_%s_%s.md' % (chapter, declared_fv))
        if not os.path.exists(fact_file):
            issues.append('C-01b  声明 FACT_VERSION=%s 但事实包文件不存在：%s' % (declared_fv, fact_file))
    else:
        warnings.append('C-01b  锚定未声明 FACT_VERSION（建议补为四元组：… ; FACT_VERSION = {v}；编辑器将回退到目录最新 FACT 版本，不阻塞）')

    # C-03 三级标题逐字比对（按章）
    if args.framework and os.path.exists(args.framework):
        with open(args.framework, 'r', encoding='utf-8') as f:
            fw_text = f.read()
        fw_titles = framework_titles_for_section(fw_text, section)
        scope = '（按 %s 比对）' % section if fw_titles else '（框架无章节分块，按全稿比对）'
        if fw_titles is None:
            fw_titles = framework_titles_all(fw_text)
        if fw_titles:
            doc_titles = set(re.findall(r'^#{3}\s+(.+?)\s*$', content, re.MULTILINE))
            extra = sorted(doc_titles - fw_titles)
            missing = sorted(fw_titles - doc_titles)
            if extra or missing:
                detail = []
                if extra:
                    detail.append('框架外 %d 个：%s' % (len(extra), '、'.join(extra[:3])))
                if missing:
                    detail.append('缺失 %d 个：%s' % (len(missing), '、'.join(missing[:3])))
                issues.append('C-03  三级标题与框架不一致%s（%s）' % (scope, '；'.join(detail)))
    else:
        if args.framework:
            notes.append('C-03  框架文件不存在，跳过标题比对：%s' % args.framework)
        else:
            notes.append('C-03  未提供 --framework，跳过标题比对（建议提供以验 C-03）')

    # C-04 覆盖率 + C-05 缺失档位链
    cov_match = COVERAGE_RE.search(content)
    if not cov_match:
        issues.append('C-04  缺少覆盖率字段（应为 覆盖率: M/N）')
    else:
        m_got, n_total = int(cov_match.group(1)), int(cov_match.group(2))
        if m_got > n_total:
            issues.append('C-04  覆盖率不自洽：%d/%d（M 不可大于 N）' % (m_got, n_total))
        elif m_got < n_total and not MISSING_DATA_RE.search(content):
            issues.append('C-05  覆盖率未满 %d/%d 但未用 [*] 标记缺失（S-10 档位链）' % (m_got, n_total))

    # C-06 判据
    v_match = VERDICT_RE.search(content)
    if not v_match or len(v_match.group(1).strip()) < 5:
        issues.append('C-06  本节判据缺失或过短（需 >= 5 字）')

    # C-09 禁止行为
    n_emoji = _count_emoji(content)
    if n_emoji:
        issues.append('C-09a  出现 emoji/图形符号 %d 个' % n_emoji)
    for p in RHETORICAL_PATTERNS:
        hit = re.findall(p, content)
        if hit:
            issues.append('C-09b  出现反问句 %d 处' % len(hit))
            break
    tag_hits = sum(content.count(t) for t in FORBIDDEN_TAGS)
    if tag_hits:
        issues.append('C-09c  出现三段式标签 %d 处（过程脚手架，禁止入稿）' % tag_hits)

    # C-12 关键数字结构化
    kn = parse_keynum_block(content)
    if not kn:
        issues.append('C-12  本节关键数字为空（撰写环节必填，跨章台账唯一数据源）')
    else:
        bad = [e for e in kn if not (e.get('key') and e.get('value')
                                     and e.get('unit') and e.get('caliber'))]
        if bad:
            issues.append('C-12  关键数字格式不合规：%d 条缺 key/value/unit/caliber 之一' % len(bad))

    # DP 引用断链检测（可选）
    if args.fact and os.path.exists(args.fact):
        with open(args.fact, 'r', encoding='utf-8') as f:
            fact_text = f.read()
        fact_ids = set(m.group(0) for m in DP_ID_RE.finditer(fact_text))
        # 正文内联引用形如 DP-ch1-1-01（标"归③"的 A- 行不计）
        refs = set(re.findall(r'DP-ch\d+-\d+-\d+(?:-\d+)?', content))
        # 跨章 P7→DP-chX-* 引用（X≠本章）改对照源章 FACT 校验，不再误报断链：
        # 仅溯源块 'P7→' 行合法；源章 FACT 缺失时跳过并记 note（不判断链）。
        mch = re.search(r'FACT_(ch\d+)_v', os.path.basename(args.fact))
        own_ch = mch.group(1) if mch else ''
        fact_dir = os.path.dirname(os.path.abspath(args.fact))
        broken = []
        for r in sorted(refs):
            if r in fact_ids:
                continue
            mr = re.match(r'DP-(ch\d+)-', r)
            rch = mr.group(1) if mr else ''
            if not rch or rch == own_ch:
                broken.append(r)
                continue
            p7_pat = r'P7\s*→\s*' + re.escape(r) + r'(?!\d|-)'
            if not re.search(p7_pat, content):
                broken.append(r)
                continue
            src_facts = sorted(glob.glob(os.path.join(fact_dir, 'FACT_%s_v*.md' % rch)))
            if not src_facts:
                notes.append('DP断链  跨章 P7 引用 %s 的源章事实包缺失，未校验' % r)
                continue
            src_fact = os.path.join(fact_dir, 'FACT_%s_v%s.md' % (
                rch, max((re.search(r'_v([0-9.]+)\.md$', os.path.basename(p)).group(1)
                          for p in src_facts), key=lambda v: [int(x) for x in v.split('.')])))
            with open(src_fact, 'r', encoding='utf-8') as f:
                src_ids = set(m.group(0) for m in DP_ID_RE.finditer(f.read()))
            if r not in src_ids:
                broken.append(r)
        broken = sorted(broken)
        if broken:
            issues.append('DP断链  正文中引用了事实包不存在的 DP：%s' % '、'.join(broken[:5]))
    elif args.fact:
        notes.append('DP断链  事实包文件不存在，跳过断链检测：%s' % args.fact)
    else:
        notes.append('DP断链  未提供 --fact，跳过断链检测（建议提供以验引用完整性）')

    # C-15 正文禁用内部编码（软提示，不计入硬失败；过渡期不阻塞旧格式底稿）
    v = prose_dp_violations(content)
    for sec_title, dps in v.items():
        if dps:
            uniq = sorted(set(dps))
            warnings.append('C-15  节「%s」叙事正文含 DP 编号 %s（应移至「数据溯源」块，正文只用来源名）'
                            % (sec_title, '、'.join(uniq[:5])))
    vs = prose_standard_code_violations(content)
    for sec_title, codes in vs.items():
        if codes:
            uniq = sorted(set(codes))
            warnings.append('C-15  节「%s」叙事正文含内部编码 %s（S-/C- 是机器/流程信号，对读者无意义；若需体现标准内涵请用自然语言表述，如"依据竞品选取原则"而非"依 S-12"）'
                            % (sec_title, '、'.join(uniq[:5])))
    # C-16 正文叙述写作过程/合规自述（软提示；启发式，仅捕获最明确的写作行为措辞）
    for p in PROC_META_PATTERNS:
        hit = re.search(p, content)
        if hit:
            warnings.append('C-16  正文疑似含写作过程/合规自述（"%s" 等）——报告即交付物，正文应只呈现分析结论与论证，不叙述写作行为/编辑决策（受众需要的分析方法论除外）'
                            % hit.group(0))
            break

    # C-17 语言完整性（软提示；writing_style §二·补 语-1~3；不阻塞 pass）
    fact_vals = {}
    if args.fact and os.path.exists(args.fact):
        with open(args.fact, 'r', encoding='utf-8') as f:
            fact_vals = parse_fact_values(f.read())
    warnings.extend(language_integrity_warnings(content, fact_vals))

    ok = not issues
    if args.json:
        print(json.dumps({'pass': ok, 'issues': issues, 'notes': notes, 'warnings': warnings}, ensure_ascii=False))
    else:
        print('STATUS: draft 本地自检')
        print('PASS' if ok else 'FAIL')
        for it in issues:
            print(it)
        for nt in notes:
            print(nt)
        for wn in warnings:
            print(wn)
        if not issues:
            print('• 硬检查全部通过（C-01/C-03/C-04/C-05/C-06/C-09/C-12 + DP 断链）' + ('；另有 %d 条建议见上' % len(warnings) if warnings else ''))
    return 0 if ok else 1


if __name__ == '__main__':
    sys.exit(main())
