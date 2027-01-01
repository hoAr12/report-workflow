#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
compliance_check.py — 大脑 skill 的契约校验器

由 real-estate-report-chain-repo/scripts/l1_check.py 扩展而来。
差异（有意偏离，勿改回）：
  1. 三段式标签由「必含项」改为「违禁项」（C-09c）——过程脚手架不该出现在交付稿
  2. 新增 C-01..C-08 / C-10 的契约类检查（版本三元组、文件名、标题逐字比对、覆盖率、判据、回传摘要）
  3. 输出刻意简短：只回 pass/fail + 违规编号，绝不回显正文——大脑上下文不得被产物污染

用法（旧：摘要由大脑直接传入，正文有进上下文的风险）：
  python3 compliance_check.py --stage draft --file <产物路径> \
      --framework <框架路径> --project-id <ID> \
      --framework-version v1.0 --standard-version v1 --summary "<回传摘要>"

用法（推荐：回传落文件，大脑只传路径，摘要由脚本机械截断到 S-09 上限）：
  python3 compliance_check.py --stage draft --file <产物路径> \
      --framework <框架路径> --project-id <ID> \
      --framework-version v1.0 --standard-version v1 \
      --return-file <RETURN_*.md 路径> --max-summary 300

退出码：0 = pass, 1 = fail, 2 = 用法/文件错误
"""

import argparse
import json
import os
import re
import sys

# ---- emoji 精确区间（沿用 l1_check.py，勿简化）----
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

# 违禁三段式标签（C-09c）
FORBIDDEN_TAGS = ['【核心观点】', '【论据支撑】', '【结论摘要】']

RHETORICAL_PATTERNS = [
    r'难道[^？\n]*[吗么]？',
    r'[是否]真的[^？\n]*[吗么]？',
    r'[不没]是[吗么]？',
    r'怎么[能会]够[^？\n]*？',
    r'[难莫]道[^？\n]*[吗么]？',
]

# 产物三元组：只读首行（R3，2026-11-19）。ANCHOR_RE 保留供「回传 ANCHOR 行」解析用，
# 但产物本身的 C-01 绝不再用全文 search——否则版本记录里的历史三元组会抢先匹配。
ANCHOR_RE = re.compile(
    r'PROJECT_ID\s*=\s*([^;\n]+).*?'
    r'FRAMEWORK_VERSION\s*=\s*([^;\n]+).*?'
    r'STANDARD_VERSION\s*=\s*([^;\n]+)',
    re.DOTALL)
FIRST_LINE_ANCHOR_RE = re.compile(
    r'^\s*PROJECT_ID\s*=\s*([^;\n]+?)\s*;\s*'
    r'FRAMEWORK_VERSION\s*=\s*([^;\n]+?)\s*;\s*'
    r'STANDARD_VERSION\s*=\s*([^;\n]+?)\s*'
    r'(?:;\s*FACT_VERSION\s*=\s*[^;\n]+)?\s*$')
# 首行第 4 项 FACT_VERSION 可选（仅 ③ 撰写）：身份核对只看前三元组，
# FACT_VERSION 属数据版本维度，由 write 侧 C-01b 负责（见 cross_skill_contracts.md §一）。


def version_key(version):
    """版本号 → 可比较元组（R1，跨 skill 唯一实现；本函数即参考实现）。

    'v1.10' -> (1, 10) ; 'v2' -> (2,) ; 'v1.2' -> (1, 2)
    优先匹配带 v/V 前缀的版本段（兼容文件名 'FRAMEWORK_v1.10.md'），
    无前缀时退回纯数字段；无匹配返回 ()，绝不抛异常。
    禁止字符串 max()（v1.10 会输给 v1.9）。详见 references/version_rules.md。
    其余 skill（framework / collect / write / audit）复制本函数逐字一致。
    """
    s = str(version or '')
    m = re.search(r'[vV](\d+(?:\.\d+)*)', s) or re.search(r'(\d+(?:\.\d+)*)', s)
    if not m:
        return ()
    return tuple(int(x) for x in m.group(1).split('.'))
COVERAGE_RE = re.compile(r'覆盖率\s*[:：]\s*(\d+)\s*/\s*(\d+)')
VERDICT_RE = re.compile(r'判据\s*[:：]\s*(.+)')
VERSION_IN_NAME_RE = re.compile(r'_v\d+(?:\.\d+)?\.md$')
MISSING_DATA_RE = re.compile(r'\[\*\]')

# REVIEW 产物「判定: pass|fail」行 —— ④ 对**被审章**的裁决（≠ RETURN.STATUS）。
# 只锚定行首 `判定[:：]`；`判定依据:` 不会误匹配（「判定」后紧跟「依据」而非冒号）。
REVIEW_VERDICT_RE = re.compile(
    r'^\s*判定\s*[:：]\s*(pass|fail)\b', re.MULTILINE | re.IGNORECASE)
# RETURN 第 9 字段 REWORK_ADVICE 的五个机切分子项（顺序沿用 dispatch_protocol §3.2）
REWORK_ADVICE_KEYS = ('route', 'scope', 'target', 'blocker', 'rationale')
REWORK_NONE_TOKENS = ('', '无', '-', 'n/a', 'na', 'none')

# 回传文件字段（RETURN_*.md）
RETURN_FIELDS = {
    'anchor': re.compile(r'^ANCHOR\s*[:：]\s*(.+?)\s*$', re.MULTILINE),
    'status': re.compile(r'^STATUS\s*[:：]\s*(\S+?)\s*$', re.MULTILINE),
    'artifact': re.compile(r'^ARTIFACT\s*[:：]\s*(\S+?)\s*$', re.MULTILINE),
    'artifacts_extra': re.compile(
        r'^ARTIFACTS_EXTRA\s*[:：]\s*([\s\S]+?)(?=^\s*SUMMARY\s*[:：]|\Z)', re.MULTILINE),
    'summary': re.compile(
        r'^SUMMARY\s*[:：]\s*([\s\S]+?)(?=^\s*(?:KEY_NUMBERS|ISSUES)\s*[:：]|\Z)',
        re.MULTILINE),
    'key_numbers': re.compile(
        r'^KEY_NUMBERS\s*[:：]\s*([\s\S]+?)(?=^\s*ISSUES\s*[:：]|\Z)', re.MULTILINE),
    'issues': re.compile(r'^ISSUES\s*[:：]\s*(.+?)\s*$', re.MULTILINE),
    'trace': re.compile(r'^TRACE\s*[:：]\s*([\s\S]+)$', re.MULTILINE),
    # 第 9 字段：④ 审核输出专属的 REWORK_ADVICE（单行）。独立逐字段匹配，
    # 不依赖 trace 的分段边界（trace 正则会贪婪吃至文件末尾，但本字段独立 search 不受影响；
    # 其多余的尾行不含 "- read:"，也不会污染 C-11 的行为痕迹集合）。
    'rework_advice': re.compile(
        r'^REWORK_ADVICE\s*[:：]\s*(.+?)\s*$', re.MULTILINE),
}


def parse_return_file(path):
    """解析 sub-agent 写入的回传文件。

    设计意图：回传落文件而非直接进上下文。大脑只拿到路径，
    由本脚本读文件、截断摘要、只回结构化结果——正文永不进大脑上下文。
    """
    with open(path, 'r', encoding='utf-8') as f:
        text = f.read()
    out = {}
    for key, regex in RETURN_FIELDS.items():
        m = regex.search(text)
        out[key] = m.group(1).strip() if m else None
    return out


def parse_key_numbers(text):
    """解析 KEY_NUMBERS 块：每行 key=.. ; value=.. ; unit=.. ; caliber=.."""
    out = []
    for raw in (text or '').splitlines():
        line = raw.strip().lstrip('-•').strip()
        if not line or line in ('无', '-', 'N/A'):
            continue
        if 'key=' not in line:
            continue
        item = {}
        for part in re.split(r'[;；]', line):
            if '=' in part:
                k, v = part.split('=', 1)
                item[k.strip().lower()] = v.strip()
        out.append(item)
    return out


def parse_trace(text):
    """解析 TRACE 块：提取实际读取的文件名集合"""
    read = set()
    for raw in (text or '').splitlines():
        m = re.match(r'^\s*[-•]?\s*read\s*[:：]\s*(.+?)\s*$', raw)
        if m:
            read.add(os.path.basename(m.group(1).replace('\\', '/')))
    return read


def parse_rework_advice(raw):
    """把 RETURN 第 9 字段 REWORK_ADVICE 机切分为 {key: value}。

    只验「可机切分」这一层：分号分隔、key=value、值非空。
    不校验 route/scope/target 取值是否合法——那是大脑 C7/C7' 分流的活；
    更不解析 rationale 内容（dispatch_protocol §3.2b：机判不解析内容）。
    出现任一段不是 key=value（散文式）即返回 None 表示不可机切分。
    """
    items = {}
    for seg in re.split(r'[;；]', raw or ''):
        seg = seg.strip()
        if not seg:
            continue
        if '=' not in seg:
            return None
        k, v = seg.split('=', 1)
        items[k.strip().lower()] = v.strip()
    return items


def truncate_summary(summary, limit):
    """把摘要机械压平并截断到 S-09 上限。

    关键：C-07 / C-08 用**原始**摘要判定违规（否则查不出问题），
    但输出给大脑的是**压平后**的单行——段落结构永不进大脑上下文。
    """
    if summary is None:
        return None
    summary = re.sub(r'\s+', ' ', summary).strip()
    if len(summary) <= limit:
        return summary
    return '%s…（原 %d 字，超上限 %d 字，已截断）' % (
        summary[:limit], len(summary), len(summary) - limit)


def _count_emoji(text):
    return sum(1 for ch in text
               if any(s <= ord(ch) <= e for s, e in EMOJI_RANGES))


def _check_c01(content, args):
    """C-01 产物首行声明的三元组与派发一致（只读首行，R3/2026-11-19）"""
    first_line = content.split('\n', 1)[0] if content else ''
    m = FIRST_LINE_ANCHOR_RE.match(first_line)
    if not m:
        return 'C-01  产物首行未声明合法锚定三元组（PROJECT_ID=… ; FRAMEWORK_VERSION=… ; STANDARD_VERSION=…）'
    pid, fw, std = (x.strip() for x in m.groups())
    if pid != args.project_id:
        return 'C-01  PROJECT_ID 不一致：产物 %s / 派发 %s' % (pid, args.project_id)
    if fw != args.framework_version:
        return 'C-01  FRAMEWORK_VERSION 不一致：产物 %s / 派发 %s' % (fw, args.framework_version)
    if std != args.standard_version:
        return 'C-01  STANDARD_VERSION 不一致：产物 %s / 派发 %s' % (std, args.standard_version)
    return None


def _check_return_anchor(ret, args):
    """C-01 回传 ANCHOR 行声明的三元组与派发一致（串台的唯一机判信号）

    ANCHOR 本来就要求单行，这里用首行锚定正则（不带 DOTALL），
    与产物 C-01 共用同一套「只读首行」语义；保留 ANCHOR_RE 作宽松兜底以兼容历史回传格式。
    """
    anchor = ret.get('anchor')
    if not anchor:
        return 'C-01  回传未声明锚定三元组（ANCHOR 行缺失）'
    first_line = anchor.split('\n', 1)[0]
    m = FIRST_LINE_ANCHOR_RE.match(first_line) or ANCHOR_RE.search(first_line)
    if not m:
        return 'C-01  回传 ANCHOR 格式非法：%s' % anchor[:40]
    pid, fw, std = (x.strip() for x in m.groups())
    if pid != args.project_id:
        return 'C-01  回传 PROJECT_ID 不一致：%s / 派发 %s' % (pid, args.project_id)
    if fw != args.framework_version:
        return 'C-01  回传 FRAMEWORK_VERSION 不一致：%s / 派发 %s' % (fw, args.framework_version)
    if std != args.standard_version:
        return 'C-01  回传 STANDARD_VERSION 不一致：%s / 派发 %s' % (std, args.standard_version)
    return None


def _check_c13(ret, args):
    """C-13 ARTIFACTS_EXTRA 声明的附加产物必须真实存在"""
    if ret is None:
        return None
    raw = ret.get('artifacts_extra')
    if not raw or raw.strip() in ('无', '-', 'N/A'):
        return None
    root = os.path.dirname(os.path.dirname(os.path.abspath(args.file)))
    missing = []
    for line in raw.splitlines():
        p = line.strip().lstrip('-•').strip()
        if not p:
            continue
        if not os.path.exists(os.path.join(root, p)):
            missing.append(p)
    if missing:
        return 'C-13  ARTIFACTS_EXTRA 声明的产物不存在：%s' % '、'.join(missing[:3])
    return None


def _check_c11(ret, args):
    """C-11 行为痕迹：实际读取的输入 ⊇ 派发指定的必读输入"""
    if not args.required_inputs:
        return None
    read = parse_trace(ret.get('trace'))
    required = [os.path.basename(p.strip().replace('\\', '/'))
                for p in args.required_inputs.split(',') if p.strip()]
    missing = [r for r in required if r not in read]
    if missing:
        return 'C-11  行为痕迹缺失：未声明读取 %s（凭记忆执行的征兆）' % '、'.join(missing)
    return None


def _check_c12(ret, args):
    """C-12 关键数字字段（跨章台账的唯一数据源）"""
    if args.stage != 'draft':
        return None
    entries = parse_key_numbers(ret.get('key_numbers'))
    if not entries:
        return 'C-12  撰写环节未回传关键数字（KEY_NUMBERS 为空），跨章台账无法填充'
    bad = [e for e in entries if not e.get('key') or not e.get('value')]
    if bad:
        return 'C-12  关键数字格式不合规：%d 条缺 key 或 value' % len(bad)
    return None


def _check_rework_advice(ret, args, content):
    """RETURN-9：回传第 9 字段 REWORK_ADVICE 的「形式门」。

    仅 stage=review 且 REVIEW 产物裁决为 fail 时触发；只验「存在 + 五个子项
    可机切分」，不解析内容、不校验 route/scope/target 取值（那是大脑 C7/C7' 的活）。

    这是**回传字段形式门标签**，不是新的合规验收编号——C-01..C-13 / S-xx
    编号体系一律不动。同构先例：C-12（仅 stage=draft 校验 KEY_NUMBERS 形式）。

    触发信号只认 REVIEW 产物「判定: fail」行，**绝不用 RETURN.STATUS 判定被审章**：
      ④ 审出 fail 是正常交付，STATUS=done + 填建议；
      STATUS=fail/blocked 只表 ④ 自身未达标（§3.2d 走 C4 退 ④ 自己），
      此时产物不构成有效裁决，豁免本检查，避免把「④ 自己挂了」当成「审出 fail」。
    """
    if ret is None or args.stage != 'review':
        return None
    if (ret.get('status') or '').strip().lower() in ('fail', 'blocked'):
        return None
    m = REVIEW_VERDICT_RE.search(content)
    if not m or m.group(1).lower() != 'fail':
        return None
    raw = (ret.get('rework_advice') or '').strip()
    if not raw or raw.lower() in REWORK_NONE_TOKENS:
        return 'RETURN-9  产物判定 fail 但回传缺 REWORK_ADVICE 结构化串（pass/blocked 才写「无」）'
    items = parse_rework_advice(raw)
    if items is None:
        return 'RETURN-9  REWORK_ADVICE 不可机切分（须分号分隔 key=value，禁散文式建议）'
    missing = [k for k in REWORK_ADVICE_KEYS if not items.get(k)]
    if missing:
        return 'RETURN-9  REWORK_ADVICE 缺子项或值为空：%s' % '、'.join(missing)
    return None


def merge_ledger(path, entries, section):
    """把关键数字合入跨章台账。返回本次新增的冲突数。

    同 key 同值 → 追加 appears_in；同 key 不同值 → 记 conflict。
    大脑只看冲突计数，不读数字本身。
    """
    data = {'version': 'v1', 'entries': [], 'conflicts': []}
    if os.path.exists(path):
        with open(path, 'r', encoding='utf-8') as f:
            data = json.load(f)
    data.setdefault('entries', [])
    data.setdefault('conflicts', [])
    new_conflicts = 0

    for e in entries:
        key = e.get('key')
        if not key:
            continue
        found = None
        for ent in data['entries']:
            if ent.get('key') == key:
                found = ent
                break
        if found is None:
            data['entries'].append({
                'key': key, 'value': e.get('value'),
                'unit': e.get('unit'), 'caliber': e.get('caliber'),
                'appears_in': [section],
            })
        elif str(found.get('value')) != str(e.get('value')):
            data['conflicts'].append({
                'key': key, 'existing': found.get('value'),
                'incoming': e.get('value'), 'section': section,
            })
            new_conflicts += 1
        elif section not in found.get('appears_in', []):
            found.setdefault('appears_in', []).append(section)

    with open(path, 'w', encoding='utf-8') as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
    return new_conflicts


SECTION_RE = re.compile(r'(ch\d+)')


def infer_section(path):
    """从产物文件名推断章 ID（如 DRAFT_ch3_v1.md → ch3）。"""
    m = SECTION_RE.search(os.path.basename(path))
    return m.group(1) if m else ''


def framework_titles_for_section(fw_text, section):
    """按章分块提取框架的三级标题。

    框架二级标题形如 `## ch1 宏观背景`。逐章循环下底稿只含本章标题，
    若拿全稿标题去比对，会把其余 5 章全判成「缺失」——必须先分块。
    框架无 `## chN` 结构时返回 None，由调用方回退为全量比对。
    """
    if not section:
        return None
    blocks = re.split(r'^##\s+', fw_text, flags=re.MULTILINE)[1:]
    for block in blocks:
        m = re.match(r'(ch\d+)', block.strip())
        if m and m.group(1) == section:
            return set(re.findall(r'^#{3}\s+(.+?)\s*$', block, re.MULTILINE))
    return None


def _check_c02(path):
    """C-02 文件名含合法版本号"""
    if not VERSION_IN_NAME_RE.search(os.path.basename(path)):
        return 'C-02  文件名缺少版本号（应为 _v{N}.md 或 _v{N.M}.md）'
    return None


def _check_c03(content, args):
    """C-03 三级标题与框架逐字一致（按章比对，非全稿）"""
    if not args.framework or not os.path.exists(args.framework):
        return None
    with open(args.framework, 'r', encoding='utf-8') as f:
        fw_text = f.read()
    section = args.section or infer_section(args.file)
    fw_titles = framework_titles_for_section(fw_text, section)
    scope = '（按 %s 比对）' % section if fw_titles else '（框架无章节分块，按全稿比对）'
    if fw_titles is None:
        fw_titles = set(re.findall(r'^#{3}\s+(.+?)\s*$', fw_text, re.MULTILINE))
    if not fw_titles:
        return None
    doc_titles = set(re.findall(r'^#{3}\s+(.+?)\s*$', content, re.MULTILINE))
    extra = sorted(doc_titles - fw_titles)
    missing = sorted(fw_titles - doc_titles)
    if extra or missing:
        detail = []
        if extra:
            detail.append('框架外 %d 个：%s' % (len(extra), '、'.join(extra[:3])))
        if missing:
            detail.append('缺失 %d 个：%s' % (len(missing), '、'.join(missing[:3])))
        return 'C-03  三级标题与框架不一致%s（%s）' % (scope, '；'.join(detail))
    return None


def _check_c04(content):
    """C-04 覆盖率字段存在且自洽 M <= N"""
    m = COVERAGE_RE.search(content)
    if not m:
        return 'C-04  缺少覆盖率字段（应为 覆盖率: M/N）'
    m_got, n_total = int(m.group(1)), int(m.group(2))
    if m_got > n_total:
        return 'C-04  覆盖率不自洽：%d/%d' % (m_got, n_total)
    return None


def _check_c05(content):
    """C-05 缺失数据按档位链处理"""
    m = COVERAGE_RE.search(content)
    if not m or int(m.group(1)) >= int(m.group(2)):
        return None
    if not MISSING_DATA_RE.search(content):
        return 'C-05  覆盖率未满但未用 [*] 标记缺失数据（S-10 档位链）'
    return None


def _check_c06(content):
    """C-06 判据字段存在且非空"""
    m = VERDICT_RE.search(content)
    if not m or len(m.group(1).strip()) < 5:
        return 'C-06  判据字段缺失或过短'
    return None


def _check_c07(args):
    """C-07 回传摘要长度 <= S-09 上限"""
    if args.summary is None:
        return None
    limit = args.max_summary
    if len(args.summary) > limit:
        return 'C-07  回传摘要 %d 字，超过上限 %d 字' % (len(args.summary), limit)
    return None


def _check_c08(args):
    """C-08 回传不含正文（段落级文本）"""
    if args.summary is None:
        return None
    if '\n\n' in args.summary.strip():
        return 'C-08  回传摘要含段落级正文'
    return None


def _check_c09(content):
    """C-09 禁止行为清单"""
    issues = []
    n = _count_emoji(content)
    if n:
        issues.append('C-09a 出现 emoji/图形符号 %d 个' % n)
    for p in RHETORICAL_PATTERNS:
        hit = re.findall(p, content)
        if hit:
            issues.append('C-09b 出现反问句 %d 处' % len(hit))
            break
    tag_hits = sum(content.count(t) for t in FORBIDDEN_TAGS)
    if tag_hits:
        issues.append('C-09c 出现三段式标签 %d 处（过程脚手架，禁止入稿）' % tag_hits)
    return issues


def _check_c10(args):
    """C-10 产物路径与声明环节匹配"""
    expected = {
        'framework': '01_框架',
        'fact': '02_事实包',
        'draft': '03_底稿',
        'review': '04_审核',
    }.get(args.stage)
    if expected and expected not in args.file.replace('\\', '/'):
        return 'C-10  环节 %s 的产物应落在 %s/ 下' % (args.stage, expected)
    return None


def run_checks(args, content):
    issues = []
    for fn in (
        lambda: _check_c01(content, args),
        lambda: _check_c02(args.file),
        lambda: (_check_c03(content, args) if args.stage == 'draft' else None),
        lambda: (_check_c04(content) if args.stage in ('fact', 'draft') else None),
        lambda: (_check_c05(content) if args.stage in ('fact', 'draft') else None),
        lambda: (_check_c06(content) if args.stage == 'draft' else None),
        lambda: _check_c07(args),
        lambda: _check_c08(args),
        lambda: _check_c10(args),
    ):
        r = fn()
        if r:
            issues.append(r)
    issues.extend(_check_c09(content))
    return issues


def main():
    ap = argparse.ArgumentParser(description='大脑 skill 契约校验器')
    ap.add_argument('--stage', required=True,
                    choices=['framework', 'fact', 'draft', 'review'])
    ap.add_argument('--file', required=True)
    ap.add_argument('--framework')
    ap.add_argument('--project-id', required=True)
    ap.add_argument('--framework-version', default='')
    ap.add_argument('--standard-version', default='')
    ap.add_argument('--summary')
    ap.add_argument('--return-file',
                    help='sub-agent 写入的回传文件路径（RETURN_*.md）。'
                         '提供时摘要从该文件解析并机械截断到 S-09 上限')
    ap.add_argument('--required-inputs', default='',
                    help='派发时指定过的必读输入路径，逗号分隔（C-11 行为痕迹比对）')
    ap.add_argument('--write-ledger',
                    help='把 KEY_NUMBERS 合入该跨章台账文件（仅撰写环节用）')
    ap.add_argument('--section', default='',
                    help='当前章节 ID，写入台账的 appears_in')
    ap.add_argument('--max-summary', type=int, default=200,
                    help='S-09 回传摘要字数上限，默认 200')
    ap.add_argument('--json', action='store_true')
    args = ap.parse_args()

    ret = None
    if args.return_file:
        if not os.path.exists(args.return_file):
            sys.stderr.write('回传文件不存在：%s\n' % args.return_file)
            return 2
        ret = parse_return_file(args.return_file)
        if ret.get('summary'):
            args.summary = ret['summary']

    if not os.path.exists(args.file):
        sys.stderr.write('文件不存在：%s\n' % args.file)
        return 2
    with open(args.file, 'r', encoding='utf-8') as f:
        content = f.read()

    issues = run_checks(args, content)

    if ret is not None:
        anchor_issue = _check_return_anchor(ret, args)
        if anchor_issue:
            issues.insert(0, anchor_issue)
        if ret.get('status') and ret['status'] not in ('done', 'fail', 'blocked'):
            issues.insert(0, 'C-01  回传 STATUS 取值非法：%s' % ret['status'])
        for extra in (_check_c11(ret, args), _check_c12(ret, args),
                      _check_c13(ret, args),
                      _check_rework_advice(ret, args, content)):
            if extra:
                issues.append(extra)

    ledger_note = None
    if ret is not None and args.write_ledger and args.stage == 'draft':
        entries = parse_key_numbers(ret.get('key_numbers'))
        if entries:
            section = args.section or infer_section(args.file)
            n = merge_ledger(args.write_ledger, entries, section)
            ledger_note = 'LEDGER: 合入 %d 条' % len(entries)
            if n:
                ledger_note += ' · 冲突 %d（交审核裁决，你不要判）' % n

    ok = not issues

    if args.json:
        payload = {'pass': ok, 'issues': issues}
        if ret is not None:
            payload['status'] = ret.get('status')
            payload['summary'] = truncate_summary(args.summary, args.max_summary)
        print(json.dumps(payload, ensure_ascii=False))
    else:
        if ret is not None:
            print('STATUS: %s' % (ret.get('status') or '未声明'))
            shown = truncate_summary(args.summary, args.max_summary)
            if shown:
                print('SUMMARY: %s' % shown)
        print('PASS' if ok else 'FAIL')
        for it in issues:
            print(it)
        if ledger_note:
            print(ledger_note)
    return 0 if ok else 1


if __name__ == '__main__':
    sys.exit(main())
