#!/bin/zsh
set -eu
cd "$(dirname "$0")"
if [[ ! -x .venv/bin/python ]]; then
  echo "请先按 README 完成基础依赖安装。"
  exit 1
fi
export HF_HUB_OFFLINE=1
echo "启动后访问 http://127.0.0.1:${ZHIYE_PORT:-8767} ，停止按 Control+C。"
exec .venv/bin/python app.py
