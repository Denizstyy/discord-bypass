#!/usr/bin/env bash
# Sistem genelinde (VPN gibi) engel aşmayı kurar. Bilgisayar açılınca kendiliğinden başlar;
# Discord, Roblox (Sober), tarayıcılar... hiçbir ayar gerekmeden engelsiz çalışır.
#
#   sudo bash sistem_kur.sh            -> kur / güncelle ve aç
#   sudo bash sistem_kur.sh --kapat    -> kapat (kurulu kalır)
#   sudo bash sistem_kur.sh --ac       -> yeniden aç
#   sudo bash sistem_kur.sh --kaldir   -> tamamen kaldır
#   sudo bash sistem_kur.sh --yenile   -> dosyaları yenile, açık/kapalı durumunu değiştirme
#   sudo bash sistem_kur.sh --reklam acik|kapali -> reklam engelleyici (varsayılan: açık)
#
# Kurulumdan sonra sistem modu GitHub'dan kendiliğinden güncellenir (sistem_guncelle.sh,
# 6 saatte bir); tekrar kurmak ya da şifre girmek gerekmez.
#   sudo bash sistem_kur.sh --mod hepsi  -> engelli tüm siteler (varsayılan)
#   sudo bash sistem_kur.sh --mod liste  -> yalnızca Discord, Roblox ve alanlar.txt
set -e
SRC="$(cd "$(dirname "$0")" && pwd)"
DEST="/opt/discord-erisim"
UNIT="/etc/systemd/system/discord-erisim.service"
UPD_SERVICE="/etc/systemd/system/discord-erisim-guncelle.service"
UPD_TIMER="/etc/systemd/system/discord-erisim-guncelle.timer"
POLKIT_RULE="/etc/polkit-1/rules.d/50-discord-erisim.rules"
CONF_DIR="/etc/discord-erisim"

if [ "$(id -u)" -ne 0 ]; then
    exec sudo bash "$0" "$@"
fi

MODE_ARG=""
YENILE=0
case "$1" in
    --yenile)
        YENILE=1 ;;
    --ile-mod)
        # Kurulumla birlikte mod seç (arayüz kullanır)
        case "$2" in hepsi|liste) MODE_ARG="$2" ;; *) echo "Kullanım: --ile-mod hepsi|liste"; exit 1 ;; esac ;;
    --kapat)
        systemctl disable --now discord-erisim
        echo "Sistem genelinde engel aşma kapatıldı."
        exit 0 ;;
    --ac)
        systemctl enable --now discord-erisim
        echo "Sistem genelinde engel aşma açıldı."
        exit 0 ;;
    --mod)
        case "$2" in hepsi|liste) ;; *) echo "Kullanım: --mod hepsi|liste"; exit 1 ;; esac
        install -d "$CONF_DIR"
        echo "$2" > "$CONF_DIR/mod"
        if systemctl is-enabled --quiet discord-erisim 2>/dev/null; then
            systemctl restart discord-erisim
        fi
        if [ "$2" = hepsi ]; then echo "Mod: engelli tüm siteler."
        else echo "Mod: yalnızca Discord, Roblox ve listedeki siteler."; fi
        exit 0 ;;
    --reklam)
        case "$2" in acik|kapali) ;; *) echo "Kullanım: --reklam acik|kapali"; exit 1 ;; esac
        install -d "$CONF_DIR"
        echo "$2" > "$CONF_DIR/reklam"
        if systemctl is-active --quiet discord-erisim; then
            systemctl restart discord-erisim
        fi
        if [ "$2" = acik ]; then echo "Reklam engelleyici açıldı."
        else echo "Reklam engelleyici kapatıldı."; fi
        exit 0 ;;
    --kaldir)
        systemctl disable --now discord-erisim discord-erisim-guncelle.timer 2>/dev/null || true
        rm -f "$UNIT" "$UPD_SERVICE" "$UPD_TIMER" "$POLKIT_RULE"
        systemctl daemon-reload
        if [ -f "$DEST/discord_sistem.py" ]; then
            /usr/bin/python3 "$DEST/discord_sistem.py" --temizle || true
        fi
        rm -rf "$DEST" /var/lib/discord-erisim
        echo "Sistem genelinde engel aşma kaldırıldı. ($CONF_DIR/alanlar.txt bırakıldı.)"
        exit 0 ;;
esac

if ! command -v systemctl >/dev/null; then
    echo "Bu mod systemd gerektirir."
    exit 1
fi

if ! command -v nft >/dev/null; then
    echo "nftables kuruluyor..."
    if command -v apt >/dev/null; then apt install -y nftables
    elif command -v dnf >/dev/null; then dnf install -y nftables
    elif command -v pacman >/dev/null; then pacman -S --noconfirm nftables
    elif command -v zypper >/dev/null; then zypper install -y nftables
    fi
    command -v nft >/dev/null || { echo "nftables kurulamadı."; exit 1; }
