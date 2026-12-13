#!/usr/bin/env python3
"""
Discord Erişim Aracı (DPI / DNS engelini aşan yerel proxy)
==========================================================

Nasıl çalışır?
  1. DNS engeli: Alan adlarını operatörün DNS'i yerine şifreli DNS (DoH,
     Cloudflare 1.1.1.1 / Google 8.8.8.8) ile çözer.
  2. SNI (DPI) engeli: Tarayıcının/Discord'un gönderdiği ilk TLS paketini
     (ClientHello) birden fazla küçük TLS kaydına bölerek gönderir. Böylece
     operatörün filtresi "discord.com" adını tek parça halinde göremez.

Ek kütüphane gerekmez, sadece Python 3.8+.

Kullanım:
  python discord_bypass.py              -> proxy'yi başlatır (127.0.0.1:8881)
  python discord_bypass.py --discord    -> proxy'yi başlatır ve Discord'u açar
  python discord_bypass.py --port 9000  -> farklı port
"""

import argparse
import asyncio
import json
import os
import platform
import random
import socket
import subprocess
import sys
import time
import urllib.request

# ------------------------------------------------------ Reklam engelleyici --

ADBLOCK_URL = "https://raw.githubusercontent.com/StevenBlack/hosts/master/hosts"
ADBLOCK_MAX_AGE = 24 * 3600
# Bunlar asla engellenmez: engel aşmanın ve güncellemenin kendisi bozulmasın
ADBLOCK_NEVER = ("discord.com", "discord.gg", "discordapp.com", "discordapp.net",
                 "discord.media", "discordcdn.com", "roblox.com", "rbxcdn.com",
                 "github.com", "githubusercontent.com", "cloudflare-dns.com", "dns.google")


def _parse_hosts(text):
    """hosts biçimi ('0.0.0.0 alan.adı') ya da satır başına bir alan adı."""
    names = set()
    for line in text.splitlines():
        line = line.split("#", 1)[0].strip()
        if not line:
            continue
        parts = line.split()
        name = parts[1] if len(parts) >= 2 and parts[0] in ("0.0.0.0", "127.0.0.1") else parts[0]
        name = name.lower().rstrip(".")
        if "." in name and name not in ("localhost", "0.0.0.0", "local", "broadcasthost"):
            names.add(name)
    return names


class AdBlock:
    """Reklam ve izleme sunucularının listesi (StevenBlack/hosts, günde bir yenilenir).

    Hem yerel proxy (CONNECT isteğini reddeder) hem sistem modu (DNS'te yok der) kullanır."""

    def __init__(self, path):
        self.path = path
        self.names = frozenset()
        self.blocked_count = 0
        self.load()

    def load(self):
        try:
            with open(self.path, encoding="utf-8", errors="ignore") as f:
                self.names = frozenset(_parse_hosts(f.read()))
        except OSError:
            self.names = frozenset()

    def blocked(self, name):
        if not self.names or not name:
            return False
        name = name.lower().rstrip(".")
        for keep in ADBLOCK_NEVER:
            if name == keep or name.endswith("." + keep):
                return False
        labels = name.split(".")
        for i in range(len(labels) - 1):  # kendisi ve üst alan adları (TLD hariç)
            if ".".join(labels[i:]) in self.names:
                self.blocked_count += 1
                return True
        return False

    def needs_refresh(self):
        try:
            return time.time() - os.path.getmtime(self.path) > ADBLOCK_MAX_AGE
        except OSError:
            return True

    def refresh(self, force=False):
        """Listeyi indirir (gerekirse). Ağ işlemi: ayrı iş parçacığında çağırın."""
        if not force and not self.needs_refresh():
            return True
        try:
            req = urllib.request.Request(ADBLOCK_URL, headers={"User-Agent": "discord-erisim"})
            with urllib.request.urlopen(req, timeout=60) as r:
                text = r.read(16 * 1024 * 1024).decode("utf-8", "ignore")
        except Exception:
            return False
        names = _parse_hosts(text)
        if len(names) < 1000:  # bozuk / yarım indirme
            return False
        os.makedirs(os.path.dirname(self.path), exist_ok=True)
        tmp = self.path + ".yeni"
        with open(tmp, "w", encoding="utf-8") as f:
            f.write("\n".join(sorted(names)))
        os.replace(tmp, self.path)
        self.names = frozenset(names)
        return True


ADBLOCK = None  # açıkken AdBlock örneği (arayüz ya da --reklam ayarlar)


