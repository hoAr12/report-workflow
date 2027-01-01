#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
④ 最终章导出物生成：把全部章节 DRAFT 合并为一份面向读者的报告合并稿。

契约（audit/SKILL.md §八 / 大脑 D1-D2）：
  - **章节数唯一来源 = FRAMEWORK_v{N.M}.md 的 `## chN` 块数**（默认 6 章，用户可在框架阶段增删/重排）；
    脚本不内置任何章号常量，按框架解析出的实际章列表与顺序遍历；
  - 必须全部章节齐全，章标题与三级标题与 FRAMEWORK_v{N.M}.md **逐字一致**；
  - 只保留叙事正文与表格；底稿机器字段（锚定行、章定位说明、覆盖率、本节判据、
    本节关键数字、数据溯源块）不进导出稿；
  - 落盘前复用同目录 check_emoji.py 的 C-09 预检，检出违禁项则不写文件；
  - 任何校验不通过一律不落盘（退出码非 0），避免产出半份报告被 C-13 误放行。

用法：
  python3 export_report.py --case <案例目录> --out <案例目录>/05_导出/REPORT_v1.md
      # 不传版本参数 = 框架 / 各章底稿 / 审阅版本默认取目录内版本号语义最大者
  python3 export_report.py --case <案例目录> --dry-run       # 只校验不落盘
  python3 export_report.py --case <案例目录> \
      --draft-versions 'ch1=v3,ch2=v2,ch3=v1,ch4=v2,ch5=v2' --dry-run
      # 逐章版本映射：解决多章返工后版本分叉（如 ch1=v3 而 ch3=v1）时
      # 单一 --draft-version 会静默导出旧稿的问题。指定的版本缺失即报错，
      # 不回退到其他版本；未列出的章沿用 --draft-version，未传则按章取最新。

版本选择优先级（2026-12-02 统一，见 brain/references/version_rules.md R2/R6）：
  --draft-versions 中该章的显式版本（缺失即拒绝回退）
    > 显式 --draft-version（全局锁定）
    > 该章目录内版本号语义最大者（默认；mtime 仅同版本兜底）
  框架 / 审阅同理：显式参数 > 目录内语义最大；不再写死 v1.0/v1，不再按 mtime 盲选。
