#!/usr/bin/env python3
"""Discord Erişim panel simgesi (sistem tepsisi).

Üst çubukta durumu gösterir: sarı simge açık, gri simge kapalı.
Tıklayınca menü: aç/kapat, Discord, Roblox, siteler, pencereyi aç.
Oturum açılınca kendiliğinden başlar (~/.config/autostart).
"""
import importlib
import os
import socket
import subprocess
import sys
import threading

DIR = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, DIR)

import gi  # noqa: E402

gi.require_version("Gtk", "3.0")
from gi.repository import GLib, Gtk  # noqa: E402

import discord_bypass as core  # noqa: E402
import discord_erisim_gui as gui  # noqa: E402  (yalnızca yardımcı işlevler)

ICONS = os.path.join(DIR, "icons")
AUTOSTART = os.path.join(os.path.expanduser("~"), ".config", "autostart",
                         "discord-erisim-panel.desktop")


def load_indicator():
    for name in ("AyatanaAppIndicator3", "AppIndicator3"):
        try:
            gi.require_version(name, "0.1")
            return importlib.import_module("gi.repository." + name)
        except (ValueError, ImportError):
            continue
    return None


def single_instance():
    """Aynı kullanıcı için ikinci kopyayı açmaz."""
    s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    try:
        s.bind(f"\0discord-erisim-panel-{os.getuid()}")
    except OSError:
        return None
    return s


def install_autostart():
    os.makedirs(os.path.dirname(AUTOSTART), exist_ok=True)
    text = (
        "[Desktop Entry]\n"
        "Type=Application\n"
        "Name=Discord Erişim (panel simgesi)\n"
        "Comment=Engel aşmanın durumunu üst çubukta gösterir\n"
        f"Exec=python3 \"{os.path.join(DIR, 'discord_erisim_tray.py')}\"\n"
        f"Icon={os.path.join(ICONS, 'discord-erisim.png')}\n"
        "Terminal=false\n"
        "X-GNOME-Autostart-enabled=true\n"
        "X-GNOME-Autostart-Delay=3\n"
    )
    try:
        with open(AUTOSTART, encoding="utf-8") as f:
            if f.read() == text:
                return
    except OSError:
        pass
    with open(AUTOSTART, "w", encoding="utf-8") as f:
        f.write(text)


def local_running():
    """Pencerenin geçici engel aşması açık mı? (pencere işaret dosyası bırakır)"""
    try:
        with open(gui.LOCAL_MARK, encoding="utf-8") as f:
            pid = int(f.read().strip())
        os.kill(pid, 0)
        return True
    except (OSError, ValueError):
        return False


