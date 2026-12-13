#!/usr/bin/env python3
"""
Discord Erişim — sistem genelinde engel aşma (Linux, VPN gibi)

root olarak çalışır (systemd hizmeti). Bilgisayardaki TÜM uygulamalar için:
  1. DNS: Bütün DNS sorguları (UDP 53) yerel bir sunucuya yönlendirilir; o da
     şifreli DNS (DoH) ile çözer. DNS engeli herkes için kalkar.
  2. DPI: Listedeki alan adlarının (Discord, Roblox...) IP'leri bir nftables
     kümesine eklenir. Yalnızca bu IP'lere giden HTTPS (TCP 443) bağlantıları
     yerel şeffaf proxy'den geçer; proxy ilk TLS paketini (ClientHello) parçalar.
     Diğer bütün trafik hiç dokunulmadan doğrudan gider.
  3. Listedeki alan adları için IPv6 (AAAA) yanıtı verilmez, böylece trafik
     IPv4 üzerinden ve kümeden geçer. QUIC (UDP 443) reddedilir, TCP'ye düşülür.

Kullanım (root):
  discord_sistem.py            -> çalıştır (systemd bunu kullanır)
  discord_sistem.py --temizle  -> güvenlik duvarı kurallarını kaldır
"""

import asyncio
import http.client
import os
import queue
import shutil
import signal
import socket
import struct
import subprocess
import sys
import threading
import time

DIR = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, DIR)
import discord_bypass as core  # noqa: E402  (ClientHello parçalama)

TABLE = "discord_erisim"
MARK = 0x2A              # kendi bağlantılarımız bu işaretle yönlendirmeden muaf
DNS_PORT = 15353
TP_PORT = 18882
SET_TIMEOUT = "12h"
DOMAINS_FILE = "/etc/discord-erisim/alanlar.txt"
MODE_FILE = "/etc/discord-erisim/mod"
ADBLOCK_FILE = "/etc/discord-erisim/reklam"          # "acik" (varsayılan) ya da "kapali"
ADBLOCK_LIST = "/var/lib/discord-erisim/reklam.txt"   # "hepsi" (varsayılan) ya da "liste"
LOCAL_NETS = ("0.0.0.0/8, 10.0.0.0/8, 100.64.0.0/10, 127.0.0.0/8, 169.254.0.0/16, "
              "172.16.0.0/12, 192.168.0.0/16, 224.0.0.0/4, 240.0.0.0/4")
LOCAL_NETS6 = "::/127, fc00::/7, fe80::/10, ff00::/8"
DEFAULT_DOMAINS = [
    # Discord
    "discord.com", "discord.gg", "discord.media", "discordapp.com", "discordapp.net",
    "discord.gift", "discord.new", "discord.dev", "discordcdn.com", "discordstatus.com",
    "dis.gd",
    # Roblox
    "roblox.com", "rbxcdn.com", "rbx.com", "robloxlabs.com", "roblox.qq.com",
    "rbxtrk.com", "robloxdev.com",
]
DOH_SERVERS = [("1.1.1.1", "/dns-query"), ("8.8.8.8", "/dns-query"),
               ("9.9.9.9", "/dns-query"), ("1.0.0.1", "/dns-query")]
PLAIN_DNS = ["1.1.1.1", "8.8.8.8"]
SO_ORIGINAL_DST = 80


def log(msg):
    print(time.strftime("%H:%M:%S ") + msg, flush=True)


def nft_bin():
    return shutil.which("nft") or "/usr/sbin/nft"


# ---------------------------------------------------------------- nftables --

def load_mode():
    try:
        with open(MODE_FILE, encoding="utf-8") as f:
            return "liste" if f.read().strip() == "liste" else "hepsi"
    except FileNotFoundError:
        return "hepsi"