def user_cache_dir():
    if platform.system() == "Windows":
        base = os.environ.get("LOCALAPPDATA") or os.path.expanduser("~")
    else:
        base = os.environ.get("XDG_CACHE_HOME") or os.path.join(os.path.expanduser("~"), ".cache")
    return os.path.join(base, "discord-erisim")


def enable_adblock(path=None):
    """Reklam engelleyiciyi açar; liste eskiyse arka planda yeniler."""
    import threading
    global ADBLOCK
    ADBLOCK = AdBlock(path or os.path.join(user_cache_dir(), "reklam.txt"))
    threading.Thread(target=ADBLOCK.refresh, daemon=True).start()
    return ADBLOCK


def disable_adblock():
    global ADBLOCK
    ADBLOCK = None


# ---------------------------------------------------------------- DNS (DoH) --

DOH_SERVERS = [
    "https://1.1.1.1/dns-query",
    "https://8.8.8.8/resolve",
    "https://9.9.9.9:5053/dns-query",
]
_dns_cache = {}  # host -> (ip, expire_time)


def _doh_lookup(host):
    for server in DOH_SERVERS:
        url = f"{server}?name={host}&type=A"
        req = urllib.request.Request(url, headers={"accept": "application/dns-json"})
        try:
            with urllib.request.urlopen(req, timeout=4) as r:
                data = json.loads(r.read().decode())
            for ans in data.get("Answer", []):
                if ans.get("type") == 1:  # A kaydı
                    return ans["data"], int(ans.get("TTL", 300))
        except Exception:
            continue
    return None, 0


async def resolve(host):
    # Zaten IP ise olduğu gibi döndür
    try:
        socket.inet_aton(host)
        return host
    except OSError:
        pass
    cached = _dns_cache.get(host)
    if cached and cached[1] > time.time():
        return cached[0]
    loop = asyncio.get_running_loop()
    ip, ttl = await loop.run_in_executor(None, _doh_lookup, host)
    if not ip:  # DoH başarısızsa sistem DNS'ine düş
        try:
            infos = await loop.getaddrinfo(host, None, family=socket.AF_INET)
            ip, ttl = infos[0][4][0], 60
        except Exception:
            return None
    _dns_cache[host] = (ip, time.time() + max(ttl, 60))
    return ip


# ------------------------------------------------ TLS ClientHello parçalama --

