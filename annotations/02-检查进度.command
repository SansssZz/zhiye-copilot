#!/bin/zsh
cd "$(dirname "$0")/.." || exit 1
export ZHIYE_REVEAL=1 PYTHONDONTWRITEBYTECODE=1
if [[ -x .venv/bin/python ]]; then
  interpreter=".venv/bin/python"
else
  interpreter="python3"
fi
"$interpreter" -m annotations.validate
result=$?
if [[ -t 0 ]]; then
  read -r "?按回车退出"
fi
exit "$result"