"""

import os
import re
import sys
import json
import glob
import argparse

HERE = os.path.dirname(os.path.abspath(__file__))
PROJECT_ROOT = os.path.abspath(os.path.join(HERE, "..", ".."))
sys.path.insert(0, HERE)
try:
    import check_emoji  # 复用 ④ 现有 C-09 预检，不修改它
except ImportError:  # pragma: no cover
    check_emoji = None

FRAMEWORK_CH_RE = re.compile(r'^##\s+(ch\d+)\s+(.+?)\s*$')
FRAMEWORK_SEC_RE = re.compile(r'^###\s+(\d+)\.(\d+)\s+(.+?)\s*$')
DRAFT_SEC_RE = re.compile(r'^###\s+(\d+)\.(\d+)\s+(.+?)\s*$')
MACHINE_HEAD_RE = re.compile(r'^\s*(覆盖率|本节判据|本节关键数字|数据溯源)\s*[:：]')
ANCHOR_RE = re.compile(r'PROJECT_ID\s*=\s*([^;\n]+)')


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


def scan_latest_version(directory, name_re):
    """只读文件名扫目录，取版本号语义最大者；无匹配返回 None。
    name_re 须含一个捕获组取其版本串（如 r'FRAMEWORK_(v[0-9.]+)\\.md'）。"""
    if not os.path.isdir(directory):
        return None
    best, best_key = None, None
    for fname in os.listdir(directory):
        m = re.match(name_re, fname)
        if not m:
            continue
        try:
            key = version_key(m.group(1))
        except (ValueError, AttributeError):
            continue
        if best_key is None or key > best_key:
            best, best_key = m.group(1), key
    return best


def parse_args():
    ap = argparse.ArgumentParser(description="④ 最终章全部章节合并导出（章数取自框架）")
    ap.add_argument("--case", required=True,
                    help="案例目录名（<PROJECT_ROOT>/cases/<case>）或绝对路径")
    ap.add_argument("--framework-version", default="",
                    help="框架文件版本（默认运行时扫描 01_框架/ 取语义最大者）")
    ap.add_argument("--draft-version", default="",
                    help="DRAFT_{章ID}_<version>.md 的全局版本；不传则按章取目录内语义最大者（可被 --draft-versions 覆盖）")
    ap.add_argument("--draft-versions", default="",
                    help="逐章版本映射，格式 'ch1=v3,ch2=v2,...'；显式指定的版本缺失即报错，禁止静默回退")
    ap.add_argument("--review-version", default="", help="信息性：REVIEW 版本（默认扫描 04_审核/ 取语义最大者）")
    ap.add_argument("--out", default="", help="导出物路径；默认 <case>/05_导出/REPORT_v1.md")
    ap.add_argument("--dry-run", action="store_true", help="只校验与预览，不写任何文件")
    ap.add_argument("--json", action="store_true", help="以 JSON 输出结果")
    return ap.parse_args()


def parse_framework(path):
    """返回 {'chapters': {chN: {'heading': '## chN 名称', 'sections': ['N.M 名称', ...]}}}"""
    with open(path, "r", encoding="utf-8") as f:
        lines = f.read().split("\n")
    chapters, cur = {}, None
    for line in lines:
        cm = FRAMEWORK_CH_RE.match(line)
        if cm:
            cur = cm.group(1)
            chapters[cur] = {"heading": line.rstrip(), "sections": []}
            continue
        sm = FRAMEWORK_SEC_RE.match(line)
        if sm and cur:
            chapters[cur]["sections"].append("%s.%s %s" % (sm.group(1), sm.group(2), sm.group(3)))
    return chapters


def parse_draft(path):
    """返回 {'sections': [{'title': 'N.M 名称', 'body': 叙事正文}, ...]}"""
    with open(path, "r", encoding="utf-8") as f:
        lines = f.read().split("\n")
    sections, cur, skip = [], None, False
    for line in lines:
        sm = DRAFT_SEC_RE.match(line)
        if sm:
            cur = {"title": "%s.%s %s" % (sm.group(1), sm.group(2), sm.group(3)),
                   "body": []}
            sections.append(cur)
            skip = False
            continue
        if cur is None or skip:
            continue
        if MACHINE_HEAD_RE.match(line):
            # 机器字段集中在节尾；本标题起至下个 ### 之间都不是交付正文
            skip = True
            continue
        cur["body"].append(line)
    for sec in sections:
        # 去掉首尾空行，保留段间空行与 Markdown 表格
        body = "\n".join(sec["body"]).strip("\n")
        sec["body"] = body.rstrip()
    return sections


def parse_version_map(spec):
    """解析 --draft-versions 的 'ch1=v3,ch2=v2' 形式；返回 (映射, 错误列表)。"""
    mapping, errors = {}, []
    if not spec or not spec.strip():
        return mapping, errors
    for raw in spec.split(","):
        item = raw.strip()
        if not item:
            continue
        if "=" not in item:
            errors.append("--draft-versions 项格式错误（缺少 =）：%s" % item)
            continue
        ch, ver = item.split("=", 1)
        ch, ver = ch.strip(), ver.strip()
        if not re.match(r'^ch\d+$', ch):
            errors.append("--draft-versions 章ID格式错误：%s" % ch)
            continue
        if not re.match(r'^v\d+(?:\.\d+)?$', ver):
            errors.append("--draft-versions 版本格式错误：%s=%s" % (ch, ver))
            continue
        if ch in mapping:
            errors.append("--draft-versions 章ID重复指定：%s" % ch)
            continue
        mapping[ch] = ver
    return mapping, errors


def version_from_filename(name):
    """从 DRAFT_chN_v{N}.md 提取版本串；不符合形态返回 None。"""
    m = re.match(r'^DRAFT_ch\d+_(v[0-9.]+)\.md$', os.path.basename(name))
    return m.group(1) if m else None


def latest_draft(draft_dir, chapter, version, explicit=False):
    """取该章底稿：显式版本 > 全局版本 > 目录内版本号语义最大者。

    explicit=True（该章在 --draft-versions 中显式指定）：
        文件缺失时返回 (None, False)，由调用方报错，禁止回退到别的版本。
    version 非空但文件缺失且 explicit=False（全局锁定）：
        回退到该章语义最大版本并标 fallback（警示）。
    version 为空（默认）：
        直接取该章语义最大版本；mtime 仅同版本兜底，不算 fallback。
    """
    if version:
        p = os.path.join(draft_dir, "DRAFT_%s_%s.md" % (chapter, version))
        if os.path.isfile(p):
            return p, False
        if explicit:
            return None, False
    candidates = glob.glob(os.path.join(draft_dir, "DRAFT_%s_*.md" % chapter))
    if not candidates:
        return None, False

    def _sort_key(path):
        ver = version_from_filename(path)
        return (version_key(ver) if ver else (), os.stat(path).st_mtime)

    return max(candidates, key=_sort_key), bool(version)


def main():
    args = parse_args()
    case_dir = (os.path.abspath(args.case) if os.path.isdir(args.case)
                else os.path.join(PROJECT_ROOT, "cases", args.case))
    # 版本默认取目录内语义最大者（R2）；显式参数优先（R6）。不再写死 v1.0 / v1。
    framework_version = args.framework_version or scan_latest_version(
        os.path.join(case_dir, "01_框架"), r'FRAMEWORK_(v[0-9.]+)\.md')
    review_version = args.review_version or scan_latest_version(
        os.path.join(case_dir, "04_审核"), r'REVIEW_ch\d+_(v[0-9.]+)\.md')
    framework = os.path.join(case_dir, "01_框架",
                             "FRAMEWORK_%s.md" % framework_version if framework_version else "FRAMEWORK_.md")
    draft_dir = os.path.join(case_dir, "03_底稿")
    out_path = args.out or os.path.join(case_dir, "05_导出", "REPORT_v1.md")

    result = {"case": case_dir, "framework": framework, "out": out_path,
              "chapters": [], "errors": [], "warnings": [], "written": False,
              "expectedChapters": 0, "versionMap": {}, "versionSource": {},
              "frameworkVersion": framework_version, "reviewVersion": review_version}

    version_map, vm_errors = parse_version_map(args.draft_versions)
    result["errors"].extend(vm_errors)
    if vm_errors:
        return _finish(result, args, 2)

    if not framework_version:
        result["errors"].append("01_框架/ 下无 FRAMEWORK_v*.md，且未显式传 --framework-version；禁止导出")
        return _finish(result, args, 2)
    if not os.path.isfile(framework):
        result["errors"].append("框架文件不存在：%s" % framework)
        return _finish(result, args, 2)
    chapters = parse_framework(framework)
    # 章数唯一来源：框架 `## chN` 块；dict 保持插入顺序，因此该列表即交付章序。
    chapter_ids = list(chapters.keys())
    result["expectedChapters"] = len(chapter_ids)
    if not chapter_ids:
        result["errors"].append("框架未解析到任何 `## chN` 章块，章数无法确定，禁止导出")
        return _finish(result, args, 2)

    project_id = ""
    with open(framework, "r", encoding="utf-8") as f:
        am = ANCHOR_RE.search(f.read(1024))
        if am:
            project_id = am.group(1).strip()

    parts = ["# %s · 市场调查报告" % (project_id or os.path.basename(case_dir)), ""]
    for ch in chapter_ids:
        spec = chapters.get(ch)
        if not spec:
            result["errors"].append("框架缺少章标题：%s" % ch)
            continue
        explicit = ch in version_map
        version = version_map.get(ch, args.draft_version) or None
        source = ("draft-versions（显式）" if explicit else
                  ("draft-version（全局）" if version else "目录最新（语义）"))
        path, fallback = latest_draft(draft_dir, ch, version, explicit=explicit)
        if not path:
            if explicit:
                result["errors"].append(
                    "%s 指定了版本 %s，但 DRAFT_%s_%s.md 不存在；按显式版本约束禁止回退到其他版本"
                    % (ch, version, ch, version))
            else:
                result["errors"].append("缺少 %s 的 DRAFT 底稿，禁止导出半份报告" % ch)
            continue
        if fallback:
            result["warnings"].append("%s 未找到 DRAFT_%s_%s.md，回退到该章语义最新 %s"
                                      % (ch, ch, version, os.path.basename(path)))
        result["versionSource"][ch] = source
        result["versionMap"][ch] = version or version_from_filename(path) or ""
        sections = parse_draft(path)
        draft_titles = [s["title"] for s in sections]
        fw_titles = spec["sections"]

        if draft_titles != fw_titles:
            missing = [t for t in fw_titles if t not in draft_titles]
            extra = [t for t in draft_titles if t not in fw_titles]
            if missing:
                result["errors"].append("%s 三级标题缺失或与框架不逐字一致：%s"
                                        % (ch, "、".join(missing[:4])))
            if extra:
                result["errors"].append("%s 出现框架外三级标题：%s"
                                        % (ch, "、".join(extra[:4])))
            if not missing and not extra:
                result["errors"].append("%s 三级标题顺序与框架不一致" % ch)
            continue

        parts.append(spec["heading"])
        parts.append("")
        for sec in sections:
            parts.append("### %s" % sec["title"])
            parts.append("")
            if sec["body"]:
                parts.append(sec["body"])
                parts.append("")
        result["chapters"].append({"chapter": ch, "heading": spec["heading"],
                                  "sections": len(sections), "source": os.path.basename(path),
                                  "version": result["versionMap"][ch],
                                  "versionSource": result["versionSource"][ch],
                                  "fallback": fallback})

    if len(result["chapters"]) != len(chapter_ids):
        result["errors"].append("全部章节未齐全（框架 %d 章 / 实际合并 %d 章），禁止导出"
                               % (len(chapter_ids), len(result["chapters"])))

    text = "\n".join(parts).rstrip() + "\n"

    # C-09 预检（复用 check_emoji.py，不改它）
    if check_emoji is not None:
        n_emoji = len(check_emoji.count_emoji(text))
        n_tag = len(check_emoji.find_tags(text))
        n_rhet = len(check_emoji.find_rhetorical(text))
        result["c09"] = {"emoji": n_emoji, "tags": n_tag, "rhetorical": n_rhet}
        if n_emoji or n_tag or n_rhet:
            result["errors"].append("导出物 C-09 预检未通过（emoji=%d / 标签=%d / 反问=%d），不落盘"
                                    % (n_emoji, n_tag, n_rhet))
    else:
        result["warnings"].append("未找到 check_emoji.py，跳过 C-09 预检")

    result["chars"] = len(text)
    if result["errors"]:
        return _finish(result, args, 1)

    if args.dry_run:
        result["preview_head"] = text[:400]
        return _finish(result, args, 0)

    os.makedirs(os.path.dirname(out_path), exist_ok=True)
    with open(out_path, "w", encoding="utf-8") as f:
        f.write(text)
    result["written"] = True
    return _finish(result, args, 0)


def _finish(result, args, code):
    if args.json:
        print(json.dumps(result, ensure_ascii=False, indent=2))
    else:
        print("=== ④ 导出合并校验 ===")
        print("框架: %s" % result["framework"])
        print("章数: %d/%d（框架实际章数）  字数: %d"
              % (len(result["chapters"]), result.get("expectedChapters", 0),
                 result.get("chars", 0)))
        for c in result["chapters"]:
            print("  %-4s %-24s %d 节  <- %s [%s / %s]"
                  % (c["chapter"], c["heading"], c["sections"], c["source"],
                     c.get("version", "?"), c.get("versionSource", "?")))
        for w in result["warnings"]:
            print("  [提示] %s" % w)
        for e in result["errors"]:
            print("  [错误] %s" % e)
        print("C-09 预检: %s" % result.get("c09", "跳过"))
        print("落盘: %s" % ("是 -> %s" % result["out"] if result["written"] else "否"))
    return code


if __name__ == "__main__":
    sys.exit(main())