def fragment_client_hello(data, host):
    """TLS ClientHello'yu birden çok TLS kaydına böler.

    Sunucular parçalı kayıtları sorunsuz birleştirir; basit DPI kutuları ise
    yalnızca ilk kaydı inceler ve SNI'yi bulamaz.
    """
    if len(data) < 6 or data[0] != 0x16:  # TLS handshake değil
        return [data]
    rec_len = int.from_bytes(data[3:5], "big")
    if len(data) < 5 + rec_len:
        return [data]
    version = data[1:3]
    payload = data[5:5 + rec_len]
    rest = data[5 + rec_len:]

    # Bölme noktaları: başlangıçtan hemen sonra + SNI alan adının ortası
    cuts = {1}
    idx = payload.find(host.encode()) if host else -1
    if idx > 0:
        cuts.add(idx + 1)
        cuts.add(idx + max(1, len(host) // 2))
    else:
        cuts.add(random.randint(2, max(2, len(payload) // 2)))
    cuts = sorted(c for c in cuts if 0 < c < len(payload))

    pieces, prev = [], 0
    for c in cuts + [len(payload)]:
        chunk = payload[prev:c]
        if chunk:
            pieces.append(b"\x16" + version + len(chunk).to_bytes(2, "big") + chunk)
        prev = c
    if rest:
        pieces.append(rest)
    return pieces


async def read_first(reader, timeout=15):
    """İstemcinin ilk verisini okur; TLS ClientHello birden çok parçada gelirse
    kaydın tamamı gelene kadar bekler (yeni tarayıcıların ClientHello'su ~2 KB'tır)."""
    data = await asyncio.wait_for(reader.read(65536), timeout)
    while len(data) >= 5 and data[0] == 0x16:
        need = 5 + int.from_bytes(data[3:5], "big")
        if len(data) >= need or need > 20000:
            break
        try:
            more = await asyncio.wait_for(reader.read(need - len(data)), 2)
        except asyncio.TimeoutError:
            break
        if not more:
            break
        data += more
    return data


# ------------------------------------------------------------- Proxy kısmı --

async def pipe(reader, writer):
    try:
        while True:
            buf = await reader.read(65536)
            if not buf:
                break
            writer.write(buf)
            await writer.drain()
    except Exception:
        pass
    finally:
        try:
            writer.close()
        except Exception:
            pass


async def handle_client(c_reader, c_writer):
    try:
        header = await asyncio.wait_for(c_reader.readuntil(b"\r\n\r\n"), 15)
    except Exception:
        c_writer.close()
        return

    first_line = header.split(b"\r\n", 1)[0].decode(errors="ignore")
    parts = first_line.split()
    if len(parts) < 3:
        c_writer.close()
        return
    method, target = parts[0].upper(), parts[1]

    if method == "CONNECT":
        host, _, port = target.rpartition(":")
        port = int(port or 443)
    else:
        # Düz HTTP isteği (http://host/...)
        from urllib.parse import urlsplit
        u = urlsplit(target)
        host, port = u.hostname, u.port or 80
        path = (u.path or "/") + (("?" + u.query) if u.query else "")
        header = header.replace(target.encode(), path.encode(), 1)

    host = host.strip("[]")
    if ADBLOCK is not None and ADBLOCK.blocked(host):
        c_writer.write(b"HTTP/1.1 403 Forbidden\r\nContent-Length: 0\r\n\r\n")
        c_writer.close()
        return
    ip = await resolve(host)
    if not ip:
        c_writer.write(b"HTTP/1.1 502 Bad Gateway\r\n\r\n")
        c_writer.close()
        return

    try:
        s_reader, s_writer = await asyncio.wait_for(asyncio.open_connection(ip, port), 10)
    except Exception:
        c_writer.write(b"HTTP/1.1 504 Gateway Timeout\r\n\r\n")
        c_writer.close()
        return

    sock = s_writer.get_extra_info("socket")
    if sock is not None:
        sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)

    if method == "CONNECT":
        c_writer.write(b"HTTP/1.1 200 Connection Established\r\n\r\n")
        await c_writer.drain()
        try:
            first = await read_first(c_reader)
        except Exception:
            first = b""
        if first:
            # Her parçayı ayrı TCP segmenti olarak gönder
            for piece in fragment_client_hello(first, host):
                s_writer.write(piece)
                await s_writer.drain()
                await asyncio.sleep(0.005)
    else:
        s_writer.write(header)
        await s_writer.drain()

    await asyncio.gather(pipe(c_reader, s_writer), pipe(s_reader, c_writer))


# --------------------------------------------------------- Discord başlatma --

def find_discord():
    system = platform.system()
    if system == "Windows":
        base = os.path.join(os.environ.get("LOCALAPPDATA", ""), "Discord")
        if os.path.isdir(base):
            apps = sorted(d for d in os.listdir(base) if d.startswith("app-"))
            if apps:
                return os.path.join(base, apps[-1], "Discord.exe")
    elif system == "Darwin":
        p = "/Applications/Discord.app/Contents/MacOS/Discord"
        if os.path.exists(p):
            return p
    else:
        for p in ("/usr/bin/discord", "/usr/share/discord/Discord", "/opt/discord/Discord",
                  "/snap/bin/discord"):
            if os.path.exists(p):
                return [p]
        # Flatpak kurulumu
        try:
            r = subprocess.run(["flatpak", "info", "com.discordapp.Discord"],
                               stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            if r.returncode == 0:
                return ["flatpak", "run", "com.discordapp.Discord"]
        except FileNotFoundError:
            pass
        return None
    return None


def notify(msg):
    """Masaüstü bildirimi (Linux, notify-send varsa)."""
    print(msg)
    if platform.system() == "Linux":
        try:
            subprocess.Popen(["notify-send", "-a", "Discord Erişim", "Discord Erişim", msg],
                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        except FileNotFoundError:
            pass


def launch_discord(port):
    exe = find_discord()
    if not exe:
        notify("Discord bulunamadı. Önce Discord'u kurun.")
        print(f'    Elle açmak için: Discord --proxy-server="http://127.0.0.1:{port}"')
        return False
    cmd = exe if isinstance(exe, list) else [exe]
    print(f"[+] Discord açılıyor: {' '.join(cmd)}")
    subprocess.Popen(cmd + [f"--proxy-server=http://127.0.0.1:{port}"],
                     stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                     start_new_session=True)
    return True


# ----------------------------------------------------- Roblox (Sober, Linux) --

SOBER_ID = "org.vinegarhq.Sober"


def sober_installed():
    try:
        return subprocess.run(["flatpak", "info", SOBER_ID], stdout=subprocess.DEVNULL,
                              stderr=subprocess.DEVNULL).returncode == 0
    except FileNotFoundError:
        return False


def sober_running():
    try:
        return subprocess.run(["pgrep", "-x", "sober"], stdout=subprocess.DEVNULL).returncode == 0
    except FileNotFoundError:
        return False


def kill_sober():
    subprocess.run(["flatpak", "kill", SOBER_ID], stdout=subprocess.DEVNULL,
                   stderr=subprocess.DEVNULL)


def launch_roblox(port):
    """Roblox'u Sober ile, proxy ortam değişkenleri verilerek başlatır.

    Sober'ın içindeki Roblox istemcisi bu değişkenlere uyarsa web/API trafiği
    proxy'den geçer (DoH + ClientHello parçalama). Oyun sunucularına giden UDP
    trafiği doğrudan gider.
    """
    if not sober_installed():
        notify("Sober bulunamadı. Kurun: flatpak install flathub org.vinegarhq.Sober")
        return False
    url = f"http://127.0.0.1:{port}"
    env = []
    for k in ("http_proxy", "https_proxy", "HTTP_PROXY", "HTTPS_PROXY", "all_proxy", "ALL_PROXY"):
        env.append(f"--env={k}={url}")
    env += ["--env=no_proxy=localhost,127.0.0.1", "--env=NO_PROXY=localhost,127.0.0.1"]
    print("[+] Roblox (Sober) açılıyor.")
    subprocess.Popen(["flatpak", "run", *env, SOBER_ID],
                     stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                     start_new_session=True)
    return True


# ---------------------------------------------------------- Tarayıcı (Linux) --

HOME = os.path.expanduser("~")
PROFILE_NAME = "discord-erisim-profil"

# (ad, komut, tür, profil klasörü). Tarayıcı zaten açıksa proxy ayarı yok sayılır,
# bu yüzden her zaman ayrı bir profil kullanılır. Snap/Flatpak tarayıcılar gizli
# klasörlere (~/.config) erişemediği için profil kendi alanlarına konur.
_CHROMIUM_BINS = ("google-chrome", "google-chrome-stable", "chromium", "chromium-browser",
                  "brave-browser", "microsoft-edge", "vivaldi")
_CHROMIUM_FLATPAKS = ("com.google.Chrome", "org.chromium.Chromium", "com.brave.Browser",
                      "com.microsoft.Edge", "com.vivaldi.Vivaldi")


def _which(name):
    for d in os.environ.get("PATH", "").split(os.pathsep):
        f = os.path.join(d, name)
        if os.path.isfile(f) and os.access(f, os.X_OK):
            return f
    return None


def _flatpak_has(app_id):
    try:
        return subprocess.run(["flatpak", "info", app_id], stdout=subprocess.DEVNULL,
                              stderr=subprocess.DEVNULL).returncode == 0
    except FileNotFoundError:
        return False


def _is_snap(path, snap):
    # Ubuntu'da /usr/bin/firefox, snap'e yönlendiren bir betiktir; snap kuruluysa onu kullanır
    return os.path.realpath(path).startswith("/snap/") or os.path.exists(f"/snap/bin/{snap}")


def find_browser():
    """Dönüş: (ad, komut_listesi, tür ["chromium"|"firefox"], profil_klasörü) ya da None."""
    data = os.path.join(HOME, ".local", "share", "discord-erisim")
    for b in _CHROMIUM_BINS:
        path = _which(b)
        if path:
            snap = b.replace("-browser", "") if b.startswith("chromium") else b
            prof = (os.path.join(HOME, "snap", snap, "common", PROFILE_NAME)
                    if _is_snap(path, snap) else os.path.join(data, f"{b}-profil"))
            return b, [path], "chromium", prof
    path = _which("firefox")
    if path:
        prof = (os.path.join(HOME, "snap", "firefox", "common", PROFILE_NAME)
                if _is_snap(path, "firefox") else os.path.join(data, "firefox-profil"))
        return "firefox", [path], "firefox", prof
    for app in _CHROMIUM_FLATPAKS:
        if _flatpak_has(app):
            return app, ["flatpak", "run", app], "chromium", \
                os.path.join(HOME, ".var", "app", app, "data", PROFILE_NAME)
    if _flatpak_has("org.mozilla.firefox"):
        return "firefox (flatpak)", ["flatpak", "run", "org.mozilla.firefox"], "firefox", \
            os.path.join(HOME, ".var", "app", "org.mozilla.firefox", "data", PROFILE_NAME)
    return None


def _firefox_prefs(port):
    return "\n".join([
        'user_pref("network.proxy.type", 1);',
        'user_pref("network.proxy.http", "127.0.0.1");',
        f'user_pref("network.proxy.http_port", {port});',
        'user_pref("network.proxy.ssl", "127.0.0.1");',
        f'user_pref("network.proxy.ssl_port", {port});',
        'user_pref("network.proxy.share_proxy_settings", true);',
        'user_pref("network.proxy.no_proxies_on", "localhost, 127.0.0.1");',
        # Ad çözümlemesini proxy yapsın (şifreli DNS), Firefox'un kendi DoH'u kapalı
        'user_pref("network.trr.mode", 5);',
        'user_pref("http3.enabled", false);',
        'user_pref("browser.shell.checkDefaultBrowser", false);',
        'user_pref("browser.aboutwelcome.enabled", false);',
        'user_pref("datareporting.policy.dataSubmissionPolicyBypassNotification", true);',
    ]) + "\n"


def launch_browser(port, url):
    """Sitesi engelli bir adresi, proxy ayarlı ayrı bir tarayıcı profilinde açar."""
    found = find_browser()
    if not found:
        notify("Desteklenen bir tarayıcı bulunamadı (Chrome, Chromium, Brave, Edge, Firefox).")
        return None
    name, cmd, kind, prof = found
    os.makedirs(prof, exist_ok=True)
    if kind == "chromium":
        args = cmd + [f"--proxy-server=http://127.0.0.1:{port}",
                      "--proxy-bypass-list=<-loopback>",
                      f"--user-data-dir={prof}", "--no-first-run",
                      "--no-default-browser-check", "--new-window", url]
    else:
        with open(os.path.join(prof, "user.js"), "w", encoding="utf-8") as f:
            f.write(_firefox_prefs(port))
        args = cmd + ["--no-remote", "--profile", prof, url]
    print(f"[+] {url} açılıyor ({name}).")
    subprocess.Popen(args, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                     start_new_session=True)
    return name


DISCORD_PROCS = ("Discord", "discord", "DiscordCanary", "DiscordPTB")


def discord_running():
    for name in DISCORD_PROCS:
        try:
            if subprocess.run(["pgrep", "-x", name], stdout=subprocess.DEVNULL).returncode == 0:
                return True
        except FileNotFoundError:
            return True  # pgrep yoksa kapanışı izleyemeyiz, açık say
    return False


def kill_discord():
    for name in DISCORD_PROCS:
        subprocess.run(["pkill", "-x", name], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


async def watch_discord(server):
    """Uygulama modu: Discord kapanınca proxy'yi de kapat."""
    await asyncio.sleep(20)  # Discord'un açılması için süre tanı
    while discord_running():
        await asyncio.sleep(5)
    print("[+] Discord kapandı, proxy durduruluyor.")
    server.close()


# ---------------------------------------------------------------------- main --

async def main():
    ap = argparse.ArgumentParser(description="Discord engel aşma proxy'si")
    ap.add_argument("--port", type=int, default=8881)
    ap.add_argument("--discord", action="store_true", help="Discord'u proxy ile başlat")
    ap.add_argument("--roblox", action="store_true", help="Roblox'u (Sober) proxy ile başlat")
    ap.add_argument("--web", metavar="ADRES",
                    help="Adresi proxy ayarlı tarayıcıda aç (ör. https://discord.com)")
    ap.add_argument("--reklam", action="store_true", help="Reklam ve izleme sunucularını engelle")
    ap.add_argument("--app", action="store_true",
                    help="Uygulama modu: Discord'u açar, Discord kapanınca proxy de kapanır")
    args = ap.parse_args()
    if args.reklam:
        enable_adblock()

    try:
        server = await asyncio.start_server(handle_client, "127.0.0.1", args.port)
    except OSError:
        if args.app:
            # Proxy zaten çalışıyor (ikinci tıklama): sadece Discord'u aç
            launch_discord(args.port)
            return
        print(f"[!] {args.port} portu kullanımda. Program zaten açık olabilir.")
        return

    if args.app:
        if platform.system() != "Windows":
            kill_discord()  # proxy'siz açık Discord'u kapat
            await asyncio.sleep(1)
        if not launch_discord(args.port):
            server.close()
            return
        notify("Engel aşma etkin, Discord açılıyor.")
        asyncio.create_task(watch_discord(server))
        async with server:
            try:
                await server.serve_forever()
            except asyncio.CancelledError:
                pass
        return

    print(f"[+] Proxy çalışıyor: http://127.0.0.1:{args.port}")
    print("    Tarayıcıda kullanmak için HTTP/HTTPS proxy olarak bu adresi girin.")
    print("    Kapatmak için Ctrl+C.")
    if args.discord:
        launch_discord(args.port)
    if args.roblox:
        launch_roblox(args.port)
    if args.web:
        launch_browser(args.port, args.web)
    async with server:
        await server.serve_forever()


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        print("\n[+] Kapatıldı.")
        sys.exit(0)
