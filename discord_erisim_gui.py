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
}
UPDATE_INTERVAL = 6 * 3600    # saniye

# Renkler (Android uygulamasıyla aynı)
BG = "#101418"
PANEL = "#1A2027"
FG = "#E8EAED"
MUTED = "#8B949E"
YELLOW = "#FFD84A"
INK = "#101418"
GREEN = "#3FB950"
RED = "#F85149"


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
        code, out, _ = git("log", "-1", "--format=%h · %cd", "--date=format:%d.%m.%Y", timeout=5)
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


def system_mode():
    try:
        with open("/etc/discord-erisim/mod", encoding="utf-8") as f:
            return "liste" if f.read().strip() == "liste" else "hepsi"
    except OSError:
        return "hepsi"


def system_outdated():
    """Kurulu kopya depodakinden eski mi? (arayüz kendini güncelleyince olur)"""
    for f in ("discord_bypass.py", "discord_sistem.py"):
        try:
            with open(os.path.join(DIR, f), "rb") as a, open(os.path.join(SYS_DIR, f), "rb") as b:
                if a.read() != b.read():
                    return True
        except OSError:
            return True
    return False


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


# ----------------------------------------------------------------------- Arayüz --

class App:
    def __init__(self, root):
        self.root = root
        self.settings = load_settings()
        self.proxy = ProxyRunner()
        self.events = queue.Queue()
        self.updating = False

        root.title("Discord Erişim")
        root.configure(bg=BG)
        root.geometry("420x780")
        root.minsize(380, 500)
        icon_path = os.path.join(DIR, "icons", "discord-erisim.png")
        if os.path.exists(icon_path):
            try:
                self.icon = tk.PhotoImage(file=icon_path)
                root.iconphoto(True, self.icon)
            except tk.TclError:
                self.icon = None
        root.protocol("WM_DELETE_WINDOW", self.on_close)

        self.build()
        self.refresh_status()
        self.refresh_system()
        root.after(100, self.process_events)

        if "--resume" in sys.argv:
            # Güncelleme sonrası yeniden başlatma: proxy'yi sürdür, Discord'u tekrar açma
            root.after(200, lambda: self.start(open_discord=False))
        elif self.settings["auto_start"]:
            root.after(200, lambda: self.start(open_discord=self.settings["open_discord"]))
        if self.settings["auto_update"]:
            root.after(3000, self.update_check)
        root.after(UPDATE_INTERVAL * 1000, self.periodic_update)

    # ---- yerleşim
    def build(self):
        r = self.root
        pad = {"padx": 20}

        head = tk.Frame(r, bg=BG)
        head.pack(fill="x", pady=(20, 10), **pad)
        if getattr(self, "icon", None):
            small = self.icon.subsample(max(1, self.icon.width() // 48))
            self.head_icon = small
            tk.Label(head, image=small, bg=BG).pack(side="left")
        titles = tk.Frame(head, bg=BG)
        titles.pack(side="left", padx=12)
        tk.Label(titles, text="Discord Erişim", bg=BG, fg=FG,
                 font=("Sans", 16, "bold")).pack(anchor="w")
        tk.Label(titles, text="Şifreli DNS + SNI parçalama", bg=BG, fg=MUTED,
                 font=("Sans", 9)).pack(anchor="w")

        # Durum kartı
        card = tk.Frame(r, bg=PANEL)
        card.pack(fill="x", pady=10, **pad)
        row = tk.Frame(card, bg=PANEL)
        row.pack(fill="x", padx=16, pady=(16, 4))
        self.dot = tk.Canvas(row, width=14, height=14, bg=PANEL, highlightthickness=0)
        self.dot.pack(side="left")
        self.dot_id = self.dot.create_oval(2, 2, 12, 12, fill=RED, outline="")
        self.status_lbl = tk.Label(row, text="", bg=PANEL, fg=FG, font=("Sans", 12, "bold"))
        self.status_lbl.pack(side="left", padx=8)
        self.detail_lbl = tk.Label(card, text="", bg=PANEL, fg=MUTED, font=("Sans", 9),
                                   justify="left", anchor="w")
        self.detail_lbl.pack(fill="x", padx=16, pady=(0, 12))

        self.main_btn = tk.Button(card, text="", command=self.toggle, bg=YELLOW, fg=INK,
                                  activebackground="#FFE27A", activeforeground=INK,
                                  relief="flat", bd=0, font=("Sans", 12, "bold"),
                                  cursor="hand2", height=2, highlightthickness=0)
        self.main_btn.pack(fill="x", padx=16, pady=(0, 8))
        self.discord_btn = tk.Button(card, text="Discord'u aç", command=self.open_discord,
                                     bg=PANEL, fg=YELLOW, activebackground=BG,
                                     activeforeground=YELLOW, relief="solid", bd=1,
                                     highlightbackground=YELLOW, font=("Sans", 10, "bold"),
                                     cursor="hand2")
        self.discord_btn.pack(fill="x", padx=16, pady=(0, 8))
        self.roblox_btn = tk.Button(card, text="Roblox'u aç (Sober)", command=self.open_roblox,
                                    bg=PANEL, fg=YELLOW, activebackground=BG,
                                    activeforeground=YELLOW, relief="solid", bd=1,
                                    highlightbackground=YELLOW, font=("Sans", 10, "bold"),
                                    cursor="hand2")
        self.roblox_btn.pack(fill="x", padx=16, pady=(0, 10))

        tk.Label(card, text="Tarayıcıda aç", bg=PANEL, fg=MUTED, font=("Sans", 9, "bold"),
                 anchor="w").pack(fill="x", padx=16)
        web = tk.Frame(card, bg=PANEL)
        web.pack(fill="x", padx=16, pady=(4, 16))
        self.web_btns = []
        for i, (label, url) in enumerate((("discord.com", "https://discord.com/app"),
                                          ("roblox.com", "https://www.roblox.com"))):
            b = tk.Button(web, text=label, command=lambda u=url: self.open_web(u),
                          bg=PANEL, fg=YELLOW, activebackground=BG, activeforeground=YELLOW,
                          relief="solid", bd=1, highlightbackground=YELLOW,
                          font=("Sans", 10, "bold"), cursor="hand2")
            b.grid(row=0, column=i, sticky="ew", padx=(0, 4) if i == 0 else (4, 0))
            web.columnconfigure(i, weight=1)
            self.web_btns.append(b)

        # Sistem genelinde mod kartı
        self.sys_card = tk.Frame(r, bg=PANEL)
        if system_mode_supported():
            self.sys_card.pack(fill="x", pady=(0, 6), **pad)
        srow = tk.Frame(self.sys_card, bg=PANEL)
        srow.pack(fill="x", padx=16, pady=(12, 2))
        self.sys_dot = tk.Canvas(srow, width=14, height=14, bg=PANEL, highlightthickness=0)
        self.sys_dot.pack(side="left")
        self.sys_dot_id = self.sys_dot.create_oval(2, 2, 12, 12, fill=MUTED, outline="")
        tk.Label(srow, text="Sistem genelinde (VPN gibi)", bg=PANEL, fg=FG,
                 font=("Sans", 11, "bold")).pack(side="left", padx=8)
        self.sys_lbl = tk.Label(self.sys_card, text="", bg=PANEL, fg=MUTED, font=("Sans", 9),
                                justify="left", anchor="w", wraplength=330)
        self.sys_lbl.pack(fill="x", padx=16)
        self.sys_btn = tk.Button(self.sys_card, text="", command=self.system_action,
                                 bg=PANEL, fg=YELLOW, activebackground=BG,
                                 activeforeground=YELLOW, relief="solid", bd=1,
                                 highlightbackground=YELLOW, font=("Sans", 10, "bold"),
                                 cursor="hand2")
        self.sys_all = tk.BooleanVar(value=system_mode() == "hepsi")
        self.sys_all_chk = tk.Checkbutton(
            self.sys_card, text="Engelli tüm siteler (önerilen)",
            variable=self.sys_all, command=self.system_mode_changed, bg=PANEL, fg=FG,
            selectcolor=BG, activebackground=PANEL, activeforeground=FG,
            highlightthickness=0, bd=0, font=("Sans", 9), anchor="w")
        self.sys_all_chk.pack(fill="x", padx=14, pady=(4, 0))
        self.sys_btn.pack(fill="x", padx=16, pady=(6, 12))
        self.sys_busy = False

        # Ayarlar
        opts = tk.Frame(r, bg=BG)
        opts.pack(fill="x", pady=(4, 4), **pad)
        self.vars = {}
        for key, text in (("auto_start", "Açılışta engel aşmayı başlat"),
                          ("open_discord", "Açılışta Discord'u da aç"),
                          ("auto_update", "Güncellemeleri otomatik yükle")):
            v = tk.BooleanVar(value=self.settings[key])
            self.vars[key] = v
            tk.Checkbutton(opts, text=text, variable=v, command=self.save_opts,
                           bg=BG, fg=FG, selectcolor=PANEL, activebackground=BG,
                           activeforeground=FG, highlightthickness=0, bd=0,
                           font=("Sans", 10), anchor="w").pack(fill="x", pady=1)

        # Alt bilgi: sürüm + güncelleme
        foot = tk.Frame(r, bg=BG)
        foot.pack(side="bottom", fill="x", pady=(8, 14), **pad)
        self.ver_lbl = tk.Label(foot, text=f"Sürüm: {current_version()}", bg=BG, fg=MUTED,
                                font=("Sans", 9))
        self.ver_lbl.pack(side="left")
        self.upd_btn = tk.Button(foot, text="Güncellemeleri denetle", command=self.update_check,
                                 bg=BG, fg=YELLOW, activebackground=BG, activeforeground=YELLOW,
                                 relief="flat", bd=0, font=("Sans", 9, "underline"),
                                 cursor="hand2", highlightthickness=0)
        self.upd_btn.pack(side="right")

        # Günlük
        tk.Label(r, text="Günlük", bg=BG, fg=MUTED, font=("Sans", 9, "bold"),
                 anchor="w").pack(fill="x", pady=(10, 2), **pad)
        self.log_box = tk.Text(r, height=4, bg=PANEL, fg=FG, relief="flat", bd=0,
                               font=("Monospace", 9), wrap="word", state="disabled",
                               highlightthickness=0, padx=8, pady=6)
        self.log_box.pack(fill="both", expand=True, **pad)

    # ---- yardımcılar
    def log(self, msg):
        """Herhangi bir iş parçacığından güvenle çağrılabilir."""
        self.events.put(("log", msg))

    def _append_log(self, msg):
        self.log_box.configure(state="normal")
        self.log_box.insert("end", time.strftime("%H:%M  ") + msg + "\n")
        self.log_box.see("end")
        self.log_box.configure(state="disabled")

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

    def refresh_system(self):
        if not system_mode_supported() or self.sys_busy:
            return
        state = system_state()
        if state == "acik":
            color, btn = GREEN, "Kapat"
            text = ("Açık. Bilgisayar açılınca kendiliğinden başlar; "
                    + ("engelli siteler ve uygulamalar" if system_mode() == "hepsi"
                       else "Discord ve Roblox")
                    + " ayar gerekmeden engelsiz çalışır.")
            if system_outdated():
                btn, text = "Güncelle", "Yeni sürüm var. Sistem modunu güncellemek için tıklayın."
        elif state == "kapali":
            color, btn = RED, "Aç"
            text = "Kurulu ama kapalı."
        else:
            color, btn = MUTED, "Kur ve aç"
            text = ("Bir kere kurun, her zaman çalışsın: bu pencereyi açmanız bile gerekmez. "
                    "Kurulumda şifreniz istenir.")
        self.sys_state = state
        self.sys_all.set(system_mode() == "hepsi")
        self.sys_dot.itemconfig(self.sys_dot_id, fill=color)
        self.sys_lbl.config(text=text)
        self.sys_btn.config(text=btn, state="normal")
        if not self.proxy.running:
            self.refresh_status()

    def system_action(self):
        if self.sys_busy:
            return
        label = self.sys_btn.cget("text")
        args = {"Kapat": ("--kapat",), "Aç": ("--ac",)}.get(
            label, ("--ile-mod", "hepsi" if self.sys_all.get() else "liste"))
        if label == "Kapat" and not messagebox.askyesno(
                "Discord Erişim", "Sistem genelinde engel aşma kapatılsın mı?\n"
                                  "Bilgisayar açılınca da başlamaz."):
            return
        self.sys_busy = True
        self.sys_btn.config(state="disabled", text="Bekleyin…")
        self.log({"Kapat": "Sistem modu kapatılıyor…", "Aç": "Sistem modu açılıyor…"}
                 .get(label, "Sistem modu kuruluyor (şifre penceresi açılacak)…"))

        def work():
            ok, msg = run_as_root(*args)
            self.events.put(("system_done", (ok, msg)))

        threading.Thread(target=work, daemon=True).start()

    def system_mode_changed(self):
        if self.sys_busy:
            return
        mode = "hepsi" if self.sys_all.get() else "liste"
        if system_state() == "yok":
            return  # kurulumda varsayılan "hepsi"; kurulmadan değiştirmek için root gerekmez
        self.sys_busy = True
        self.sys_btn.config(state="disabled", text="Bekleyin…")
        self.log("Sistem modu değiştiriliyor (şifre penceresi açılacak)…")

        def work():
            ok, msg = run_as_root("--mod", mode)
            self.events.put(("system_done", (ok, msg)))

        threading.Thread(target=work, daemon=True).start()

    def on_system_done(self, ok, msg):
        self.sys_busy = False
        self.log(msg if ok else "Sistem modu: " + msg)
        self.refresh_system()

    def refresh_status(self):
        port = self.settings["port"]
        if self.proxy.running:
            self.dot.itemconfig(self.dot_id, fill=GREEN)
            self.status_lbl.config(text="Engel aşma açık")
            self.detail_lbl.config(text=f"Proxy: 127.0.0.1:{port}\n"
                                        "Discord ve Roblox'u bu uygulamadan açın.")
            self.main_btn.config(text="Durdur")
            self.discord_btn.config(state="normal")
            self.roblox_btn.config(state="normal")
            for b in self.web_btns:
                b.config(state="normal")
        else:
            self.dot.itemconfig(self.dot_id, fill=RED)
            self.status_lbl.config(text="Engel aşma kapalı")
            if system_mode_supported() and system_state() == "acik":
                self.status_lbl.config(text="Sistem modu açık")
                self.dot.itemconfig(self.dot_id, fill=GREEN)
                self.detail_lbl.config(text="Burayı başlatmanıza gerek yok: Discord ve Roblox'u\n"
                                            "normal şekilde açabilirsiniz.")
            else:
                self.detail_lbl.config(text="Başlatınca Discord engelsiz açılır.\n ")
            self.main_btn.config(text="Başlat")
            self.discord_btn.config(state="disabled")
            self.roblox_btn.config(state="disabled")
            for b in self.web_btns:
                b.config(state="disabled")

    def save_opts(self):
        for k, v in self.vars.items():
            self.settings[k] = v.get()
        save_settings(self.settings)

    # ---- eylemler
    def start(self, open_discord=False):
        port = self.settings["port"]
        try:
            self.proxy.start(port)
        except OSError:
            self.log(f"{port} portu kullanımda. Uygulama başka bir pencerede açık olabilir.")
            self.refresh_status()
            return
        self.log("Engel aşma başlatıldı.")
        self.refresh_status()
        if open_discord:
            self.open_discord()

    def stop(self):
        self.proxy.stop()
        self.log("Engel aşma durduruldu.")
        self.refresh_status()

    def toggle(self):
        if self.proxy.running:
            if self.apps_running() and not messagebox.askyesno(
                    "Discord Erişim", f"{self.apps_running()} açık. Durdurursan bağlantısı kesilir.\n"
                                      "Yine de durdurulsun mu?"):
                return
            self.stop()
        else:
            self.start(open_discord=self.settings["open_discord"])

    def open_discord(self):
        if not self.proxy.running:
            return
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
        if not self.proxy.running:
            return
        if core.sober_running():
            self.log("Açık Roblox kapatılıp engel aşmayla yeniden açılıyor.")
            core.kill_sober()
            self.root.after(1500, self._launch_roblox)
        else:
            self._launch_roblox()

    def open_web(self, url):
        if not self.proxy.running:
            return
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

    # ---- güncelleme
    def update_check(self):
        if self.updating:
            return
        self.updating = True
        self.upd_btn.config(state="disabled", text="Denetleniyor…")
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
        self.upd_btn.config(state="normal", text="Güncellemeleri denetle")
        self.log(msg)
        self.ver_lbl.config(text=f"Sürüm: {current_version()}")
        self.refresh_system()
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
                    f"{running} açık. Pencereyi kapatırsan engel aşma durur ve\n"
                    "bağlantısı kesilir. Kapatılsın mı?"):
                return
        self.proxy.stop()
        self.root.destroy()


def main():
    root = tk.Tk()
    App(root)
    root.mainloop()


if __name__ == "__main__":
    main()
