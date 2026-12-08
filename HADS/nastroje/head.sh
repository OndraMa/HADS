#!/bin/sh
# HADS (novy zaklad) 0.2.1 - instalator mistni aplikace pro Home Assistant OS
# Pouziti: bash /cesta/HADS_new_install_0.2.1.sh   (parametr --install je volitelny)
set -e
DEST="${HADS_ADDONS_DIR:-/addons}"
if [ ! -d "$DEST" ]; then
  echo "CHYBA: slozka $DEST neexistuje. Pouzij aplikaci Terminal & SSH (ne Advanced SSH s vypnutym pristupem k /addons)."
  exit 1
fi
if [ -d "$DEST/hads_new" ]; then
  echo "Nahrazuji stavajici $DEST/hads_new"
  rm -rf "$DEST/hads_new"
fi
LINE=$(awk '/^__PAYLOAD__$/{print NR+1; exit 0;}' "$0")
tail -n +"$LINE" "$0" | base64 -d | tar -xzf - -C "$DEST"
if [ ! -f "$DEST/hads_new/config.yaml" ] || [ ! -f "$DEST/hads_new/Dockerfile" ]; then
  echo "CHYBA: rozbaleni selhalo."; exit 1
fi
echo "Hotovo: $DEST/hads_new (config.yaml, Dockerfile, app/)"
if command -v ha >/dev/null 2>&1; then
  ha store reload >/dev/null 2>&1 && echo "Obchod s aplikacemi obnoven." || echo "Obnov obchod rucne."
fi
echo
echo "Dalsi krok v Home Assistantu:"
echo " Nastaveni > Aplikace > Obchod s aplikacemi > menu (tri tecky) > Zkontrolovat aktualizace"
echo " Pak v sekci 'Mistni aplikace' najdes 'HADS (novy zaklad)' 0.2.1, nainstaluj a spust."
exit 0
__PAYLOAD__
