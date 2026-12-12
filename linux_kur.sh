#!/usr/bin/env bash
# "Discord Erişim" uygulamasını Linux uygulama menüsüne ekler.
#   ./linux_kur.sh          -> kur
#   ./linux_kur.sh --kaldir -> kaldır
set -e
DIR="$(cd "$(dirname "$0")" && pwd)"
APPS="$HOME/.local/share/applications"
DESKTOP="$APPS/discord-erisim.desktop"

if [ "$1" = "--kaldir" ]; then
    pkill -f discord_erisim_tray.py 2>/dev/null || true
    rm -f "$HOME/.config/autostart/discord-erisim-panel.desktop"
    rm -f "$DESKTOP" "$HOME/Masaüstü/discord-erisim.desktop" "$HOME/Desktop/discord-erisim.desktop"
    rm -f "$HOME/.local/share/icons/hicolor/256x256/apps/discord-erisim.png" \
          "$HOME/.local/share/icons/hicolor/scalable/apps/discord-erisim.svg"
    command -v update-desktop-database >/dev/null && update-desktop-database "$APPS" 2>/dev/null || true
    echo "Discord Erişim menüden kaldırıldı."
    exit 0
fi

if ! command -v python3 >/dev/null; then
    echo "python3 bulunamadı. Kurun: sudo apt install python3"
    exit 1
fi

# Arayüz için tkinter gerekli
if ! python3 -c "import tkinter" 2>/dev/null; then
    echo "Arayüz için python3-tk gerekiyor, kuruluyor (şifreniz istenebilir)..."
    if command -v apt >/dev/null; then sudo apt install -y python3-tk
    elif command -v dnf >/dev/null; then sudo dnf install -y python3-tkinter
    elif command -v pacman >/dev/null; then sudo pacman -S --noconfirm tk
    elif command -v zypper >/dev/null; then sudo zypper install -y python3-tk
    fi
    if ! python3 -c "import tkinter" 2>/dev/null; then
        echo "python3-tk kurulamadı. Elle kurun, sonra bu betiği tekrar çalıştırın."
        exit 1
    fi
fi

# Simge: Android uygulamasıyla aynı logo
ICON_DIR="$HOME/.local/share/icons/hicolor"
mkdir -p "$ICON_DIR/256x256/apps" "$ICON_DIR/scalable/apps"
cp "$DIR/icons/discord-erisim.png" "$ICON_DIR/256x256/apps/discord-erisim.png"
cp "$DIR/icons/discord-erisim.svg" "$ICON_DIR/scalable/apps/discord-erisim.svg"
command -v gtk-update-icon-cache >/dev/null && gtk-update-icon-cache -f -t "$ICON_DIR" >/dev/null 2>&1 || true
ICON="$ICON_DIR/256x256/apps/discord-erisim.png"

mkdir -p "$APPS"
cat > "$DESKTOP" <<EOF
[Desktop Entry]
Type=Application
Name=Discord Erişim
GenericName=Discord (engelsiz)
Comment=Discord'u DNS ve DPI engelini aşarak açar
Exec=python3 "$DIR/discord_erisim_gui.py"
Icon=$ICON
Terminal=false
Categories=Network;InstantMessaging;Chat;
Keywords=discord;erisim;engel;proxy;
StartupNotify=true
StartupWMClass=Discord-erisim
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

# Üst çubuk (panel) simgesi: GTK ve AppIndicator gerekir
if ! python3 -c "import gi; gi.require_version('Gtk','3.0'); from gi.repository import Gtk" 2>/dev/null \
   || ! python3 -c "import gi; gi.require_version('AyatanaAppIndicator3','0.1')" 2>/dev/null; then
    echo "Üst çubuk simgesi için gerekli paketler kuruluyor (şifreniz istenebilir)..."
    if command -v apt >/dev/null; then sudo apt install -y python3-gi gir1.2-gtk-3.0 gir1.2-ayatanaappindicator3-0.1 || true
    elif command -v dnf >/dev/null; then sudo dnf install -y python3-gobject gtk3 libayatana-appindicator-gtk3 || true
    elif command -v pacman >/dev/null; then sudo pacman -S --noconfirm python-gobject gtk3 libayatana-appindicator || true
    fi
fi
if python3 -c "import gi; gi.require_version('Gtk','3.0'); from gi.repository import Gtk" 2>/dev/null; then
    setsid python3 "$DIR/discord_erisim_tray.py" >/dev/null 2>&1 < /dev/null &
    echo "Üst çubuğa Discord Erişim simgesi eklendi (oturum açılınca kendiliğinden gelir)."
fi

echo "Kuruldu! Uygulama menüsünde 'Discord Erişim' olarak bulabilirsiniz."
echo "Kaldırmak için: $DIR/linux_kur.sh --kaldir"
