#!/bin/sh
# Sestavi instalator HADS z adresare ../hads_new.  Pouziti: sh nastroje/build.sh [vystupni_adresar]
# Verze se bere z hads_new/config.yaml. Testy a cache se do balicku nedavaji.
set -e
HERE=$(cd "$(dirname "$0")" && pwd)
ROOT=$(cd "$HERE/.." && pwd)
OUT=${1:-$ROOT/KE_STAZENI}
mkdir -p "$OUT"
V=$(sed -n 's/^version: "\(.*\)"/\1/p' "$ROOT/hads_new/config.yaml")
[ -n "$V" ] || { echo "verze v config.yaml nenalezena"; exit 1; }
TMP=$(mktemp -d)
tar -C "$ROOT" --exclude=tests --exclude=__pycache__ --exclude=.pytest_cache -czf "$TMP/payload.tgz" hads_new
O="$OUT/HADS_install_$V.sh"
sed "s/0\.2\.1/$V/g; s/HADS (novy zaklad)/HADS/g" "$HERE/head.sh" > "$O"
base64 "$TMP/payload.tgz" >> "$O"
chmod +x "$O"
rm -rf "$TMP"
# zkouska instalace do docasne slozky
T=$(mktemp -d); HADS_ADDONS_DIR=$T sh "$O" --install >/dev/null
grep -q "version: \"$V\"" "$T/hads_new/config.yaml" && echo "OK: $O" || { echo "instalace selhala"; exit 1; }
rm -rf "$T"
