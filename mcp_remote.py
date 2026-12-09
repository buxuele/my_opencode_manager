#!/usr/bin/env python3
import json
import os
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

BASE = os.environ.get("OCM_BASE", "").rstrip("/")
BASES = [BASE] if BASE else ["http://127.0.0.1:9080", "http://127.0.0.1:7860"]
TIMEOUT = float(os.environ.get("OCM_TIMEOUT", "60"))
SERVER_INFO = {"name": "opencode-machines", "version": "1.0.0"}


class ManagerError(RuntimeError):
    pass


def request_once(base, machine, method, path, payload=None, timeout=None):
    url = f"{base}/api{path}"
    data = json.dumps(payload).encode("utf-8") if payload is not None else None
    req = urllib.request.Request(url, data=data, method=method)
    req.add_header("Content-Type", "application/json")
    if machine:
        req.add_header("X-OPC-Machine", machine)
    with urllib.request.urlopen(req, timeout=timeout or TIMEOUT) as resp:
        raw = resp.read().decode("utf-8")
        return json.loads(raw) if raw.strip() else None


def request(machine, method, path, payload=None, timeout=None):
    last = None
    for base in BASES:
        try:
            return request_once(base, machine, method, path, payload, timeout)
        except urllib.error.HTTPError as exc:
            raw = exc.read().decode("utf-8", errors="replace")
            detail = raw
            try:
                body = json.loads(raw)
                if isinstance(body, dict):
                    detail = body.get("detail", body)
            except ValueError:
                pass
            if isinstance(detail, (dict, list)):
                detail = json.dumps(detail, ensure_ascii=False)
            raise ManagerError(f"{detail}（HTTP {exc.code}）")
        except urllib.error.URLError as exc:
            last = exc
    reason = getattr(last, "reason", last)
    raise ManagerError(
        f"连不上管理器 {' 或 '.join(BASES)}：{reason}。先在项目根目录执行 ./just_run.sh"
    )


def need(args, key, hint=""):
    value = args.get(key)
    if value in (None, ""):
        raise ManagerError(f"缺少参数 {key}。{hint}".strip())
    return value


def query(params):
    items = {key: value for key, value in params.items() if value not in (None, "")}
    return f"?{urllib.parse.urlencode(items)}" if items else ""


def tool_list_machines(args):
    return request(None, "GET", "/machines")


def tool_list_sessions(args):
    machine = need(args, "machine", "先调用 list_machines 取机器编号")
    params = {
        "limit": args.get("limit") or 50,
        "project": args.get("project"),
        "search": args.get("search"),
    }
    result = request(machine, "GET", f"/sessions{query(params)}")
    sessions = result.get("data") if isinstance(result, dict) else result
    rows = []
    for item in sessions or []:
        rows.append(
            {
                "id": item.get("id"),
                "title": item.get("title") or "未命名会话",
                "projectID": item.get("projectID"),
                "updated": (item.get("time") or {}).get("updated"),
                "outcome": item.get("outcome"),
                "model": (item.get("model") or {}).get("id"),
                "parentID": item.get("parentID"),
            }
        )
    return {"count": len(rows), "sessions": rows}


def tool_get_session(args):
    machine = need(args, "machine")
    session = need(args, "session_id")
    result = request(machine, "GET", f"/sessions/{session}")
    return result.get("data", result) if isinstance(result, dict) else result


def tool_get_messages(args):
    machine = need(args, "machine")
    session = need(args, "session_id")
    limit = args.get("limit") or 30
    result = request(machine, "GET", f"/sessions/{session}/messages{query({'limit': limit})}")
    messages = result.get("data") if isinstance(result, dict) else result
    rows = []
    for item in messages or []:
        texts = []
        tools = []
        for part in item.get("content") or []:
            if not isinstance(part, dict):
                continue
            if part.get("type") == "text":
                texts.append(part.get("text") or "")
            elif part.get("type") == "tool":
                state = part.get("state") or {}
                tools.append(
                    {
                        "tool": part.get("tool"),
                        "status": state.get("status"),
                        "title": state.get("title"),
                    }
                )
        rows.append(
            {
                "id": item.get("id"),
                "type": item.get("type"),
                "created": (item.get("time") or {}).get("created"),
                "text": item.get("text") or "\n".join(texts),
                "files": [f.get("name") for f in item.get("files") or [] if isinstance(f, dict)],
                "tools": tools,
                "error": item.get("error"),
            }
        )
    return {"count": len(rows), "messages": rows}


def tool_send_prompt(args):
    machine = need(args, "machine")
    session = need(args, "session_id")
    text = str(args.get("text") or "")
    if not text.strip():
        raise ManagerError("text 不能为空")
    payload = {"text": text}
    if args.get("delivery") in {"queue", "steer"}:
        payload["delivery"] = args["delivery"]
    return request(machine, "POST", f"/sessions/{session}/prompt", payload)


