#!/bin/sh
set -eu
cd "$(dirname "$0")"
node node_modules/typescript/bin/tsc
node node_modules/esbuild/bin/esbuild main.tsx --bundle --minify --outfile=dist/workspace.js --legal-comments=eof
