#!/usr/bin/env bash
# Emülatörde uygulamayı açar; çökerse hata kaydını yazdırıp başarısız olur.
set -u
PKG=io.github.denizstyy.discorderisim
adb install -r DiscordErisim.apk || exit 1
adb logcat -c
adb shell am start -W -n $PKG/.MainActivity
sleep 10
adb exec-out screencap -p > ekran.png
adb logcat -d -b crash > crash.txt
adb logcat -d | grep -E "AndroidRuntime|$PKG|DEBUG" | tail -200 > log.txt
echo "===== çökme kaydı ====="; cat crash.txt
echo "===== uygulama kaydı ====="; tail -80 log.txt
if ! adb shell pidof $PKG >/dev/null; then
    echo "::error::Uygulama açıldıktan sonra çalışmıyor (çöktü)."
    exit 1
fi
if grep -q "FATAL EXCEPTION" crash.txt; then
    echo "::error::Uygulama çöktü."
    exit 1
fi
echo "Uygulama açıldı ve çalışıyor."