def tool_interrupt(args):
    machine = need(args, "machine")
    session = need(args, "session_id")
    return request(machine, "POST", f"/sessions/{session}/interrupt")


def tool_pending_requests(args):
    machine = need(args, "machine")
    session = need(args, "session_id")
    permissions = request(machine, "GET", f"/sessions/{session}/permissions")
    forms = request(machine, "GET", f"/sessions/{session}/forms")
    return {
        "permissions": permissions.get("data") if isinstance(permissions, dict) else permissions,
        "forms": forms.get("data") if isinstance(forms, dict) else forms,
    }


def tool_reply_permission(args):
    machine = need(args, "machine")
    session = need(args, "session_id")
    request_id = need(args, "request_id")
    decision = args.get("decision") or "once"
    if decision not in {"once", "always", "reject"}:
        raise ManagerError("decision 只能是 once、always、reject")
    return request(
        machine,
        "POST",
        f"/sessions/{session}/permissions/{request_id}/reply",
        {"decision": decision},
    )


def tool_reply_form(args):
    machine = need(args, "machine")
    session = need(args, "session_id")
    form_id = need(args, "form_id")
    answer = args.get("answer")
    if not isinstance(answer, dict):
        raise ManagerError("answer 必须是对象，键是字段名")
    return request(machine, "POST", f"/sessions/{session}/forms/{form_id}/reply", {"answer": answer})


def session_active(machine, session):
    result = request(machine, "GET", "/sessions/active")
    active = result.get("data") if isinstance(result, dict) else result
    if isinstance(active, dict):
        return session in active
    if isinstance(active, list):
        return any((item or {}).get("id") == session for item in active)
    return False


def tool_wait_session(args):
    machine = need(args, "machine")
    session = need(args, "session_id")
    timeout = min(max(int(args.get("timeout_seconds") or 60), 5), 300)
    start = time.time()
    before = tool_get_session({"machine": machine, "session_id": session})
    baseline = ((before.get("time") or {}).get("updated")) if isinstance(before, dict) else None
    grace = min(10, timeout / 2)
    seen_active = False
    while time.time() - start < timeout:
        active = session_active(machine, session)
        if active:
            seen_active = True
        elif seen_active:
            break
        elif time.time() - start >= grace:
            current = tool_get_session({"machine": machine, "session_id": session})
            updated = ((current.get("time") or {}).get("updated")) if isinstance(current, dict) else None
            if updated == baseline:
                return {"state": "idle", "note": "会话没有在执行"}
            break
        time.sleep(1)
    detail = tool_get_session({"machine": machine, "session_id": session})
    time_info = detail.get("time") if isinstance(detail, dict) else {}
    return {
        "state": "finished" if (seen_active or ((time_info or {}).get("updated") != baseline)) else "timeout",
        "outcome": detail.get("outcome") if isinstance(detail, dict) else None,
        "idle": (time_info or {}).get("idle"),
        "waited": round(time.time() - start, 1),
    }


MACHINE_ARG = {"type": "string", "description": "机器编号，来自 list_machines，例如 local 或 win10"}
SESSION_ARG = {"type": "string", "description": "会话编号，来自 list_sessions"}

