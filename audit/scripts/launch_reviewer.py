#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
[已退役 2026-12-13] 本脚本由 brain/scripts/launch_tool.py --tool review 取代，
四工具调起机制已统一（见 brain/references/cross_skill_contracts.md §七）。
保留仅为历史追溯，不再被任何 post_actions.json / runbook 钩子引用；请勿新用。

④ 只读审阅器调起器（launch_reviewer.py）—— 机制 A：每次打开前重启 + 深健康自检

由大脑 C6' 收尾副作用钩子调用（亦可直接命令行调用）。职责：
  1. 读 audit/post_actions.json 中 trigger=phase_end_REVIEW / launch_service 的配置；
  2. **终止本案例的旧 review-viewer 实例**（按 --case 精确匹配，不碰其它案例/其它 editor）；
  3. 起新实例，从启动首行解析实际监听端口（8792 占用则 server 内顺延）；
  4. **深健康自检**：不只 GET /api/health（僵尸态仍返回 200），还要 GET /api/files
     逐文件确认可解析——专抓「execution attempt 关闭后进程仍在、文件 IO 全失效」的假活；
  5. 写 STATE.json.tools.audit_editor（保留其它 tools 键）；
  6. 输出 URL / 端口 / PID / 自检结论（--json 机读，对齐跨 skill 自检输出契约）。