def load_adblock():
    """Reklam engelleyici açıksa AdBlock örneği, değilse None."""
    try:
        with open(ADBLOCK_FILE, encoding="utf-8") as f:
            if f.read().strip() == "kapali":
                return None
    except OSError:
        pass
    return core.AdBlock(ADBLOCK_LIST)


def adblock_refresher(adblock):
    """Listeyi açılışta ve günde bir yeniler (ayrı iş parçacığı)."""
    def run():
        time.sleep(5)  # önce DNS ve proxy çalışır hale gelsin
        while True:
            if adblock.refresh():
                log(f"Reklam engelleyici: {len(adblock.names)} alan adı.")
            time.sleep(6 * 3600)
    threading.Thread(target=run, daemon=True).start()


def nft_rules(mode="hepsi", ipv6=True):
    if mode == "hepsi":
        # Yerel ağ dışındaki bütün web trafiği (80/443) parçalayıcı proxy'den geçer
        web = f"""        ip daddr {{ {LOCAL_NETS} }} return
        ip6 daddr {{ {LOCAL_NETS6} }} return
        meta nfproto ipv4 tcp dport {{ 80, 443 }} redirect to :{TP_PORT}"""
        if ipv6:
            web += f"\n        meta nfproto ipv6 tcp dport {{ 80, 443 }} redirect to :{TP_PORT}"
        # QUIC (HTTP/3) parçalanamaz: reddedilince tarayıcı hemen TCP'ye geçer
        quic = f"""        ip daddr {{ {LOCAL_NETS} }} return
        ip6 daddr {{ {LOCAL_NETS6} }} return
        udp dport 443 reject"""
    else:
        # Yalnızca listedeki alan adlarının IP'leri
        web = f"        ip daddr @bypass tcp dport 443 redirect to :{TP_PORT}"
        quic = "        ip daddr @bypass udp dport 443 reject"
    return f"""
table inet {TABLE} {{
    set bypass {{
        type ipv4_addr
        flags timeout
        timeout {SET_TIMEOUT}
    }}
    chain out_nat {{
        type nat hook output priority -100; policy accept;
        meta mark {MARK} return
        udp dport 53 redirect to :{DNS_PORT}
{web}
    }}
    chain out_filter {{
        type filter hook output priority 0; policy accept;
        meta mark {MARK} return
{quic}
    }}
}}
"""


