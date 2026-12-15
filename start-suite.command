#!/bin/zsh
set -eu
cd "$(dirname "$0")"
echo "知页 · http://127.0.0.1:8768 · 启动后复制本窗口的令牌，按 Control+C 关闭"
exec .venv/bin/python stack.py
