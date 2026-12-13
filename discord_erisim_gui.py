#!/usr/bin/env python3
"""
Discord Erişim — masaüstü arayüzü (Linux / Windows / macOS)

- Engel aşma proxy'sini başlatır / durdurur
- Discord'u proxy ile açar
- GitHub'dan otomatik güncellenir (git ile kurulduysa)

Ek kütüphane gerekmez; Tkinter yeterli (Debian/Ubuntu: sudo apt install python3-tk).
"""

import asyncio
import json
import os
import queue
import subprocess
import sys
import threading
import time
import tkinter as tk
from tkinter import messagebox

DIR = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, DIR)
import discord_bypass as core  # noqa: E402

CONFIG_DIR = os.path.join(os.path.expanduser("~"), ".config", "discord-erisim")
CONFIG_FILE = os.path.join(CONFIG_DIR, "ayarlar.json")
DEFAULTS = {
    "port": 8881,
    "auto_start": True,       # açılışta engel aşmayı başlat
    "open_discord": True,     # açılışta Discord'u aç
    "auto_update": True,      # güncellemeleri otomatik indir
    "tray": True,             # üst çubukta (panelde) simge göster
    "theme": "sistem",        # sistem | acik | koyu
    "adblock": True,          # reklam ve izleme sunucularını engelle
}
# Geçici engel aşma açıkken panel simgesi görsün diye bırakılan işaret dosyası
LOCAL_MARK = os.path.join(os.environ.get("XDG_RUNTIME_DIR") or CONFIG_DIR,
                          "discord-erisim-gecici")
TRAY = os.path.join(DIR, "discord_erisim_tray.py")
UPDATE_INTERVAL = 6 * 3600    # saniye

# Renkler: Android uygulamasıyla aynı aile (sinyal sarısı, mürekkep). Açık ve koyu tema;
# masaüstü koyu temadaysa pencere de koyu açılır (Android'deki gece teması gibi).
LIGHT = dict(BG="#FFFFFF", PANEL="#F4F6F8", PANEL_HOVER="#EBEEF2", LINE="#DFE3E8",
             INK="#101418", MUTED="#4B5866", OFF="#9AA4AF", OK="#0A7A4B", ERR="#C2261B",
             SW_ON="#101418", SW_KNOB="#FFFFFF")
DARK = dict(BG="#101418", PANEL="#171D24", PANEL_HOVER="#1F262E", LINE="#2A323B",
            INK="#EEF1F4", MUTED="#A5B0BC", OFF="#5F6A75", OK="#4FD69A", ERR="#FF7A70",
            SW_ON="#FFD84A", SW_KNOB="#101418")
YELLOW = "#FFD84A"
YELLOW_HOVER = "#FFE27A"
YELLOW_INK = "#101418"   # sarı zemin üstünde yazı: iki temada da koyu
YELLOW_SUB = "#5C4D10"   # sarı zemin üstünde ikincil yazı
globals().update(LIGHT)


def system_prefers_dark():
    """GNOME/Ubuntu: renk düzeni ya da tema adı koyu mu?"""
    if not sys.platform.startswith("linux"):
        return False
    for key in ("color-scheme", "gtk-theme"):
        try:
            r = subprocess.run(["gsettings", "get", "org.gnome.desktop.interface", key],
                               capture_output=True, text=True, timeout=3)
        except (OSError, subprocess.TimeoutExpired):
            return False
        if "dark" in r.stdout.lower():
            return True
    return False


def apply_theme(name):
    """name: 'sistem' | 'acik' | 'koyu'"""
    dark = name == "koyu" or (name == "sistem" and system_prefers_dark())
    globals().update(DARK if dark else LIGHT)
    return dark


def load_settings():
    s = dict(DEFAULTS)
    try:
        with open(CONFIG_FILE, encoding="utf-8") as f:
            s.update(json.load(f))
    except Exception:
        pass
    return s


def save_settings(s):
    os.makedirs(CONFIG_DIR, exist_ok=True)
    with open(CONFIG_FILE, "w", encoding="utf-8") as f:
        json.dump(s, f, indent=2)


# ------------------------------------------------------------ Proxy iş parçacığı --

class ProxyRunner:
    """discord_bypass proxy'sini ayrı bir iş parçacığında çalıştırır."""

    def __init__(self):
        self.loop = None
        self.server = None
        self.thread = None
        self.port = None

    @property
    def running(self):
        return self.server is not None

    def start(self, port):
        if self.running:
            return
        ready = threading.Event()
        error = []

        def run():
            loop = asyncio.new_event_loop()
            asyncio.set_event_loop(loop)
            try:
                server = loop.run_until_complete(
                    asyncio.start_server(core.handle_client, "127.0.0.1", port))
            except OSError as e:
                error.append(e)
                ready.set()
                loop.close()
                return
            self.loop, self.server, self.port = loop, server, port
            try:
                os.makedirs(os.path.dirname(LOCAL_MARK), exist_ok=True)
                with open(LOCAL_MARK, "w") as f:
                    f.write(str(os.getpid()))
            except OSError:
                pass
            ready.set()
            try:
                loop.run_forever()
            finally:
                for t in asyncio.all_tasks(loop):
                    t.cancel()
                loop.run_until_complete(asyncio.sleep(0))
                loop.close()

        self.thread = threading.Thread(target=run, daemon=True)
        self.thread.start()
        ready.wait(5)
        if error:
            raise error[0]

    def stop(self):
        if not self.running:
            return
        loop, server = self.loop, self.server
        self.server = self.loop = None
        try:
            os.remove(LOCAL_MARK)
        except OSError:
            pass

        def _stop():
            server.close()
            loop.stop()

        loop.call_soon_threadsafe(_stop)
        self.thread.join(3)


# ------------------------------------------------------------------ Güncelleme --

def git(*args, proxy_port=None, timeout=90):
    cmd = ["git", "-C", DIR]
    if proxy_port:
        cmd += ["-c", f"http.proxy=http://127.0.0.1:{proxy_port}"]
    cmd += list(args)
    r = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
    return r.returncode, r.stdout.strip(), r.stderr.strip()


