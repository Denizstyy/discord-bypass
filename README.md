# Discord Erişim Aracı

Türkiye'deki Discord engelini VPN kullanmadan aşan küçük bir yerel proxy.

## Ne yapar?
- **DNS engeli:** Alan adlarını şifreli DNS (Cloudflare/Google DoH) ile çözer.
- **DPI/SNI engeli:** Bağlantının ilk TLS paketini parçalara böler. Böylece operatörün filtresi "discord.com" adını tek parça halinde göremez.

## Kurulum (Windows)
1. Python'u kurun: https://www.python.org/downloads/ (kurulumda **"Add Python to PATH"** kutusunu işaretleyin)
2. `discord_bypass.py` ve `Discord_Baslat.bat` dosyalarını aynı klasöre koyun.
3. `Discord_Baslat.bat` dosyasına çift tıklayın. Discord proxy ile açılır.
4. Discord kullanıldığı sürece siyah pencereyi **kapatmayın**.

## Tarayıcıda kullanma
`python discord_bypass.py` komutunu çalıştırın, ardından tarayıcının veya sistemin proxy ayarına
`127.0.0.1`, port `8881` girin (HTTP ve HTTPS için).

## Linux (uygulama olarak)
```
git clone https://github.com/Denizstyy/discord-bypass.git ~/discord-bypass
~/discord-bypass/linux_kur.sh
```
Uygulama menüsüne (ve masaüstüne) **Discord Erişim** simgesi eklenir. Tıklayınca arayüz açılır:
engel aşmayı başlatıp durdurabilir, Discord'u engelsiz açabilir ve günlüğü görebilirsiniz.
Masaüstü koyu temadaysa pencere de koyu açılır (Ayarlar → Görünüm: Sistem / Açık / Koyu).

**Üst çubuk simgesi:** Saatin yanındaki panelde de simge görünür: sarıysa açık, griyse kapalı.
Tıklayınca menüden aç/kapat, Discord, Roblox, discord.com ve roblox.com'a ulaşılır. Oturum
açılınca kendiliğinden gelir; pencerede "Üst çubukta simge göster" ile kapatılabilir.
GNOME'da (Ubuntu dışı) görünmezse "AppIndicator and KStatusNotifierItem Support" eklentisini açın.

