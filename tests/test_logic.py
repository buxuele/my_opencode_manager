import asyncio
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import server


def test_machine_routes_order():
    cfg = {"id": "unit-test-none", "url": "http://a", "routes": ["http://a", "http://b"]}
    assert server.machine_routes(cfg) == ["http://a", "http://b"]
    print("通过 路由顺序")


def test_scan_ports():
    cfg = {"url": "http://a:28894", "routes": ["http://a:28894"], "ports": [5000, 28894]}
    ports = server.scan_ports(cfg)
    assert ports[0] == 28894 and 5000 in ports and 4096 in ports
    assert len(ports) == len(set(ports))
    print("通过 扫描端口", ports)


def test_dictation_returns_immediately():
    server.DICTATION.update({"seq": 7, "text": "x", "final": True})
    start = time.monotonic()
    data = asyncio.run(server.dictation_get(probe=1, seq=6))
    assert data["seq"] == 7
    assert time.monotonic() - start < 1
    print("通过 听写 seq 不同立即返回")


if __name__ == "__main__":
    test_machine_routes_order()
    test_scan_ports()
    test_dictation_returns_immediately()