def current_version():
    try:
        code, out, _ = git("log", "-1", "--format=%h (%cd)", "--date=format:%d.%m.%Y", timeout=5)
        return out if code == 0 else "bilinmiyor"
    except Exception:
        return "bilinmiyor"


def check_and_update(proxy_port, log):
    """GitHub'dan yeni sürüm varsa indirir.

    Dönüş: ("guncel"|"guncellendi"|"hata"|"gitsiz", mesaj, yeniden_baslat_gerekli)
    """
    if not os.path.isdir(os.path.join(DIR, ".git")):
        return "gitsiz", "Otomatik güncelleme için program git clone ile kurulmalı.", False
    try:
        # Önce kendi proxy'mizden (DNS/DPI engeline takılmasın), olmazsa doğrudan
        code, _, err = git("fetch", "-q", "origin", "main", proxy_port=proxy_port)
        if code != 0 and proxy_port:
            code, _, err = git("fetch", "-q", "origin", "main")
        if code != 0:
            return "hata", f"GitHub'a ulaşılamadı: {err.splitlines()[-1] if err else code}", False

        _, local, _ = git("rev-parse", "HEAD")
        _, remote, _ = git("rev-parse", "origin/main")
        if local == remote:
            return "guncel", "Program güncel.", False
        if git("merge-base", "--is-ancestor", "HEAD", "origin/main")[0] != 0:
            return "hata", "Yerel değişiklikler var, otomatik güncellenemedi.", False

        _, changed, _ = git("diff", "--name-only", "HEAD", "origin/main")
        _, count, _ = git("rev-list", "--count", "HEAD..origin/main")
        code, _, err = git("merge", "--ff-only", "-q", "origin/main")
        if code != 0:
            return "hata", "Güncelleme uygulanamadı (yerel değişiklikler olabilir).", False
        log(f"{count} yeni değişiklik indirildi.")

        files = changed.splitlines()
        # Menü kısayolu / simge değiştiyse yeniden kur
        if any(f == "linux_kur.sh" or f.startswith("icons/") for f in files) and sys.platform.startswith("linux"):
            subprocess.run(["bash", os.path.join(DIR, "linux_kur.sh")],
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        restart = any(f.endswith(".py") for f in files if "/" not in f)
        return "guncellendi", "Güncelleme yüklendi.", restart
    except subprocess.TimeoutExpired:
        return "hata", "Güncelleme zaman aşımına uğradı.", False
    except FileNotFoundError:
        return "gitsiz", "git kurulu değil (sudo apt install git).", False


# ------------------------------------------------------- Sistem genelinde mod --

SERVICE = "discord-erisim"
SYS_DIR = "/opt/discord-erisim"


def system_mode_supported():
    return sys.platform.startswith("linux") and os.path.isdir("/run/systemd/system")


def system_state():
    """'yok' (kurulu değil), 'acik', 'kapali'."""
    if not os.path.exists(f"/etc/systemd/system/{SERVICE}.service"):
        return "yok"
    r = subprocess.run(["systemctl", "is-active", "--quiet", SERVICE])
    return "acik" if r.returncode == 0 else "kapali"


def system_adblock():
    """Sistem modunda reklam engelleyici açık mı? (varsayılan: açık)"""
    try:
        with open("/etc/discord-erisim/reklam", encoding="utf-8") as f:
            return f.read().strip() != "kapali"
    except OSError:
        return True


def system_enabled():
    """Bilgisayar açılınca başlıyor mu?"""
    return subprocess.run(["systemctl", "is-enabled", "--quiet", SERVICE]).returncode == 0


def system_switch(on):
    """Açar/kapatır. Kurulumdaki izin kuralı sayesinde şifre sormaz; kapatmak
    geçicidir, bilgisayar yeniden açılınca kendiliğinden açılır."""
    if on and not system_enabled():
        return run_as_root("--ac")
    try:
        r = subprocess.run(["systemctl", "start" if on else "stop", SERVICE],
                           capture_output=True, text=True, timeout=120)
    except subprocess.TimeoutExpired:
        return False, "İşlem zaman aşımına uğradı."
    if r.returncode != 0:
        return False, (r.stderr.strip().splitlines() or ["İşlem iptal edildi."])[-1]
    if on:
        return True, "Engel aşma açıldı."
    return True, "Engel aşma kapatıldı. Bilgisayar yeniden açılınca kendiliğinden açılır."


def system_mode():
    try:
        with open("/etc/discord-erisim/mod", encoding="utf-8") as f:
            return "liste" if f.read().strip() == "liste" else "hepsi"
    except OSError:
        return "hepsi"


def system_outdated():
    """Eski kurulumlarda kendiliğinden güncelleme yok; bir kereliğine eklenmesi gerekir."""
    return not os.path.exists(f"/etc/systemd/system/{SERVICE}-guncelle.timer")


def run_as_root(*args):
    """Sistemin şifre penceresiyle (pkexec) kurulum betiğini çalıştırır."""
    cmd = ["pkexec", "bash", os.path.join(DIR, "sistem_kur.sh"), *args]
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=600)
    except FileNotFoundError:
        return False, "pkexec bulunamadı. Terminalde çalıştırın: sudo bash sistem_kur.sh " + " ".join(args)
    except subprocess.TimeoutExpired:
        return False, "İşlem zaman aşımına uğradı."
    if r.returncode in (126, 127) and not r.stdout:
        return False, "Şifre girilmedi, işlem iptal edildi."
    out = (r.stdout + r.stderr).strip().splitlines()
    return r.returncode == 0, (out[-1] if out else "Bitti.")


# ------------------------------------------------------------------ Görsel parçalar --

APP_DESKTOP = {
    "discord": ["discord.desktop", "com.discordapp.Discord.desktop", "discord_discord.desktop",
                "discord-canary.desktop", "vesktop.desktop", "dev.vencord.Vesktop.desktop"],
    "roblox": ["org.vinegarhq.Sober.desktop"],
}
DESKTOP_DIRS = [os.path.expanduser("~/.local/share/applications"), "/usr/share/applications",
                "/usr/local/share/applications", "/var/lib/flatpak/exports/share/applications",
                os.path.expanduser("~/.local/share/flatpak/exports/share/applications"),
                "/var/lib/snapd/desktop/applications"]
