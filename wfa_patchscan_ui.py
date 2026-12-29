"""Fenster „Patch-Vorhersage“: welches Addon der Patch trifft, wo und warum, mit Reparatur auf Klick. GTK 3."""
from __future__ import annotations

import gi

gi.require_version("Gtk", "3.0")
from gi.repository import GLib, Gtk, Pango  # noqa: E402

import wfa_gui as G  # noqa: E402
import wfa_patchfix  # noqa: E402
import wfa_patchscan as ps  # noqa: E402
from wfa_expert import _Base, _scroller, wow_guard  # noqa: E402
from wfa_i18n import _, ngettext  # noqa: E402

_ICON = {ps.BROKEN: "✗", ps.RISK: "!", ps.UNKNOWN: "?", ps.FINE: "✓", ps.NOTE: "i"}


class PatchScanDialog(_Base):
    def __init__(self, app, parent=None):
        super().__init__(app, _("Patch-Vorhersage"), 860, 640, parent)
        self.results, self.fixes = {}, {}
        self.head = Gtk.Label(xalign=0, wrap=True)
        self.head.get_style_context().add_class("title-3")
        self.sub = Gtk.Label(xalign=0, wrap=True, max_width_chars=90)
        self.body.pack_start(self.head, False, False, 0)
        self.body.pack_start(self.sub, False, False, 0)
        self.store = Gtk.TreeStore(str, str, str, str)     # Symbol, Addon/Stelle, Urteil/Grund, Ordner
        self.tree = Gtk.TreeView(model=self.store)
        self.tree.set_tooltip_column(2)
        self.tree.set_search_column(1)
        for title, col, width in (("", 0, 0), (_("Addon / Stelle"), 1, 300), (_("Ergebnis"), 2, 0)):
            cell = Gtk.CellRendererText(ellipsize=Pango.EllipsizeMode.END if col else Pango.EllipsizeMode.NONE)
            column = Gtk.TreeViewColumn(title, cell, text=col)
            if width:
                column.set_min_width(width)
                column.set_resizable(True)
            column.set_expand(col == 2)
            self.tree.append_column(column)
            if col == 1:
                self.tree.set_expander_column(column)
        self.body.pack_start(_scroller(self.tree), True, True, 0)
        self.detail = Gtk.Label(xalign=0, wrap=True, max_width_chars=90, selectable=True)
        self.body.pack_start(self.detail, False, False, 0)
        note = Gtk.Label(xalign=0, wrap=True, max_width_chars=90, label=_(ps.DISCLAIMER))
        note.get_style_context().add_class("wfa-dim")
        self.body.pack_start(note, False, False, 0)
        row = Gtk.Box(spacing=6)
        self.fix_btn = self.button(row, _("Reparatur ansehen …"), self.on_preview, suggested=True)
        self.undo_btn = self.button(row, _("Reparatur zurücknehmen"), self.on_undo)
        self.again_btn = self.button(row, _("Neu prüfen"), lambda: self.load(True))
        self.body.pack_start(row, False, False, 0)
        self.tree.get_selection().connect("changed", lambda *_a: self.on_select())
        self.on_select()

    def run(self):
        GLib.idle_add(lambda: self.load() and False)
        super().run()

    def load(self, force=False):
        self.head.set_text(_("Addons werden geprüft …"))

        def job():
            refs, results = ps.check(self.mgr, force=force)
            fixes = {f: wfa_patchfix.plan(self.mgr.addons_dir, r) for f, r in results.items()
                     if r.verdict in (ps.BROKEN, ps.RISK)}
            return refs, results, fixes, wfa_patchfix.applied(self.mgr)

        def done(res, err):
            if not self.alive:
                return
            if err is not None:
                self.head.set_text(_("Die Prüfung ging nicht"))
                self.sub.set_text(G.err_text(err))
                return
            self.fill(*res)
        self.work(job, done, _("Die Änderungen des Patches werden geladen und die Addons gelesen …"))

    def fill(self, refs, results, fixes, applied):
        self.results, self.fixes, self.applied = results, fixes, applied
        self.head.set_text(ps.headline(refs))
        counts = ps.summary(results)
        self.sub.set_text("" if not results else ngettext("1 Addon-Ordner geprüft: ", "{n} Addon-Ordner geprüft: ", len(results))
                          .format(n=len(results))
                          + " · ".join(f"{n} {ps.verdict_label(v)}" for v, n in counts.items()))
        self.store.clear()
        first = None
        for folder, r in sorted(results.items(), key=lambda x: (ps.ORDER[x[1].verdict], x[0].lower())):
            text = ps.verdict_label(r.verdict)
            if fixes.get(folder):
                text += " · " + ngettext("Reparatur für 1 Stelle", "Reparatur für {n} Stellen",
                                         len(fixes[folder])).format(n=len(fixes[folder]))
            if folder in applied:
                text += " · " + _("repariert")
            it = self.store.append(None, [_ICON[r.verdict], folder, text, folder])
            for f in ps.shown(r)[:50]:
                self.store.append(it, [_ICON.get(f.state, "?"), f"{f.file}:{f.line}",
                                       f"{ps.reason(f)} {ps.advice(f)}", folder])
            if first is None and r.verdict != ps.FINE:
                first = it
        if first is not None:
            self.tree.expand_row(self.store.get_path(first), False)
            self.tree.get_selection().select_iter(first)
        self.on_select()

    def selected(self):
        model, it = self.tree.get_selection().get_selected()
        return (model[it][3], model[it][1], model[it][2]) if it else (None, "", "")

    def on_select(self):
        folder, where, text = self.selected()
        fixes = self.fixes.get(folder) if folder else None
        done = folder in getattr(self, "applied", {})
        self.fix_btn.set_sensitive(bool(fixes) and not done)
        self.undo_btn.set_sensitive(bool(folder) and folder in getattr(self, "applied", {}))
        if not folder:
            self.detail.set_text("")
        elif where != folder:
            self.detail.set_text(f"{where}\n{text}")
        elif done:
            self.detail.set_text(_("Repariert. Eine weitere Reparatur geht erst nach dem Zurücknehmen."))
        elif fixes:
            self.detail.set_text(_("Für dieses Addon liegt eine Reparatur bereit."))
        elif self.results[folder].verdict in (ps.BROKEN, ps.RISK):
            licensed = wfa_patchfix.license_of(self.mgr.addons_dir / folder)
            self.detail.set_text(_("Keine eindeutige Reparatur möglich – nur Hinweise.") if licensed else
                                 _("Keine freie Lizenz gefunden – der Manager ändert dieses Addon nicht."))
        else:
            self.detail.set_text("")

    def on_preview(self):
        folder = self.selected()[0]
        fixes = self.fixes.get(folder)
        if not fixes:
            return
        try:
            text = wfa_patchfix.diff_text(self.mgr.addons_dir, fixes)
        except OSError as e:
            self.fail(e)
            return
        d = preview_dialog(self.d, folder, text, any(f.guard for f in fixes))
        while True:
            answer = d.run()
            if answer == Gtk.ResponseType.APPLY:
                if wow_guard(d, self.mgr):
                    self.finish(wfa_patchfix.apply(self.mgr, fixes, wow_ok=True))
            elif answer == Gtk.ResponseType.ACCEPT:
                self.export(d, folder, fixes)
                continue
            break
        d.destroy()

    def export(self, parent, folder, fixes):
        chooser = Gtk.FileChooserNative.new(_("Änderungsvorschlag speichern"), parent, Gtk.FileChooserAction.SAVE,
                                            _("Speichern"), _("Abbrechen"))
        chooser.set_current_name(f"{folder}.patch")
        chooser.set_do_overwrite_confirmation(True)
        if chooser.run() == Gtk.ResponseType.ACCEPT:
            try:
                wfa_patchfix.export_patch(self.mgr.addons_dir, fixes, chooser.get_filename())
                self.status.set_text(_("Gespeichert. Du kannst die Datei dem Autor schicken."))
            except OSError as e:
                self.fail(e)
        chooser.destroy()

    def on_undo(self):
        folder = self.selected()[0]
        if folder and wow_guard(self.d, self.mgr):
            self.finish(wfa_patchfix.undo(self.mgr, folder, wow_ok=True))

    def finish(self, res):
        self.app.log(res.message)
        if not res.ok:
            G.message(self.d, _("Das hat nicht geklappt"), res.message, Gtk.MessageType.ERROR)
        self.load()


