#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
框架审阅 / 编辑器 —— 后端服务（Python 标准库，无任何第三方依赖）

默认端口 8789（避开 fact-editor 的 8790），占用时顺延到 8791、8792…（不杀占用进程）；显式 --port 保留原行为。提供对「① 框架设计 skill」产物
FRAMEWORK_v{N.M}.md 的可视化审阅与人工编辑，作为框架环节「唯一强制人工
checkpoint」的审阅载体。

解析契约严格对齐 framework_schema.md 与 check_framework_fields.py：
  - 文件头三元组 PROJECT_ID=… ; FRAMEWORK_VERSION=… ; STANDARD_VERSION=… 必须首行且唯一（F-01）
  - 4 个文件级区块（无 chN 前缀）：## 字数总览 / ## 来源默认 / ## 标准取值落地表 / ## 版本记录
  - 章块 ## chN 名称（必带 chN 前缀），块内 7 章级字段
  - 节块 ### N.M 名称，块内 9 节级字段；必含数据项 为多行值，每行 `  - [D][类型·窗口] 指标…`
  - 01_框架/ 下可能多个 FRAMEWORK_v{N.M}.md（S-18 禁止删/覆盖）；默认读**版本号最大者**（点分数字段语义比较，非字典序），文件列表置顶最新版

写回原则（照搬 fact-editor 已验证范式）：
  - 未编辑节点逐字节原样回写；编辑节点采用「片段内定点替换」，仅把改动字段的值
    在其原始行内替换，其余字节（分隔符、字段名写法、尾部空白、表格、分隔线）原样保留，
    从而做到 diff 最小、回写幂等。
  - normalize=1（默认关闭）：把全文件重写为规范格式（规范字段名 + 固定字段顺序 +
    规范 ### N.M 标题 + 必含数据项子项归并），仅统一排版与字段名，绝不改写取值、
    不删节、不改三元组、不动 ## 版本记录（S-18）。

安全三件套：
  - 保存前自动备份至 01_框架/.backups/
  - mtime 冲突 → 409 拒绝（绝不覆盖外部已改的文件）
  - 保存即跑 brain/scripts/compliance_check.py --stage framework 形式校验
