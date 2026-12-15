#!/bin/zsh
set -eu
cd "$(dirname "$0")"
export KB_M3=1 KB_REWRITE=1 KB_RERANK=data/cross KB_PORT=8773
echo "知页 Pro · http://127.0.0.1:8773 · 首次需下载模型，按 Control+C 关闭"
exec .venv/bin/python stack.py
