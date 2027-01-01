#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
通用审阅 / 编辑器调起器（launch_tool.py）—— 五个工具统一入口

由大脑的阶段收尾副作用钩子调用（B6' / C2' / C3' / C6' / D6'），亦可直接命令行调用。
取代原先分散的四套调起机制（framework 自起 / fact 钩子 / draft 双轨 / review 专用 launcher）；
2026-12-26 将 D6 复盘编辑器 retro 纳入同一入口，消除经验升格环节的手工起服。

统一职责：
  1. 一张工具元数据表驱动五个工具（framework / fact / draft / review / retro）；
  2. 起服后从**启动首行解析实际端口**（默认端口占用则 server 内顺延，不写死）；
  3. 深健康自检：GET /api/health + GET /api/files + GET /api/file 抽查，
     并兼容三种编辑器返回裸列表、review 返回 {"files":[...]} 两种形态；
     专抓「进程在但文件 IO 失效」的僵尸态（health 200 不等于可用）；
  4. 按 health.tool + health.case 精确识别本工具本案例旧实例，重启时不误杀其它工具；
  5. 原子写 STATE.tools.{framework_editor|fact_editor|draft_editor|audit_editor}，字段一致；
  6. 统一输出契约：--json / --check-only / --dry-run；
  7. 幂等策略按可写性分档：可写编辑器健康则复用（不打断未保存输入），只读 viewer 每次重启。

