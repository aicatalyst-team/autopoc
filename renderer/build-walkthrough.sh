#!/bin/bash
set -eu
cd "$(dirname "$0")"
stage=$(mktemp -d ./opening-XXXXXXXX)
trap 'rm -rf "$stage"' EXIT
cp -R walkthrough/. "$stage/"
mkdir -p "$stage/vendor" "$stage/public/brand"
cp components/redhat-theme.ts "$stage/components/"
cp -R vendor/topoloop "$stage/vendor/"
cp vendor/topoloop/LICENSE "$stage/public/topoloop-LICENSE.txt"
cp vendor/topoloop/src/fonts/OFL.txt "$stage/public/topoloop-OFL.txt"
cp -R assets/redhat/fonts assets/redhat/logos "$stage/public/brand/"
(cd "$stage" && ../node_modules/.bin/slidev build slides.md --out ../walkthrough-dist)
