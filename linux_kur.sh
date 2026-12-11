#!/usr/bin/env bash
# "Discord Erişim" uygulamasını Linux uygulama menüsüne ekler.
#   ./linux_kur.sh          -> kur
#   ./linux_kur.sh --kaldir -> kaldır
set -e
DIR="$(cd "$(dirname "$0")" && pwd)"
APPS="$HOME/.local/share/applications"
DESKTOP="$APPS/discord-erisim.desktop"

if [ "$1" = "--kaldir" ]; then
    rm -f "$DESKTOP" "$HOME/Masaüstü/discord-erisim.desktop" "$HOME/Desktop/discord-erisim.desktop"
    command -v update-desktop-database >/dev/null && update-desktop-database "$APPS" 2>/dev/null || true
    echo "Discord Erişim menüden kaldırıldı."
    exit 0
fi

if ! command -v python3 >/dev/null; then
    echo "python3 bulunamadı. Kurun: sudo apt install python3"
    exit 1
fi

# Simge: kurulu Discord'un simgesini kullan, yoksa genel bir simge
ICON="internet-chat"
if command -v flatpak >/dev/null && flatpak info com.discordapp.Discord >/dev/null 2>&1; then
    ICON="com.discordapp.Discord"
elif [ -e /usr/share/pixmaps/discord.png ] || [ -e /usr/share/icons/hicolor/256x256/apps/discord.png ]; then
    ICON="discord"
elif [ -e /snap/discord/current/meta/gui/icon.png ]; then
    ICON="/snap/discord/current/meta/gui/icon.png"
fi

mkdir -p "$APPS"
cat > "$DESKTOP" <<EOF
[Desktop Entry]
Type=Application
Name=Discord Erişim
GenericName=Discord (engelsiz)
Comment=Discord'u DNS ve DPI engelini aşarak açar
Exec=python3 "$DIR/discord_bypass.py" --app
Icon=$ICON
Terminal=false
Categories=Network;InstantMessaging;Chat;
Keywords=discord;erisim;engel;proxy;
StartupNotify=true
EOF
chmod +x "$DESKTOP"
command -v update-desktop-database >/dev/null && update-desktop-database "$APPS" 2>/dev/null || true

# İsteğe bağlı masaüstü kısayolu
for D in "$HOME/Masaüstü" "$HOME/Desktop"; do
    if [ -d "$D" ]; then
        cp "$DESKTOP" "$D/"
        chmod +x "$D/discord-erisim.desktop"
        command -v gio >/dev/null && gio set "$D/discord-erisim.desktop" metadata::trusted true 2>/dev/null || true
        break
    fi
done

echo "Kuruldu! Uygulama menüsünde 'Discord Erişim' olarak bulabilirsiniz."
echo "Kaldırmak için: $DIR/linux_kur.sh --kaldir"