TOOLS = [
    {
        "name": "list_machines",
        "description": "列出管理器里配置的所有机器，返回编号与名称。",
        "inputSchema": {"type": "object", "properties": {}},
    },
    {
        "name": "list_sessions",
        "description": "列出某台机器上的会话，可按项目或关键词过滤。",
        "inputSchema": {
            "type": "object",
            "properties": {
                "machine": MACHINE_ARG,
                "limit": {"type": "integer", "description": "返回条数，默认 50"},
                "project": {"type": "string", "description": "项目编号"},
                "search": {"type": "string", "description": "标题关键词"},
            },
            "required": ["machine"],
        },
    },
    {
        "name": "get_session",
        "description": "读取某台机器上一个会话的详情，含状态、模型、目录与耗时。",
        "inputSchema": {
            "type": "object",
            "properties": {"machine": MACHINE_ARG, "session_id": SESSION_ARG},
            "required": ["machine", "session_id"],
        },
    },
    {
        "name": "get_messages",
        "description": "读取会话最近的消息，文本、工具调用与错误都会返回，用于了解远端会话进度。",
        "inputSchema": {
            "type": "object",
            "properties": {
                "machine": MACHINE_ARG,
                "session_id": SESSION_ARG,
                "limit": {"type": "integer", "description": "返回条数，默认 30"},
            },
            "required": ["machine", "session_id"],
        },
    },
    {
        "name": "send_prompt",
        "description": "向远端会话发一条新指令并让那边的 opencode 执行。默认在当前回合插话，delivery 设为 queue 则排队。",
        "inputSchema": {
            "type": "object",
            "properties": {
                "machine": MACHINE_ARG,
                "session_id": SESSION_ARG,
                "text": {"type": "string", "description": "要发送的内容，只能是文字，不要带本机文件路径"},
                "delivery": {"type": "string", "enum": ["steer", "queue"], "description": "插话或排队"},
            },
            "required": ["machine", "session_id", "text"],
        },
    },
    {
        "name": "interrupt",
        "description": "中断远端会话正在进行的执行。",
        "inputSchema": {
            "type": "object",
            "properties": {"machine": MACHINE_ARG, "session_id": SESSION_ARG},
            "required": ["machine", "session_id"],
        },
    },
    {
        "name": "wait_session",
        "description": "等远端会话这一轮执行结束，返回结束状态与耗时。",
        "inputSchema": {
            "type": "object",
            "properties": {
                "machine": MACHINE_ARG,
                "session_id": SESSION_ARG,
                "timeout_seconds": {"type": "integer", "description": "最长等待秒数，默认 60，上限 300"},
            },
            "required": ["machine", "session_id"],
        },
    },
    {
        "name": "pending_requests",
        "description": "查看远端会话等待处理的授权请求与表单，驱动远端前先确认没有卡住的授权。",
        "inputSchema": {
            "type": "object",
            "properties": {"machine": MACHINE_ARG, "session_id": SESSION_ARG},
            "required": ["machine", "session_id"],
        },
    },
    {
        "name": "reply_permission",
        "description": "回复远端会话的授权请求。默认只允许一次，decision 设为 always 才长期放行。",
        "inputSchema": {
            "type": "object",
            "properties": {
                "machine": MACHINE_ARG,
                "session_id": SESSION_ARG,
                "request_id": {"type": "string", "description": "授权请求编号"},
                "decision": {"type": "string", "enum": ["once", "always", "reject"]},
            },
            "required": ["machine", "session_id", "request_id"],
        },
    },
    {
        "name": "reply_form",
        "description": "提交远端会话的表单，answer 的键是表单字段名。",
        "inputSchema": {
            "type": "object",
            "properties": {
                "machine": MACHINE_ARG,
                "session_id": SESSION_ARG,
                "form_id": {"type": "string", "description": "表单编号"},
                "answer": {"type": "object", "description": "字段名到值的映射"},
            },
            "required": ["machine", "session_id", "form_id", "answer"],
        },
    },
]

HANDLERS = {
    "list_machines": tool_list_machines,
    "list_sessions": tool_list_sessions,
    "get_session": tool_get_session,
    "get_messages": tool_get_messages,
    "send_prompt": tool_send_prompt,
    "interrupt": tool_interrupt,
    "wait_session": tool_wait_session,
    "pending_requests": tool_pending_requests,
    "reply_permission": tool_reply_permission,
    "reply_form": tool_reply_form,
}


def call_tool(name, args):
    handler = HANDLERS.get(name)
    if not handler:
        raise ManagerError(f"没有这个工具：{name}")
    return handler(args if isinstance(args, dict) else {})


def send(message):
    sys.stdout.write(json.dumps(message, ensure_ascii=False) + "\n")
    sys.stdout.flush()


def reply(mid, result):
    send({"jsonrpc": "2.0", "id": mid, "result": result})


def reply_error(mid, code, message):
    send({"jsonrpc": "2.0", "id": mid, "error": {"code": code, "message": message}})


def serve():
    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        try:
            message = json.loads(line)
        except ValueError:
            continue
        method = message.get("method")
        mid = message.get("id")
        params = message.get("params") or {}
        if method == "initialize":
            reply(
                mid,
                {
                    "protocolVersion": params.get("protocolVersion") or "2024-11-05",
                    "capabilities": {"tools": {}},
                    "serverInfo": SERVER_INFO,
                },
            )
        elif method == "notifications/initialized":
            continue
        elif method == "tools/list":
            reply(mid, {"tools": TOOLS})
        elif method == "tools/call":
            name = params.get("name")
            try:
                result = call_tool(name, params.get("arguments") or {})
                text = json.dumps(result, ensure_ascii=False, indent=2)
                reply(mid, {"content": [{"type": "text", "text": text}]})
            except ManagerError as exc:
                reply(mid, {"content": [{"type": "text", "text": str(exc)}], "isError": True})
            except Exception as exc:  # noqa: BLE001
                reply(
                    mid,
                    {"content": [{"type": "text", "text": f"调用失败：{exc}"}], "isError": True},
                )
        elif method == "ping":
            reply(mid, {})
        elif mid is not None:
            reply_error(mid, -32601, f"不支持的方法：{method}")


def main(argv):
    if "--list" in argv:
        for tool in TOOLS:
            print(tool["name"], "-", tool["description"])
        return 0
    if "--tool" in argv:
        index = argv.index("--tool")
        name = argv[index + 1] if len(argv) > index + 1 else ""
        raw = argv[index + 2] if len(argv) > index + 2 else "{}"
        try:
            result = call_tool(name, json.loads(raw))
        except ManagerError as exc:
            print(str(exc), file=sys.stderr)
            return 1
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 0
    serve()
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