零第三方依赖（stdlib only），与 review-viewer/server.py 同构。
不修改 REVIEW / DRAFT / FACT 任何产物；只写 STATE.tools.audit_editor 一个字段。
"""

import os
import re
import sys
import json
import time
import signal
import hashlib
import argparse
import subprocess
import tempfile
import urllib.request
from datetime import datetime

HERE = os.path.dirname(os.path.abspath(__file__))
AUDIT_ROOT = os.path.abspath(os.path.join(HERE, ".."))
PROJECT_ROOT = os.path.abspath(os.path.join(AUDIT_ROOT, ".."))
DEFAULT_CONFIG = os.path.join(AUDIT_ROOT, "post_actions.json")
SERVER_PY = os.path.join(HERE, "review-viewer", "server.py")
TRIGGER = "phase_end_REVIEW"

START_RE = re.compile(r"Review-viewer\s+\(READ ONLY\)\s+running on\s+http://127\.0\.0\.1:(\d+)")


# ---------------------------------------------------------------------------
# 配置 / 状态
# ---------------------------------------------------------------------------

def load_action(config_path):
    """从 post_actions.json 取 phase_end_REVIEW 的 launch_service 动作。"""
    with open(config_path, "r", encoding="utf-8") as f:
        actions = json.load(f)
    for a in actions:
        if a.get("trigger") == TRIGGER and a.get("type") == "launch_service":
            return a
    raise RuntimeError("post_actions.json 中没有 trigger=%s / type=launch_service 动作" % TRIGGER)


def resolve_case(case_arg):
    """返回 (case_id, case_dir, state_path)。案例名或绝对路径均可。"""
    if os.path.isabs(case_arg) and os.path.isdir(case_arg):
        case_dir = os.path.abspath(case_arg)
    else:
        case_dir = os.path.join(PROJECT_ROOT, "cases", case_arg)
    return os.path.basename(os.path.normpath(case_dir)), case_dir, os.path.join(case_dir, "STATE.json")


def read_state(state_path):
    if not os.path.isfile(state_path):
        return None
    with open(state_path, "r", encoding="utf-8") as f:
        return json.load(f)


def write_audit_editor(state_path, record):
    """只改 tools.audit_editor，保留 STATE 其余字段；原子写。"""
    data = read_state(state_path)
    if data is None:
        return False, "STATE.json 不存在：%s" % state_path
    tools = data.setdefault("tools", {})
    tools["audit_editor"] = record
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
# 旧实例终止（精确匹配，不误杀）
# ---------------------------------------------------------------------------

def scan_viewer_pids(case_id, port, span=12):
    """找本案例的旧 review-viewer PID，供重启前精确终止。

    沙箱环境 ps / /proc 常被禁用，故不依赖进程命令行，改用：
      lsof -Fpn 取端口→PID 映射 → 逐个 GET /api/health →
      仅当 readonly=true 且 health.case==case_id 才认定为「本案例只读审阅器」。
    draft-editor / fact-editor 的 health 不带 readonly 或 case 不同，绝不会被误杀。
    僵尸实例（health 200 但文件 IO 失效）同样命中 case 校验，会被正确终止并替换。
    """
    pids = []
    try:
        out = subprocess.run(["lsof", "-nP", "-iTCP:%d-%d" % (port, port + span),
                              "-sTCP:LISTEN", "-Fpn"],
                             capture_output=True, text=True, timeout=6).stdout
    except (OSError, subprocess.SubprocessError):
        return pids
    cur_pid = None
    targets = []
    for line in out.splitlines():
        if line.startswith("p"):
            try:
                cur_pid = int(line[1:])
            except ValueError:
                cur_pid = None
        elif line.startswith("n") and cur_pid is not None:
            if ":" in line:
                try:
                    pnum = int(line.rsplit(":", 1)[1])
                except ValueError:
                    continue
                if pnum == port or (port <= pnum <= port + span):
                    if (pnum, cur_pid) not in targets:
                        targets.append((pnum, cur_pid))
    for pnum, pid in targets:
        try:
            h = _get_json("http://127.0.0.1:%d/api/health" % pnum, timeout=2)
        except Exception:
            continue
        if h.get("readonly") is True and h.get("case") == case_id and pid != os.getpid():
            if pid not in pids:
                pids.append(pid)
    return pids


def _alive(pid):
    try:
        os.kill(pid, 0)
        return True
    except OSError:
        return False


def terminate(pids):
    for pid in pids:
        try:
            os.kill(pid, signal.SIGTERM)
        except OSError:
            pass
    deadline = time.time() + 3
    while time.time() < deadline:
        if not any(_alive(p) for p in pids):
            return
        time.sleep(0.1)
    for pid in pids:
        if _alive(pid):
            try:
                os.kill(pid, signal.SIGKILL)
            except OSError:
                pass
    time.sleep(0.2)


# ---------------------------------------------------------------------------
# 起服 + 深健康自检
# ---------------------------------------------------------------------------

def launch(port, case_dir, framework_version, log_path):
    """起 review-viewer；stdout/stderr 重定向到日志（避免 PIPE 挂起工具调用）。"""
    # -u 无缓冲：否则 stdout 重定向到日志时启动首行被块缓冲，wait_started 读不到端口。
    # 传 case_dir 绝对路径（而非 basename）：server 对 <root>/cases/<name> 外的案例也能定位；
    # server 内部 CASE_ID 仍取 basename，故 health.case 校验与 scan_viewer_pids 不受影响。
    cmd = [sys.executable, "-u", SERVER_PY, "--case", case_dir, "--port", str(port)]
    if framework_version:
        cmd += ["--framework-version", framework_version]
    # 不传 --review-version：终稿版本逐章分叉，由 server 扫目录取最新仅作锚定注入。
    with open(log_path, "w", encoding="utf-8") as log:
        proc = subprocess.Popen(cmd, stdout=log, stderr=subprocess.STDOUT,
                                cwd=PROJECT_ROOT)
    return proc, cmd


def wait_started(proc, log_path, timeout=15):
    """从日志解析实际监听端口；进程早退则立即失败。"""
    deadline = time.time() + timeout
    while time.time() < deadline:
        if proc.poll() is not None:
            return None, "server 进程提前退出（退出码 %s）" % proc.poll()
        try:
            with open(log_path, "r", encoding="utf-8", errors="replace") as f:
                text = f.read()
            m = START_RE.search(text)
            if m:
                return int(m.group(1)), ""
        except OSError:
            pass
        time.sleep(0.2)
    return None, "等待启动超时（%ss），日志：%s" % (timeout, log_path)


def _get_json(url, timeout=3):
    req = urllib.request.Request(url, headers={"Cache-Control": "no-store"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read().decode("utf-8"))


def deep_health(port, case_id, timeout=12):
    """深自检：health + files 必须都能真解析，排除「假活僵尸」。

    返回 (ok: bool, detail: dict/str)。僵尸特征：/api/files 的文件项带 error，
    且错误含 "execution attempt" / "已关闭" —— 上一轮实测根因。
    """
    deadline = time.time() + timeout
    last = ""
    while time.time() < deadline:
        try:
            h = _get_json("http://127.0.0.1:%d/api/health" % port, timeout=2)
            if h.get("readonly") is not True:
                last = "health.readonly 非 true"
                time.sleep(0.3)
                continue
            if h.get("case") != case_id:
                return False, "health.case=%s，期望 %s" % (h.get("case"), case_id)
            listing = _get_json("http://127.0.0.1:%d/api/files" % port, timeout=2)
            files = listing.get("files", [])
            bad = [f for f in files if f.get("error")]
            if bad:
                msg = bad[0].get("error", "")
                if ("execution attempt" in msg) or ("已关闭" in msg) or ("尝试" in msg):
                    return False, "僵尸实例：/api/files 文件 IO 失效（%s）" % msg[:60]
                return False, "/api/files 解析出错：%s" % msg[:60]
            # 抽查第一个文件确能解析出结构化模型
            parsed = 0
            if files:
                name = files[0].get("name", "")
                one = _get_json("http://127.0.0.1:%d/api/file?name=%s" %
                                (port, urllib.request.quote(name)), timeout=2)
                if one.get("error"):
                    return False, "/api/file 抽查失败：%s" % str(one.get("error"))[:60]
                parsed = 1
            return True, {"readonly": True, "port": port, "case": case_id,
                          "files": len(files), "sampled": parsed,
                          "check": "health + /api/files + /api/file 抽查"}
        except Exception as e:  # noqa: 自检阶段任何异常都视为尚未就绪
            last = "%s: %s" % (type(e).__name__, str(e)[:80])
            time.sleep(0.3)
    return False, "深自检超时：%s" % last


# ---------------------------------------------------------------------------
# 主流程
# ---------------------------------------------------------------------------

def main():
    ap = argparse.ArgumentParser(description="④ 审阅器调起器（机制 A：重启 + 深自检）")
    ap.add_argument("--case", required=True, help="案例目录名或绝对路径")
    ap.add_argument("--config", default=DEFAULT_CONFIG, help="post_actions.json 路径")
    ap.add_argument("--port", type=int, default=None, help="覆盖配置中的端口")
    ap.add_argument("--framework-version", default=None, help="覆盖 STATE.framework_version")
    ap.add_argument("--json", action="store_true", help="输出 JSON（默认输出人可读 KV）")
    ap.add_argument("--dry-run", action="store_true", help="只打印将执行的动作，不起服不写 STATE")
    ap.add_argument("--check-only", action="store_true",
                    help="只对现有实例做深自检，不重启、不写 STATE（D0 复用前诊断用）")
    args = ap.parse_args()

    action = load_action(args.config)
    case_id, case_dir, state_path = resolve_case(args.case)
    port = args.port if args.port is not None else int(action.get("port", 8792))
    state = read_state(state_path)
    if state is None:
        print("ERROR: 未找到 STATE.json：%s" % state_path, file=sys.stderr)
        return 2
    fw = args.framework_version or state.get("framework_version") or ""

    if args.check_only:
        old = (state.get("tools") or {}).get("audit_editor") or {}
        old_port = int(old.get("port") or port)
        ok, detail = deep_health(old_port, case_id, timeout=4)
        out = {"action": "check_only", "case_id": case_id, "port": old_port,
               "healthy": ok, "detail": detail}
        print(json.dumps(out, ensure_ascii=False) if args.json else
              "HEALTHY: %s\nPORT: %d\nDETAIL: %s" % (ok, old_port, detail))
        return 0 if ok else 1

    old_pids = scan_viewer_pids(case_id, port)
    if args.dry_run:
        print(json.dumps({"dry_run": True, "case_id": case_id, "port": port,
                          "framework_version": fw, "kill_pids": old_pids,
                          "server": SERVER_PY}, ensure_ascii=False))
        return 0

    # 机制 A：每次打开前先杀旧实例再起新实例
    terminate(old_pids)
    digest = hashlib.md5(case_id.encode("utf-8")).hexdigest()[:8]
    log_path = os.path.join(tempfile.gettempdir(), "review-viewer-%s.log" % digest)
    proc, cmd = launch(port, case_dir, fw, log_path)
    real_port, err = wait_started(proc, log_path)
    if err:
        terminate([proc.pid])
        write_audit_editor(state_path, {
            "running": False, "url": "", "port": port, "case_id": case_id,
            "readonly": True, "note": "调起失败：%s（%s）" % (err, now_iso())})
        print("ERROR: %s" % err, file=sys.stderr)
        return 3

    ok, detail = deep_health(real_port, case_id)
    if not ok:
        terminate([proc.pid])
        write_audit_editor(state_path, {
            "running": False, "url": "", "port": real_port, "case_id": case_id,
            "readonly": True, "note": "深自检失败：%s（%s）" % (detail, now_iso())})
        print("ERROR: 深自检失败：%s" % detail, file=sys.stderr)
        return 4

    url = "http://127.0.0.1:%d" % real_port
    record = {
        "running": True,
        "url": url,
        "port": real_port,
        "case_id": case_id,
        "pid": proc.pid,
        "readonly": True,
        "started_at": now_iso(),
        "health": "deep_ok",
        "checked_files": detail.get("files", 0) if isinstance(detail, dict) else 0,
        "note": "机制 A：每次打开前重启 + 深自检（health + /api/files + /api/file 抽查）；"
                "不传 --review-version，逐章终稿版本以各 REVIEW 声明为准；只读，不回写任何文件。",
    }
    saved, serr = write_audit_editor(state_path, record)
    if not saved:
        terminate([proc.pid])
        print("ERROR: %s" % serr, file=sys.stderr)
        return 5

    if args.json:
        print(json.dumps({"action": "launch", "case_id": case_id, "url": url,
                          "port": real_port, "pid": proc.pid, "health": "deep_ok",
                          "checked_files": record["checked_files"],
                          "killed_pids": old_pids, "state_written": True,
                          "log": log_path}, ensure_ascii=False))
    else:
        print("REVIEWER_URL: %s" % url)
        print("PORT: %d" % real_port)
        print("PID: %d" % proc.pid)
        print("HEALTH: deep_ok (%s files parsed)" % record["checked_files"])
        print("KILLED_OLD: %s" % (",".join(str(p) for p in old_pids) or "none"))
        print("STATE: tools.audit_editor updated")
    return 0


if __name__ == "__main__":
    sys.exit(main())