**Otomatik güncelleme:** Uygulama açılışta ve 6 saatte bir GitHub'ı denetler; yeni sürüm varsa
indirip kendini yeniden başlatır (Discord'un bağlantısı kesilmez). Arayüzden kapatılabilir.
Güncelleme, DNS engeline takılmamak için uygulamanın kendi proxy'si üzerinden yapılır.
Kaldırmak için: `~/discord-bypass/linux_kur.sh --kaldir`

### Sistem genelinde mod (VPN gibi) — önerilen
Bir kere kurun, her zaman çalışsın: bilgisayar açılınca kendiliğinden başlar, arayüzü açmanız bile gerekmez.
Discord, Roblox (Sober), tarayıcılar ve diğer bütün uygulamalar hiçbir ayar gerekmeden engelsiz çalışır.

Arayüzde **Sistem genelinde (VPN gibi) → Kur ve aç**'a basın (şifreniz istenir) ya da terminalden:
```
sudo bash ~/discord-bypass/sistem_kur.sh
```
Kapatmak: `sudo bash sistem_kur.sh --kapat` · Tamamen kaldırmak: `sudo bash sistem_kur.sh --kaldir`

**Tekrar kurmak gerekmez:** Sistem modu 6 saatte bir GitHub'daki son sürüme kendiliğinden güncellenir
(`discord-erisim-guncelle.timer`); şifre sormaz, açık/kapalı durumunu değiştirmez.

**Şifresiz aç/kapat:** Pencereden ya da üst çubuk simgesinden açıp kapatmak şifre sormaz (yalnızca bu hizmet
için bir polkit kuralı eklenir). Böyle kapatmak geçicidir; bilgisayar yeniden açılınca kendiliğinden açılır.
Kalıcı kapatmak için: `sudo bash sistem_kur.sh --kapat`

**İki mod var** (arayüzdeki "Engelli tüm siteler" kutusu ya da `sudo bash sistem_kur.sh --mod hepsi|liste`):
- **Tüm siteler (varsayılan):** Bütün DNS sorguları yerel bir şifreli DNS (DoH) sunucusuna yönlendirilir (nftables);
  yerel ağ dışındaki bütün web bağlantıları (TCP 80/443) ilk paketi parçalayan yerel proxy'den geçer
  (HTTPS'te TLS ClientHello, HTTP'de `Host` başlığı bölünür). DNS ve SNI ile engellenen her site açılır.
  IPv6 bağlantılar da aynı proxy'den geçer; yine de güvenlik için IPv6 adresleri DNS yanıtlarından çıkarılır.
  QUIC (HTTP/3) parçalanamadığı için reddedilir; tarayıcılar hemen normal HTTPS'e geçer.
- **Liste:** Yalnızca Discord, Roblox ve `/etc/discord-erisim/alanlar.txt`'deki alan adlarının IP'lerine giden
  bağlantılar proxy'den geçer; diğer trafiğe dokunulmaz.

IP adresinden engellenen siteler bu yöntemle açılamaz (bunun için uzak sunuculu gerçek bir VPN gerekir).
Hizmet durursa kurallar kendiliğinden kalkar.

### Roblox (Sober)
Linux'ta Roblox'u [Sober](https://flathub.org/apps/org.vinegarhq.Sober) ile oynuyorsanız arayüzdeki
**Roblox'u aç (Sober)** düğmesi Sober'ı engel aşma proxy'si ayarlarıyla başlatır.
Sober kurulu değilse: `flatpak install flathub org.vinegarhq.Sober`
Terminalden: `python3 discord_bypass.py --roblox`

> Deneysel: Sober'ın proxy ayarlarına uyduğu henüz doğrulanmadı. Oyun sunucularına giden
> UDP trafiği proxy'den geçmez, doğrudan gider.

### Web siteleri (discord.com, roblox.com)
Arayüzdeki **Tarayıcıda aç** düğmeleri siteyi proxy ayarlı, **ayrı bir tarayıcı profilinde** açar
(Chrome, Chromium, Brave, Edge, Vivaldi veya Firefox; normal, Snap ve Flatpak kurulumlar desteklenir).
Ayrı profil gerekli: tarayıcı zaten açıksa proxy ayarı yok sayılır. Bu profilde bir kez giriş yapmanız yeterli,
oturumunuz sonraki açılışlarda hatırlanır.
Terminalden: `python3 discord_bypass.py --web https://discord.com/app`

## macOS / Linux (terminalden)
```
python3 discord_bypass.py --discord
```

## Android (10 ve üzeri)
`android/` klasöründe Kotlin ile yazılmış bir uygulama var. Aynı yöntemi (DoH + ClientHello parçalama) telefonda uygular.
Tüm telefona şifreli DNS ve engel aşma uygular. Wi-Fi'da da mobil veride de çalışır, root gerektirmez.

**APK'yı almak:** [Son sürümü indirin](https://github.com/Denizstyy/discord-bypass/releases/latest/download/DiscordErisim.apk).
GitHub Actions her sürümü aynı anahtarla imzalayıp Releases sayfasına koyar.

**Otomatik güncelleme (2.5):** Uygulama 6 saatte bir yeni sürüme bakar, varsa indirip kurar; VPN açıksa
kurulumdan sonra kendiliğinden yeniden açılır. İlk seferde Android "bilinmeyen uygulamaları yükleme"
iznini ister; Android 12 ve üzerinde sonraki güncellemeler soru sormadan yüklenir. Uygulamadaki
"Güncellemeleri otomatik yükle" anahtarıyla kapatılabilir.

**Kendiniz derlemek:** `android/` klasörünü Android Studio ile açıp Run deyin ya da:
```
cd android && ./gradlew assembleDebug
```

**Nasıl çalışır (2.0):** Normal bir VPN gibi açılır ama trafik başka bir sunucuya gitmez.
VPN arayüzünü [hev-socks5-tunnel](https://github.com/heiher/hev-socks5-tunnel) (git alt modülü) okur ve
her bağlantıyı uygulamanın içindeki yerel SOCKS5 sunucusuna getirir. Bu sunucu:
- DNS sorgularını şifreli DNS'e (Cloudflare / Google / Quad9) iletir,
- HTTPS bağlantılarının ilk paketini (TLS ClientHello) alan adının ortasından parçalar,
- sesli sohbet gibi UDP trafiğini olduğu gibi iletir.

Kapsam uygulamadan seçilir: **tüm telefon** (varsayılan) ya da **yalnızca Discord ve Roblox**.
Bildirim panelindeki "Erişim" kutucuğuyla açılıp kapatılabilir.
**Bir kere açın, hep çalışsın:** "Telefon açılınca başlat" anahtarı ya da uygulamadaki düğmeyle açılan
"Her zaman açık VPN" ayarı. VPN açıkken Discord, Roblox, discord.com ve roblox.com kısayolları görünür.

Repoyu klonlarken alt modülleri de alın: `git clone --recursive …` (ya da `git submodule update --init --recursive`).

## Reklam engelleyici
Bilgisayarda (sistem modu ve geçici mod) ve Android'de reklam ve izleme sunucuları engellenir
(varsayılan: açık). Liste [StevenBlack/hosts](https://github.com/StevenBlack/hosts) (~87.000 alan adı),
günde bir kendiliğinden yenilenir. Bu adlar için DNS "böyle bir alan adı yok" der, yerel proxy de
bağlantıyı reddeder; reklam hiç yüklenmez. Discord, Roblox ve GitHub asla engellenmez.
Kapatmak: arayüzde ya da panel simgesinde "Reklamları engelle", Android'de aynı adlı anahtar,
terminalden `sudo bash sistem_kur.sh --reklam kapali`. Yerel proxy için `--reklam` seçeneği.
YouTube'un kendi videolarının içindeki reklamlar aynı sunucudan geldiği için bu yöntemle engellenemez.

## Notlar
- **Sesli sohbet** UDP kullanır ve bu proxy'den geçmez. Mesajlaşma çalışıp ses çalışmıyorsa
  ses bölgesi ayarını değiştirin veya bunun yerine GoodbyeDPI/zapret gibi sistem geneli araçları kullanın.
- Operatörünüz yöntemini değiştirirse araç çalışmayabilir.
