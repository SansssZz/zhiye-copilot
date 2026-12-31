#!/bin/sh
set -eu
cd "$(dirname "$0")"
node node_modules/typescript/bin/tsc
node_modules/.bin/esbuild main.tsx --bundle --minify --outfile=../site/workspace.js --legal-comments=eof
