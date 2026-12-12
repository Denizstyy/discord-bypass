#!/usr/bin/env bash
# Sistem modunu GitHub'daki son sürüme kendiliğinden günceller (root, zamanlayıcıyla çalışır).
# Böylece bir kere kurulduktan sonra şifre sormadan güncel kalır.
set -e
REPO="https://github.com/Denizstyy/discord-bypass.git"
DEST="/opt/discord-erisim"
SRC="$DEST/kaynak"

command -v git >/dev/null || exit 0
if [ -d "$SRC/.git" ]; then
    git -C "$SRC" fetch -q --depth 1 origin main
    git -C "$SRC" reset -q --hard FETCH_HEAD
else
    rm -rf "$SRC"
    git clone -q --depth 1 "$REPO" "$SRC"
fi

for f in discord_bypass.py discord_sistem.py sistem_kur.sh sistem_guncelle.sh; do
    if ! cmp -s "$SRC/$f" "$DEST/$f"; then
        echo "Yeni sürüm bulundu, sistem modu güncelleniyor."
        exec bash "$SRC/sistem_kur.sh" --yenile
    fi
done
echo "Sistem modu güncel."