def preview_dialog(parent, folder, text, guard=False):
    d = G.make_dialog(_("Reparatur für {folder}").format(folder=folder), parent, 760, 500)
    d.add_button(_("Abbrechen"), Gtk.ResponseType.CANCEL)
    d.add_button(_("Als Datei speichern …"), Gtk.ResponseType.ACCEPT)
    d.add_button(_("Einspielen"), Gtk.ResponseType.APPLY).get_style_context().add_class("suggested-action")
    box = d.get_content_area()
    note = Gtk.Label(xalign=0, wrap=True, max_width_chars=80,
                     label=_("Rot fällt weg, Grün kommt dazu. Vorher wird gesichert. Das nächste Update des Addons "
                             "ersetzt die Reparatur."))
    box.pack_start(note, False, False, 6)
    if guard:
        warn = Gtk.Label(xalign=0, wrap=True, max_width_chars=80, label=_(wfa_patchfix.GUARD_NOTE))
        warn.get_style_context().add_class("heading")
        box.pack_start(warn, False, False, 0)
    view = Gtk.TextView(editable=False, monospace=True, cursor_visible=False)
    buf = view.get_buffer()
    tags = {"-": buf.create_tag("weg", foreground="#c01c28"), "+": buf.create_tag("neu", foreground="#26803a")}
    for line in text.splitlines(keepends=True):
        tag = None if line.startswith(("---", "+++")) else tags.get(line[:1])
        if tag:
            buf.insert_with_tags(buf.get_end_iter(), line, tag)
        else:
            buf.insert(buf.get_end_iter(), line)
    sw = Gtk.ScrolledWindow(vexpand=True, hexpand=True)
    sw.add(view)
    box.pack_start(sw, True, True, 0)
    d.show_all()
    return d


def open_patchscan(app, parent=None):
    PatchScanDialog(app, parent).run()
