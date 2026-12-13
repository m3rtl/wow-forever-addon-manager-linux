"""Dialog „Abgleich zwischen Rechnern“ (Gtk). Die Arbeit steckt in wfa_sync; hier nur Bedienung."""
from __future__ import annotations

import gi

gi.require_version("Gtk", "3.0")
from gi.repository import Gtk  # noqa: E402

import wfa_expert as X  # noqa: E402
import wfa_gui as G  # noqa: E402
import wfa_sync as sync  # noqa: E402
from wfa_i18n import _, ngettext  # noqa: E402


class SyncDialog(X._Base):
    def __init__(self, app):
        self.s = sync.load_settings(app.mgr)       # wirft bei kaputter Datei, bevor ein Fenster entsteht
        super().__init__(app, _("Abgleich zwischen Rechnern"), 640, 620)
        self.states = []
        self.chosen = {}
        self.loading = True        # Auswahlfeld wird gefuellt: keine Speicher-/Aktualisierungs-Rueckrufe
        self.export_hint = ""
        self.base_note = ""        # bleibt stehen, auch wenn spaeter ein Vergleich fertig wird
        intro = Gtk.Label(xalign=0, wrap=True, max_width_chars=70, label=_(
            "Wähle einen Ordner, den dein Sync-Programm (z. B. Syncthing, Nextcloud, Dropbox) auf deinen Rechnern "
            "abgleicht. Der Manager legt dort Addon-Liste und Einstellungen ab und kann sie auf dem anderen Rechner übernehmen."))
        intro.get_style_context().add_class("wfa-dim")
        self.body.pack_start(intro, False, False, 0)

        grid = Gtk.Grid(column_spacing=8, row_spacing=6)
        self.folder = Gtk.Entry(hexpand=True, text=self.s["folder"], editable=False)
        grid.attach(Gtk.Label(label=_("Ordner"), xalign=0), 0, 0, 1, 1)
        grid.attach(self.folder, 1, 0, 1, 1)
        pick = Gtk.Button(label=_("Wählen …"))
        pick.connect("clicked", lambda *_a: self.on_pick())
        grid.attach(pick, 2, 0, 1, 1)
        self.machine = Gtk.Entry(hexpand=True, text=self.s["machine"])
        self.machine.connect("changed", lambda *_a: self.save())
        grid.attach(Gtk.Label(label=_("Name dieses Rechners"), xalign=0), 0, 1, 1, 1)
        grid.attach(self.machine, 1, 1, 2, 1)
        self.auto = Gtk.CheckButton(label=_("Automatisch ablegen (nach Updates und beim Beenden)"))
        self.auto.set_active(self.s["auto_export"])
        self.auto.connect("toggled", lambda *_a: self.save())
        grid.attach(self.auto, 0, 2, 3, 1)
        self.key = Gtk.ComboBoxText(hexpand=True)
        self.key.connect("changed", lambda *_a: self.on_key())
        grid.attach(Gtk.Label(label=_("Installation im Ordner"), xalign=0), 0, 3, 1, 1)
        grid.attach(self.key, 1, 3, 2, 1)
        self.body.pack_start(grid, False, False, 0)

        self.warn_box = Gtk.Box(spacing=8)
        self.warn = Gtk.Label(xalign=0, wrap=True, max_width_chars=60, label=_(
            "Die Einstellungen wurden wohl von einem anderen Rechner kopiert (gleiche Rechner-ID)."))
        self.warn_box.pack_start(self.warn, True, True, 0)
        self.warn_box.pack_start(self.button_widget(_("Neue Rechner-ID erzeugen"), self.on_new_id), False, False, 0)
        self.warn_box.set_no_show_all(True)
        self.body.pack_start(self.warn_box, False, False, 0)

        self.store = Gtk.ListStore(str, str, str)
        self.tree = Gtk.TreeView(model=self.store)
        X._text_col(self.tree, _("Rechner"), 0, expand=True)
        X._text_col(self.tree, _("Stand vom"), 1)
        X._text_col(self.tree, _("Addons"), 2)
        self.tree.get_selection().connect("changed", lambda *_a: self.on_select())
        sw = X._scroller(self.tree)
        sw.set_min_content_height(110)
        self.body.pack_start(sw, False, True, 0)

        self.preview = Gtk.Label(xalign=0, yalign=0, wrap=True, selectable=True, max_width_chars=72)
        psw = Gtk.ScrolledWindow(hexpand=True, vexpand=True)
        psw.set_shadow_type(Gtk.ShadowType.IN)
        psw.add(self.preview)
        self.body.pack_start(psw, True, True, 0)

        self.note = Gtk.Label(xalign=0, wrap=True, max_width_chars=70)
        self.note.get_style_context().add_class("wfa-dim")
        self.body.pack_start(self.note, False, False, 0)
        row = Gtk.Box(spacing=6)
        self.export_btn = self.button(row, _("Stand ablegen"), self.on_export)
        self.import_btn = self.button(row, _("Stand übernehmen …"), self.on_import, suggested=True)
        self.body.pack_start(row, False, False, 0)
        self.diff = None
        self.loading = False
        self.refresh()

    def button_widget(self, label, cb):
        b = Gtk.Button(label=label)
        b.connect("clicked", lambda *_a: cb())
        return b

    def on_new_id(self):
        try:
            sync.regenerate_machine_id(self.mgr)
        except sync.SyncError as e:
            self.fail(e)
            return
        self.refresh()

    def fill_keys(self):
        """Auswahl: eigener Vorgabeschluessel oder einer der im Ordner vorhandenen (falls die Namen je Rechner abweichen)."""
        self.loading = True
        own = sync.default_key(self.mgr)
        cur = sync.install_key(self.mgr, self.s)
        self.key_items = [""] + [k for k in sync.list_install_keys(self.s["folder"]) if k != own]
        if cur != own and cur not in self.key_items:
            self.key_items.append(cur)
        self.key.remove_all()
        for k in self.key_items:
            self.key.append_text(_("Eigener: {key}").format(key=own) if not k else k)
        self.key.set_active(self.key_items.index("" if cur == own else cur))
        self.loading = False

    def on_key(self):
        if self.loading or self.key.get_active() < 0:
            return
        k = self.key_items[self.key.get_active()]
        path = str(self.mgr.addons_dir)
        if k:
            self.s["keys"][path] = k
        else:
            self.s["keys"].pop(path, None)
        self.save()
        self.refresh()

    def save(self):
        if self.loading:
            return
        self.s["machine"] = self.machine.get_text().strip() or sync.machine_default()
        self.s["auto_export"] = self.auto.get_active()
        try:
            cur = sync.load_settings(self.mgr)       # seen/applied/baseline stammen aus anderen Wegen, nicht ueberschreiben
            for k in ("folder", "machine", "auto_export", "keys"):
                cur[k] = self.s[k]
            self.s = cur
            sync.save_settings(self.mgr, self.s)
        except OSError as e:
            self.fail(e)

    def selected(self):
        model, it = self.tree.get_selection().get_selected()
        return self.states[model.get_path(it)[0]] if it else None

    def on_pick(self):
        path = G.choose_folder(self.d, _("Abgleich-Ordner wählen"))
        if path:
            self.s["folder"] = path
            self.folder.set_text(path)
            self.save()
            self.refresh()

    def refresh(self):
        ok = sync.configured(self.mgr, self.s)
        self.store.clear()
        self.states, self.diff = [], None
        self.preview.set_text("")
        for b in (self.export_btn, self.import_btn):
            b.set_sensitive(ok)
        if not ok:
            self.note.set_text(_("Bitte zuerst einen Ordner wählen."))
            return
        self.save()
        self.fill_keys()
        try:
            self.states = sync.list_states(self.mgr, self.s["folder"])
        except sync.SyncError as e:       # nie eine Ausnahme im GTK-Hauptthread
            self.note.set_text(str(e))
            return
        if any(x.dup_id for x in self.states):
            self.warn_box.show_all()
        else:
            self.warn_box.hide()
        sync.mark_seen(self.mgr, self.states)
        self.chosen = {}
        n = len(self.states.ignored)
        self.base_note = sync.conflict_note(n) if n else ""
        self.note.set_text(self.base_note)
        for st in self.states:
            name = _("{machine} (dieser Rechner)").format(machine=st.machine) if st.own else st.machine
            self.store.append([name, sync.fmt_ts(st.created_ts), st.error or str(st.addons)])
        other = sync.newest_foreign(self.states)
        if other:
            self.tree.get_selection().select_path(self.states.index(other))
        else:
            self.preview.set_text(_("Noch kein Stand eines anderen Rechners im Ordner."))
        self.on_select()

    def on_select(self):
        st = self.selected()
        self.diff = None
        self.chosen = {}
        self.import_btn.set_sensitive(bool(st and not st.own and not st.error))
        if not st:
            return
        if st.own:
            self.preview.set_text(_("Das ist der zuletzt abgelegte Stand dieses Rechners."))
            return
        if st.error:
            self.preview.set_text(st.error)
            return
        self.work(lambda: sync.compare(self.mgr, st, pkgs=self.app.pkgs or None),
                  lambda d, err: self.fail(err) if err else self.show_diff(d), _("Vergleiche …"))

    def show_diff(self, d):
        self.diff = d
        self.preview.set_text(sync.describe(d))
        running = self.mgr.wow_running()
        self.note.set_text("\n".join(x for x in (self.base_note, _("WoW läuft: Übernehmen ist erst nach dem Beenden möglich.") if running else "") if x))

    def on_export(self):
        running = self.mgr.wow_running()
        # Der Hinweis wird erst nach dem Aktualisieren gesetzt, sonst ueberschreibt refresh() ihn gleich wieder.
        self.export_hint = _("Hinweis: WoW läuft. Einstellungen werden erst beim Ausloggen geschrieben; "
                             "lege den Stand danach noch einmal ab.") if running else ""
        self.work(lambda: sync.export_state(self.mgr, self.s["folder"], pkgs=self.app.pkgs or None), self.exported, _("Lege ab …"))

    def exported(self, r, err):
        if not self.alive:
            return
        if err:
            if isinstance(err, sync.NameTaken) and err.state and G.ask(
                    self.d, _("Rechnername schon vergeben"), str(err) + "\n\n" + _(
                        "Gehört diese Datei zu diesem Rechner (zum Beispiel nach einer Neuinstallation)? "
                        "Dann kann ihre Kennung übernommen werden. Sonst bitte oben einen anderen Namen wählen."),
                    _("Diesen Stand als eigenen übernehmen")):
                try:
                    sync.adopt_machine_id(self.mgr, err.state)
                except sync.SyncError as e:
                    self.fail(e)
                    return
                self.refresh()
                return
            if not isinstance(err, sync.NameTaken):
                self.fail(err)
            else:
                self.note.set_text(str(err))
            return
        self.refresh()
        if r.unchanged:
            self.base_note = "\n".join(x for x in (_("Der Stand ist schon aktuell."), self.export_hint, self.base_note) if x)
            self.note.set_text(self.base_note)
            self.export_hint = ""
            return
        text = ngettext("Abgelegt: 1 Addon", "Abgelegt: {n} Addons", r.addons).format(n=r.addons) + \
            (" – " + _("nicht übertragbar: {names}").format(names=", ".join(r.untransferable)) if r.untransferable else "")
        self.base_note = "\n".join(x for x in (text, self.export_hint, self.base_note) if x)
        self.note.set_text(self.base_note)
        self.export_hint = ""

    def ask_mapping(self, st):
        """Auswahl der Konten, die nicht von selbst zugeordnet werden konnten. -> dict oder None (Abbruch)."""
        amap = self.diff.accounts
        if not amap.unresolved:
            return {}
        d = G.make_dialog(_("Konten zuordnen"), self.d, 440)
        d.add_button(_("Abbrechen"), Gtk.ResponseType.CANCEL)
        G.add_button(d, _("Weiter"), Gtk.ResponseType.OK, suggested=True)
        box = d.get_content_area()
        box.pack_start(Gtk.Label(xalign=0, wrap=True, max_width_chars=56, label=_(
            "Die Konten heißen auf den Rechnern verschieden. Wähle, in welches Konto hier die Einstellungen sollen.")), False, False, 0)
        combos = {}
        for r in amap.unresolved:
            row = Gtk.Box(spacing=8)
            row.pack_start(Gtk.Label(label=r, xalign=0), True, True, 0)
            c = Gtk.ComboBoxText()
            c.append_text(_("nicht übernehmen"))
            for a in amap.local:
                c.append_text(a)
            c.set_active(0)
            row.pack_start(c, False, False, 0)
            box.pack_start(row, False, False, 0)
            combos[r] = c
        d.show_all()
        ok = d.run() == Gtk.ResponseType.OK
        out = {r: c.get_active_text() for r, c in combos.items() if c.get_active() > 0}
        d.destroy()
        return out if ok else None

    def on_import(self):
        st = self.selected()
        if not st or st.own or not self.diff:
            return
        if not X.wow_guard(self.d, self.mgr):
            return
        chosen = self.ask_mapping(st)
        if chosen is None:
            return
        self.chosen = chosen
        if not chosen and not self.diff.accounts.unresolved:
            self.confirm_import(st, self.diff)
            return
        # Die Vorschau muss die gewaehlte Zuordnung zeigen, bevor bestaetigt wird.
        self.work(lambda: sync.compare(self.mgr, st, chosen, pkgs=self.app.pkgs or None),
                  lambda d, err: self.fail(err) if err else self.confirm_import(st, d), _("Vergleiche …"))

    def confirm_import(self, st, d):
        if not self.alive:
            return
        self.diff = d
        self.preview.set_text(sync.describe(d))
        chosen = self.chosen
        if not G.ask(self.d, _("Stand von {machine} übernehmen?").format(machine=st.machine),
                     sync.describe(d) + "\n\n" + _("Vorher wird eine Sicherung deiner Einstellungen angelegt. Nichts wird gelöscht."),
                     _("Übernehmen")):
            return
        self.work(lambda: sync.apply_state(self.mgr, st, chosen, wow_closed=True), lambda r, err: self.imported(st, r, err),
                  _("Übernehme …"))

    def imported(self, st, r, err):
        if err:
            self.fail(err)
            return
        lines = [r.summary()]
        lines += ["{}: {}".format(i.name, i.message) for i in r.items if i.status == "error"][:6]
        if r.backup:
            lines.append(_("Sicherung: {name}").format(name=r.backup))
        G.message(self.parent, _("Abgleich fertig") if r.ok else _("Abgleich mit Problemen"), "\n".join(lines),
                  Gtk.MessageType.INFO if r.ok else Gtk.MessageType.WARNING)
        if self.alive:
            self.refresh()


def open_sync(app):
    """Menueeintrag „Abgleich zwischen Rechnern“."""
    if not app.mgr.addons_dir:
        G.message(app.win, _("Kein AddOns-Ordner gewählt"), _("Bitte zuerst in den Einstellungen einen AddOns-Ordner wählen."))
        return
    try:
        dlg = SyncDialog(app)
    except sync.SyncError as e:
        G.message(app.win, _("Abgleich nicht möglich"), str(e), Gtk.MessageType.ERROR)
        return
    dlg.run()