ICON_ROOTS = [os.path.expanduser("~/.local/share/icons"), "/usr/share/icons",
              "/var/lib/flatpak/exports/share/icons",
              os.path.expanduser("~/.local/share/flatpak/exports/share/icons")]


def find_app_icon(app, size=24):
    """Yüklü uygulamanın PNG simgesini bulur (menü girdisindeki Icon= satırından)."""
    for name in APP_DESKTOP.get(app, []):
        for d in DESKTOP_DIRS:
            try:
                with open(os.path.join(d, name), encoding="utf-8") as f:
                    icon = next((ln.split("=", 1)[1].strip() for ln in f
                                 if ln.startswith("Icon=")), None)
            except OSError:
                continue
            if not icon:
                continue
            if os.path.isabs(icon):
                if icon.endswith(".png") and os.path.exists(icon):
                    return icon
                continue
            # En küçük yeterli boyuttan başla: küçültme daha az bozar
            for px in (size, 32, 48, 64, 22, 128, 256, 512):
                for root in ICON_ROOTS:
                    p = os.path.join(root, "hicolor", f"{px}x{px}", "apps", icon + ".png")
                    if os.path.exists(p):
                        return p
            p = os.path.join("/usr/share/pixmaps", icon + ".png")
            if os.path.exists(p):
                return p
    return None


def load_icon(path, size=22):
    """PNG'yi yaklaşık size piksele getirir (yalnızca Tk ile; tamsayı oranlı küçültme)."""
    try:
        img = tk.PhotoImage(file=path)
    except tk.TclError:
        return None
    w = img.width()
    if w <= size:
        return img
    # Önce büyüt sonra küçült: 2/3, 3/4 gibi oranlar da elde edilir
    best, best_err = (1, 1), abs(w - size)
    for z in range(1, 5):
        for sub in range(1, 40):
            err = abs(w * z / sub - size)
            if w * z / sub <= size + 1 and err < best_err:
                best, best_err = (z, sub), err
    z, sub = best
    if z > 1 and w * z > 1200:
        z, sub = 1, max(1, round(w / size))
    return (img.zoom(z) if z > 1 else img).subsample(sub)

def pick_font(*names):
    import tkinter.font as tkfont
    have = set(tkfont.families())
    for n in names:
        if n in have:
            return n
    return "Sans"


def rrect(c, x1, y1, x2, y2, r, **kw):
    """Canvas üzerinde yuvarlatılmış dikdörtgen."""
    r = max(0, min(r, (x2 - x1) / 2, (y2 - y1) / 2))
    pts = [x1 + r, y1, x2 - r, y1, x2, y1, x2, y1 + r, x2, y2 - r, x2, y2,
           x2 - r, y2, x1 + r, y2, x1, y2, x1, y2 - r, x1, y1 + r, x1, y1]
    return c.create_polygon(pts, smooth=True, **kw)


class Btn(tk.Canvas):
    """Yuvarlatılmış düğme. kind: 'primary' (sarı) ya da 'ghost' (çerçeveli)."""

    def __init__(self, master, text, command, kind="ghost", height=40, font=None, image=None):
        super().__init__(master, height=height, bg=master["bg"], highlightthickness=0,
                         bd=0, takefocus=1, cursor="hand2", width=120)
        self.text, self.command, self.kind = text, command, kind
        self.image = image
        self.font = font
        self.hover = self.focus = False
        self.enabled = True
        for ev, fn in (("<Configure>", lambda e: self.draw()),
                       ("<Enter>", lambda e: self._set("hover", True)),
                       ("<Leave>", lambda e: self._set("hover", False)),
                       ("<FocusIn>", lambda e: self._set("focus", True)),
                       ("<FocusOut>", lambda e: self._set("focus", False)),
                       ("<ButtonRelease-1>", self._click),
                       ("<Return>", self._click), ("<space>", self._click)):
            self.bind(ev, fn)

    def _set(self, k, v):
        setattr(self, k, v)
        self.draw()

    def _click(self, _e=None):
        if self.enabled and self.command:
            self.command()

    def configure_btn(self, text=None, enabled=None):
        if text is not None:
            self.text = text
        if enabled is not None:
            self.enabled = enabled
            self.config(cursor="hand2" if enabled else "arrow")
        self.draw()

    def draw(self):
        self.delete("all")
        w, h = self.winfo_width(), self.winfo_height()
        if w < 4:
            return
        if self.kind == "primary":
            fill = YELLOW_HOVER if self.hover and self.enabled else YELLOW
            outline, fg = fill, YELLOW_INK
        else:
            fill = PANEL_HOVER if self.hover and self.enabled else PANEL
            outline, fg = (MUTED if self.hover and self.enabled else LINE), INK
        if not self.enabled:
            fill, outline, fg = BG, LINE, OFF
        rrect(self, 1, 1, w - 1, h - 1, 12, fill=fill, outline=outline, width=1.5)
        if self.focus:
            rrect(self, 3, 3, w - 3, h - 3, 10, fill="",
                  outline=YELLOW_INK if self.kind == "primary" else INK, width=2)
        if self.image is not None:
            # Simge + yazı: sola hizalı, kısayol düğmesi gibi
            x = 16
            self.create_image(x, h / 2, image=self.image, anchor="w")
            self.create_text(x + self.image.width() + 10, h / 2, text=self.text, anchor="w",
                             fill=fg, font=self.font)
        else:
            self.create_text(w / 2, h / 2, text=self.text, fill=fg, font=self.font)


class Switch(tk.Canvas):
    """Açma/kapama anahtarı."""

    def __init__(self, master, value, command):
        super().__init__(master, width=46, height=26, bg=master["bg"], highlightthickness=0,
                         bd=0, takefocus=1, cursor="hand2")
        self.value, self.command, self.focus = value, command, False
        self.enabled = True
        self.bind("<ButtonRelease-1>", self._toggle)
        self.bind("<space>", self._toggle)
        self.bind("<Return>", self._toggle)
        self.bind("<FocusIn>", lambda e: self._f(True))
        self.bind("<FocusOut>", lambda e: self._f(False))
        self.draw()

    def _f(self, v):
        self.focus = v
        self.draw()

    def _toggle(self, _e=None):
        if not self.enabled:
            return
        self.value = not self.value
        self.draw()
        self.command(self.value)

    def set(self, v, enabled=True):
        self.value, self.enabled = bool(v), enabled
        self.draw()

    def draw(self):
        self.delete("all")
        on = self.value
        track = SW_ON if on else LINE
        if not self.enabled:
            track = PANEL
        rrect(self, 2, 3, 44, 23, 10, fill=track, outline=track)
        x = 34 if on else 12
        knob = SW_KNOB if on else ("#FFFFFF" if BG == "#FFFFFF" else MUTED)
        self.create_oval(x - 8, 5, x + 8, 21, fill=knob, outline=knob)
        if self.focus:
            rrect(self, 0, 1, 46, 25, 12, fill="", outline=MUTED if on else INK, width=2)


