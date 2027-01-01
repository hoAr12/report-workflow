#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
skill 就绪检查器（大脑 A1.5 用）

判定一个执行 skill 是否"配置就绪"，而非仅"目录存在"。
就绪硬标准（本项目 4 个 skill 应同款结构，对齐 framework / collect）：
  - 目录存在
  - 含 SKILL.md
  - 含非空 scripts/ 目录（执行能力，如自检脚本）
  - 含非空 references/ 目录（知识完备性）
四项全满足 => hard_ready = true；否则 false。

这解决了"A1.5 只验目录+SKILL.md 存在"的弱检查缺陷：
裸 SKILL.md（无 scripts/references）会被判 NOT READY，从而拦在 FACT→WRITE 门外。

输出 JSON（--json）供脚本消费，并打印人类可读摘要。
退出码：全部 ready => 0；任一 not ready => 1。

用法：
  python3 check_skill_ready.py --skill-root /abs/path/to/skills [--json]
"""
import os
import sys
import json
import argparse

SKILLS = ["framework", "collect", "write", "audit"]


def probe(skill_root, name):
    d = os.path.join(skill_root, name)
    info = {
        "dir": d,
        "exists": os.path.isdir(d),
        "has_skill_md": False,
        "has_scripts": False,
        "has_references": False,
    }
    if not info["exists"]:
        return info
    info["has_skill_md"] = os.path.isfile(os.path.join(d, "SKILL.md"))
    scripts = os.path.join(d, "scripts")
    if os.path.isdir(scripts):
        info["has_scripts"] = any(
            f.endswith(".py") for f in os.listdir(scripts)
        )
    refs = os.path.join(d, "references")
    if os.path.isdir(refs):
        info["has_references"] = len(os.listdir(refs)) > 0
    return info


def is_ready(info):
    return bool(info["exists"] and info["has_skill_md"]
                and info["has_scripts"] and info["has_references"])


def main():
    ap = argparse.ArgumentParser(description="skill 就绪检查器")
    ap.add_argument("--skill-root", required=True,
                    help="五个 skill 平级的那层目录（含 framework/collect/write/audit）")
    ap.add_argument("--json", action="store_true", help="输出 JSON")
    args = ap.parse_args()

    results = {s: probe(args.skill_root, s) for s in SKILLS}
    ready = {s: is_ready(results[s]) for s in SKILLS}

    if args.json:
        print(json.dumps({"skills": results, "ready": ready},
                         ensure_ascii=False, indent=2))
    else:
        print("skill 就绪检查（硬标准：目录 + SKILL.md + 非空 scripts/ + 非空 references/）")
        print("-" * 64)
        for s in SKILLS:
            r = results[s]
            flags = "".join([
                "D" if r["exists"] else "-",
                "M" if r["has_skill_md"] else "-",
                "S" if r["has_scripts"] else "-",
                "R" if r["has_references"] else "-",
            ])
            # D=目录 M=SKILL.md S=scripts R=references
            print("  %-10s [%s]  %s" % (s, flags, "READY" if ready[s] else "NOT READY"))
        print("-" * 64)
        not_ready = [s for s in SKILLS if not ready[s]]
        if not_ready:
            print("未就绪: %s" % ", ".join(not_ready))
        else:
            print("全部就绪")

    sys.exit(0 if all(ready.values()) else 1)


if __name__ == "__main__":
    main()
