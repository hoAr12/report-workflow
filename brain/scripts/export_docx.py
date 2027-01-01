#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""brain/scripts/export_docx.py — D4 可选增值门：REPORT_v{N}.md → 排版后的 REPORT_v{N}.docx

唯一规格源：brain/references/export_docx_settings.md
对应任务：TASKS.md 任务 10（由 brain 自跑，不派发 sub-agent）

输出纪律（硬，见规格 §五「生成类脚本纪律」）：
  * stdout 成功只回一行 `OUT: <相对路径>`；失败只回 stderr `ERROR: <错误码> <原因>`。
  * 绝不输出任何正文/md 内容，绝不把正文回灌 brain 上下文。
  * 不写 04_回传/RETURN_*、不写 STATE.json、不跑 compliance_check.py、不新增 RETURN 字段。
  * 只读源 md，绝不改写/删除；已存在同名 docx 按 S-18 递增版本号，不覆盖。
  * 依赖缺失或转换失败 → 非零退出 + 明确原因，不静默降级、不留半成品。

用法示例：
  python3 brain/scripts/export_docx.py --md "<case>/05_导出/REPORT_v1.md" \
      --case-dir "<case>" --title "XX 项目" --addr "深圳市南山区" \
      --settings-json '{"fontName":"SimHei","sizeBody":11}'
