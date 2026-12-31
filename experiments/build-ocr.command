#!/bin/zsh
set -eu
cd "$(dirname "$0")/.."
mkdir -p data/tools
swiftc -module-cache-path data/tools/swiftcache experiments/recognize.swift -o data/tools/recognize
