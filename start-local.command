#!/bin/zsh
set -eu
cd "$(dirname "$0")"
export ZHIYE_LOCAL=1
exec ./start.command
