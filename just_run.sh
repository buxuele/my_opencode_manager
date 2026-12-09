#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"

pick_port() {
  python3 - <<'PY'
import socket

for port in range(7860, 7871):
    probe = socket.socket()
    probe.settimeout(0.2)
    try:
        probe.connect(("127.0.0.1", port))
    except OSError:
        probe.close()
    else:
        probe.close()
        print(port)
        raise SystemExit(0)

    listener = socket.socket()
    try:
        listener.bind(("127.0.0.1", port))
    except OSError:
        listener.close()
        continue
    listener.close()
    print(port)
    raise SystemExit(0)

raise SystemExit(1)
PY
}

FOUND_PID=""
FOUND_CMD=""

detect_port() {
  local port="$1" pid cwd cmd
  pid="$(lsof -nP -iTCP:${port} -sTCP:LISTEN -t 2>/dev/null | head -1 || true)"
  if [ -z "${pid}" ]; then
    return 1
  fi
  cwd="$(lsof -a -p "${pid}" -d cwd -Fn 2>/dev/null | sed -n 's/^n//p')"
  cmd="$(ps -p "${pid}" -o command= 2>/dev/null || true)"
  FOUND_PID="${pid}"
  FOUND_CMD="${cmd}"
  if [ "${cwd}" = "$(pwd -P)" ] && [[ "${cmd}" == *"uvicorn server:app"* ]]; then
    return 0
  fi
  return 2
}

if [ -z "${PORT:-}" ]; then
  for candidate in $(seq 7860 7870); do
    if detect_port "${candidate}"; then
      PORT="${candidate}"
      break
    fi
  done
fi

if [ -z "${PORT:-}" ]; then
  for candidate in $(seq 9080 9089); do
    if detect_port "${candidate}"; then
      echo "发现旧的 9080 端口实例（进程 ${FOUND_PID}），先停掉再按 7860 启动。"
      kill "${FOUND_PID}" 2>/dev/null || true
      for _ in $(seq 1 20); do
        lsof -nP -iTCP:${candidate} -sTCP:LISTEN -t >/dev/null 2>&1 || break
        sleep 0.2
      done
      FOUND_PID=""
      break
    fi
  done
fi

if [ -z "${PORT:-}" ]; then
  if ! command -v python3 >/dev/null 2>&1; then
    echo "没有找到 Python 3，请先安装 Python 3 后重试。"
    exit 1
  fi
  if ! PORT="$(pick_port)"; then
    echo "7860 到 7870 都无法绑定，请先检查系统保留端口段。"
    exit 1
  fi
fi

URL="http://127.0.0.1:${PORT}/"
VENV=".venv"
STAMP="${VENV}/.requirements.sha"

printf '\033]0;opencode_manager:%s\007' "${PORT}"

detect_instance() {
  detect_port "${PORT}"
}

open_page() {
  if [ -n "${OCM_NO_OPEN:-}" ]; then
    return 0
  fi
  open "${URL}" 2>/dev/null || echo "自动打开失败，请手动访问 ${URL}"
}

handle_busy() {
  detect_instance && DETECTED=0 || DETECTED=$?
  if [ "${DETECTED}" -eq 0 ]; then
    local pid_tty
    pid_tty="$(ps -o tty= -p "${FOUND_PID}" 2>/dev/null | tr -d ' ' || true)"
    if [ -z "${pid_tty}" ] || [ "${pid_tty}" = "??" ]; then
      pid_tty="无终端"
    fi
    echo "发现本项目旧实例（进程 ${FOUND_PID}，${pid_tty}），先停掉再起新的，保证跑最新代码。"
    kill "${FOUND_PID}" 2>/dev/null || true
    for _ in $(seq 1 30); do
      if ! lsof -nP -iTCP:${PORT} -sTCP:LISTEN -t >/dev/null 2>&1; then
        break
      fi
      sleep 0.2
    done
    if lsof -nP -iTCP:${PORT} -sTCP:LISTEN -t >/dev/null 2>&1; then
      echo "旧实例没有退出，端口 ${PORT} 仍被占用，请手动处理。"
      exit 1
    fi
    return 0
  fi
  if [ "${DETECTED}" -eq 2 ]; then
    echo "端口 ${PORT} 被其他程序占用，占用者："
    lsof -nP -iTCP:${PORT} -sTCP:LISTEN
    exit 1
  fi
}

handle_busy

if ! python3 ensure_opencode.py; then
  echo "opencode 后台服务没有就绪，已停止启动。"
  exit 1
fi

if [ ! -x "${VENV}/bin/python" ]; then
  echo "正在创建虚拟环境。"
  python3 -m venv "${VENV}"
fi

REQ_HASH="$(shasum -a 256 requirements.txt | awk '{print $1}')"
STAMP_HASH=""
if [ -f "${STAMP}" ]; then
  STAMP_HASH="$(cat "${STAMP}")"
fi
if [ "${STAMP_HASH}" != "${REQ_HASH}" ]; then
  echo "正在安装后端依赖。"
  if ! "${VENV}/bin/python" -m pip install -q -r requirements.txt; then
    echo "默认源安装失败，改用清华镜像重试。"
    "${VENV}/bin/python" -m pip install -q -r requirements.txt -i https://pypi.tuna.tsinghua.edu.cn/simple
  fi
  printf '%s' "${REQ_HASH}" >"${STAMP}"
fi

if [ ! -d web/node_modules ]; then
  if ! command -v npm >/dev/null 2>&1; then
    echo "没有找到 npm，请先安装 Node.js 后重试。"
    exit 1
  fi
  echo "正在安装前端依赖。"
  (cd web && npm install --no-audit --no-fund)
fi

if [ ! -f dist/index.html ] || [ -n "$(find web/src web/index.html -newer dist/index.html -print -quit 2>/dev/null)" ]; then
  echo "正在构建前端。"
  (cd web && npm run build)
fi

handle_busy

echo "opencode 管理界面准备就绪：${URL}"
echo "终端标题为 opencode_manager:${PORT}，服务就绪后会打开页面，按 Ctrl+C 停止。"
(
  for _ in $(seq 1 60); do
    if curl -fsS -o /dev/null "${URL}" 2>/dev/null; then
      open_page
      exit 0
    fi
    sleep 0.5
  done
  echo "服务在 30 秒内没有就绪，未自动打开页面。" >&2
) &

exec "${VENV}/bin/python" -m uvicorn server:app --host 127.0.0.1 --port "${PORT}"
