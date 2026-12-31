#!/bin/zsh
cd "$(dirname "$0")" || exit 1
folder="outputs/review"
if [[ -f "$folder/intent.xlsx" ]]; then
  open "$folder"
else
  echo "未找到标注表，请在项目根目录运行 python -m annotations.export 新建空表。"
  read -r "?按回车退出"
  exit 1
fi
