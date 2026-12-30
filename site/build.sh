#!/bin/sh
# Setzt die Webseite zusammen: site/build.sh <Zielordner>
# Bilder, Icon und Schrift kommen aus dem Repo, damit sie nicht doppelt darin liegen.
set -eu
out=${1:?Zielordner fehlt}
root=$(cd "$(dirname "$0")/.." && pwd)
mkdir -p "$out/screenshots" "$out/fonts"
cp "$root/site/index.html" "$out/"
cp "$root/docs/screenshots/"*.png "$out/screenshots/"
cp "$root/assets/icon.svg" "$out/"
cp "$root/assets/fonts/cinzel/Cinzel.ttf" "$root/assets/fonts/cinzel/OFL.txt" "$out/fonts/"
