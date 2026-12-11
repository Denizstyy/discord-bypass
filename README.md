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

## macOS / Linux
```
python3 discord_bypass.py --discord
```

## Android (10 ve üzeri)
`android/` klasöründe Kotlin ile yazılmış bir uygulama var. Aynı yöntemi (DoH + ClientHello parçalama) telefonda uygular.
Wi-Fi'da da mobil veride de çalışır, root gerektirmez.

**APK'yı almak:** Depoya her push'ta GitHub Actions APK'yı derler (Actions → "Android APK" → Artifacts).
`v1.0` gibi bir etiket atınca APK, Releases sayfasına da eklenir.

**Kendiniz derlemek:** `android/` klasörünü Android Studio ile açıp Run deyin ya da:
```
cd android && ./gradlew assembleDebug
```

**Nasıl çalışır:** Uygulama telefonda yerel bir proxy açar. Android'in VPN arayüzünü yalnızca
Discord'a (isteğe bağlı Chrome'a) bu proxy'yi tanıtmak için kullanır. Trafik başka bir sunucuya gitmez.
Discord'u uygulama başlatıldıktan sonra tamamen kapatıp yeniden açın.

**Sesli sohbet (deneysel):** Ses paketleri (UDP) uygulama içinde doğrudan iletilir.
Operatör ses sunucularını da engelliyorsa ses çalışmayabilir.

## Notlar
- **Sesli sohbet** UDP kullanır ve bu proxy'den geçmez. Mesajlaşma çalışıp ses çalışmıyorsa
  ses bölgesi ayarını değiştirin veya bunun yerine GoodbyeDPI/zapret gibi sistem geneli araçları kullanın.
- Operatörünüz yöntemini değiştirirse araç çalışmayabilir.