fi

install -d "$DEST"
install -m 644 "$SRC/discord_bypass.py" "$SRC/discord_sistem.py" \
    "$SRC/sistem_kur.sh" "$SRC/sistem_guncelle.sh" "$DEST/"

# Kendiliğinden güncelleme git ister
if ! command -v git >/dev/null; then
    if command -v apt >/dev/null; then apt install -y git || true
    elif command -v dnf >/dev/null; then dnf install -y git || true
    elif command -v pacman >/dev/null; then pacman -S --noconfirm git || true
    elif command -v zypper >/dev/null; then zypper install -y git || true
    fi
fi

install -d "$CONF_DIR"
if [ -n "$MODE_ARG" ]; then echo "$MODE_ARG" > "$CONF_DIR/mod"
elif [ ! -f "$CONF_DIR/mod" ]; then echo hepsi > "$CONF_DIR/mod"; fi
[ -f "$CONF_DIR/reklam" ] || echo acik > "$CONF_DIR/reklam"
install -d /var/lib/discord-erisim
if [ ! -f "$CONF_DIR/alanlar.txt" ]; then
    cat > "$CONF_DIR/alanlar.txt" <<'EOF'
# "liste" modunda engeli aşılacak ek alan adları (her satıra bir tane; alt alan adları dahil).
# "hepsi" modunda (varsayılan) bütün siteler zaten kapsanır.
# Discord ve Roblox zaten varsayılan olarak ekli. Değiştirdikten sonra:
#   sudo systemctl restart discord-erisim
EOF
fi

cat > "$UNIT" <<EOF
[Unit]
Description=Discord Erişim (sistem genelinde engel aşma)
After=network-online.target
Wants=network-online.target

[Service]
ExecStart=/usr/bin/python3 $DEST/discord_sistem.py
# Ne olursa olsun kurallar kalkar; böylece hizmet çökerse internet kesilmez
ExecStopPost=/usr/bin/python3 $DEST/discord_sistem.py --temizle
Restart=always
RestartSec=3

[Install]
WantedBy=multi-user.target
EOF

cat > "$UPD_SERVICE" <<EOF
[Unit]
Description=Discord Erişim sistem modunu güncelle
After=network-online.target discord-erisim.service
Wants=network-online.target

[Service]
Type=oneshot
ExecStart=/bin/bash $DEST/sistem_guncelle.sh
EOF

cat > "$UPD_TIMER" <<EOF
[Unit]
Description=Discord Erişim sistem modunu 6 saatte bir güncelle

[Timer]
OnBootSec=3min
OnUnitActiveSec=6h
RandomizedDelaySec=10min

[Install]
WantedBy=timers.target
EOF

# Yönetici grubundaki, ekran başındaki kullanıcı engel aşmayı şifresiz açıp kapatabilsin
# (yalnızca bu hizmet için başlat/durdur; başka hiçbir şeye izin verilmez)
if [ -d /etc/polkit-1/rules.d ] || [ -d /usr/share/polkit-1/rules.d ]; then
    install -d -m 755 /etc/polkit-1/rules.d
    cat > "$POLKIT_RULE" <<'EOF'
polkit.addRule(function(action, subject) {
    if (action.id == "org.freedesktop.systemd1.manage-units" &&
        action.lookup("unit") == "discord-erisim.service" &&
        subject.local && subject.active &&
        (subject.isInGroup("sudo") || subject.isInGroup("wheel") || subject.isInGroup("admin"))) {
        var verb = action.lookup("verb");
        if (verb == "start" || verb == "stop" || verb == "restart") {
            return polkit.Result.YES;
        }
    }
});
EOF
    chmod 644 "$POLKIT_RULE"
fi

systemctl daemon-reload
systemctl enable --now discord-erisim-guncelle.timer >/dev/null 2>&1 || true

if [ "$YENILE" = 1 ]; then
    # Açık/kapalı durumuna dokunma; açıksa yeni sürümle yeniden başlat
    if systemctl is-active --quiet discord-erisim; then
        systemctl restart discord-erisim
    fi
    echo "Sistem modu güncellendi."
    exit 0
fi

systemctl enable discord-erisim >/dev/null 2>&1
systemctl restart discord-erisim
sleep 2
if systemctl is-active --quiet discord-erisim; then
    echo "Kuruldu ve açıldı! Bilgisayar her açıldığında kendiliğinden çalışacak."
    if [ "$(cat "$CONF_DIR/mod")" = hepsi ]; then
        echo "Engelli siteler ve uygulamalar (Discord, Roblox...) normal şekilde açılır."
    else
        echo "Discord, Roblox ve listedeki siteler normal şekilde açılır."
    fi
else
    echo "Hizmet başlatılamadı. Son kayıtlar:"
    journalctl -u discord-erisim -n 20 --no-pager
    exit 1
fi