def spawn(cmd):
    subprocess.Popen(cmd, start_new_session=True,
                     stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


class Tray:
    def __init__(self):
        self.busy = False
        self.state = None
        self.indicator = None
        self.status_icon = None

        self.menu = Gtk.Menu()
        self.status_item = self._item("", None)
        self.status_item.set_sensitive(False)
        self.toggle_item = self._item("", self.toggle)
        self._syncing = False
        self.ad_item = Gtk.CheckMenuItem(label="Reklamları engelle")
        self.ad_item.connect("toggled", self.ad_toggled)
        self.menu.append(self.ad_item)
        self.menu.append(Gtk.SeparatorMenuItem())
        self.app_items = [
            self._item("Discord'u aç", self.open_discord),
            self._item("Roblox'u aç (Sober)", self.open_roblox),
            self._item("discord.com", lambda *_: self.open_web("https://discord.com/app")),
            self._item("roblox.com", lambda *_: self.open_web("https://www.roblox.com")),
        ]
        self.menu.append(Gtk.SeparatorMenuItem())
        self._item("Pencereyi aç", self.open_window)
        self._item("Panelden kaldır", self.quit)
        self.menu.show_all()

        ind = load_indicator()
        if ind is not None:
            self.indicator = ind.Indicator.new(
                "discord-erisim", "discord-erisim-off",
                ind.IndicatorCategory.APPLICATION_STATUS)
            self.indicator.set_icon_theme_path(ICONS)
            self.indicator.set_title("Discord Erişim")
            self.indicator.set_status(ind.IndicatorStatus.ACTIVE)
            self.indicator.set_menu(self.menu)
            # Orta tık: aç/kapat
            self.indicator.set_secondary_activate_target(self.toggle_item)
        else:
            # Eski tip tepsi (XFCE, MATE, Cinnamon vb.)
            self.status_icon = Gtk.StatusIcon()
            self.status_icon.set_title("Discord Erişim")
            self.status_icon.connect("activate", self._popup)
            self.status_icon.connect("popup-menu", self._popup)

        self.refresh()
        GLib.timeout_add_seconds(3, self.refresh)

    def _item(self, label, cb):
        it = Gtk.MenuItem(label=label)
        if cb:
            it.connect("activate", cb)
        self.menu.append(it)
        return it

    def _popup(self, *_):
        self.menu.popup_at_pointer(None)

    # ------------------------------------------------------------------ durum --
    def current(self):
        if gui.system_mode_supported():
            st = gui.system_state()
            if st == "acik":
                return "acik"
            if local_running():
                return "gecici"
            return st
        return "gecici" if local_running() else "yok"

    def sync_adblock(self):
        installed = gui.system_mode_supported() and gui.system_state() != "yok"
        self.ad_item.set_visible(installed)
        if installed and self.ad_item.get_active() != gui.system_adblock():
            self._syncing = True
            self.ad_item.set_active(gui.system_adblock())
            self._syncing = False

    def ad_toggled(self, item):
        if self._syncing or self.busy:
            return
        on = item.get_active()
        self.run_root(("--reklam", "acik" if on else "kapali"),
                      "Reklam engelleyici " + ("açılıyor…" if on else "kapatılıyor…"))

    def refresh(self):
        if self.busy:
            return True
        self.sync_adblock()
        st = self.current()
        if st == self.state:
            return True
        self.state = st
        on = st in ("acik", "gecici")
        if st == "acik":
            what = "engelli tüm siteler" if gui.system_mode() == "hepsi" else "Discord ve Roblox"
            text, toggle = f"Açık: {what}", "Kapat"
        elif st == "gecici":
            text, toggle = "Açık (geçici, pencere açıkken)", "Pencereyi aç"
        elif st == "kapali":
            text, toggle = "Kapalı", "Aç"
        else:
            text, toggle = "Kapalı, kurulu değil", "Kur ve aç…"
        self.status_item.set_label(text)
        self.toggle_item.set_label(toggle)
        for it in self.app_items:
            it.set_sensitive(on)
        self.set_icon("discord-erisim-on" if on else "discord-erisim-off",
                      "Discord Erişim: " + text)
        return True

    def set_icon(self, name, tip):
        if self.indicator is not None:
            self.indicator.set_icon_full(name, tip)
        else:
            self.status_icon.set_from_file(os.path.join(ICONS, name + ".svg"))
            self.status_icon.set_tooltip_text(tip)

    def set_busy(self, text):
        self.busy = True
        self.status_item.set_label(text)
        self.toggle_item.set_sensitive(False)
        self.set_icon("discord-erisim-off", "Discord Erişim: " + text)

    # -------------------------------------------------------------- eylemler --
    def toggle(self, *_):
        st = self.current()
        if st == "acik":
            self.run_root(lambda: gui.system_switch(False), "Kapatılıyor…")
        elif st == "kapali":
            self.run_root(lambda: gui.system_switch(True), "Açılıyor…")
        elif st == "yok" and gui.system_mode_supported():
            self.run_root(("--ile-mod", "hepsi"), "Kuruluyor…")
        else:
            self.open_window()

    def run_root(self, args, text):
        self.set_busy(text)

        def work():
            ok, msg = args() if callable(args) else gui.run_as_root(*args)
            if msg:
                core.notify(msg)
            GLib.idle_add(self.done)

        threading.Thread(target=work, daemon=True).start()

    def done(self):
        self.busy = False
        self.state = None
        self.toggle_item.set_sensitive(True)
        self.refresh()
        return False

    def open_discord(self, *_):
        if self.state == "gecici":
            return self.open_window()
        exe = core.find_discord()
        if exe:
            spawn(exe if isinstance(exe, list) else [exe])
        else:
            core.notify("Discord bulunamadı. Önce Discord'u kurun.")

    def open_roblox(self, *_):
        if self.state == "gecici":
            return self.open_window()
        if core.sober_installed():
            spawn(["flatpak", "run", core.SOBER_ID])
        else:
            core.notify("Sober bulunamadı: flatpak install flathub org.vinegarhq.Sober")

    def open_web(self, url):
        if self.state == "gecici":
            return self.open_window()
        spawn(["xdg-open", url])

    def open_window(self, *_):
        spawn([sys.executable, os.path.join(DIR, "discord_erisim_gui.py")])

    def quit(self, *_):
        # Bir sonraki oturumda da açılmasın; pencereden yeniden açılabilir
        settings = gui.load_settings()
        settings["tray"] = False
        gui.save_settings(settings)
        try:
            os.remove(AUTOSTART)
        except OSError:
            pass
        Gtk.main_quit()


def main():
    if "--kaldir" in sys.argv:
        try:
            os.remove(AUTOSTART)
        except OSError:
            pass
        return
    lock = single_instance()
    if lock is None:
        return
    install_autostart()
    Tray()
    Gtk.main()


if __name__ == "__main__":
    main()