"""
from __future__ import annotations

import argparse
import datetime
import json
import os
import re
import sys
import tempfile

# ---------------------------------------------------------------------------
# 一、20 键内置默认（逐值移植自 Web 版 server.py L34-55 DEFAULT_EXPORT_SETTINGS）
# ---------------------------------------------------------------------------
DEFAULT_SETTINGS = {
    "coverTitle": "房地产市场调研报告",
    "org": "",
    "fontName": "SimSun",
    "sizeCoverTitle": 24,
    "sizeProjectTitle": 18,
    "sizeOrg": 13,
    "sizeAddr": 12,
    "sizeDate": 11,
    "sizeH1": 16,
    "sizeH2": 14,
    "sizeBody": 10.5,
    "sizeTable": 9,
    "spacing": 1.5,
    "indent": 2,
    "before": 0,
    "after": 6,
    "margin": "normal",
    "colorH1": "#1a1a2e",
    "colorBody": "#2d3436",
    "tableStyle": "Table Grid",
}

NUMERIC_KEYS = {
    "sizeCoverTitle", "sizeProjectTitle", "sizeOrg", "sizeAddr", "sizeDate",
    "sizeH1", "sizeH2", "sizeBody", "sizeTable", "spacing", "indent",
    "before", "after",
}
STRING_KEYS = {"coverTitle", "org", "fontName", "margin", "colorH1", "colorBody", "tableStyle"}
MARGIN_CM = {"narrow": 1.91, "normal": 2.54, "wide": 3.18}
HEX_RE = re.compile(r"^#[0-9a-fA-F]{6}$")
INLINE_BOLD_RE = re.compile(r"(\*\*.+?\*\*)")
LABEL_RE = re.compile(r"^(【.+?】)(.+)$")
TABLE_SEP_RE = re.compile(r"^\|[\s\-:|]+\|$")
RULE_LINES = {"---", "***", "___"}

EXIT_CODES = {
    "E_DEP": 2,       # python-docx 缺失
    "E_INPUT": 3,     # 源 md / 路径问题
    "E_SETTINGS": 4,  # 参数或设置文件问题
    "E_CONVERT": 5,   # 转换过程失败
    "E_WRITE": 6,     # 落盘失败
}


class ExportError(Exception):
    """只含错误码与可安全外显的原因（绝不含正文片段）。"""

    def __init__(self, code, reason):
        super().__init__(reason)
        self.code = code
        self.reason = reason
        self.exit_code = EXIT_CODES.get(code, 5)


# ---------------------------------------------------------------------------
# 二、参数合并：内置默认 < 案例级设置 < 调用参数（右侧覆盖左侧）
# ---------------------------------------------------------------------------
def _coerce(key, value):
    """把单层设置里的值规整为合法类型；非法值返回 None 表示回落到下一层。"""
    if key in NUMERIC_KEYS:
        if isinstance(value, bool):
            return None
        try:
            num = float(value)
        except (TypeError, ValueError):
            return None
        return num if num >= 0 else None
    if key in STRING_KEYS:
        if not isinstance(value, str):
            return None
        if key in ("colorH1", "colorBody") and not HEX_RE.match(value):
            return None
        if key == "margin" and value not in MARGIN_CM:
            return None
        return value
    return None


def merge_settings(case_settings, call_params):
    """未知键一律忽略；缺键/非法值回落到下一层（规格 §二）。"""
    merged = dict(DEFAULT_SETTINGS)
    for layer in (case_settings, call_params):
        if not isinstance(layer, dict):
            continue
        for key, value in layer.items():
            if key not in DEFAULT_SETTINGS:
                continue  # 未知键忽略，不得污染默认值
            fixed = _coerce(key, value)
            if fixed is not None:
                merged[key] = fixed
    return merged


def _load_json_object(path, label):
    if not os.path.isfile(path):
        return {}
    try:
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, UnicodeError, ValueError) as exc:
        raise ExportError("E_SETTINGS", "%s 解析失败（%s）" % (label, type(exc).__name__))
    if not isinstance(data, dict):
        raise ExportError("E_SETTINGS", "%s 顶层必须是对象" % label)
    return data


def load_call_params(args):
    """调用参数层：--settings-json 与 --settings-file，后者优先合并到前者之上。"""
    params = {}
    if args.settings_json:
        try:
            data = json.loads(args.settings_json)
        except ValueError as exc:
            raise ExportError("E_SETTINGS", "--settings-json 非法 JSON（%s）" % type(exc).__name__)
        if not isinstance(data, dict):
            raise ExportError("E_SETTINGS", "--settings-json 顶层必须是对象")
        params.update(data)
    if args.settings_file:
        params.update(_load_json_object(args.settings_file, "--settings-file"))
    # --org 是 20 键之一，但作为显式封面调用参数也允许直接给
    if args.org is not None:
        params["org"] = args.org
    return params


# ---------------------------------------------------------------------------
# 三、封面信息：只认显式键值 / 调用参数，绝不从正文推测（规格 §三.1）
# ---------------------------------------------------------------------------
def load_cover_info(case_dir, args):
    title = ""
    addr = ""
    pdef = os.path.join(case_dir, "00_定义", "PROJECT_DEFINITION.md")
    if os.path.isfile(pdef):
        try:
            with open(pdef, "r", encoding="utf-8") as f:
                text = f.read()
        except (OSError, UnicodeError) as exc:
            raise ExportError("E_INPUT", "PROJECT_DEFINITION.md 读取失败（%s）" % type(exc).__name__)
        m = re.search(r"^\s*PROJECT_ID\s*=\s*(.+?)\s*$", text, re.MULTILINE)
        if m:
            title = m.group(1).strip()
        # 地址只认显式键值；不从「项目背景」等自然语言段落里推测
        for pattern in (
            r"^\s*\|\s*地址\s*\|\s*(.+?)\s*\|",
            r"^\s*addr\s*[:=]\s*(.+?)\s*$",
            r"^\s*项目地址\s*[:=]\s*(.+?)\s*$",
        ):
            m = re.search(pattern, text, re.MULTILINE)
            if m:
                addr = m.group(1).strip()
                break
    if args.title is not None:
        title = args.title.strip()
    if args.addr is not None:
        addr = args.addr.strip()
    if not title:
        # 兜底只用案例目录名（元数据，不是正文内容）
        title = os.path.basename(os.path.normpath(case_dir))
    return title, addr


# ---------------------------------------------------------------------------
# 四、产物路径：与 md 并存；同名已存在按 S-18 递增版本号，绝不覆盖
# ---------------------------------------------------------------------------
def resolve_out_path(out_dir, md_path):
    stem = os.path.splitext(os.path.basename(md_path))[0]
    m = re.match(r"^(.*_v)(\d+)$", stem)
    if m:
        prefix, version = m.group(1), int(m.group(2))
    else:
        prefix, version = stem + "_v", 1
    while True:
        candidate = os.path.join(out_dir, "%s%d.docx" % (prefix, version))
        if not os.path.exists(candidate):
            return candidate
        version += 1


# ---------------------------------------------------------------------------
# 五、docx 构建
# ---------------------------------------------------------------------------
def _hex_to_rgb(hex_color):
    from docx.shared import RGBColor
    value = hex_color.lstrip("#")
    return RGBColor(int(value[0:2], 16), int(value[2:4], 16), int(value[4:6], 16))


def _set_ea_font(obj, name):
    """同时设拉丁字体与 w:eastAsia 中文字体（对齐 Web 版 L2039-2045）。"""
    from docx.oxml.ns import qn
    obj.font.name = name
    el = obj.element if hasattr(obj, "element") else obj._element
    rpr = el.get_or_add_rPr()
    rfonts = rpr.get_or_add_rFonts()
    rfonts.set(qn("w:eastAsia"), name)


def _apply_styles(doc, s):
    from docx.shared import Pt, Cm
    h1_color = _hex_to_rgb(s["colorH1"])
    body_color = _hex_to_rgb(s["colorBody"])

    normal = doc.styles["Normal"]
    _set_ea_font(normal, s["fontName"])
    normal.font.size = Pt(s["sizeBody"])
    normal.font.color.rgb = body_color
    pf = normal.paragraph_format
    pf.line_spacing = float(s["spacing"])
    pf.space_before = Pt(s["before"])
    pf.space_after = Pt(s["after"])
    pf.first_line_indent = Cm(float(s["indent"]) * 0.37) if s["indent"] > 0 else Cm(0)

    for level, size_key in ((1, "sizeH1"), (2, "sizeH2")):
        hs = doc.styles["Heading %d" % level]
        _set_ea_font(hs, s["fontName"])
        hs.font.size = Pt(s[size_key])
        hs.font.color.rgb = h1_color
        hs.font.bold = True
        # 标题不继承正文首行缩进
        hs.paragraph_format.first_line_indent = Cm(0)

    margin_cm = MARGIN_CM.get(s["margin"], MARGIN_CM["normal"])
    for section in doc.sections:
        section.top_margin = Cm(margin_cm)
        section.bottom_margin = Cm(margin_cm)
        section.left_margin = Cm(margin_cm)
        section.right_margin = Cm(margin_cm)
    return h1_color


def _add_cover(doc, s, title, addr, h1_color):
    from docx.shared import Pt
    from docx.enum.text import WD_ALIGN_PARAGRAPH

    for _ in range(5):
        doc.add_paragraph()

    def centered(text, size, bold=False, color=None):
        p = doc.add_paragraph()
        p.alignment = WD_ALIGN_PARAGRAPH.CENTER
        run = p.add_run(text)
        run.font.size = Pt(size)
        run.font.bold = bold
        if color is not None:
            run.font.color.rgb = color
        return p

    centered(s["coverTitle"], s["sizeCoverTitle"], bold=True, color=h1_color)
    if str(s["org"]).strip():
        centered(str(s["org"]), s["sizeOrg"], color=h1_color)
    centered(title, s["sizeProjectTitle"], color=h1_color)
    centered(addr, s["sizeAddr"])
    centered(datetime.date.today().strftime("%Y年%m月%d日"), s["sizeDate"])
    doc.add_page_break()


def _add_heading(doc, text, level, h1_color):
    p = doc.add_heading(text, level=level)
    for run in p.runs:
        run.font.color.rgb = h1_color
    return p


def _add_formatted_runs(paragraph, text, s, h1_color):
    """支持 **粗体** 内联，并对齐 Web 版对【标签】的处理。"""
    from docx.shared import Pt
    label_match = LABEL_RE.match(text)
    if label_match:
        run = paragraph.add_run(label_match.group(1))
        run.font.bold = True
        run.font.size = Pt(s["sizeBody"] - 1)
        run.font.color.rgb = h1_color
        text = label_match.group(2)
    for part in INLINE_BOLD_RE.split(text):
        if not part:
            continue
        if part.startswith("**") and part.endswith("**") and len(part) > 4:
            run = paragraph.add_run(part[2:-2])
            run.font.bold = True
        else:
            paragraph.add_run(part)


def _add_table(doc, rows, s):
    from docx.shared import Pt
    if not rows or not rows[0]:
        return
    ncols = max(len(row) for row in rows)
    table = doc.add_table(rows=len(rows), cols=ncols)
    try:
        table.style = s["tableStyle"]
    except KeyError:
        table.style = DEFAULT_SETTINGS["tableStyle"]
    for ri, row in enumerate(rows):
        for ci in range(min(len(row), ncols)):
            cell = table.cell(ri, ci)
            cell.text = row[ci].strip()
            for p in cell.paragraphs:
                for run in p.runs:
                    run.font.size = Pt(s["sizeTable"])
                    if ri == 0:
                        run.font.bold = True
    doc.add_paragraph()


def _render_content(doc, md_text, s, h1_color):
    """层级映射（规格 §三.3，不可照抄 Web 版）：
       首个 '# ' = 报告总标题 → 跳过（封面已含项目名）
       '## '   → Heading 1（章）
       '### '  → Heading 2（节）
       其余     → 正文 / 表格 / 分隔线跳过
    防御：首个之后若仍出现 '# '（历史遗留产物把章写成 '# 第一章'），
    也按 Heading 1 处理，避免整篇章标题丢失；对当前 export_report.py 产物零影响。
    """
    lines = md_text.split("\n")
    i = 0
    skipped_report_title = False
    while i < len(lines):
        stripped = lines[i].strip()

        # 表格块：连续以 | 开头的行，跳过 |---| 分隔行
        if stripped.startswith("|") and stripped.endswith("|"):
            rows = []
            while i < len(lines):
                cur = lines[i].strip()
                if not (cur.startswith("|") and cur.endswith("|")):
                    break
                if not TABLE_SEP_RE.match(cur):
                    rows.append([c.strip() for c in cur.split("|")[1:-1]])
                i += 1
            _add_table(doc, rows, s)
            continue

        if stripped.startswith("### "):
            _add_heading(doc, stripped[4:].strip(), 2, h1_color)
            i += 1
            continue
        if stripped.startswith("## "):
            _add_heading(doc, stripped[3:].strip(), 1, h1_color)
            i += 1
            continue
        if stripped.startswith("# "):
            if not skipped_report_title:
                skipped_report_title = True  # 报告总标题，封面已有，跳过
            else:
                _add_heading(doc, stripped[2:].strip(), 1, h1_color)
            i += 1
            continue
        if stripped in RULE_LINES or not stripped:
            i += 1
            continue

        p = doc.add_paragraph()
        _add_formatted_runs(p, stripped, s, h1_color)
        i += 1


def build_docx(md_text, out_path, s, title, addr):
    """导入 python-docx 放在此处，依赖缺失才能给出明确 E_DEP 而非栈回溯。"""
    try:
        from docx import Document
    except ImportError:
        raise ExportError("E_DEP", "python-docx 未安装（pip install python-docx）；未产出任何文件")

    doc = Document()
    h1_color = _apply_styles(doc, s)
    _add_cover(doc, s, title, addr, h1_color)
    _render_content(doc, md_text, s, h1_color)

    # 先写同目录临时文件，成功后原子替换；失败绝不留下半成品或伪 docx
    out_dir = os.path.dirname(os.path.abspath(out_path))
    tmp_path = None
    try:
        fd, tmp_path = tempfile.mkstemp(prefix=".export_docx_", suffix=".tmp", dir=out_dir)
        os.close(fd)
        doc.save(tmp_path)
        if not os.path.isfile(tmp_path) or os.path.getsize(tmp_path) == 0:
            raise ExportError("E_WRITE", "生成的 docx 为空")
        os.replace(tmp_path, out_path)
        tmp_path = None
    except ExportError:
        raise
    except (OSError, ValueError, KeyError, AttributeError) as exc:
        raise ExportError("E_WRITE", "落盘失败（%s）" % type(exc).__name__)
    finally:
        if tmp_path and os.path.exists(tmp_path):
            try:
                os.remove(tmp_path)
            except OSError:
                pass


# ---------------------------------------------------------------------------
# 六、主流程
# ---------------------------------------------------------------------------
def parse_args(argv):
    parser = argparse.ArgumentParser(
        description="D4 可选增值门：REPORT_v{N}.md → 排版后的 docx（brain 自跑，无派发）")
    parser.add_argument("--md", required=True, help="源 md 路径（只读，绝不改写）")
    parser.add_argument("--case-dir", default=None, help="案例根目录；默认取 md 所在目录的父目录")
    parser.add_argument("--out-dir", default=None, help="输出目录；默认与 md 同目录")
    parser.add_argument("--title", default=None, help="封面项目名（显式调用参数，优先于 PROJECT_DEFINITION.md）")
    parser.add_argument("--addr", default=None, help="封面地址（显式调用参数）")
    parser.add_argument("--org", default=None, help="封面机构名（20 键 org 的显式覆盖）")
    parser.add_argument("--settings-json", default=None, help="调用参数 JSON 字符串（最高优先级）")
    parser.add_argument("--settings-file", default=None, help="调用参数 JSON 文件路径（叠加在 --settings-json 之上）")
    parser.add_argument("--case-settings", default=None, help="案例级设置路径；默认 <case-dir>/00_定义/EXPORT_SETTINGS.json")
    return parser.parse_args(argv)


def run(args):
    md_path = os.path.abspath(args.md)
    if not os.path.isfile(md_path):
        raise ExportError("E_INPUT", "源 md 不存在")
    try:
        with open(md_path, "r", encoding="utf-8") as f:
            md_text = f.read()
    except (OSError, UnicodeError) as exc:
        raise ExportError("E_INPUT", "源 md 读取失败（%s）" % type(exc).__name__)
    if not md_text.strip():
        raise ExportError("E_INPUT", "源 md 为空")

    case_dir = os.path.abspath(args.case_dir) if args.case_dir else os.path.dirname(os.path.dirname(md_path))
    out_dir = os.path.abspath(args.out_dir) if args.out_dir else os.path.dirname(md_path)
    if not os.path.isdir(out_dir):
        raise ExportError("E_INPUT", "输出目录不存在")
    if not os.access(out_dir, os.W_OK):
        raise ExportError("E_INPUT", "输出目录不可写")

    case_settings_path = args.case_settings or os.path.join(case_dir, "00_定义", "EXPORT_SETTINGS.json")
    case_settings = _load_json_object(case_settings_path, "案例级 EXPORT_SETTINGS.json")
    call_params = load_call_params(args)
    settings = merge_settings(case_settings, call_params)
    title, addr = load_cover_info(case_dir, args)

    out_path = resolve_out_path(out_dir, md_path)
    build_docx(md_text, out_path, settings, title, addr)
    return os.path.relpath(out_path, case_dir).replace(os.sep, "/")


def main(argv=None):
    args = parse_args(argv)
    try:
        rel_path = run(args)
    except ExportError as exc:
        sys.stderr.write("ERROR: %s %s\n" % (exc.code, exc.reason))
        return exc.exit_code
    except Exception as exc:
        # 兜底只报异常类型名，绝不把异常信息里可能夹带的正文回灌上下文
        sys.stderr.write("ERROR: E_CONVERT 未预期异常（%s）\n" % type(exc).__name__)
        return EXIT_CODES["E_CONVERT"]
    sys.stdout.write("OUT: %s\n" % rel_path)
    return 0


if __name__ == "__main__":
    sys.exit(main())