def nft_cleanup():
    subprocess.run([nft_bin(), "delete", "table", "inet", TABLE],
                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def nft_setup(mode="hepsi", ipv6=True):
    nft_cleanup()
    r = subprocess.run([nft_bin(), "-f", "-"], input=nft_rules(mode, ipv6), text=True,
                       capture_output=True)
    if r.returncode != 0:
        raise RuntimeError("nftables kuralları yüklenemedi: " + r.stderr.strip())


_added = {}  # ip -> son ekleme zamanı


async def nft_add_ips(ips):
    now = time.time()
    new = [ip for ip in ips if now - _added.get(ip, 0) > 3600]
    if not new:
        return
    elems = ", ".join(new)
    proc = await asyncio.create_subprocess_exec(
        nft_bin(), "add", "element", "inet", TABLE, "bypass", "{ " + elems + " }",
        stdout=asyncio.subprocess.DEVNULL, stderr=asyncio.subprocess.PIPE)
    _, err = await proc.communicate()
    if proc.returncode == 0:
        for ip in new:
            _added[ip] = now
    else:
        log("nft eleman eklenemedi: " + err.decode().strip())


# --------------------------------------------------------------- alan adları --

def load_domains():
    domains = list(DEFAULT_DOMAINS)
    try:
        with open(DOMAINS_FILE, encoding="utf-8") as f:
            for line in f:
                line = line.split("#", 1)[0].strip().lower().rstrip(".")
                if line and line not in domains:
                    domains.append(line)
    except FileNotFoundError:
        pass
    return domains


def matches(name, domains):
    name = name.lower().rstrip(".")
    return any(name == d or name.endswith("." + d) for d in domains)


# ------------------------------------------------------------------- DNS ayrıştırma --

def read_name(buf, off):
    labels, jumped, end = [], False, None
    for _ in range(128):
        n = buf[off]
        if n == 0:
            off += 1
            break
        if n & 0xC0 == 0xC0:
            ptr = struct.unpack_from("!H", buf, off)[0] & 0x3FFF
            if not jumped:
                end = off + 2
            jumped, off = True, ptr
            continue
        labels.append(buf[off + 1:off + 1 + n].decode("ascii", "replace"))
        off += 1 + n
    return ".".join(labels), (end if jumped else off)


def parse_question(q):
    if len(q) < 17:
        return None
    name, off = read_name(q, 12)
    qtype, = struct.unpack_from("!H", q, off)
    return name, qtype, off + 4  # sorunun bittiği yer


def parse_a_records(resp):
    """Yanıttaki A kayıtları ve en küçük TTL."""
    ips, ttl = [], 3600
    try:
        qd, an = struct.unpack_from("!HH", resp, 4)
        off = 12
        for _ in range(qd):
            _, off = read_name(resp, off)
            off += 4
        for _ in range(an):
            _, off = read_name(resp, off)
            rtype, _, rttl, rdlen = struct.unpack_from("!HHIH", resp, off)
            off += 10
            if rtype == 1 and rdlen == 4:
                ips.append(socket.inet_ntoa(resp[off:off + 4]))
                ttl = min(ttl, rttl)
            off += rdlen
    except (struct.error, IndexError):
        pass
    return ips, ttl


def empty_answer(q, q_end):
    """Sorunun kendisini içeren, yanıtsız (NOERROR) bir DNS cevabı."""
    flags = 0x8180 | (struct.unpack_from("!H", q, 2)[0] & 0x0100)
    return q[:2] + struct.pack("!HHHHH", flags, 1, 0, 0, 0) + q[12:q_end]


def nxdomain(q, q_end):
    """"Böyle bir alan adı yok": reklam sunucusu hiç çözülmez."""
    flags = 0x8183 | (struct.unpack_from("!H", q, 2)[0] & 0x0100)
    return q[:2] + struct.pack("!HHHHH", flags, 1, 0, 0, 0) + q[12:q_end]


def servfail(q):
    return q[:2] + struct.pack("!HHHHH", 0x8182, 0, 0, 0, 0)


# -------------------------------------------------------------- Üst DNS (DoH) --

class MarkedHTTPS(http.client.HTTPSConnection):
    """Soket işaretli (MARK) HTTPS bağlantısı: kendi kurallarımıza takılmaz."""

    def __init__(self, host, **kw):
        super().__init__(host, timeout=5, **kw)
        self._create_connection = self._marked

    @staticmethod
    def _marked(addr, timeout=None, source_address=None):
        s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        s.setsockopt(socket.SOL_SOCKET, socket.SO_MARK, MARK)
        s.settimeout(timeout)
        s.connect(addr)
        return s


class Upstream:
    def __init__(self):
        self.pool = queue.Queue()
        self.cache = {}  # (ad, tür) -> (yanıt, bitiş)

    def _doh(self, q):
        for host, path in DOH_SERVERS:
            for _attempt in range(2):
                try:
                    conn = self.pool.get_nowait() if not self.pool.empty() else None
                except queue.Empty:
                    conn = None
                if conn is None or conn.host != host:
                    if conn:
                        conn.close()
                    conn = MarkedHTTPS(host)
                try:
                    conn.request("POST", path, body=q, headers={
                        "content-type": "application/dns-message",
                        "accept": "application/dns-message"})
                    r = conn.getresponse()
                    data = r.read()
                    if r.status == 200 and len(data) >= 12:
                        if self.pool.qsize() < 8:
                            self.pool.put(conn)
                        return data
                    conn.close()
                    break
                except Exception:
                    conn.close()  # bayat bağlantı: bir kez yeniden dene
        return None

    def _plain(self, q):
        for server in PLAIN_DNS:
            s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            s.setsockopt(socket.SOL_SOCKET, socket.SO_MARK, MARK)
            s.settimeout(2)
            try:
                s.sendto(q, (server, 53))
                data, _ = s.recvfrom(4096)
                return data
            except OSError:
                continue
            finally:
                s.close()
        return None

    def resolve(self, q, key):
        hit = self.cache.get(key)
        if hit and hit[1] > time.time():
            return q[:2] + hit[0][2:]
        # Kimlik (ID) sabit gönderilir: önbelleğe uygun ve DoH önerisiyle uyumlu
        wire = b"\x00\x00" + q[2:]
        data = self._doh(wire) or self._plain(wire)
        if data is None:
            return None
        _, ttl = parse_a_records(data)
        if len(self.cache) > 5000:
            self.cache.clear()
        self.cache[key] = (data, time.time() + max(30, min(ttl, 300)))
        return q[:2] + data[2:]


# ------------------------------------------------------------------ DNS sunucusu --

class DNSServer(asyncio.DatagramProtocol):
    def __init__(self, upstream, domains, mode="hepsi", adblock=None):
        self.up, self.domains, self.mode = upstream, domains, mode
        self.adblock = adblock

    def connection_made(self, transport):
        self.transport = transport

    def datagram_received(self, data, addr):
        asyncio.get_running_loop().create_task(self.handle(data, addr))

    async def handle(self, q, addr):
        try:
            parsed = parse_question(q)
        except (IndexError, struct.error):
            parsed = None
        if not parsed:
            return
        name, qtype, q_end = parsed
        if self.adblock is not None and self.adblock.blocked(name):
            self.transport.sendto(nxdomain(q, q_end), addr)
            return
        hit = matches(name, self.domains)
        if qtype == 28 and (hit or self.mode == "hepsi"):
            # AAAA: IPv6'yı kapat; trafik IPv4'ten gitsin ki proxy'den geçebilsin
            self.transport.sendto(empty_answer(q, q_end), addr)
            return
        loop = asyncio.get_running_loop()
        resp = await loop.run_in_executor(None, self.up.resolve, q, (name.lower(), qtype))
        if resp is None:
            self.transport.sendto(servfail(q), addr)
            return
        if hit:
            ips, _ = parse_a_records(resp)
            if ips:
                await nft_add_ips(ips)  # yanıttan ÖNCE: ilk bağlantı da yönlendirilsin
        self.transport.sendto(resp, addr)


# ---------------------------------------------------------------- Şeffaf proxy --

def parse_sni(data):
    """TLS ClientHello'daki sunucu adı (SNI)."""
    try:
        if data[0] != 0x16 or data[5] != 0x01:
            return None
        off = 5 + 4 + 2 + 32
        off += 1 + data[off]                                   # oturum kimliği
        off += 2 + struct.unpack_from("!H", data, off)[0]      # şifre takımları
        off += 1 + data[off]                                   # sıkıştırma
        end = off + 2 + struct.unpack_from("!H", data, off)[0]
        off += 2
        while off + 4 <= end:
            etype, elen = struct.unpack_from("!HH", data, off)
            off += 4
            if etype == 0:
                nlen = struct.unpack_from("!H", data, off + 3)[0]
                return data[off + 5:off + 5 + nlen].decode("ascii", "replace")
            off += elen
    except (IndexError, struct.error):
        pass
    return None


async def handle_transparent(c_reader, c_writer):
    sock = c_writer.get_extra_info("socket")
    family = sock.family
    try:
        if family == socket.AF_INET6:
            raw = sock.getsockopt(socket.IPPROTO_IPV6, SO_ORIGINAL_DST, 28)
            port = struct.unpack_from("!H", raw, 2)[0]
            ip = socket.inet_ntop(socket.AF_INET6, raw[8:24])
        else:
            raw = sock.getsockopt(socket.SOL_IP, SO_ORIGINAL_DST, 16)
            port, ip = struct.unpack_from("!2xH4s", raw)
            ip = socket.inet_ntoa(ip)
    except OSError:
        c_writer.close()
        return
    loop = asyncio.get_running_loop()
    up = socket.socket(family, socket.SOCK_STREAM)
    up.setsockopt(socket.SOL_SOCKET, socket.SO_MARK, MARK)
    up.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
    up.setblocking(False)
    try:
        await asyncio.wait_for(loop.sock_connect(up, (ip, port)), 10)
        s_reader, s_writer = await asyncio.open_connection(sock=up)
    except Exception:
        up.close()
        c_writer.close()
        return
    try:
        first = await core.read_first(c_reader)
    except Exception:
        first = b""
    if first and port == 80:
        # HTTP: istek, "Host:" başlığındaki alan adının ortasından iki TCP parçasına bölünür
        i = first.lower().find(b"\r\nhost:")
        if i >= 0:
            start = i + 7
            while start < len(first) and first[start:start + 1] == b" ":
                start += 1
            end = first.find(b"\r\n", start)
            end = len(first) if end < 0 else end
            cut = start + max(1, (end - start) // 2)
        else:
            cut = 1
        pieces = [first[:cut], first[cut:]]
    elif first:
        pieces = core.fragment_client_hello(first, parse_sni(first) or "")
    else:
        pieces = []
    if pieces:
        for piece in pieces:
            if not piece:
                continue
            s_writer.write(piece)
            await s_writer.drain()
            await asyncio.sleep(0.005)
    await asyncio.gather(core.pipe(c_reader, s_writer), core.pipe(s_reader, c_writer))


# ---------------------------------------------------------------------- main --

async def run():
    domains = load_domains()
    mode = load_mode()
    adblock = load_adblock()
    loop = asyncio.get_running_loop()
    upstream = Upstream()

    transports = []
    for host in ("127.0.0.1", "::1"):
        try:
            t, _ = await loop.create_datagram_endpoint(
                lambda: DNSServer(upstream, domains, mode, adblock), local_addr=(host, DNS_PORT))
            transports.append(t)
        except OSError as e:
            if host == "127.0.0.1":
                raise
            log(f"IPv6 DNS dinlenemedi ({e}), yalnızca IPv4.")
    servers = [await asyncio.start_server(handle_transparent, "127.0.0.1", TP_PORT)]
    try:
        servers.append(await asyncio.start_server(handle_transparent, "::1", TP_PORT))
    except OSError as e:
        log(f"IPv6 proxy dinlenemedi ({e}), IPv6 web trafiğine dokunulmayacak.")

    if adblock is not None:
        adblock_refresher(adblock)
    nft_setup(mode, ipv6=len(servers) > 1)  # dinleyiciler hazır olduktan SONRA yönlendir
    if mode == "hepsi":
        log("Sistem genelinde engel aşma açık: tüm siteler.")
    else:
        log(f"Sistem genelinde engel aşma açık: yalnızca liste ({len(domains)} alan adı).")

    stop = asyncio.Event()
    for sig in (signal.SIGTERM, signal.SIGINT):
        loop.add_signal_handler(sig, stop.set)
    try:
        await stop.wait()
    finally:
        nft_cleanup()
        for srv in servers:
            srv.close()
        for t in transports:
            t.close()
        log("Kapatıldı, kurallar kaldırıldı.")


def main():
    if "--temizle" in sys.argv:
        nft_cleanup()
        return
    if os.geteuid() != 0:
        sys.exit("Bu program root olarak çalışmalı (sistem_kur.sh ile kurun).")
    try:
        asyncio.run(run())
    except Exception as e:
        nft_cleanup()  # yarım kalan kurallar interneti kesmesin
        sys.exit(f"Hata: {e}")


if __name__ == "__main__":
    main()