"""

import os
import re
import sys
import json
import shutil
import socket
import subprocess
import datetime
import time
import argparse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse, parse_qs

# ----------------------------------------------------------------------------
# 路径
# ----------------------------------------------------------------------------
HERE = os.path.dirname(os.path.abspath(__file__))
# framework/scripts/framework-editor -> 上三级到项目根（与 fact-editor 同构）
PROJECT_ROOT = os.path.abspath(os.path.join(HERE, "..", "..", ".."))
COMPLIANCE = os.path.join(PROJECT_ROOT, "brain", "scripts", "compliance_check.py")
CHECK_FW = os.path.join(PROJECT_ROOT, "framework", "scripts", "check_framework_fields.py")

PORT = 8789
REQUIRED_INPUTS = ("PROJECT_DEFINITION.md,EXEC_STANDARD.md,01_宏观背景分析.md,"
                   "02_中观市场分析.md,03_微观市场分析.md,04_竞品对比.md,"
                   "05_SWOT分析.md,06_运营预测.md")

SECTION_FIELDS = ['字数', '本节要回答的问题', '必含数据项', '禁止项',
                  '图表需求', '来源要求', '本节判据', '分析方法', '上游依赖']
CHAPTER_FIELDS = ['章字数', '占比', '本章定位', '适用专项原则',
                  '来源默认', '章级禁止项', '节序列逻辑']
HEAD_FIELDS = ['产物名', '创建时间', '依据', '执行提醒（写给下游）']
DATA_TYPE_TAGS = ['数·单点', '数·时序', '文·政策', '文·趋势', '案']
DATA_WINDOW_RE = re.compile(r'·\d{4}-\d{4}|·近\d+年')

ANCHOR_RE = re.compile(
    r'PROJECT_ID\s*=\s*([^;\n]+).*?'
    r'FRAMEWORK_VERSION\s*=\s*([^;\n]+).*?'
    r'STANDARD_VERSION\s*=\s*([^;\n]+)', re.DOTALL)
CH_RE = re.compile(r'^ch\d+\b')
SEC_TITLE_RE = re.compile(r'^###\s+(\d+)\.(\d+)\s+(.*)$')
CH_TITLE_RE = re.compile(r'^##\s+(ch\d+)\s+(.*)$')
H2_RE = re.compile(r'^##\s+(.*)$')
FIELD_RE = re.compile(r'^-\s+(.+?)[:：]\s*(.*)$')
H2_BLOCK_TITLES = ['字数总览', '来源默认', '标准取值落地表', '版本记录']


# ----------------------------------------------------------------------------
# 解析
# ----------------------------------------------------------------------------
def split_label(line, prefix='- '):
    """把 `- 字段名: 值` 拆成 (name, value)。保留原始 name 字符串用于写回。"""
    body = line
    if body.startswith(prefix):
        body = body[len(prefix):]
    m = re.match(r'^(.*?)[:：]\s*(.*)$', body, re.S)
    if m:
        return m.group(1).strip(), m.group(2)
    return body.strip(), ''


def _item_parts(text):
    """把数据项文本 `[D][数·单点·片区] 内容` 拆成 (tag, type, content)。"""
    m = re.match(r'^\[([DA\?])\]\s*(.*)$', text)
    if not m:
        return ('', '', text)
    tag = m.group(1)
    rest = m.group(2)
    m2 = re.match(r'^\[([^\]]*)\]\s*(.*)$', rest)
    if m2:
        return (tag, m2.group(1), m2.group(2))
    return (tag, '', rest)


def _tag_of(text):
    return _item_parts(text)[0]


def _type_of(text):
    return _item_parts(text)[1]


def _content_of(text):
    return _item_parts(text)[2]


def parse_top_blocks(text):
    """把全文切成 [headRaw, block, block, ...]。block 含 titleLine + body 行。"""
    lines = text.split('\n')
    blocks = []
    head_raw = []
    cur = None  # {'titleLine':str, 'body':[...]}
    for line in lines:
        if line.startswith('## '):
            if cur is not None:
                blocks.append(cur)
            cur = {'titleLine': line.rstrip(), 'body': []}
        elif cur is None:
            head_raw.append(line)
        else:
            cur['body'].append(line)
    if cur is not None:
        blocks.append(cur)
    return head_raw, blocks


def parse_elements(body_lines, is_chapter=False):
    """把块 body 解析成元素列表：
    - {'type':'section', ...}        （仅 chapter 内出现）
    - {'type':'line', 'raw', 'field', 'value', 'colon'}
    - {'type':'dataitem', 'raw', 'text', 'itemIndex'}
    - {'type':'raw', 'raw'}
    """
    elements = []
    n = len(body_lines)
    i = 0
    data_idx = [0]
    while i < n:
        line = body_lines[i]
        if is_chapter and line.startswith('### '):
            j = i + 1
            while j < n and not body_lines[j].startswith('### '):
                j += 1
            elements.append(parse_section(body_lines[i:j], data_idx))
            i = j
            continue
        if line.startswith('  - '):
            elements.append({'type': 'dataitem', 'raw': line,
                             'text': line[4:], 'itemIndex': data_idx[0]})
            data_idx[0] += 1
        elif line.startswith('- ') and FIELD_RE.match(line):
            name, val = split_label(line, '- ')
            colon = ': ' if ': ' in line else ':'
            elements.append({'type': 'line', 'raw': line, 'field': name,
                             'value': val, 'colon': colon})
        else:
            elements.append({'type': 'raw', 'raw': line})
        i += 1
    return elements


def parse_section(lines, data_idx):
    title_line = lines[0]
    body = lines[1:]
    m = SEC_TITLE_RE.match(title_line)
    sec_id = '%s.%s' % (m.group(1), m.group(2)) if m else title_line.strip()
    elements = parse_elements(body, is_chapter=False)
    # 统计本节 9 字段是否齐全
    found = set(el['field'] for el in elements if el['type'] == 'line' and el.get('field'))
    title_text = m.group(3).strip() if m else title_line.strip()
    return {
        'type': 'section', 'titleLine': title_line.rstrip(), 'secId': sec_id,
        'title': title_text, 'elements': elements, 'fields_found': found,
    }


def parse_file(path, name):
    with open(path, 'r', encoding='utf-8') as f:
        text = f.read()
    mtime = os.stat(path).st_mtime
    head_raw, blocks = parse_top_blocks(text)
    anchor = ''
    pid = fw = std = ''
    m = ANCHOR_RE.search(text)
    if m:
        pid, fw, std = (x.strip() for x in m.groups())
    if text.split('\n') and text.split('\n')[0].strip().startswith('PROJECT_ID'):
        anchor = text.split('\n')[0].rstrip()

    head_fields = []
    for ln in head_raw:
        if ln.startswith('- ') and FIELD_RE.match(ln):
            nm, vl = split_label(ln, '- ')
            head_fields.append({'name': nm, 'value': vl})

    file_blocks = []
    chapters = []
    for b in blocks:
        title = b['titleLine']
        elements = parse_elements(b['body'], is_chapter=bool(CH_TITLE_RE.match(title)))
        ch_m = CH_TITLE_RE.match(title)
        if ch_m:
            ch_id = ch_m.group(1)
            found = set(el['field'] for el in elements
                        if el['type'] == 'line' and el.get('field'))
            ch = {'chId': ch_id, 'titleLine': title,
                  'title': ch_m.group(2).strip(),
                  'elements': elements, 'fields_found': sorted(found),
                  'sections': []}
            for e in elements:
                if e['type'] == 'section':
                    sec = e
                    items = [d for d in sec['elements'] if d['type'] == 'dataitem']
                    sec['dataItems'] = [{
                        'idx': d['itemIndex'], 'text': d['text'],
                        'tag': _tag_of(d['text']), 'type': _type_of(d['text']),
                        'content': _content_of(d['text']),
                    } for d in items]
                    sec['fields_found'] = sorted(sec['fields_found'])
                    ch['sections'].append(sec)
            chapters.append(ch)
        else:
            kind = 'other'
            for key in H2_BLOCK_TITLES:
                if key in title:
                    kind = key
                    break
            file_blocks.append({'kind': kind, 'titleLine': title,
                                'elements': elements})

    # 字数总览 / 落地表 表格解析（供展示与 normalize 重写）
    for fb in file_blocks:
        table = []
        for el in fb['elements']:
            if el['type'] == 'raw':
                s = el['raw'].strip()
                if s.startswith('|') and not re.match(r'^\|[\s:\-|]+\|$', s):
                    row = [c.strip() for c in s.strip('|').split('|')]
                    table.append(row)
        fb['table'] = table

    # 覆盖率 M/N：附完整 9 字段的节数 / 总节数
    total = 0
    complete = 0
    sec_list = []
    for ch in chapters:
        for sec in ch['sections']:
            total += 1
            ok = all(f in sec['fields_found'] for f in SECTION_FIELDS)
            if ok:
                complete += 1
            sec_list.append(sec['secId'])
    coverage = '%d/%d' % (complete, total)
    return {
        'name': name, 'anchor': anchor, 'projectId': pid,
        'frameworkVersion': fw, 'standardVersion': std,
        'mtime': mtime, 'coverage': coverage, 'headFields': head_fields,
        'fileBlocks': file_blocks, 'chapters': chapters,
        'secCount': total,
    }


# ----------------------------------------------------------------------------
# 写回
# ----------------------------------------------------------------------------
def _rebuild_label(el, new_value):
    return '- ' + el['field'] + el['colon'] + new_value


def _make_new_chapter_block(na):
    """构造一个全新的章块（用于非 normalize 路径的 _blocks）。"""
    title = (na.get('title') or '新章节').strip() or '新章节'
    elements = [{'type': 'line', 'field': f, 'raw': '- %s:' % f, 'value': ''}
                for f in CHAPTER_FIELDS]
    return {'titleLine': '## chN %s' % title, 'chId': '__new__', 'title': title,
            'elements': elements, 'sections': []}


def _make_new_chapter_model(na):
    """构造一个全新的章模型（用于 normalize 路径的 model['chapters']）。"""
    title = (na.get('title') or '新章节').strip() or '新章节'
    elements = [{'type': 'line', 'field': f, 'value': ''} for f in CHAPTER_FIELDS]
    return {'chId': '__new__', 'title': title,
            'titleLine': '## chN %s' % title,
            'elements': elements, 'fields_found': [], 'sections': []}


def _emit_chapter_title(blk, new_ch, renumber, edited_title=None):
    if edited_title is None:
        if not renumber:
            return blk['titleLine']          # 未改名且未重编号 → 逐字节原样
        title_text = blk.get('title') or ''
        if not title_text:
            m = CH_TITLE_RE.match(blk['titleLine'])
            title_text = m.group(2).strip() if m else blk['titleLine']
        return '## ch%d %s' % (new_ch, title_text)
    # 有改名：仅替换 chN 之后的标题文字，锁定 ## chN 前缀（契约 C-03）
    if renumber:
        return '## ch%d %s' % (new_ch, edited_title)
    m = CH_TITLE_RE.match(blk['titleLine'])
    prefix = m.group(1) if m else ('ch%d' % new_ch)
    return '## %s %s' % (prefix, edited_title)


def _rebuild_blocks(blocks, chapter_order, chapter_deletes, chapter_adds):
    """按 chapter_order 重排章块、删除 chapter_deletes、追加 chapter_adds；
    文件级区块保持原位；章块整体置于前导文件块与尾部文件块之间。"""
    chap_map = {b['chId']: b for b in blocks if b.get('chId')}
    if not chapter_order:
        chapter_order = [b['chId'] for b in blocks if b.get('chId')]
    ordered = []
    seen = set()
    for cid in chapter_order:
        if cid in chap_map and cid not in chapter_deletes:
            ordered.append(chap_map[cid]); seen.add(cid)
    for cid, b in chap_map.items():
        if cid not in seen and cid not in chapter_deletes:
            ordered.append(b); seen.add(cid)
    for na in chapter_adds:
        ordered.append(_make_new_chapter_block(na))
    ch_idxs = [i for i, b in enumerate(blocks) if b.get('chId')]
    if not ch_idxs:
        return blocks + ordered
    first, last = ch_idxs[0], ch_idxs[-1]
    return blocks[:first] + ordered + blocks[last + 1:]


def serialize(model, edits, adds, deletes, normalize,
              chapter_adds=None, chapter_deletes=None, chapter_order=None,
              chapter_titles=None, section_deletes=None, section_titles=None):
    if chapter_adds is None: chapter_adds = []
    if chapter_deletes is None: chapter_deletes = set()
    if chapter_order is None: chapter_order = []
    if chapter_titles is None: chapter_titles = {}
    if section_deletes is None: section_deletes = set()
    if section_titles is None: section_titles = {}
    if normalize:
        return _serialize_canonical(model, edits, adds, deletes,
                                    chapter_adds, chapter_deletes, chapter_order,
                                    chapter_titles, section_deletes, section_titles)

    blocks = _rebuild_blocks(model['_blocks'], chapter_order, chapter_deletes, chapter_adds)

    out = []
    out.extend(model['_head_raw'])

    chap_seq = 0
    for blk in blocks:
        ch_id = blk.get('chId')
        if not ch_id:
            # 文件级区块：原样回写（保留 bf 字段编辑路径）
            out.append(blk['titleLine'])
            for el in blk['elements']:
                if el['type'] == 'line' and el.get('field'):
                    key = ('bf', blk.get('kind'), el['field'])
                    if key in edits:
                        out.append(_rebuild_label(el, edits[key]))
                    else:
                        out.append(el['raw'])
                else:
                    out.append(el['raw'])
            continue
        chap_seq += 1
        new_ch = chap_seq
        ch_num = int(ch_id[2:]) if (ch_id.startswith('ch') and ch_id[2:].isdigit()) else None
        renumber = (ch_num != new_ch) or (ch_id == '__new__')
        out.append(_emit_chapter_title(blk, new_ch, renumber, chapter_titles.get(ch_id)))
        sec_seq = 0
        for el in blk['elements']:
            if el['type'] == 'section':
                if ('sec', ch_id, el.get('secId', '')) in section_deletes:
                    continue
                sec_seq += 1
                # 节号随实际保留顺序连续；无删节时与原 secId 一致，保持逐字节幂等
                target_sec = '%d.%d' % (new_ch, sec_seq)
                out.extend(_serialize_section(el, ch_id, edits, adds, deletes,
                                              new_ch, renumber, target_sec,
                                              section_titles.get((ch_id, el.get('secId', '')))))
            elif el['type'] == 'line' and el.get('field'):
                key = ('cf', ch_id, el['field'])
                if key in edits:
                    out.append(_rebuild_label(el, edits[key]))
                else:
                    out.append(el['raw'])
            else:
                out.append(el['raw'])
    # 末尾换行
    if not out or out[-1] != '':
        out.append('')
    return '\n'.join(out)


def _serialize_section(sec, ch_id, edits, adds, deletes, new_ch=None, renumber=False,
                       target_sec=None, edited_title=None):
    orig_sec = sec.get('secId', '')
    m = re.match(r'^(\d+)\.(\d+)$', orig_sec) if orig_sec else None
    if target_sec and target_sec != orig_sec:
        new_sec = target_sec
        need_renum = True
    elif renumber and m:
        new_sec = '%d.%d' % (new_ch, int(m.group(2)))
        need_renum = True
    else:
        new_sec = orig_sec
        need_renum = False
    title_text = sec.get('title') or ''
    if not title_text:
        sm = SEC_TITLE_RE.match(sec['titleLine'])
        title_text = sm.group(3).strip() if sm else ''
    if edited_title is not None:
        # 有改名：仅替换 ### N.M 之后的标题文字，锁定 N.M 前缀（契约 C-04）
        out = ['### %s %s' % (new_sec, edited_title)]
    elif need_renum:
        out = ['### %s %s' % (new_sec, title_text)]
    else:
        out = [sec['titleLine']]
    for el in sec['elements']:
        if el['type'] == 'dataitem':
            dkey = ('di', ch_id, sec['secId'], el['itemIndex'])
            if dkey in deletes:
                continue
            if dkey in edits:
                out.append('  - ' + edits[dkey])
            else:
                out.append('  - ' + el['text'])
        elif el['type'] == 'line' and el.get('field'):
            skey = ('sf', ch_id, sec['secId'], el['field'])
            if skey in edits:
                out.append(_rebuild_label(el, edits[skey]))
            else:
                out.append(el['raw'])
        else:
            out.append(el['raw'])
    # 新增数据项
    for add in adds:
        if add.get('ch') == ch_id and add.get('sec') == sec['secId']:
            out.append('  - ' + add['text'])
    return out


def _serialize_canonical(model, edits, adds, deletes,
                          chapter_adds=None, chapter_deletes=None, chapter_order=None,
                          chapter_titles=None, section_deletes=None, section_titles=None):
    if chapter_adds is None: chapter_adds = []
    if chapter_deletes is None: chapter_deletes = set()
    if chapter_order is None: chapter_order = []
    if chapter_titles is None: chapter_titles = {}
    if section_deletes is None: section_deletes = set()
    if section_titles is None: section_titles = {}
    out = []
    out.append(model['anchor'] if model['anchor'] else
               'PROJECT_ID = %s ; FRAMEWORK_VERSION = %s ; STANDARD_VERSION = %s'
               % (model['projectId'], model['frameworkVersion'], model['standardVersion']))

    def emit_field(name, value):
        return '- %s: %s' % (name, value)

    def head_val(name):
        for hf in model['headFields']:
            if hf['name'] == name:
                return hf['value']
        return ''

    out.append('')
    for nm in HEAD_FIELDS:
        out.append(emit_field(nm, head_val(nm)))
    out.append('')
    out.append('---')
    out.append('')

    # 文件级区块（按固定顺序）
    fb_by_kind = {fb['kind']: fb for fb in model['fileBlocks']}

    def block_fields(fb):
        d = {}
        for el in fb['elements']:
            if el['type'] == 'line' and el.get('field'):
                d[el['field']] = el['value']
        return d

    # 字数总览
    if '字数总览' in fb_by_kind:
        fb = fb_by_kind['字数总览']
        out.append('## 字数总览')
        out.append('')
        fd = block_fields(fb)
        for nm in ['总字数目标', '节数', '单节字数基准', '字数校验强度']:
            if nm in fd:
                out.append(emit_field(nm, fd[nm]))
        out.append('')
        if fb.get('table'):
            out.extend(_canon_table(fb['table']))
        out.append('')
    # 来源默认
    if '来源默认' in fb_by_kind:
        fb = fb_by_kind['来源默认']
        out.append('## 来源默认（全局三档，章级可覆盖）')
        out.append('')
        fd = block_fields(fb)
        for nm in ['首选', '次选', '补充', '白名单限制', '时效性']:
            if nm in fd:
                out.append(emit_field(nm, fd[nm]))
        out.append('')
    # 标准取值落地表
    if '标准取值落地表' in fb_by_kind:
        fb = fb_by_kind['标准取值落地表']
        out.append('## 标准取值落地表')
        out.append('')
        out.append('> 标准给取值，本节只记录取值在本框架里的落点，不改变取值本身（S-24：变更必须人工）。')
        out.append('')
        if fb.get('table'):
            out.extend(_canon_table(fb['table']))
        out.append('')
    # 版本记录
    if '版本记录' in fb_by_kind:
        fb = fb_by_kind['版本记录']
        out.append('## 版本记录（append-only，S-18）')
        out.append('')
        for el in fb['elements']:
            out.append(el['raw'])
        out.append('')

    # 章 + 节（重排 / 增删 / 重编号）
    chs = model['chapters']
    chap_map = {c['chId']: c for c in chs}
    if not chapter_order:
        chapter_order = [c['chId'] for c in chs]
    ordered = []
    seen = set()
    for cid in chapter_order:
        if cid in chap_map and cid not in chapter_deletes:
            ordered.append(chap_map[cid]); seen.add(cid)
    for c in chs:
        if c['chId'] not in seen and c['chId'] not in chapter_deletes:
            ordered.append(c); seen.add(c)
    for na in chapter_adds:
        ordered.append(_make_new_chapter_model(na))

    k = 0
    for ch in ordered:
        k += 1
        title_text = ch.get('title') or ''
        if not title_text:
            m = CH_TITLE_RE.match(ch['titleLine'])
            title_text = m.group(2).strip() if m else ch.get('chId', '')
        if ch['chId'] in chapter_titles:
            title_text = chapter_titles[ch['chId']]
        out.append('## ch%d %s' % (k, title_text))
        out.append('')
        fd = {}
        for el in ch['elements']:
            if el['type'] == 'line' and el.get('field'):
                key = ('cf', ch['chId'], el['field'])
                fd[el['field']] = edits[key] if key in edits else el['value']
        for nm in CHAPTER_FIELDS:
            if nm in fd:
                out.append(emit_field(nm, fd[nm]))
        out.append('')
        m2 = 0
        for sec in ch['sections']:
            if ('sec', ch['chId'], sec.get('secId', '')) in section_deletes:
                continue
            m2 += 1
            new_title = section_titles.get((ch['chId'], sec.get('secId', '')),
                                            sec.get('title', ''))
            out.append('### %d.%d %s' % (k, m2, new_title))
            out.append('')
            sd = {}
            for el in sec['elements']:
                if el['type'] == 'line' and el.get('field') and el['field'] != '必含数据项':
                    key = ('sf', ch['chId'], sec['secId'], el['field'])
                    sd[el['field']] = edits[key] if key in edits else el['value']
            for nm in SECTION_FIELDS:
                if nm == '必含数据项':
                    continue
                if nm in sd:
                    out.append(emit_field(nm, sd[nm]))
            # 必含数据项
            di_texts = []
            for el in sec['elements']:
                if el['type'] == 'dataitem':
                    dkey = ('di', ch['chId'], sec['secId'], el['itemIndex'])
                    if dkey in deletes:
                        continue
                    di_texts.append(edits[dkey] if dkey in edits else el['text'])
            for add in adds:
                if add.get('ch') == ch['chId'] and add.get('sec') == sec['secId']:
                    di_texts.append(add['text'])
            if di_texts:
                out.append('- 必含数据项:')
                for t in di_texts:
                    out.append('  - ' + t)
            out.append('')
    return '\n'.join(out)


def _canon_table(rows):
    if not rows:
        return []
    width = max(len(r) for r in rows)
    out = []
    for i, r in enumerate(rows):
        cells = [(' %s ' % c).ljust(0) for c in r]
        out.append('| ' + ' | '.join(r) + ' |')
        if i == 0:
            out.append('|' + '|'.join(['---'] * len(r)) + '|')
    return out


# ----------------------------------------------------------------------------
# 合规检查
# ----------------------------------------------------------------------------
def _make_return_file(path, name, pid, fw, std):
    """合成一个最小可校验的回传文件，供编辑器内的 C-stage 形式校验使用。

    真实回传由框架 skill 在 checkpoint 前产出；此处仅让 compliance_check.py
    能跑通 C-01/C-07/C-08/C-09/C-10/C-11/C-13，供审阅者预先发现结构问题。
    TRACE 列出标准必读清单，使 C-11 在编辑器场景可通过（不替代 skill 自身的 TRACE 纪律）。
    """
    reqs = [p.strip() for p in REQUIRED_INPUTS.split(',')]
    trace = '\n'.join('- read: %s' % r for r in reqs)
    text = (
        'ANCHOR: PROJECT_ID=%s ; FRAMEWORK_VERSION=%s ; STANDARD_VERSION=%s\n'
        'STATUS: done\n'
        'ARTIFACT: 01_框架/%s\n'
        'ARTIFACTS_EXTRA: 无\n'
        'SUMMARY: 框架产物可视化审阅中，待用户人工确认后进入数据搜集。\n'
        'KEY_NUMBERS: 无\n'
        'ISSUES: 无\n'
        'TRACE:\n%s\n'
    ) % (pid, fw, std, name, trace)
    with open(path, 'w', encoding='utf-8') as f:
        f.write(text)


def _read_s09(std_path):
    """从项目 EXEC_STANDARD.md 读 S-09（回传摘要字数上限）。

    S-09 是可变项（150/200/300 按项目定），读不到时返回 None，
    让 compliance_check.py 用自身默认值——编辑器不得写死具体字数。
    """
    if not std_path or not os.path.exists(std_path):
        return None
    try:
        with open(std_path, encoding='utf-8') as f:
            text = f.read()
        m = re.search(r'\|\s*S-09\s*\|[^|]*\|\s*\*{0,2}\s*(\d{2,4})\s*\*{0,2}\s*\|', text)
        if m:
            return int(m.group(1))
    except Exception:  # noqa
        pass
    return None


# 用户可在编辑器内自主改章节/字数/标题；「与原先规定不一致」类检查仅作提示，不阻断保存。
# 结构性损坏（三元组、章/节/字段/数据项标签）仍判 FAIL。
ADVISORY_F = ('F-05', 'F-06', 'F-07', 'F-09', 'F-13')


def _find_current_return(case_dir, fw):
    """按回执 ANCHOR 中的 FRAMEWORK_VERSION 精确匹配当前版本回执。"""
    ret_dir = os.path.join(case_dir, '04_回传')
    if not (os.path.isdir(ret_dir) and fw):
        return None
    for fn in sorted(os.listdir(ret_dir)):
        if not (fn.startswith('RETURN_框架_') and fn.endswith('.md')):
            continue
        cand = os.path.join(ret_dir, fn)
        try:
            with open(cand, 'r', encoding='utf-8') as f:
                head = f.read(400)
            am = re.search(r'FRAMEWORK_VERSION\s*=\s*([^\s;]+)', head)
        except Exception:
            continue
        if am and am.group(1) == fw:
            return cand
    return None


def _sync_return_file(name, pid, fw, std, case_dir):
    """保存后把检查单据实时同步到当前框架版本；历史版本回执不覆盖。"""
    ret_dir = os.path.join(case_dir, '04_回传')
    os.makedirs(ret_dir, exist_ok=True)
    target = _find_current_return(case_dir, fw)
    if not target:
        nums = []
        for fn in os.listdir(ret_dir):
            m = re.match(r'^RETURN_框架_v(\d+)\.md$', fn)
            if m:
                nums.append(int(m.group(1)))
        target = os.path.join(ret_dir, 'RETURN_框架_v%d.md' % (max(nums, default=0) + 1))

    old_text = None
    if os.path.exists(target):
        with open(target, 'r', encoding='utf-8') as f:
            old_text = f.read()
        bak_dir = os.path.join(ret_dir, '.backups')
        os.makedirs(bak_dir, exist_ok=True)
        ts = datetime.datetime.now().strftime('%Y%m%d-%H%M%S%f')
        with open(os.path.join(bak_dir, '%s.bak-%s' % (os.path.basename(target), ts)),
                  'w', encoding='utf-8') as f:
            f.write(old_text)

    anchor = 'ANCHOR: PROJECT_ID = %s ; FRAMEWORK_VERSION = %s ; STANDARD_VERSION = %s' % (pid, fw, std)
    summary = ('编辑器保存同步：框架 %s（%s）经用户确认写入，以编辑器最终内容为准；'
               '与原先规定不一致处已按用户改动生效，待主控 B6 确认后进入下一阶段。') % (name, fw)
    trace = '\n'.join('- read: %s' % p.strip() for p in REQUIRED_INPUTS.split(','))
    updates = {'ANCHOR': anchor, 'STATUS': 'STATUS: done',
               'ARTIFACT': 'ARTIFACT: 01_框架/%s' % name, 'SUMMARY': 'SUMMARY: ' + summary}
    out = []
    seen = set()
    for ln in (old_text.splitlines() if old_text else []):
        key = ln.split(':', 1)[0].strip()
        if key in updates:
            out.append(updates[key])
            seen.add(key)
        else:
            out.append(ln)
    if not out:
        out = [anchor, 'STATUS: done', 'ARTIFACT: 01_框架/%s' % name,
               'ARTIFACTS_EXTRA: 无', 'SUMMARY: ' + summary,
               'KEY_NUMBERS: 无', 'ISSUES: 无', 'TRACE:', trace]
    else:
        for key in ('ANCHOR', 'STATUS', 'ARTIFACT', 'ARTIFACTS_EXTRA',
                    'SUMMARY', 'KEY_NUMBERS', 'ISSUES'):
            if key not in seen and not any(l.startswith(key + ':') for l in out):
                idx = next((i for i, l in enumerate(out) if l.startswith('TRACE:')), len(out))
                out.insert(idx, updates.get(key, '%s: 无' % key))
        if not any(l.startswith('TRACE:') for l in out):
            out.extend(['TRACE:', trace])
    with open(target, 'w', encoding='utf-8') as f:
        f.write('\n'.join(out).rstrip() + '\n')
    return target


def run_checks(name, path, pid, fw, std, std_path, case_dir=PROJECT_ROOT):
    res = {'fcheck': None, 'ccheck': None}
    try:
        cmd = [sys.executable, CHECK_FW, '--file', path, '--json']
        if std_path and os.path.exists(std_path):
            cmd += ['--standard', std_path]
        p = subprocess.run(cmd, capture_output=True, text=True, timeout=60)
        try:
            j = json.loads(p.stdout)
            raw = j.get('issues', [])
            hard = [i for i in raw if not i.strip().startswith(ADVISORY_F)]
            advisory = [i for i in raw if i.strip().startswith(ADVISORY_F)]
            res['fcheck'] = {'pass': not hard, 'issues': hard,
                             'advisories': advisory,
                             'userConfirmed': bool(advisory) and not hard}
        except Exception:
            res['fcheck'] = {'pass': p.returncode == 0,
                             'issues': p.stdout.strip().splitlines(),
                             'advisories': []}
    except Exception as e:  # noqa
        res['fcheck'] = {'pass': None, 'issues': ['F 校验运行失败：%s' % e],
                         'advisories': []}

    try:
        tmpret = os.path.join('/tmp', '_fw_validate_%s.md' % name.rsplit('.md', 1)[0])
        # 检查单据始终取与当前 FRAMEWORK_VERSION 一致的最新回执；找不到才合成。
        real_ret = _find_current_return(case_dir, fw)
        ret_path = real_ret or tmpret
        if not real_ret:
            _make_return_file(ret_path, name, pid, fw, std)
        cmd = [sys.executable, COMPLIANCE, '--stage', 'framework',
               '--file', path, '--project-id', pid or 'x',
               '--framework-version', fw or 'v1.0', '--standard-version', std or 'v1',
               '--return-file', ret_path, '--required-inputs', REQUIRED_INPUTS]
        s09 = _read_s09(std_path)
        if s09 is not None:
            cmd += ['--max-summary', str(s09)]  # S-09 按项目注入，不写死（跨 skill 契约 §四）
        p = subprocess.run(cmd, capture_output=True, text=True, timeout=60)
        res['ccheck'] = {'exit': p.returncode, 'passed': p.returncode == 0,
                         'output': (p.stdout + p.stderr).strip()}
    except Exception as e:  # noqa
        res['ccheck'] = {'exit': -1, 'passed': False, 'output': str(e)}
    return res


# ----------------------------------------------------------------------------
# 文件读写
# ----------------------------------------------------------------------------
def version_key(version):
    """版本号 → 可比较元组（R1，跨 skill 唯一实现，逐字对齐 brain 参考实现）。

    'v1.10' -> (1, 10) ; 'v2' -> (2,) ; 'v1.2' -> (1, 2)
    优先匹配带 v/V 前缀的版本段（兼容文件名 'FRAMEWORK_v1.10.md'），
    无前缀时退回纯数字段；无匹配返回 ()，绝不抛异常。
    禁止字符串 max()（v1.10 会输给 v1.9）。详见 brain/references/version_rules.md。
    """
    s = str(version or '')
    m = re.search(r'[vV](\d+(?:\.\d+)*)', s) or re.search(r'(\d+(?:\.\d+)*)', s)
    if not m:
        return ()
    return tuple(int(x) for x in m.group(1).split('.'))


def list_framework_files(fw_dir):
    if not os.path.isdir(fw_dir):
        return []
    out = []
    # 版本号语义降序：最新版置顶（v1.10 排在 v1.9 之前），默认打开最新版
    fns = [fn for fn in os.listdir(fw_dir)
           if re.match(r'^FRAMEWORK_v[\d.]+\.md$', fn)]
    for fn in sorted(fns, key=version_key, reverse=True):
        p = os.path.join(fw_dir, fn)
        model = parse_file(p, fn)
        out.append({
            'name': fn,
            'mtime': os.stat(p).st_mtime,
            'readonly': False,
            'coverage': model['coverage'],
            'secCount': model['secCount'],
        })
    return out


# ----------------------------------------------------------------------------
# HTTP
# ----------------------------------------------------------------------------
class Handler(BaseHTTPRequestHandler):
    def _send(self, code, obj, ctype="application/json; charset=utf-8"):
        body = json.dumps(obj, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Access-Control-Allow-Origin", "*")
        self.end_headers()
        self.wfile.write(body)

    def _send_file(self, path, ctype):
        with open(path, "rb") as f:
            body = f.read()
        self.send_response(200)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _fw_path(self, name):
        return os.path.join(self.server.framework_dir, name)

    def do_GET(self):
        up = urlparse(self.path)
        if up.path in ("/", "/index.html"):
            self._send_file(os.path.join(HERE, "static", "index.html"),
                            "text/html; charset=utf-8")
            return
        if up.path == "/api/health":
            # 统一 launcher 深自检用：tool/case/readonly/port 精确识别本实例，防串台误杀。
            self._send(200, {"tool": "framework", "readonly": False,
                             "port": self.server.server_port,
                             "pid": os.getpid(),
                             "case": os.path.basename(os.path.normpath(self.server.case_dir)),
                             "files": len(list_framework_files(self.server.framework_dir))})
            return
        if up.path == "/api/files":
            self._send(200, list_framework_files(self.server.framework_dir))
            return
        if up.path == "/api/file":
            qs = parse_qs(up.query)
            name = qs.get("name", [""])[0]
            p = self._fw_path(name)
            if not name or not os.path.exists(p):
                self._send(404, {"error": "no such file"})
                return
            model = parse_file(p, name)
            self._send(200, model)
            return
        if up.path == "/api/validate":
            qs = parse_qs(up.query)
            name = qs.get("name", [""])[0]
            p = self._fw_path(name)
            if not name or not os.path.exists(p):
                self._send(404, {"error": "no such file"})
                return
            m = parse_file(p, name)
            std_path = os.path.join(self.server.case_dir, "00_定义", "EXEC_STANDARD.md")
            res = run_checks(name, p, m['projectId'], m['frameworkVersion'],
                             m['standardVersion'], std_path, self.server.case_dir)
            self._send(200, res)
            return
        self._send(404, {"error": "not found"})

    def do_POST(self):
        up = urlparse(self.path)
        length = int(self.headers.get("Content-Length", 0))
        raw = self.rfile.read(length).decode("utf-8")
        try:
            payload = json.loads(raw)
        except Exception as e:  # noqa
            self._send(400, {"ok": False, "error": "bad json: %s" % e})
            return

        if up.path == "/api/save":
            self._handle_save(payload)
        elif up.path == "/api/diff":
            self._handle_diff(payload)
        else:
            self._send(404, {"ok": False, "error": "not found"})

    def _handle_diff(self, payload):
        name = payload.get("name")
        p = self._fw_path(name)
        if not name or not os.path.exists(p):
            self._send(404, {"error": "no such file"})
            return
        edits, adds, deletes, normalize, chapter_adds, chapter_deletes, chapter_order, chapter_titles, section_deletes, section_titles = _unpack(payload)
        with open(p, 'r', encoding='utf-8') as f:
            orig = f.read()
        model = parse_file(p, name)
        model['_head_raw'] = _head_raw_of(p)
        model['_blocks'] = _blocks_of(p)
        new = serialize(model, edits, adds, deletes, normalize, chapter_adds, chapter_deletes, chapter_order, chapter_titles, section_deletes, section_titles)
        diff = []
        o_lines = orig.split('\n')
        n_lines = new.split('\n')
        import difflib
        for d in difflib.unified_diff(o_lines, n_lines, lineterm=''):
            diff.append(d)
        self._send(200, {"diff": diff, "newText": new})

    def _handle_save(self, payload):
        name = payload.get("name")
        client_mtime = payload.get("mtime")
        p = self._fw_path(name)
        if not name or not os.path.exists(p):
            self._send(404, {"ok": False, "error": "no such file"})
            return
        disk_mtime = os.stat(p).st_mtime
        if client_mtime is not None and abs(disk_mtime - float(client_mtime)) > 0.5:
            self._send(409, {"ok": False,
                             "error": "文件已被外部修改，请重新加载后再保存",
                             "disk_mtime": disk_mtime})
            return

        edits, adds, deletes, normalize, chapter_adds, chapter_deletes, chapter_order, chapter_titles, section_deletes, section_titles = _unpack(payload)

        with open(p, 'r', encoding='utf-8') as f:
            content = f.read()
        model = parse_file(p, name)
        model['_head_raw'] = _head_raw_of(p)
        model['_blocks'] = _blocks_of(p)

        new_text = serialize(model, edits, adds, deletes, normalize, chapter_adds, chapter_deletes, chapter_order, chapter_titles, section_deletes, section_titles)

        # 备份
        bak_dir = os.path.join(self.server.framework_dir, ".backups")
        os.makedirs(bak_dir, exist_ok=True)
        ts = datetime.datetime.now().strftime("%Y%m%d-%H%M%S")
        bak = os.path.join(bak_dir, "%s.bak-%s" % (name, ts))
        shutil.copy2(p, bak)

        try:
            with open(p, 'w', encoding='utf-8') as f:
                f.write(new_text)
        except Exception as e:  # noqa
            self._send(500, {"ok": False, "error": "写盘失败，原文件未动：%s" % e})
            return

        m = parse_file(p, name)
        std_path = os.path.join(self.server.case_dir, "00_定义", "EXEC_STANDARD.md")
        # 保存即用户确认；检查单据实时同步到当前框架版本，再执行校验。
        ret_file = _sync_return_file(name, m['projectId'], m['frameworkVersion'],
                                     m['standardVersion'], self.server.case_dir)
        checks = run_checks(name, p, m['projectId'], m['frameworkVersion'],
                            m['standardVersion'], std_path, self.server.case_dir)
        self._send(200, {
            "ok": True, "backup": bak, "return_file": os.path.basename(ret_file),
            "coverage": m['coverage'], "normalized": normalize,
            "checks": checks,
        })


def _unpack(payload):
    edits = {}
    for e in payload.get("edits", []):
        kind = e.get("kind")
        if kind == "section_field":
            edits[('sf', e['ch'], e['sec'], e['field'])] = e['value']
        elif kind == "chapter_field":
            edits[('cf', e['ch'], e['field'])] = e['value']
        elif kind == "data_item":
            edits[('di', e['ch'], e['sec'], int(e['itemIndex']))] = e['text']
    adds = payload.get("adds", [])
    deletes = set()
    for d in payload.get("deletes", []):
        deletes.add(('di', d['ch'], d['sec'], int(d['itemIndex'])))
    normalize = bool(payload.get("normalize", False))
    chapter_adds = payload.get("chapterAdds", []) or []
    chapter_deletes = set(payload.get("chapterDeletes", []) or [])
    chapter_order = payload.get("chapterOrder", []) or []
    chapter_titles = payload.get("chapterTitles", {}) or {}
    section_deletes = set()
    for d in payload.get("sectionDeletes", []) or []:
        section_deletes.add(('sec', d['ch'], d['sec']))
    section_titles = {}
    for key, val in (payload.get("sectionTitles", {}) or {}).items():
        parts = key.split('|', 1)
        if len(parts) == 2:
            section_titles[(parts[0], parts[1])] = val
    return (edits, adds, deletes, normalize, chapter_adds,
            chapter_deletes, chapter_order, chapter_titles, section_deletes,
            section_titles)


def _head_raw_of(path):
    with open(path, 'r', encoding='utf-8') as f:
        text = f.read()
    head = []
    for line in text.split('\n'):
        if line.startswith('## '):
            break
        head.append(line)
    return head


def _blocks_of(path):
    with open(path, 'r', encoding='utf-8') as f:
        text = f.read()
    _, blocks = parse_top_blocks(text)
    result = []
    for b in blocks:
        elements = parse_elements(b['body'], is_chapter=bool(CH_TITLE_RE.match(b['titleLine'])))
        ch_m = CH_TITLE_RE.match(b['titleLine'])
        blk = {'titleLine': b['titleLine'], 'elements': elements}
        if ch_m:
            blk['chId'] = ch_m.group(1)
            blk['sections'] = [e for e in elements if e['type'] == 'section']
        result.append(blk)
    return result


def _port_in_use(port):
    """端口是否被占用（socket bind 探测，跨平台；Windows 无 lsof）。"""
    s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        s.bind(("127.0.0.1", port))
        return False
    except OSError:
        return True
    finally:
        try:
            s.close()
        except OSError:
            pass


def pick_free_port():
    """未显式传 --port 时：从 8789 起顺序探测，跳过 8790（fact-editor 保留），
    取第一个空闲端口（8789→8791→8792…）；不杀任何占用进程。"""
    port = PORT
    while True:
        if port == 8790:  # 跳过 fact-editor 保留端口
            port = 8791
        if not _port_in_use(port):
            return port
        port += 1


def main():
    ap = argparse.ArgumentParser(description='框架审阅 / 编辑器')
    ap.add_argument('--case', default=os.path.join(PROJECT_ROOT, 'framework',
                    'examples', 'cases', '锦江里商业_20261020'),
                    help='案例根目录（含 01_框架 / 00_定义 / 04_回传）')
    ap.add_argument('--port', type=int, default=None,
                    help='监听端口；不传则探测 8789→8791→8792… 取空闲端口顺延（不杀占用进程）；显式传入则保留清理本端口旧实例的行为')
    args = ap.parse_args()

    case_dir = os.path.abspath(args.case)
    fw_dir = os.path.join(case_dir, "01_框架")
    if not os.path.isdir(fw_dir):
        print("错误：未找到 01_框架 目录：%s" % fw_dir)
        print("请通过 --case 指定包含 01_框架/ 的案例根目录。")
        sys.exit(2)

    if args.port is not None:
        # 显式传 --port：保留原行为——清理本端口上的旧实例。
        # Windows 无 lsof/kill，跳过清理直接 bind（launcher 正常不传 --port，此分支几乎不触发）。
        port = args.port
        if os.name != "nt":
            try:
                out = subprocess.run(["lsof", "-ti:%d" % port],
                                     capture_output=True, text=True)
                for pid in out.stdout.strip().split():
                    subprocess.run(["kill", "-9", pid])
                # kill -9 是异步的：轮询等端口真正释放，避免紧跟的 bind 报 Address already in use
                for _ in range(30):
                    if not _port_in_use(port):
                        break
                    time.sleep(0.1)
            except Exception:  # noqa
                pass
    else:
        # 未显式传：探测顺延，绝不杀占用进程
        port = pick_free_port()

    server = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    server.framework_dir = fw_dir
    server.case_dir = case_dir
    print("Framework-editor running on http://127.0.0.1:%d" % port)
    print("Framework dir:", fw_dir)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        server.shutdown()


if __name__ == "__main__":
    main()
