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

## Notlar
- **Sesli sohbet** UDP kullanır ve bu proxy'den geçmez. Mesajlaşma çalışıp ses çalışmıyorsa
  ses bölgesi ayarını değiştirin veya bunun yerine GoodbyeDPI/zapret gibi sistem geneli araçları kullanın.
- Operatörünüz yöntemini değiştirirse araç çalışmayabilir.
