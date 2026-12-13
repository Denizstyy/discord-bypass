# Discord Erişim: çalışma kuralları

## Her değişiklik her sürüme
Bir özellik ya da düzeltme bir sürüme eklendiğinde, anlamlı olduğu **bütün** sürümlere aynı
değişiklikte eklenir:

| Sürüm | Dosyalar |
|---|---|
| Masaüstü proxy (Windows, macOS, Linux) | `discord_bypass.py` |
| Linux arayüzü ve panel simgesi | `discord_erisim_gui.py`, `discord_erisim_tray.py`, `linux_kur.sh` |
| Linux sistem modu (VPN gibi) | `discord_sistem.py`, `sistem_kur.sh`, `sistem_guncelle.sh` |
| Android | `android/app/src/main/java/io/github/denizstyy/discorderisim/*.kt` |

- Engel aşma yöntemindeki değişiklik (ClientHello bölme, HTTP Host bölme, DNS, QUIC, IPv6) hem
  `discord_bypass.py`/`discord_sistem.py` hem de Android'deki `SocksServer.kt`/`TlsFragment.kt`/`Doh.kt`
  tarafına yapılır.
- Arayüz değişikliği (yeni kısayol, yeni ayar, metin) Linux arayüzüne, panel simgesine ve Android
  ana ekranına yapılır.
- Bir sürüme uygulanamıyorsa (ör. Android'de sessiz güncelleme yok) en yakın karşılığı yapılır ve
  bu, kullanıcıya söylenir.
- README.md ve site/index.html güncel tutulur.

## Android sürümü
Android'de kod değiştiğinde `android/app/build.gradle.kts` içindeki `versionCode` bir artırılır ve
`versionName` yükseltilir: main'e her push GitHub Actions'ta `v{versionName}` sürümünü yayınlar,
uygulama da yeni sürümü buradan bulur.

## İmza anahtarı
Android APK'sı her sürümde aynı anahtarla imzalanmalı (GitHub gizli değişkeni `ANDROID_KEYSTORE`,
base64 PKCS12, parola ve takma ad `discorderisim`). Anahtar yoksa iş akışı sürüm yayınlamaz.
Anahtarı değiştirmek, telefonlardaki uygulamanın kendini güncelleyememesi demektir.

## Yayından önce test
İş akışı APK'yı emülatörde açar (`.github/scripts/android_smoke.sh`); çökerse sürüm yayınlanmaz.
Çökme kaydı `smoke` işinin günlüğündedir (`gh api repos/Denizstyy/discord-bypass/actions/jobs/<id>/logs`).

## Güncelleme yolu
- Linux arayüzü kendini `git pull` ile günceller; sistem modu root zamanlayıcıyla
  (`discord-erisim-guncelle.timer`) kendini günceller. Kullanıcıdan yeniden kurulum istenmez.
- Android uygulaması (2.5+) 6 saatte bir son sürümü indirip paket yükleyiciyle kurar
  (`Updater.kt`, `UpdateJob.kt`, `UpdateReceiver.kt`).
