#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
④ 审核产物 C-09 预检脚本（本地兜底，供 sub-agent 写产物前自检）

覆盖机判 compliance_check.py --stage review 的 C-09a/b/c：
  C-09a  emoji / 图形符号
  C-09b  反问句
  C-09c  三段式标签（过程脚手架，禁止入稿）

用法：
  python3 check_emoji.py --file <产物.md>              # 仅检测，列出所有违禁项
  python3 check_emoji.py --file <产物.md> --strip      # 检测并就地把违禁项清除后回写

退出码：
  0 = 无违禁项（可落盘）
  1 = 存在违禁项（--strip 模式下已清除并回写，仍返回 1 提示复核）
"""

import argparse
import re
import sys

# ---- emoji 精确区间（与 compliance_check.py 保持一致，勿简化）----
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

# 反问句模式（C-09b）
RHETORICAL_PATTERNS = [
    r'难道[^？\n]*[吗么]？',
    r'[是否]真的[^？\n]*[吗么]？',
    r'[不没]是[吗么]？',
    r'怎么[能会]够[^？\n]*？',
]

# 箭头等图形符号统一替代表（strip 时用文字替代以保语义）
ARROW_REPL = {'→': '至', '➜': '至', '⇒': '导致', '↔': '与', '↑': '上升', '↓': '下降'}


def count_emoji(text):
    found = []
    for i, ch in enumerate(text):
        cp = ord(ch)
        if any(s <= cp <= e for s, e in EMOJI_RANGES):
            found.append((i, ch))
    return found


def find_tags(text):
    hits = []
    for tag in FORBIDDEN_TAGS:
        start = 0
        while True:
            idx = text.find(tag, start)
            if idx == -1:
                break
            hits.append((idx, tag))
            start = idx + len(tag)
    return hits


def find_rhetorical(text):
    hits = []
    for pat in RHETORICAL_PATTERNS:
        for m in re.finditer(pat, text):
            hits.append((m.start(), m.group(0)))
    return hits


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--file', required=True, help='待检产物路径')
    ap.add_argument('--strip', action='store_true', help='就地清除违禁项并回写')
    args = ap.parse_args()

    with open(args.file, encoding='utf-8') as f:
        content = f.read()

    emoji_hits = count_emoji(content)
    tag_hits = find_tags(content)
    rhet_hits = find_rhetorical(content)

    print('=== C-09 预检报告：%s ===' % args.file)
    print('C-09a emoji/图形符号 : %d' % len(emoji_hits))
    for pos, ch in emoji_hits[:50]:
        print('   [pos %d] U+%04X %r' % (pos, ord(ch), ch))
    print('C-09b 反问句         : %d' % len(rhet_hits))
    for pos, seg in rhet_hits[:20]:
        print('   [pos %d] %r' % (pos, seg[:30]))
    print('C-09c 三段式标签     : %d' % len(tag_hits))
    for pos, tag in tag_hits:
        print('   [pos %d] %s' % (pos, tag))

    total = len(emoji_hits) + len(tag_hits) + len(rhet_hits)
    print('EMOJI_COUNT=%d  TAG_COUNT=%d  RHETORICAL_COUNT=%d  TOTAL=%d'
          % (len(emoji_hits), len(tag_hits), len(rhet_hits), total))

    if args.strip and total > 0:
        new = content
        # 清除 emoji
        for _, ch in emoji_hits:
            new = new.replace(ch, '')
        # 箭头等图形符号语义替换
        for sym, repl in ARROW_REPL.items():
            new = new.replace(sym, repl)
        # 三段式标签整段删除
        for _, tag in tag_hits:
            new = new.replace(tag, '')
        with open(args.file, 'w', encoding='utf-8') as f:
            f.write(new)
        print('[strip] 已就地清除并回写 %s' % args.file)
        # strip 后仍返回 1，提示人工复核反问句（无法自动改写语义）
        return 1

    return 1 if total > 0 else 0


if __name__ == '__main__':
    sys.exit(main())
