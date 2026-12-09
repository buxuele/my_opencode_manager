import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "mcp_remote.py"


def run_list():
    result = subprocess.run(
        [sys.executable, str(SCRIPT), "--list"], capture_output=True, text=True, timeout=30
    )
    assert result.returncode == 0, result.stderr
    return [line.split(" - ")[0] for line in result.stdout.strip().splitlines() if line]


def handshake():
    proc = subprocess.Popen(
        [sys.executable, str(SCRIPT)],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )
    messages = [
        {
            "jsonrpc": "2.0",
            "id": 1,
            "method": "initialize",
            "params": {"protocolVersion": "2024-11-05", "capabilities": {}, "clientInfo": {"name": "test"}},
        },
        {"jsonrpc": "2.0", "method": "notifications/initialized"},
        {"jsonrpc": "2.0", "id": 2, "method": "tools/list"},
    ]
    out, _ = proc.communicate("\n".join(json.dumps(item) for item in messages) + "\n", timeout=30)
    replies = [json.loads(line) for line in out.strip().splitlines() if line.strip()]
    return replies


def main():
    names = run_list()
    assert len(names) == 10, names
    for required in ("list_machines", "list_sessions", "get_messages", "send_prompt", "wait_session"):
        assert required in names, required
    print("通过 工具清单", len(names))

    replies = handshake()
    init = next(item for item in replies if item.get("id") == 1)
    assert init["result"]["serverInfo"]["name"] == "opencode-machines"
    assert "tools" in init["result"]["capabilities"]
    print("通过 握手", init["result"]["protocolVersion"])

    listing = next(item for item in replies if item.get("id") == 2)
    tools = listing["result"]["tools"]
    assert len(tools) == 10
    assert all(tool["inputSchema"]["type"] == "object" for tool in tools)
    print("通过 工具结构", len(tools))


if __name__ == "__main__":
    main()
