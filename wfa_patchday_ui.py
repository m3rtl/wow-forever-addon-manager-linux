"""Dialog „Patch-Übersicht“: was nach einer neuen Spielversion noch passt. GTK 3, Muster wie wfa_expert."""
from __future__ import annotations

import gi

gi.require_version("Gtk", "3.0")
from gi.repository import Gtk  # noqa: E402

import wfa_gui as G  # noqa: E402
import wfa_patchday  # noqa: E402
from wfa_expert import _Base, _scroller, _text_col, wow_guard  # noqa: E402
from wfa_i18n import _, ngettext  # noqa: E402

GROUP_OK, GROUP_FIX, GROUP_OLD = 0, 1, 2   # Reihenfolge der drei Gruppen in der Liste


def header_text(rep):
    if rep.changed:
        return _("WoW wurde von {old} auf {new} aktualisiert.").format(old=rep.old, new=rep.new)
    if rep.new:
        return _("Spielversion {new}").format(new=rep.new)
    return _("Spielversion unbekannt")


def summary_text(rep):
    stale = len(rep.stale)
    if not stale:
        return _("Alle Addons mit Forever-Datei passen zu dieser Version.")
    text = ngettext("1 Addon ist für diese Version noch nicht freigegeben.",
                    "{n} Addons sind für diese Version noch nicht freigegeben.", stale).format(n=stale)
    if rep.fixable:
        text += " " + ngettext("Für 1 davon gibt es schon ein Update.", "Für {n} davon gibt es schon ein Update.",
                               len(rep.fixable)).format(n=len(rep.fixable))
    return text


class PatchdayDialog(_Base):
    def __init__(self, app):
        super().__init__(app, _("Patch-Übersicht"), 640, 600)
        self.head = Gtk.Label(xalign=0, wrap=True, use_markup=False)
        self.head.get_style_context().add_class("title-3")
        self.sub = Gtk.Label(xalign=0, wrap=True, max_width_chars=70)
        self.body.pack_start(self.head, False, False, 0)
        self.body.pack_start(self.sub, False, False, 0)
        self.store = Gtk.ListStore(str, str, str, str, int)   # Symbol, Addon, Ordner, Hinweis, Gruppe
        self.tree = Gtk.TreeView(model=self.store)
        self.tree.set_search_column(1)
        _text_col(self.tree, "", 0)
        _text_col(self.tree, _("Addon"), 1, expand=True)
        _text_col(self.tree, _("Betrifft"), 2)
        _text_col(self.tree, _("Stand"), 3)
        self.body.pack_start(_scroller(self.tree), True, True, 0)
        self.note = Gtk.Label(xalign=0, wrap=True, max_width_chars=70)
        self.note.get_style_context().add_class("wfa-dim")
        self.body.pack_start(self.note, False, False, 0)
        row = Gtk.Box(spacing=6)
        self.upd_btn = self.button(row, _("Updates installieren"), self.on_update, suggested=True)
        self.off_btn = self.button(row, _("Veraltete vorübergehend abschalten"), self.on_disable)
        self.on_btn = self.button(row, _("Wieder einschalten"), self.on_enable)
        self.button(row, _("Addon-Code prüfen …"), self.on_scan)
        self.body.pack_start(row, False, False, 0)
        self.load_sw = None
        if wfa_patchday.LOAD_OUTDATED_SUPPORTED:
            lrow = Gtk.Box(spacing=8)
            self.load_sw = Gtk.Switch(valign=Gtk.Align.CENTER)
            lrow.pack_start(self.load_sw, False, False, 0)
            lab = Gtk.Label(xalign=0, wrap=True, max_width_chars=60,
                            label=_("Veraltete Addons trotzdem laden (kann zu Fehlern führen)"))
            lrow.pack_start(lab, True, True, 0)
            self.body.pack_start(lrow, False, False, 0)
        self.refresh()
        if self.load_sw is not None:
            self.load_sw.connect("notify::active", self.on_load_toggled)

    def refresh(self):
        self.rep = rep = wfa_patchday.report(self.mgr, self.app.pkgs)
        self.head.set_text(header_text(rep))
        self.sub.set_text(summary_text(rep))
        self.store.clear()
        for it in rep.ok:
            self.store.append(["✓", it.pkg.name, "", _("passt"), GROUP_OK])
        for it in rep.fixable:
            self.store.append(["↻", it.pkg.name, ", ".join(it.folders),
                               _("Update behebt es vermutlich ({version})").format(
                                   version=it.pkg.remote.display or it.pkg.remote.version), GROUP_FIX])
        for it in rep.outdated + rep.unmanaged:
            hint = _("Noch keine passende Version") if it in rep.outdated else _("Keine Quelle zugeordnet")
            self.store.append(["!", it.pkg.name, ", ".join(it.folders), hint, GROUP_OLD])
        mem = wfa_patchday.remembered(self.mgr)
        self.note.set_text(ngettext("1 Addon ist von uns vorübergehend abgeschaltet und wird automatisch wieder "
                                    "eingeschaltet, sobald eine passende Version installiert ist.",
                                    "{n} Addons sind von uns vorübergehend abgeschaltet und werden automatisch wieder "
                                    "eingeschaltet, sobald eine passende Version installiert ist.",
                                    len(mem)).format(n=len(mem)) if mem else "")
        self.upd_btn.set_sensitive(bool(rep.fixable) and callable(getattr(self.app, "patchday_update", None)))
        self.off_btn.set_sensitive(bool(rep.stale))
        self.on_btn.set_sensitive(bool(mem))
        if self.load_sw is not None:
            state = wfa_patchday.load_outdated_state(self.mgr)
            self.load_sw.set_sensitive(state is not None)
            self._setting = True
            self.load_sw.set_active(bool(state))
            self._setting = False

    def on_update(self):
        fn = getattr(self.app, "patchday_update", None)
        if callable(fn):
            fn([i.pkg for i in self.rep.fixable])
            self.d.response(Gtk.ResponseType.CLOSE)

    def on_scan(self):
        import wfa_patchscan_ui
        wfa_patchscan_ui.open_patchscan(self.app, self.d)

    def on_disable(self):
        if not wow_guard(self.d, self.mgr):
            return
        res = wfa_patchday.disable_outdated(self.mgr, self.rep.stale, wow_ok=True)
        self.finish(res)

    def on_enable(self):
        if not wow_guard(self.d, self.mgr):
            return
        self.finish(wfa_patchday.reenable(self.mgr, wow_ok=True))

    def on_load_toggled(self, sw, _p):
        if getattr(self, "_setting", False):
            return
        if sw.get_active() and not G.ask(
                self.d, _("Veraltete Addons trotzdem laden?"),
                _("Addons, die noch nicht für diese WoW-Version freigegeben sind, können Fehler verursachen. "
                  "Du kannst das jederzeit wieder ausschalten."), _("Trotzdem laden"), kind=Gtk.MessageType.WARNING):
            self.refresh()
            return
        if not wow_guard(self.d, self.mgr):
            self.refresh()
            return
        self.finish(wfa_patchday.set_load_outdated(self.mgr, sw.get_active(), wow_ok=True))

    def finish(self, res):
        self.app.log(res.message)
        if not res.ok:
            G.message(self.d, _("Das hat nicht geklappt"), res.message, Gtk.MessageType.ERROR)
        self.refresh()
        self.status.set_text(res.message)


def open_patchday(app):
    PatchdayDialog(app).run()
