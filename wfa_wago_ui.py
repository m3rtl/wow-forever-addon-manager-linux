"""Dialog "WeakAuras-Updates": installierte Auras mit wago.io vergleichen und Updates fuers Spiel bereitstellen."""
from __future__ import annotations

import gi

gi.require_version("Gdk", "3.0")
gi.require_version("Gtk", "3.0")
from gi.repository import Gdk, Gtk  # noqa: E402

import wfa_gui as G  # noqa: E402
import wfa_wago as W  # noqa: E402
from wfa_expert import _Base, _scroller, _text_col  # noqa: E402
from wfa_i18n import _, ngettext  # noqa: E402

C_NAME, C_OLD, C_NEW, C_STATUS, C_SLUG = range(5)


class WagoDialog(_Base):
    def __init__(self, app, profiles, auras):
        super().__init__(app, _("WeakAuras-Updates"), 720, 480)
        self.profiles, self.auras = profiles, auras      # auras: {Profil-Schluessel: [Aura]}
        self.cfg_dir = self.mgr.paths.config_dir
        self.settings = W.load_settings(self.cfg_dir)
        self.updates = []
        self.http = W.default_http()
        info = Gtk.Label(xalign=0, wrap=True, label=_(
            "Prüft deine WeakAuras auf wago.io. Gefundene Updates legt der Manager für das Spiel bereit – sie "
            "erscheinen dort nach /reload oder beim nächsten Anmelden. Das geht auch, während WoW läuft."))
        info.get_style_context().add_class("wfa-dim")
        self.body.pack_start(info, False, False, 0)
        self.store = Gtk.ListStore(str, str, str, str, str)
        self.tree = Gtk.TreeView(model=self.store)
        _text_col(self.tree, _("Aura"), C_NAME, expand=True)
        _text_col(self.tree, _("Installiert"), C_OLD)
        _text_col(self.tree, _("Neu"), C_NEW)
        _text_col(self.tree, _("Status"), C_STATUS)
        self.tree.connect("button-press-event", self.on_button)
        self.body.pack_start(_scroller(self.tree), True, True, 0)
        row = Gtk.Box(spacing=8)
        self.check_btn = self.button(row, _("Prüfen"), self.on_check)
        self.apply_btn = self.button(row, _("Updates bereitstellen"), self.on_apply, suggested=True)
        self.apply_btn.set_sensitive(False)
        self.body.pack_start(row, False, False, 0)
        self.auto = Gtk.CheckButton(label=_("Bei jeder Update-Prüfung automatisch bereitstellen"))
        self.auto.set_active(self.settings["auto_apply"])
        self.auto.connect("toggled", self.on_auto)
        self.body.pack_start(self.auto, False, False, 0)
        self.fill()

    # -- Anzeige
    def fill(self):
        self.store.clear()
        by = {u.aura.slug: u for u in self.updates}
        for auras in self.auras.values():
            for a in auras:
                u = by.get(a.slug)
                status = _(W.STATUS_TEXT["ignored" if a.ignored and not u else u.status if u else "unchecked"])
                new = str(u.version) if u and u.version else ""
                self.store.append([a.name, str(a.version), new, status, a.slug])
        ready = sum(1 for u in self.updates if u.newer and u.encoded)
        self.apply_btn.set_sensitive(bool(ready))

    def on_auto(self, btn):
        self.settings["auto_apply"] = btn.get_active()
        try:
            W.save_settings(self.cfg_dir, self.settings)
        except OSError as e:
            self.fail(e)

    # -- Aktionen
    def on_check(self):
        def job():
            errs = []
            ups = []
            for p in self.profiles:
                auras = W.load_auras(p, self.settings["ignored"])
                found = W.check(auras, self.http, errs)
                W.fetch_strings(found, self.http, cache_dir=self.mgr.paths.cache, errors=errs)
                ups.append((p, auras, found))
            return ups, errs

        def done(res, err):
            if err:
                self.fail(err)
                return
            ups, errs = res
            self.auras = {p.fork.key: auras for p, auras, _f in ups}
            self.updates = [u for _p, _a, found in ups for u in found]
            self._found = ups
            if self.alive:
                self.fill()
                n = sum(1 for u in self.updates if u.newer and u.encoded)
                self.status.set_text(
                    "; ".join(errs[:1]) if errs and not n else
                    ngettext("{n} Update gefunden.", "{n} Updates gefunden.", n).format(n=n) if n
                    else _("Alle Auras sind aktuell."))
        self.work(job, done, _("Prüfe auf wago.io …"))

    def on_apply(self):
        found = getattr(self, "_found", [])

        def job():
            n = skipped = 0
            for p, _auras, ups in found:
                if not W.safe_to_write(ups):
                    skipped += 1
                    continue
                W.write_companion(p, ups, self.mgr.addons_dir, self.client_interface(), self.mgr.paths.cache)
                n += sum(1 for u in ups if u.newer and u.encoded)
                W.prune_cache(self.mgr.paths.cache, ups)
            return n, skipped

        def done(res, err):
            if err:
                self.fail(err)
                return
            n, skipped = res
            if skipped:
                G.message(self.parent, _("Nicht bereitgestellt"),
                          _("Die Prüfung war nicht vollständig. Bitte erneut prüfen; der bisherige Stand bleibt erhalten."))
                if not n:
                    return
            G.message(self.parent, ngettext("{n} Update bereitgestellt", "{n} Updates bereitgestellt", n).format(n=n),
                      _("Im Spiel erscheinen sie nach /reload oder beim nächsten Anmelden (WeakAuras-Fenster, "
                        "Bereich „Updates“)."))
        self.work(job, done, _("Stelle Updates bereit …"))

    def client_interface(self):
        return W._client_interface(self.mgr.addons_dir)

    # -- Rechtsklick
    def on_button(self, tree, ev):
        if ev.type != Gdk.EventType.BUTTON_PRESS or ev.button != 3:
            return False
        hit = tree.get_path_at_pos(int(ev.x), int(ev.y))
        if not hit:
            return False
        tree.get_selection().select_path(hit[0])
        slug = self.store[hit[0]][C_SLUG]
        menu = Gtk.Menu()
        it = Gtk.MenuItem(label=_("Auf wago.io öffnen"))
        it.connect("activate", lambda *_a: self.app.open_uri("https://wago.io/" + slug))
        menu.append(it)
        ignored = slug in self.settings["ignored"]
        it = Gtk.MenuItem(label=_("Nicht mehr ignorieren") if ignored else _("Ignorieren"))
        it.connect("activate", lambda *_a: self.toggle_ignore(slug))
        menu.append(it)
        menu.show_all()
        menu.popup_at_pointer(ev)
        return True

    def toggle_ignore(self, slug):
        ign = set(self.settings["ignored"])
        ign ^= {slug}
        self.settings["ignored"] = sorted(ign)
        try:
            W.save_settings(self.cfg_dir, self.settings)
        except OSError as e:
            self.fail(e)
            return
        for auras in self.auras.values():
            for a in auras:
                if a.slug == slug:
                    a.ignored = slug in ign
        for u in self.updates:
            if u.aura.slug == slug and slug in ign:
                u.status = "ignored"
        self.fill()


def open_weakauras(app):
    """Menueeintrag: oeffnet den Dialog (oder erklaert, was fehlt)."""
    mgr = app.mgr
    if not mgr.addons_dir:
        G.message(app.win, _("Kein AddOns-Ordner gewählt"), _("Bitte zuerst in den Einstellungen einen AddOns-Ordner wählen."))
        return
    profiles, auras = W.scan(mgr)
    if not profiles:
        G.message(app.win, _("Kein unterstütztes WeakAuras-Addon gefunden"),
                  _("Updates für WeakAuras gibt es für Addons, die den Companion-Weg unterstützen, zum Beispiel "
                    "Musca Auras (über „Neues Addon“ installierbar). Starte das Spiel nach der Installation einmal, "
                    "damit es seine Einstellungen anlegt."))
        return
    dlg = WagoDialog(app, profiles, auras)
    dlg.run()