class Segmented(tk.Canvas):
    """Birkaç seçenekten biri (ör. görünüm: Sistem / Açık / Koyu)."""

    def __init__(self, master, options, value, command, font):
        super().__init__(master, height=30, width=60 * len(options) + 8, bg=master["bg"],
                         highlightthickness=0, bd=0, takefocus=1, cursor="hand2")
        self.options, self.value, self.command, self.font = options, value, command, font
        self.focus = False
        self.bind("<Configure>", lambda e: self.draw())
        self.bind("<ButtonRelease-1>", self._click)
        self.bind("<FocusIn>", lambda e: self._f(True))
        self.bind("<FocusOut>", lambda e: self._f(False))
        self.bind("<Left>", lambda e: self._step(-1))
        self.bind("<Right>", lambda e: self._step(1))

    def _f(self, v):
        self.focus = v
        self.draw()

    def _keys(self):
        return [k for k, _ in self.options]

    def _choose(self, key):
        if key != self.value:
            self.value = key
            self.draw()
            self.command(key)

    def _step(self, d):
        keys = self._keys()
        self._choose(keys[(keys.index(self.value) + d) % len(keys)])

    def _click(self, e):
        w = self.winfo_width()
        i = min(len(self.options) - 1, max(0, int((e.x - 2) / ((w - 4) / len(self.options)))))
        self._choose(self.options[i][0])

    def draw(self):
        self.delete("all")
        w, h = self.winfo_width(), self.winfo_height()
        if w < 10:
            return
        rrect(self, 1, 1, w - 1, h - 1, 10, fill=PANEL,
              outline=INK if self.focus else LINE, width=1.5)
        seg = (w - 4) / len(self.options)
        for i, (key, text) in enumerate(self.options):
            x1 = 2 + i * seg
            sel = key == self.value
            if sel:
                rrect(self, x1 + 2, 4, x1 + seg - 2, h - 4, 8, fill=YELLOW, outline=YELLOW)
            self.create_text(x1 + seg / 2, h / 2, text=text, font=self.font,
                             fill=YELLOW_INK if sel else MUTED)


class StatusTile(tk.Canvas):
    """Logodaki üç çubuk, durumun kendisi: kapalıyken boş, açıkken sarı zeminde dolu."""

    # Logodaki çubuklar (108'lik görüntü alanında x1, x2; y 44..64)
    PILLS = ((33, 46), (50, 58), (62, 75))

    def __init__(self, master, command, fonts):
        super().__init__(master, height=140, bg=master["bg"], highlightthickness=0, bd=0,
                         takefocus=1, cursor="hand2")
        self.command, self.fonts = command, fonts
        self.state, self.title, self.sub = "off", "", ""
        self.lit = 3          # açılış animasyonunda yanan çubuk sayısı
        self.pulse = 0        # meşgulken yanan çubuk
        self.hover = self.focus = False
        self._anim = None
        for ev, fn in (("<Configure>", lambda e: self.draw()),
                       ("<Enter>", lambda e: self._set("hover", True)),
                       ("<Leave>", lambda e: self._set("hover", False)),
                       ("<FocusIn>", lambda e: self._set("focus", True)),
                       ("<FocusOut>", lambda e: self._set("focus", False)),
                       ("<ButtonRelease-1>", lambda e: self.command()),
                       ("<Return>", lambda e: self.command()),
                       ("<space>", lambda e: self.command())):
            self.bind(ev, fn)

    def _set(self, k, v):
        setattr(self, k, v)
        self.draw()

    def show(self, state, title, sub):
        """state: 'on' | 'off' | 'busy' | 'error'"""
        turning_on = state == "on" and self.state != "on"
        self.state, self.title, self.sub = state, title, sub
        if self._anim:
            self.after_cancel(self._anim)
            self._anim = None
        if turning_on:
            self.lit = 0
            self._light_up()
        elif state == "busy":
            self._pulse()
        else:
            self.lit = 3
            self.draw()

    def _light_up(self):
        # Tek hareket: açılınca çubuklar soldan sağa sırayla yanar
        self.lit += 1
        self.draw()
        if self.lit < 3:
            self._anim = self.after(130, self._light_up)
        else:
            self._anim = None

    def _pulse(self):
        self.pulse = (self.pulse + 1) % 3
        self.draw()
        self._anim = self.after(260, self._pulse)

    def draw(self):
        self.delete("all")
        w, h = self.winfo_width(), self.winfo_height()
        if w < 10:
            return
        on = self.state == "on"
        fill = YELLOW if on else PANEL
        if self.hover or self.focus:
            outline = YELLOW_INK if on else MUTED
        else:
            outline = YELLOW if on else LINE
        rrect(self, 1, 1, w - 1, h - 1, 22, fill=fill, outline=outline,
              width=2 if (self.hover or self.focus) else 1.5)

        # Üç çubuk: 46x46'lık logo alanından ölçeklenir
        s, ox, oy = 2.0, 28, h / 2
        for i, (x1, x2) in enumerate(self.PILLS):
            X1, X2 = ox + (x1 - 33) * s, ox + (x2 - 33) * s
            Y1, Y2 = oy - 10 * s, oy + 10 * s
            if self.state == "busy":
                lit = i == self.pulse
                rrect(self, X1, Y1, X2, Y2, 4 * s, fill=YELLOW if lit else PANEL,
                      outline=YELLOW if lit else OFF, width=2)
            elif on:
                lit = i < self.lit
                rrect(self, X1, Y1, X2, Y2, 4 * s, fill=YELLOW_INK if lit else YELLOW,
                      outline=YELLOW_INK, width=2)
            else:
                rrect(self, X1, Y1, X2, Y2, 4 * s, fill="",
                      outline=ERR if self.state == "error" else OFF, width=2)

        tx = ox + 42 * s + 26
        self.create_text(tx, oy - 22, text=self.title, anchor="w",
                         fill=YELLOW_INK if on else INK,
                         font=self.fonts["display"])
        self.create_text(tx, oy + 2, text=self.sub, anchor="nw", width=w - tx - 20,
                         fill=YELLOW_SUB if on else MUTED, font=self.fonts["small"])