零第三方依赖（stdlib only）。不读任何产物正文、不改任何产物；只写 STATE.tools 一个字段。
规格源：brain/references/cross_skill_contracts.md §二 / §七。
"""

import os
import re
import sys
import json
import time
import signal
import socket
import hashlib
import argparse
import subprocess
import tempfile
import urllib.request
from datetime import datetime

HERE = os.path.dirname(os.path.abspath(__file__))
PROJECT_ROOT = os.path.abspath(os.path.join(HERE, "..", ".."))

# ---------------------------------------------------------------------------
# 工具元数据表（唯一真相源；改工具行为只改这里）
# ---------------------------------------------------------------------------
TOOLS = {
    "framework": {
        "server": "framework/scripts/framework-editor/server.py",
        "state_key": "framework_editor",
        "default_port": 8789,
        "start_re": r"Framework-editor running on http://127\.0\.0\.1:(\d+)",
        "readonly": False,
        "files_shape": "list",        # /api/files 返回裸列表
        "idempotent": "reuse",        # 可写编辑器：健康则复用
        "case_arg": "dir",            # --case 传案例根目录绝对路径
        "version_args": [],           # framework-editor 只有 --case / --port
        "trigger": "phase_end_FRAMEWORK",
    },
    "fact": {
        "server": "collect/scripts/fact-editor/server.py",
        "state_key": "fact_editor",
        "default_port": 8790,
        "start_re": r"Fact-editor running on http://127\.0\.0\.1:(\d+)",
        "readonly": False,
        "files_shape": "list",
        "idempotent": "reuse",
        "case_arg": "name",           # --case 传案例名
        "version_args": ["--framework-version", "--fact-version"],
        "trigger": "phase_end_FACT",
    },
    "draft": {
        "server": "write/scripts/draft-editor/server.py",
        "state_key": "draft_editor",
        "default_port": 8791,
        "start_re": r"Draft-editor running on http://127\.0\.0\.1:(\d+)",
        "readonly": False,
        "files_shape": "list",
        "idempotent": "reuse",
        "case_arg": "name",
        "version_args": ["--framework-version", "--draft-version", "--standard-version"],
        "trigger": "phase_end_WRITE",
    },
    "review": {
        "server": "audit/scripts/review-viewer/server.py",
        "state_key": "audit_editor",
        "default_port": 8792,
        "start_re": r"Review-viewer \(READ ONLY\) running on http://127\.0\.0\.1:(\d+)",
        "readonly": True,
        "files_shape": "dict",        # /api/files 返回 {"files":[...]}
        "idempotent": "restart",      # 只读 viewer：每次重启，治僵尸态
        "case_arg": "name",
        "version_args": ["--framework-version"],  # 不传单值 --review-version
        "trigger": "phase_end_REVIEW",
    },
    "retro": {
        "server": "brain/scripts/retro-editor/server.py",
        "state_key": "retro_editor",
        "default_port": 8793,
        "start_re": r"retro-editor: http://127\.0\.0\.1:(\d+)",
        "readonly": False,
        "files_shape": "list",        # /api/files 返回裸列表（候选项索引）
        "idempotent": "reuse",        # 可写编辑器：健康则复用，不打断未保存勾选
        "case_arg": "name",
        "version_args": [],
        "trigger": "phase_end_RETRO",
    },
}


# ---------------------------------------------------------------------------
# 配置 / 状态
# ---------------------------------------------------------------------------

def load_tool_config(tool):
    """读对应 skill 的 post_actions.json，取该 trigger 的 launch_service 动作。
    声明缺失只作警告（向后兼容），launcher 以本文件元数据表为准。"""
    skill = {"framework": "framework", "fact": "collect",
             "draft": "write", "review": "audit", "retro": "brain"}[tool]
    cfg = os.path.join(PROJECT_ROOT, skill, "post_actions.json")
    if not os.path.isfile(cfg):
        return None, "post_actions.json 不存在：%s" % cfg
    with open(cfg, "r", encoding="utf-8") as f:
        actions = json.load(f)
    trigger = TOOLS[tool]["trigger"]
    for a in actions:
        if a.get("trigger") == trigger and a.get("type") == "launch_service":
            return a, ""
    return None, "post_actions.json 无 trigger=%s / launch_service 动作" % trigger


def resolve_case(case_arg, tool):
    """返回 (case_id, case_dir, state_path, server_case_arg)。
    framework 的 --case 收案例根目录绝对路径；其余收案例名。"""
    if os.path.isabs(case_arg) and os.path.isdir(case_arg):
        case_dir = os.path.abspath(case_arg)
    else:
        case_dir = os.path.join(PROJECT_ROOT, "cases", case_arg)
    case_id = os.path.basename(os.path.normpath(case_dir))
    state_path = os.path.join(case_dir, "STATE.json")
    server_arg = case_dir if TOOLS[tool]["case_arg"] == "dir" else case_id
    return case_id, case_dir, state_path, server_arg


def read_state(state_path):
    if not os.path.isfile(state_path):
        return None
    with open(state_path, "r", encoding="utf-8") as f:
        return json.load(f)


def write_state_key(state_path, state_key, record):
    """只改 tools.<state_key>，保留 STATE 其余字段与其它 tools 键；原子写。"""
    data = read_state(state_path)
    if data is None:
        return False, "STATE.json 不存在：%s" % state_path
    tools = data.setdefault("tools", {})
    tools[state_key] = record
    fd, tmp = tempfile.mkstemp(prefix=".STATE.", suffix=".tmp", dir=os.path.dirname(state_path))
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=2)
            f.write("\n")
        os.replace(tmp, state_path)
    except OSError as e:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        return False, "写 STATE 失败：%s" % e
    return True, ""


def now_iso():
    return datetime.now().astimezone().isoformat(timespec="seconds")


# ---------------------------------------------------------------------------
# HTTP
# ---------------------------------------------------------------------------

def _get_json(url, timeout=3):
    req = urllib.request.Request(url, headers={"Cache-Control": "no-store"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read().decode("utf-8"))


def _files_list(listing):
    """兼容两种 /api/files 形态：裸列表 或 {"files":[...]}。"""
    if isinstance(listing, list):
        return listing
    if isinstance(listing, dict):
        return listing.get("files", [])
    return []


def deep_health(port, case_id, tool, timeout=12):
    """深自检：health + files 全解析 + file 抽查，排除假活僵尸。
    成功返回 (True, {port, case, tool, files, sampled, check})。"""
    meta = TOOLS[tool]
    deadline = time.time() + timeout
    last = ""
    while time.time() < deadline:
        try:
            h = _get_json("http://127.0.0.1:%d/api/health" % port, timeout=2)
            # tool / case / readonly 三项必须全对，防串台与误判
            if h.get("tool") != tool:
                last = "health.tool=%s，期望 %s" % (h.get("tool"), tool)
                time.sleep(0.3)
                continue
            if h.get("case") != case_id:
                return False, "health.case=%s，期望 %s" % (h.get("case"), case_id)
            if h.get("readonly") is not meta["readonly"]:
                return False, "health.readonly=%s，期望 %s" % (h.get("readonly"), meta["readonly"])

            listing = _get_json("http://127.0.0.1:%d/api/files" % port, timeout=2)
            files = _files_list(listing)
            bad = [f for f in files if isinstance(f, dict) and f.get("error")]
            if bad:
                msg = str(bad[0].get("error", ""))
                if ("execution attempt" in msg) or ("已关闭" in msg) or ("尝试" in msg):
                    return False, "僵尸实例：/api/files 文件 IO 失效（%s）" % msg[:60]
                return False, "/api/files 解析出错：%s" % msg[:60]

            parsed = 0
            if files:
                name = files[0].get("name", "")
                if name:
                    one = _get_json("http://127.0.0.1:%d/api/file?name=%s" %
                                    (port, urllib.request.quote(str(name))), timeout=2)
                    if one.get("error"):
                        return False, "/api/file 抽查失败：%s" % str(one.get("error"))[:60]
                    parsed = 1
            return True, {"tool": tool, "readonly": meta["readonly"], "port": port,
                          "case": case_id, "files": len(files), "sampled": parsed,
                          "check": "health + /api/files + /api/file 抽查"}
        except Exception as e:  # noqa: 自检阶段任何异常都视为尚未就绪
            last = "%s: %s" % (type(e).__name__, str(e)[:80])
            time.sleep(0.3)
    return False, "深自检超时：%s" % last


def health_of_state(state, tool, fallback_port):
    """从 STATE.tools.<state_key> 取现有实例的端口，供 check-only / reuse 用。"""
    key = TOOLS[tool]["state_key"]
    old = (state.get("tools") or {}).get(key) or {}
    port = old.get("port") or fallback_port
    try:
        return int(port)
    except (TypeError, ValueError):
        return fallback_port


# ---------------------------------------------------------------------------
# 旧实例终止（按 tool + case 精确匹配，不误杀其它工具/其它案例）
# ---------------------------------------------------------------------------

def scan_tool_pids(tool, case_id, port, span=12):
    """跨平台：socket 连接探测默认端口段 → 逐个 GET /api/health →
    仅当 tool+case 全匹配才认定本实例，取 health.pid（非 lsof，Windows 亦可用）。"""
    pids = []
    for pnum in range(port, port + span + 1):
        s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        s.settimeout(0.3)
        try:
            s.connect(("127.0.0.1", pnum))
        except OSError:
            continue
        finally:
            try:
                s.close()
            except OSError:
                pass
        try:
            h = _get_json("http://127.0.0.1:%d/api/health" % pnum, timeout=2)
        except Exception:
            continue
        pid = h.get("pid")
        if (h.get("tool") == tool and h.get("case") == case_id
                and isinstance(pid, int) and pid != os.getpid() and pid not in pids):
            pids.append(pid)
    return pids


def _alive(pid):
    """进程是否存活（跨平台）。Windows 用 tasklist 查询，Unix 用 os.kill(pid, 0)。"""
    if os.name == "nt":
        try:
            out = subprocess.run(["tasklist", "/FI", "PID eq %d" % pid],
                                 capture_output=True, text=True, timeout=6).stdout
            return str(pid) in out
        except Exception:
            return False
    try:
        os.kill(pid, 0)
        return True
    except OSError:
        return False


def _kill(pid):
    """终止单个进程（跨平台）。Windows 用 taskkill /F /T，Unix 用 SIGTERM。"""
    if os.name == "nt":
        try:
            subprocess.run(["taskkill", "/F", "/T", "/PID", str(pid)],
                           capture_output=True, timeout=15)
        except Exception:
            pass
    else:
        try:
            os.kill(pid, signal.SIGTERM)
        except OSError:
            pass


def terminate(pids):
    if not pids:
        return
    for pid in pids:
        _kill(pid)
    deadline = time.time() + 3
    while time.time() < deadline:
        if not any(_alive(p) for p in pids):
            return
        time.sleep(0.1)
    # Unix 兜底 SIGKILL；Windows 的 taskkill /F 已是强制终止，无需再杀。
    if os.name != "nt":
        for pid in pids:
            if _alive(pid):
                try:
                    os.kill(pid, signal.SIGKILL)
                except OSError:
                    pass
    time.sleep(0.2)


# ---------------------------------------------------------------------------
# 起服 + 启动首行解析
# ---------------------------------------------------------------------------

def build_cmd(tool, server_arg, state):
    """构造启动命令。**刻意不传 --port**：
    framework/fact 的 server 收到显式 --port 会 kill -9 清理该端口旧实例，
    可能误杀恰好占用该端口的其它工具进程；不传则五工具统一走默认端口顺延探测、
    不杀任何占用进程。实际监听端口由 wait_started 从启动首行解析（不写死）。
    --port 入参仅用于 check-only / dry-run / scan 端口段提示。"""
    meta = TOOLS[tool]
    server = os.path.join(PROJECT_ROOT, meta["server"])
    cmd = [sys.executable, "-u", server, "--case", server_arg]
    fw = state.get("framework_version") or ""
    for arg in meta["version_args"]:
        if arg == "--framework-version" and fw:
            cmd += ["--framework-version", fw]
        elif arg == "--fact-version" and state.get("fact_version"):
            cmd += ["--fact-version", state["fact_version"]]
        elif arg == "--draft-version" and state.get("draft_version"):
            cmd += ["--draft-version", state["draft_version"]]
        elif arg == "--standard-version" and state.get("standard_version"):
            cmd += ["--standard-version", state["standard_version"]]
    return cmd


def launch(cmd, log_path):
    # -u 无缓冲：否则 stdout 重定向到日志时启动首行被块缓冲，wait_started 读不到端口。
    with open(log_path, "w", encoding="utf-8") as log:
        proc = subprocess.Popen(cmd, stdout=log, stderr=subprocess.STDOUT, cwd=PROJECT_ROOT)
    return proc


def wait_started(proc, log_path, tool, timeout=15):
    start_re = re.compile(TOOLS[tool]["start_re"])
    deadline = time.time() + timeout
    while time.time() < deadline:
        if proc.poll() is not None:
            return None, "server 进程提前退出（退出码 %s），日志：%s" % (proc.poll(), log_path)
        try:
            with open(log_path, "r", encoding="utf-8", errors="replace") as f:
                text = f.read()
            m = start_re.search(text)
            if m:
                return int(m.group(1)), ""
        except OSError:
            pass
        time.sleep(0.2)
    return None, "等待启动超时（%ss），日志：%s" % (timeout, log_path)


def make_record(tool, case_id, port, pid, detail, note, reused=False, old=None):
    meta = TOOLS[tool]
    rec = dict(old or {})
    rec.update({
        "running": True,
        "url": "http://127.0.0.1:%d" % port,
        "port": port,
        "case_id": case_id,
        "pid": pid,
        "tool": tool,
        "readonly": meta["readonly"],
        "health": "deep_ok",
        "checked_files": detail.get("files", 0) if isinstance(detail, dict) else 0,
        "last_checked_at": now_iso(),
        "note": note,
    })
    if reused:
        rec["reused"] = True
    else:
        rec["started_at"] = now_iso()
        rec.pop("reused", None)
    return rec


def failed_record(tool, case_id, port, note):
    return {"running": False, "url": "", "port": port, "case_id": case_id,
            "tool": tool, "readonly": TOOLS[tool]["readonly"], "note": note}


# ---------------------------------------------------------------------------
# 主流程
# ---------------------------------------------------------------------------

def main():
    ap = argparse.ArgumentParser(description="通用审阅/编辑器调起器（五工具统一入口）")
    ap.add_argument("--tool", required=True, choices=sorted(TOOLS.keys()), help="工具名")
    ap.add_argument("--case", required=True, help="案例目录名或绝对路径")
    ap.add_argument("--config", default=None, help="覆盖 post_actions.json 路径（默认按 tool 取）")
    ap.add_argument("--port", type=int, default=None, help="覆盖默认端口（仍由 server 内顺延）")
    ap.add_argument("--framework-version", default=None, help="覆盖 STATE.framework_version")
    ap.add_argument("--json", action="store_true", help="输出 JSON（默认输出人可读 KV）")
    ap.add_argument("--dry-run", action="store_true", help="只打印将执行的动作，不起服不写 STATE")
    ap.add_argument("--check-only", action="store_true",
                    help="只对现有实例深自检，不重启、不写 STATE（复用地址前诊断用）")
    args = ap.parse_args()

    tool = args.tool
    meta = TOOLS[tool]
    _action, cfg_warn = load_tool_config(tool)
    case_id, case_dir, state_path, server_arg = resolve_case(args.case, tool)
    port = args.port if args.port is not None else meta["default_port"]
    state = read_state(state_path)
    if state is None:
        print("ERROR: 未找到 STATE.json：%s" % state_path, file=sys.stderr)
        return 2
    if args.framework_version:
        state = dict(state)
        state["framework_version"] = args.framework_version

    existing_port = health_of_state(state, tool, port)

    if args.check_only:
        ok, detail = deep_health(existing_port, case_id, tool, timeout=4)
        out = {"action": "check_only", "tool": tool, "case_id": case_id,
               "port": existing_port, "healthy": ok, "detail": detail}
        print(json.dumps(out, ensure_ascii=False) if args.json else
              "HEALTHY: %s\nTOOL: %s\nPORT: %d\nDETAIL: %s" % (ok, tool, existing_port, detail))
        return 0 if ok else 1

    # 先探现有实例：可写编辑器健康则复用；review 无论健康与否都重启。
    old_pids = scan_tool_pids(tool, case_id, port)
    reuse = False
    if meta["idempotent"] == "reuse" and old_pids:
        ok, detail = deep_health(existing_port, case_id, tool, timeout=4)
        if ok:
            reuse = True

    if args.dry_run:
        print(json.dumps({
            "dry_run": True, "tool": tool, "case_id": case_id, "port": port,
            "existing_port": existing_port, "idempotent": meta["idempotent"],
            "plan": "reuse" if reuse else "restart",
            "kill_pids": [] if reuse else old_pids,
            "server": os.path.join(PROJECT_ROOT, meta["server"]),
            "server_case_arg": server_arg,
            "config_warning": cfg_warn or "",
        }, ensure_ascii=False))
        return 0

    # 复用分支：不重启，刷新 STATE 的 last_checked_at 即可。
    if reuse:
        key = meta["state_key"]
        old = (state.get("tools") or {}).get(key) or {}
        rec = make_record(tool, case_id, existing_port, old.get("pid"),
                          {"files": 0}, "复用现有实例（健康自检通过，未重启，不打断未保存输入）",
                          reused=True, old=old)
        rec["checked_files"] = old.get("checked_files", 0)
        saved, serr = write_state_key(state_path, key, rec)
        if not saved:
            print("ERROR: %s" % serr, file=sys.stderr)
            return 5
        out = {"action": "reuse", "tool": tool, "case_id": case_id,
               "url": rec["url"], "port": existing_port, "pid": rec.get("pid"),
               "health": "deep_ok", "state_written": True}
        print(json.dumps(out, ensure_ascii=False) if args.json else
              "REUSE_URL: %s\nTOOL: %s\nPORT: %d\nHEALTH: deep_ok\nSTATE: tools.%s updated" %
              (rec["url"], tool, existing_port, key))
        return 0

    # 重启分支：精确终止本工具本案例旧实例 → 起新 → 从首行解析端口 → 深自检。
    terminate(old_pids)
    digest = hashlib.md5(("%s:%s" % (tool, case_id)).encode("utf-8")).hexdigest()[:8]
    log_path = os.path.join(tempfile.gettempdir(), "launch-%s-%s.log" % (tool, digest))
    cmd = build_cmd(tool, server_arg, state)
    proc = launch(cmd, log_path)
    real_port, err = wait_started(proc, log_path, tool)
    key = meta["state_key"]
    if err:
        terminate([proc.pid])
        write_state_key(state_path, key,
                        failed_record(tool, case_id, port, "调起失败：%s（%s）" % (err, now_iso())))
        print("ERROR: %s" % err, file=sys.stderr)
        return 3

    ok, detail = deep_health(real_port, case_id, tool)
    if not ok:
        terminate([proc.pid])
        write_state_key(state_path, key,
                        failed_record(tool, case_id, real_port, "深自检失败：%s（%s）" % (detail, now_iso())))
        print("ERROR: 深自检失败：%s" % detail, file=sys.stderr)
        return 4

    note = ("统一 launcher 调起：%s；从启动首行解析实际端口（占用已顺延，不写死）；"
            "深自检 health + /api/files + /api/file 抽查通过；%s" %
            ("只读，不回写产物" if meta["readonly"] else "可写，健康时复用不打断输入", now_iso()))
    rec = make_record(tool, case_id, real_port, proc.pid, detail, note)
    saved, serr = write_state_key(state_path, key, rec)
    if not saved:
        terminate([proc.pid])
        print("ERROR: %s" % serr, file=sys.stderr)
        return 5

    if args.json:
        print(json.dumps({
            "action": "launch", "tool": tool, "case_id": case_id,
            "url": rec["url"], "port": real_port, "pid": proc.pid,
            "health": "deep_ok", "checked_files": rec["checked_files"],
            "killed_pids": old_pids, "state_written": True, "log": log_path,
            "config_warning": cfg_warn or "",
        }, ensure_ascii=False))
    else:
        print("TOOL_URL: %s" % rec["url"])
        print("TOOL: %s" % tool)
        print("PORT: %d" % real_port)
        print("PID: %d" % proc.pid)
        print("HEALTH: deep_ok (%s files parsed)" % rec["checked_files"])
        print("KILLED_OLD: %s" % (",".join(str(p) for p in old_pids) or "none"))
        print("STATE: tools.%s updated" % key)
    return 0


if __name__ == "__main__":
    sys.exit(main())