# ----------------------------------------------------------------------- Arayüz --

class App:
    def __init__(self, root):
        self.root = root
        self.settings = load_settings()
        self.proxy = ProxyRunner()
        self.events = queue.Queue()
        self.updating = False
        self.sys_busy = False
        self.sys_state = "yok"

        family = pick_font("Inter", "Ubuntu", "Cantarell", "Noto Sans", "DejaVu Sans")
        display = pick_font("Inter Display", family)
        self.fonts = {
            "title": (display, 17, "bold"),
            "display": (display, 22, "bold"),
            "section": (family, 11, "bold"),
            "body": (family, 10),
            "body_b": (family, 10, "bold"),
            "small": (family, 9),
            "link": (family, 9, "underline"),
        }

        self.dark = apply_theme(self.settings["theme"])
        self.more_open = not system_mode_supported()  # geçici mod tek yolsa ayarlar açık
        root.title("Discord Erişim")
        root.configure(bg=BG)
        root.minsize(400, 480)
        icon_path = os.path.join(DIR, "icons", "discord-erisim.png")
        self.icon = None
        if os.path.exists(icon_path):
            try:
                self.icon = tk.PhotoImage(file=icon_path)
                root.iconphoto(True, self.icon)
            except tk.TclError:
                self.icon = None
        root.protocol("WM_DELETE_WINDOW", self.on_close)

        if self.settings["adblock"]:
            core.enable_adblock()  # geçici engel aşmada (yerel proxy) da reklam engellensin
        self.app_icons = {}
        for app in ("discord", "roblox"):
            path = find_app_icon(app)
            self.app_icons[app] = load_icon(path) if path else None
        self.log_lines = []
        self.build()
        self.refresh()
        self.fit(first=True)
        root.after(100, self.process_events)
        root.after(3000, self.poll_state)
        if self.settings["tray"]:
            self.start_tray()

        if "--resume" in sys.argv:
            # Güncelleme sonrası yeniden başlatma: proxy'yi sürdür, Discord'u tekrar açma
            root.after(200, lambda: self.start(open_discord=False))
        elif self.settings["auto_start"] and not self.system_on():
            root.after(200, lambda: self.start(open_discord=self.settings["open_discord"]))
        if self.settings["auto_update"]:
            root.after(3000, self.update_check)
        root.after(UPDATE_INTERVAL * 1000, self.periodic_update)

    # ------------------------------------------------------------------ yerleşim --
    def label(self, master, text, font="body", fg=None, **kw):
        kw.setdefault("anchor", "w")
        return tk.Label(master, text=text, bg=master["bg"], fg=fg or INK, font=self.fonts[font],
                        justify="left", **kw)

    def rule(self, master):
        tk.Frame(master, bg=LINE, height=1).pack(fill="x")

    def switch_row(self, master, title, sub, value, command):
        row = tk.Frame(master, bg=BG)
        row.pack(fill="x", pady=8)
        sw = Switch(row, value, command)
        sw.pack(side="right", padx=(12, 0))
        texts = tk.Frame(row, bg=BG)
        texts.pack(side="left", fill="x", expand=True)
        self.label(texts, title, "body").pack(fill="x")
        sub_lbl = None
        if sub:
            sub_lbl = self.label(texts, sub, "small", fg=MUTED, wraplength=320)
            sub_lbl.pack(fill="x")
        return sw, sub_lbl

    def build(self):
        r = self.root
        outer = self.outer = tk.Frame(r, bg=BG)
        outer.pack(fill="both", expand=True, padx=24, pady=(20, 14))

        # Başlık
        head = tk.Frame(outer, bg=BG)
        head.pack(fill="x")
        if self.icon:
            self.head_icon = self.icon.subsample(max(1, self.icon.width() // 40))
            tk.Label(head, image=self.head_icon, bg=BG).pack(side="left")
        titles = tk.Frame(head, bg=BG)
        titles.pack(side="left", padx=12)
        self.label(titles, "Discord Erişim", "title").pack(fill="x")
        self.label(titles, "Engelli siteleri ve uygulamaları açar", "small", fg=MUTED).pack(fill="x")

        # Durum kutusu: ana eylem
        self.tile = StatusTile(outer, self.tile_action, self.fonts)
        self.tile.pack(fill="x", pady=(18, 6))
        self.tile_hint = self.label(outer, "", "small", fg=MUTED)
        self.tile_hint.pack(fill="x")

        # Sistem modu ayarı
        self.sys_frame = tk.Frame(outer, bg=BG)
        if system_mode_supported():
            self.sys_frame.pack(fill="x", pady=(6, 0))
        self.sys_all_sw, _ = self.switch_row(
            self.sys_frame, "Engelli tüm siteler",
            "Kapalıyken yalnızca Discord ve Roblox", system_mode() == "hepsi",
            self.system_mode_changed)
        self.ad_sw, _ = self.switch_row(
            self.sys_frame if system_mode_supported() else outer, "Reklamları engelle",
            "Reklam ve izleme sunucuları açılmaz", self.ad_value(), self.adblock_changed)
        self.sys_update_btn = Btn(self.sys_frame, "Son bir kez güncelle, sonra hep kendisi güncellesin",
                                  self.system_update,
                                  "primary", height=36, font=self.fonts["body_b"])

        # Uygulamalar ve siteler: yüklüyse uygulamanın kendi simgesiyle
        self.label(outer, "Aç", "section").pack(fill="x", pady=(16, 8))
        grid = tk.Frame(outer, bg=BG)
        grid.pack(fill="x")
        ic = self.app_icons
        items = (("Discord", self.open_discord, ic.get("discord")),
                 ("Roblox", self.open_roblox, ic.get("roblox")),
                 ("discord.com", lambda: self.open_web("https://discord.com/app"), ic.get("discord")),
                 ("roblox.com", lambda: self.open_web("https://www.roblox.com"), ic.get("roblox")))
        for i, (text, fn, img) in enumerate(items):
            b = Btn(grid, text, fn, "ghost", height=46, font=self.fonts["body_b"], image=img)
            b.grid(row=i // 2, column=i % 2, sticky="ew",
                   padx=(0, 5) if i % 2 == 0 else (5, 0), pady=(0, 10))
        grid.columnconfigure(0, weight=1, uniform="a")
        grid.columnconfigure(1, weight=1, uniform="a")

        # Ayarlar: sistem modu varken gerekmez, katlanır
        self.more_head = tk.Frame(outer, bg=BG, cursor="hand2", takefocus=1)
        self.more_head.pack(fill="x", pady=(8, 0))
        self.more_lbl = self.label(self.more_head, "", "section")
        self.more_lbl.pack(side="left")
        self.more_chev = self.label(self.more_head, "", "section", fg=MUTED)
        self.more_chev.pack(side="right")
        for w in (self.more_head, self.more_lbl, self.more_chev):
            w.bind("<Button-1>", lambda e: self.toggle_more())
        self.more_head.bind("<Return>", lambda e: self.toggle_more())
        self.more_head.bind("<space>", lambda e: self.toggle_more())
        self.more = tk.Frame(outer, bg=BG)

        m = self.more
        self.local_sw, self.local_sub = self.switch_row(
            m, "Geçici engel aşma", "Yalnızca bu pencere açıkken çalışır", False,
            self.local_toggle)
        self.rule(m)
        self.opt_sw = {}
        for key, title in (("auto_start", "Pencere açılınca geçici engel aşmayı başlat"),
                           ("open_discord", "Başlatınca Discord'u da aç")):
            self.opt_sw[key], _ = self.switch_row(m, title, None, self.settings[key],
                                                  lambda v, k=key: self.save_opt(k, v))
            self.rule(m)
        self.opt_sw["auto_update"], _ = self.switch_row(
            m, "Güncellemeleri otomatik yükle", None, self.settings["auto_update"],
            lambda v: self.save_opt("auto_update", v))
        if sys.platform.startswith("linux"):
            self.rule(m)
            self.opt_sw["tray"], _ = self.switch_row(
                m, "Üst çubukta simge göster", None, self.settings["tray"],
                self.tray_changed)
        self.rule(m)
        row = tk.Frame(m, bg=BG)
        row.pack(fill="x", pady=8)
        self.label(row, "Görünüm", "body").pack(side="left")
        Segmented(row, (("sistem", "Sistem"), ("acik", "Açık"), ("koyu", "Koyu")),
                  self.settings["theme"], self.theme_changed, self.fonts["small"]).pack(side="right")
        self.show_more(self.more_open)

        # Alt bilgi
        foot = tk.Frame(outer, bg=BG)
        foot.pack(side="bottom", fill="x", pady=(8, 0))
        self.ver_lbl = self.label(foot, f"Sürüm {current_version()}", "small", fg=MUTED)
        self.ver_lbl.pack(side="left")
        self.upd_link = tk.Label(foot, text="Güncellemeleri denetle", bg=BG, fg=INK,
                                 font=self.fonts["link"], cursor="hand2", takefocus=1)
        self.upd_link.pack(side="right")
        self.upd_link.bind("<Button-1>", lambda e: self.update_check())
        self.upd_link.bind("<Return>", lambda e: self.update_check())

        # Son olay (günlük): tek satır, son mesaj
        self.log_lbl = self.label(outer, "", "small", fg=MUTED, wraplength=380, height=2,
                                  anchor="sw")
        self.log_lbl.pack(side="bottom", fill="x", pady=(10, 0))

    # ---------------------------------------------------------------- yardımcılar --
    def log(self, msg):
        """Herhangi bir iş parçacığından güvenle çağrılabilir."""
        self.events.put(("log", msg))

    def _append_log(self, msg):
        print(time.strftime("%H:%M:%S ") + msg, flush=True)
        self.log_lines = (self.log_lines + [time.strftime("%H:%M  ") + msg])[-2:]
        self.log_lbl.config(text="\n".join(self.log_lines))

    def process_events(self):
        try:
            while True:
                kind, data = self.events.get_nowait()
                if kind == "log":
                    self._append_log(data)
                elif kind == "update_done":
                    self.on_update_done(*data)
                elif kind == "system_done":
                    self.on_system_done(*data)
        except queue.Empty:
            pass
        self.root.after(150, self.process_events)

    def ad_value(self):
        if system_mode_supported() and self.sys_state != "yok":
            return system_adblock()
        return self.settings["adblock"]

    def adblock_changed(self, value):
        self.save_opt("adblock", value)
        if value:
            core.enable_adblock()
        else:
            core.disable_adblock()
        if system_mode_supported() and self.sys_state != "yok" and system_adblock() != value:
            self.run_system(("--reklam", "acik" if value else "kapali"),
                            "Reklam engelleyici " + ("açılıyor…" if value else "kapatılıyor…"))
        else:
            self.log("Reklam engelleyici " + ("açık." if value else "kapalı."))

    def show_more(self, open_):
        self.more_open = open_
        self.more_lbl.config(text="Ayarlar")
        self.more_chev.config(text="Gizle" if open_ else "Göster")
        if open_:
            self.more.pack(fill="x", after=self.more_head, pady=(4, 0))
        else:
            self.more.pack_forget()

    def toggle_more(self):
        self.show_more(not self.more_open)
        self.fit()

    def fit(self, first=False):
        """Pencere yüksekliğini içeriğe göre ayarla (ayarlar açılıp kapanınca)."""
        self.root.update_idletasks()
        h = self.outer.winfo_reqheight() + 34
        h = min(h, self.root.winfo_screenheight() - 80)
        w = 440 if first else max(400, self.root.winfo_width())
        self.root.geometry(f"{w}x{h}")

    def theme_changed(self, value):
        self.save_opt("theme", value)
        self.rebuild()

    def rebuild(self):
        """Temayı değiştirip arayüzü yeniden çizer (geçici engel aşma sürer)."""
        self.dark = apply_theme(self.settings["theme"])
        for w in self.root.winfo_children():
            w.destroy()
        self.root.configure(bg=BG)
        self.build()
        self.log_lbl.config(text="\n".join(self.log_lines[-2:]))
        self.refresh()
        self.fit()

    def poll_state(self):
        """Panel simgesinden yapılan değişiklikler pencereye de yansısın."""
        if not self.sys_busy:
            if (self.settings["theme"] == "sistem"
                    and system_prefers_dark() != self.dark):
                self.rebuild()  # masaüstü teması değişti
            else:
                self.refresh()
        self.root.after(3000, self.poll_state)

    def start_tray(self):
        if not sys.platform.startswith("linux"):
            return
        r = subprocess.run([sys.executable, "-c",
                            "import gi; gi.require_version('Gtk', '3.0'); "
                            "from gi.repository import Gtk"],
                           capture_output=True)
        if r.returncode != 0:
            self.log("Üst çubuk simgesi için şunu kurun: "
                     "sudo apt install python3-gi gir1.2-ayatanaappindicator3-0.1")
            return
        subprocess.Popen([sys.executable, TRAY], start_new_session=True,
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

    def tray_changed(self, value):
        self.save_opt("tray", value)
        if value:
            self.start_tray()
        else:
            subprocess.run([sys.executable, TRAY, "--kaldir"])
            subprocess.run(["pkill", "-f", TRAY], capture_output=True)

    def system_on(self):
        return system_mode_supported() and system_state() == "acik"

    def save_opt(self, key, value):
        self.settings[key] = value
        save_settings(self.settings)

    # -------------------------------------------------------------------- durum --
    def refresh(self):
        """Durum kutusunu ve satırları güncel duruma göre çizer."""
        local = self.proxy.running
        self.local_sw.set(local)
        if local and not self.more_open:
            self.show_more(True)  # geçici mod açıkken anahtarı görünür kalsın
            self.root.after_idle(self.fit)
        if self.sys_busy:
            return
        if system_mode_supported():
            self.sys_state = system_state()
            mode_all = system_mode() == "hepsi"
            self.sys_all_sw.set(mode_all)
            self.ad_sw.set(self.ad_value())
            if self.sys_state == "acik":
                what = "Engelli siteler ve uygulamalar" if mode_all else "Discord ve Roblox"
                self.tile.show("on", "Açık", f"{what} açılır. Bilgisayar açılınca "
                                             "kendiliğinden başlar.")
                self.tile_hint.config(text="Kapatmak için kutuya tıklayın.")
            elif self.sys_state == "kapali":
                if system_enabled():
                    self.tile.show("off", "Kapalı", "Geçici olarak kapalı. Bilgisayar yeniden "
                                                    "açılınca kendiliğinden açılır.")
                    self.tile_hint.config(text="Açmak için kutuya tıklayın.")
                else:
                    self.tile.show("off", "Kapalı", "Kurulu ama kapalı. Açmak için tıklayın.")
                    self.tile_hint.config(
                        text="Açınca bilgisayar her açıldığında kendiliğinden başlar.")
            else:
                self.tile.show("off", "Kapalı", "Bir kere kurun, her zaman açık kalsın. "
                                                "Tıklayınca şifreniz istenir.")
                self.tile_hint.config(text="Kurmadan denemek için aşağıdaki geçici engel aşmayı açın.")
            outdated = self.sys_state != "yok" and system_outdated()
            if outdated and not self.sys_update_btn.winfo_ismapped():
                self.sys_update_btn.pack(fill="x", pady=(2, 4))
            elif not outdated and self.sys_update_btn.winfo_ismapped():
                self.sys_update_btn.pack_forget()
        else:
            # systemd yoksa durum kutusu geçici engel aşmayı yönetir
            if local:
                self.tile.show("on", "Açık", "Discord ve Roblox'u aşağıdan açın.")
                self.tile_hint.config(text="Kapatmak için kutuya tıklayın.")
            else:
                self.tile.show("off", "Kapalı", "Açmak için tıklayın.")
                self.tile_hint.config(text="")
        self.local_sub.config(
            text=f"Açık, proxy 127.0.0.1:{self.settings['port']}" if local
            else "Yalnızca bu pencere açıkken çalışır")

    # ------------------------------------------------------------- sistem modu --
    def tile_action(self):
        if not system_mode_supported():
            self.toggle()
            return
        if self.sys_busy:
            return
        if self.sys_state == "acik":
            self.run_system(lambda: system_switch(False), "Kapatılıyor…")
        elif self.sys_state == "kapali":
            self.run_system(lambda: system_switch(True), "Açılıyor…")
        else:
            mode = "hepsi" if self.sys_all_sw.value else "liste"
            self.run_system(("--ile-mod", mode), "Kuruluyor… şifre penceresi açılacak.")

    def system_update(self):
        self.run_system(("--yenile",), "Güncelleniyor… şifre penceresi son kez açılacak.")

    def system_mode_changed(self, value):
        if self.sys_state == "yok":
            return  # kurulumda seçilen mod kullanılır
        self.run_system(("--mod", "hepsi" if value else "liste"),
                        "Mod değiştiriliyor… şifre penceresi açılacak.")

    def run_system(self, args, busy_text):
        self.sys_busy = True
        self.tile.show("busy", "Bekleyin", busy_text)
        self.tile_hint.config(text="")
        self.log(busy_text)

        def work():
            ok, msg = args() if callable(args) else run_as_root(*args)
            self.events.put(("system_done", (ok, msg)))

        threading.Thread(target=work, daemon=True).start()

    def on_system_done(self, ok, msg):
        self.sys_busy = False
        self.log(msg)
        self.refresh()
        if not ok:
            self.tile.show("error", "Olmadı", msg)

    # ---------------------------------------------------- geçici engel aşma --
    def local_toggle(self, value):
        if value:
            self.start(open_discord=self.settings["open_discord"])
        else:
            self.toggle()

    def start(self, open_discord=False):
        port = self.settings["port"]
        try:
            self.proxy.start(port)
        except OSError:
            self.log(f"{port} portu kullanımda. Uygulama başka bir pencerede açık olabilir.")
            self.refresh()
            return
        self.log("Geçici engel aşma açıldı.")
        self.refresh()
        if open_discord:
            self.open_discord()

    def stop(self):
        self.proxy.stop()
        self.log("Geçici engel aşma kapatıldı.")
        self.refresh()

    def toggle(self):
        if self.proxy.running:
            if self.apps_running() and not messagebox.askyesno(
                    "Discord Erişim", f"{self.apps_running()} açık. Kapatırsan bağlantısı kesilir.\n"
                                      "Yine de kapatılsın mı?"):
                self.refresh()
                return
            self.stop()
        else:
            self.start(open_discord=self.settings["open_discord"])

    # ------------------------------------------------------------- uygulamalar --
    def ready(self):
        """Uygulama açmaya hazır mı? 'local' | 'system' | None"""
        if self.proxy.running:
            return "local"
        if self.system_on():
            return "system"
        self.log("Önce engel aşmayı açın: yukarıdaki kutuya ya da geçici engel aşmaya tıklayın.")
        return None

    def open_discord(self):
        how = self.ready()
        if how == "system":
            exe = core.find_discord()
            if not exe:
                self.log("Discord bulunamadı. Önce Discord'u kurun.")
                return
            subprocess.Popen(exe if isinstance(exe, list) else [exe], start_new_session=True,
                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            self.log("Discord açılıyor.")
        elif how == "local":
            if sys.platform.startswith("linux") and core.discord_running():
                self.log("Açık Discord kapatılıp engel aşmayla yeniden açılıyor.")
                core.kill_discord()
                self.root.after(1200, self._launch)
            else:
                self._launch()

    def apps_running(self):
        names = []
        if core.discord_running():
            names.append("Discord")
        if core.sober_running():
            names.append("Roblox")
        return " ve ".join(names)

    def open_roblox(self):
        how = self.ready()
        if how == "system":
            if not core.sober_installed():
                self.log("Sober bulunamadı. Kurmak için: flatpak install flathub org.vinegarhq.Sober")
                return
            subprocess.Popen(["flatpak", "run", core.SOBER_ID], start_new_session=True,
                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            self.log("Roblox (Sober) açılıyor.")
        elif how == "local":
            if core.sober_running():
                self.log("Açık Roblox kapatılıp engel aşmayla yeniden açılıyor.")
                core.kill_sober()
                self.root.after(1500, self._launch_roblox)
            else:
                self._launch_roblox()

    def open_web(self, url):
        how = self.ready()
        if how == "system":
            import webbrowser
            webbrowser.open(url)
            self.log(f"{url} açılıyor.")
        elif how == "local":
            name = core.launch_browser(self.settings["port"], url)
            if name:
                self.log(f"{url} açılıyor ({name}, ayrı profil).")
            else:
                self.log("Tarayıcı bulunamadı (Chrome, Chromium, Brave, Edge, Firefox).")

    def _launch_roblox(self):
        if core.launch_roblox(self.settings["port"]):
            self.log("Roblox (Sober) açılıyor.")
        else:
            self.log("Sober bulunamadı. Kurmak için: flatpak install flathub org.vinegarhq.Sober")

    def _launch(self):
        if core.launch_discord(self.settings["port"]):
            self.log("Discord açılıyor.")
        else:
            self.log("Discord bulunamadı. Önce Discord'u kurun.")

    # --------------------------------------------------------------- güncelleme --
    def update_check(self):
        if self.updating:
            return
        self.updating = True
        self.upd_link.config(text="Denetleniyor…")
        port = self.settings["port"] if self.proxy.running else None

        def work():
            try:
                result = check_and_update(port, self.log)
            except Exception as e:  # beklenmeyen hata arayüzü düşürmesin
                result = ("hata", f"Güncelleme hatası: {e}", False)
            self.events.put(("update_done", result))

        threading.Thread(target=work, daemon=True).start()

    def periodic_update(self):
        if self.settings["auto_update"]:
            self.update_check()
        self.root.after(UPDATE_INTERVAL * 1000, self.periodic_update)

    def on_update_done(self, status, msg, restart):
        self.updating = False
        self.upd_link.config(text="Güncellemeleri denetle")
        self.log(msg)
        self.ver_lbl.config(text=f"Sürüm {current_version()}")
        self.refresh()
        if status == "guncellendi" and restart:
            self.log("Yeni sürüm 3 saniye içinde başlatılıyor…")
            self.root.after(3000, self.restart)

    def restart(self):
        was_running = self.proxy.running
        self.proxy.stop()
        args = [sys.executable, os.path.abspath(__file__)]
        if was_running:
            args.append("--resume")  # Discord'u yeniden açmadan proxy'yi sürdür
        os.execv(sys.executable, args)

    def on_close(self):
        running = self.apps_running() if self.proxy.running else ""
        if running:
            if not messagebox.askyesno(
                    "Discord Erişim",
                    f"{running} açık. Pencereyi kapatırsan geçici engel aşma durur ve\n"
                    "bağlantısı kesilir. Kapatılsın mı?"):
                return
        self.proxy.stop()
        self.root.destroy()


WM_CLASS = "Discord-erisim"   # Tk, className'in ilk harfini büyütür


def fix_desktop_entry():
    """Eski kurulumlarda menü girdisine pencere sınıfını ekler; böylece görev çubuğunda
    "Tk" ve dişli yerine Discord Erişim adı ve simgesi görünür."""
    path = os.path.join(os.path.expanduser("~"), ".local", "share", "applications",
                        "discord-erisim.desktop")
    try:
        with open(path, encoding="utf-8") as f:
            text = f.read()
        if "StartupWMClass=" in text:
            return
        with open(path, "w", encoding="utf-8") as f:
            f.write(text.rstrip("\n") + f"\nStartupWMClass={WM_CLASS}\n")
    except OSError:
        pass


def main():
    if sys.platform.startswith("linux"):
        fix_desktop_entry()
    # className: görev çubuğu pencereyi discord-erisim.desktop ile eşleştirsin
    root = tk.Tk(className="discord-erisim")
    App(root)
    root.mainloop()


if __name__ == "__main__":
    main()
