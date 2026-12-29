"""Dialog „Addon-Pakete“ (Gtk): Starterpakete und Abos. Die Arbeit steckt in wfa_packs; hier nur Bedienung."""
from __future__ import annotations

from pathlib import Path

import gi

gi.require_version("Gtk", "3.0")
from gi.repository import GLib, Gtk, Pango  # noqa: E402

import wfa_altsources as A  # noqa: E402
import wfa_gui as G  # noqa: E402
import wfa_packs as P  # noqa: E402
import wfa_expert as X  # noqa: E402
from wfa_expert import _Base, _scroller, _text_col  # noqa: E402
from wfa_i18n import N_, _, ngettext  # noqa: E402

STATE_TEXT = {"installed": N_("installiert"), "missing": N_("fehlt"), "declined": N_("abgelehnt"),
              "queued": N_("im Spiel zu installieren"), "fork_missing": N_("kein WeakAuras-Addon"),
              "unlisted": N_("nicht mehr in der Liste"), "browser": N_("nur bei CurseForge"),
              "replaced": N_("Ersatz installiert")}
KIND_TEXT = {"addon": N_("Addon"), "aura": N_("WeakAura")}

# Spalten der Eintragsliste
E_CHECK, E_SENS, E_NAME, E_KIND, E_WHY, E_STATE, E_ID, E_OPT, E_RAW = range(9)
# Spalten der Abo-Liste
S_NAME, S_STAND, S_MODE, S_KEY = range(4)


def _tr(text):
    """Texte der eingebauten Pakete sind Daten; sie werden hier uebersetzt, falls ein Eintrag existiert."""
    return _(text) if text else ""


def _wrap_label(text="", dim=False):
    lb = Gtk.Label(xalign=0, yalign=0, wrap=True, label=text, max_width_chars=80)
    if dim:
        lb.get_style_context().add_class("wfa-dim")
    return lb


class PacksDialog(_Base):
    def __init__(self, app, tab="starter"):
        super().__init__(app, _("Addon-Pakete"), 840, 720)
        self.changed = False                       # es wurde etwas installiert: Liste danach neu einlesen
        self.loading = False
        self.starter = P.suggest(P.starter_packs(), self.suggested_roles())
        self.cur_starter = None
        self.cur_sub = None                        # (Abo, Pack)
        self.nb = Gtk.Notebook()
        self.nb.append_page(self.build_starter(), Gtk.Label(label=_("Starterpakete")))
        self.nb.append_page(self.build_subs(), Gtk.Label(label=_("Abos")))
        self.body.pack_start(self.nb, True, True, 0)
        self.fill_starter()
        self.fill_subs()
        self.d.show_all()
        self.nb.set_current_page(1 if tab == "subs" else 0)
        try:
            P.mark_builtin_seen(self.mgr)
        except OSError:
            pass

    def suggested_roles(self):
        """Rollen vom Begleit-Addon (spaeter); ohne sie bleibt die Reihenfolge."""
        return getattr(self.app, "pack_roles", None) or []

    # -- Seite „Starterpakete“
    def build_starter(self):
        page = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8, margin=8)
        page.pack_start(_wrap_label(_(
            "Fertige Zusammenstellungen für den Einstieg. Häkchen setzen oder entfernen und auf „Installieren“ "
            "klicken. Der Manager installiert nur, was noch fehlt, und löscht nie etwas."), dim=True), False, False, 0)
        if self.mgr.use_alt():
            page.pack_start(_wrap_label(_(
                "Du brauchst dafür keinen CurseForge-Schlüssel: Die Addons kommen direkt von ihren Autoren. Einen "
                "Schlüssel kannst du später in den Einstellungen ergänzen.")), False, False, 0)
        paned = Gtk.Paned(orientation=Gtk.Orientation.HORIZONTAL)
        self.st_store = Gtk.ListStore(str, str, str)               # Name, Zaehler, Index
        self.st_tree = Gtk.TreeView(model=self.st_store, headers_visible=False)
        _text_col(self.st_tree, "", 0, expand=True)
        _text_col(self.st_tree, "", 1)
        self.st_tree.get_selection().connect("changed", lambda *_a: self.on_starter_select())
        sw = _scroller(self.st_tree)
        sw.set_size_request(230, -1)
        paned.pack1(sw, False, False)
        right = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6, margin_start=8)
        self.st_title = Gtk.Label(xalign=0, wrap=True)
        self.st_title.get_style_context().add_class("wfa-title")
        self.st_desc = _wrap_label()
        right.pack_start(self.st_title, False, False, 0)
        right.pack_start(self.st_desc, False, False, 0)
        self.st_entries = self.make_entries()
        right.pack_start(_scroller(self.st_entries), True, True, 0)
        right.pack_start(self.make_alt_row(self.st_entries), False, False, 0)
        row = Gtk.Box(spacing=8)
        self.st_install = self.button(row, _("Installieren"), self.on_starter_install, suggested=True)
        self.st_hint = Gtk.Label(xalign=0, wrap=True)
        self.st_hint.get_style_context().add_class("wfa-dim")
        row.pack_start(self.st_hint, True, True, 0)
        right.pack_start(row, False, False, 0)
        paned.pack2(right, True, False)
        page.pack_start(paned, True, True, 0)
        return page

    def make_entries(self):
        """Liste der Eintraege eines Pakets; Spalte 0 ist das Haekchen."""
        store = Gtk.ListStore(bool, bool, str, str, str, str, str, bool, str)
        tree = Gtk.TreeView(model=store)
        tog = Gtk.CellRendererToggle()
        tog.connect("toggled", lambda _r, path, s=store: self.on_toggle(s, path))
        col = Gtk.TreeViewColumn("", tog, active=E_CHECK, sensitive=E_SENS, activatable=E_SENS)
        tree.append_column(col)
        _text_col(tree, _("Name"), E_NAME)
        _text_col(tree, _("Art"), E_KIND)
        _text_col(tree, _("Wofür"), E_WHY, expand=True)
        _text_col(tree, _("Stand"), E_STATE)
        tree.set_tooltip_column(E_WHY)
        tree._store = store
        tree._rows = {}
        return tree

    def make_alt_row(self, tree):
        """Knoepfe fuer Eintraege, die es nur bei CurseForge gibt; nur sichtbar, wenn so einer markiert ist."""
        row = Gtk.Box(spacing=8, no_show_all=True)
        note = _wrap_label(dim=True)
        browser = self.button(row, _("Im Browser laden"), lambda: self.on_browser(tree))
        other = self.button(row, _("Ersatz installieren"), lambda: self.on_replacement(tree))
        row.pack_start(note, True, True, 0)

        def changed(*_a):
            r = self.selected_row(tree)
            show = r is not None and r.state in ("browser", "replaced")
            row.set_visible(show)
            if not show:
                return
            for w in (browser, note):
                w.set_visible(True)
            other.set_visible(bool(r.other) and r.state == "browser")
            note.set_text(_("Ersatz: {other}").format(other=r.other_name) if r.other_name else "")
        tree.get_selection().connect("changed", changed)
        return row

    def selected_row(self, tree):
        model, it = tree.get_selection().get_selected()
        return tree._rows.get(model[it][E_ID]) if it else None

    def on_browser(self, tree):
        r = self.selected_row(tree)
        if r is None:
            return
        app, name, url = self.app, r.name, A.cf_page(r.ident.split(":", 1)[1])
        self.d.response(Gtk.ResponseType.CLOSE)    # der Browser-Download hat eigene Fenster
        GLib.idle_add(lambda: app.browser_queue([(name, None, url)]) and False)

    def on_replacement(self, tree):
        r = self.selected_row(tree)
        if r is None or not r.other:
            return
        pack = P.Pack("ersatz", r.other_name, addons=[P.PackAddon(r.other, r.other_name)])
        self.install(pack, set(), self.on_starter_select)

    def on_toggle(self, store, path):
        if store[path][E_SENS]:
            store[path][E_CHECK] = not store[path][E_CHECK]

    def fill_entries(self, tree, pack, st, default_checked):
        """Zeilen eines Pakets; Pflicht-Eintraege sind angehakt und nicht abwaehlbar, fehlende optionale nach Vorgabe."""
        store = tree._store
        store.clear()
        tree._rows = {r.ident: r for r in st.rows}
        for r in st.rows:
            check = r.state in ("installed", "queued") or (r.state == "missing" and (not r.optional or default_checked))
            sens = r.state in ("missing", "declined") and r.optional
            why = _tr(r.why) if pack.builtin else r.why
            kind = _(KIND_TEXT[r.kind])
            name = r.name + (" (" + _("optional") + ")" if r.optional and r.state != "unlisted" else "")
            store.append([check, sens, name, kind, why, _(STATE_TEXT[r.state]), r.ident, r.optional, r.state])

    def fill_starter(self):
        self.st_store.clear()
        for i, p in enumerate(self.starter):
            st = P.status(self.mgr, p)
            have = len(st.of("installed"))
            self.st_store.append([_tr(p.name), f"{have}/{len(p.addons) + len(p.auras)}", str(i)])
        if self.starter:
            self.st_tree.get_selection().select_path(Gtk.TreePath.new_first())

    def on_starter_select(self):
        model, it = self.st_tree.get_selection().get_selected()
        if not it:
            return
        self.cur_starter = self.starter[int(model[it][2])]
        p = self.cur_starter
        self.st_title.set_text(_tr(p.name))
        self.st_desc.set_text(_tr(p.description))
        st = P.status(self.mgr, p)
        self.fill_entries(self.st_entries, p, st, default_checked=True)
        n = len(st.of("missing"))
        self.st_install.set_sensitive(n > 0)
        only = len(st.of("browser"))
        hint = [ngettext("{n} Eintrag fehlt noch.", "{n} Einträge fehlen noch.", n).format(n=n)] if n else []
        if only:
            hint.append(ngettext("{n} Addon gibt es nur bei CurseForge (Zeile anklicken).",
                                 "{n} Addons gibt es nur bei CurseForge (Zeile anklicken).", only).format(n=only))
        self.st_hint.set_text(" ".join(hint) or _("Alles schon installiert."))

    def chosen(self, tree):
        """Kennungen der angehakten, noch fehlenden optionalen Eintraege."""
        return {row[E_ID] for row in tree._store if row[E_CHECK] and row[E_OPT] and row[E_RAW] in ("missing", "declined")}

    def on_starter_install(self):
        p = self.cur_starter
        if p is None:
            return
        self.install(p, self.chosen(self.st_entries), self.on_starter_select)

    # -- Gemeinsam: installieren
    def install(self, pack, include, after, shown=None):
        """Fehlende Eintraege installieren (Thread), danach Ergebnis zeigen."""
        if not X.wow_guard(self.parent, self.mgr):
            return
        lines = []

        def job():
            return P.apply(self.mgr, pack, include, log=lines.append, wow_ok=True, shown=shown)

        def done(res, err):
            if err:
                if self.alive:
                    self.fail(err)
                return
            if any(i.status == "ok" and i.kind == "addon" for i in res.items):
                self.changed = True
            if not self.alive:
                return
            after()
            self.fill_starter()
            if self.cur_sub is not None:
                self.fill_subs(keep=True)
            G.message(self.parent, _("Fertig") if res.ok else _("Fertig, aber nicht alles hat geklappt"),
                      self.describe(res), Gtk.MessageType.INFO if res.ok else Gtk.MessageType.WARNING)
        self.work(job, done, _("Installiere …"))

    def describe(self, res):
        lines = [res.summary()]
        for i in res.items:
            mark = {"ok": "✓", "skipped": "–", "error": "✗"}[i.status]
            lines.append(f"{mark} {i.name}" + (f": {i.message}" if i.message else ""))
        if any(i.kind == "aura" and i.status == "ok" for i in res.items):
            lines.append("")
            lines.append(_("WeakAuras erscheinen im Spiel nach /reload oder beim nächsten Anmelden unter „Neu installierbar“."))
        return "\n".join(lines)

    # -- Seite „Abos“
    def build_subs(self):
        page = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8, margin=8)
        page.pack_start(_wrap_label(_(
            "Abonniere die Addon-Liste deiner Gilde oder Gruppe. Der Manager zeigt, was in der Liste steht und "
            "was dir noch fehlt, und installiert es auf Wunsch. Dafür reicht ein Link (https) oder eine Datei, "
            "zum Beispiel im gemeinsamen Sync-Ordner."), dim=True), False, False, 0)
        self.sub_store = Gtk.ListStore(str, str, str, str)
        self.sub_tree = Gtk.TreeView(model=self.sub_store)
        _text_col(self.sub_tree, _("Liste"), S_NAME, expand=True)
        _text_col(self.sub_tree, _("Stand"), S_STAND)
        _text_col(self.sub_tree, _("Aktualisierung"), S_MODE)
        self.sub_tree.get_selection().connect("changed", lambda *_a: self.on_sub_select())
        sw = _scroller(self.sub_tree)
        sw.set_min_content_height(72)
        page.pack_start(sw, False, True, 0)
        row = Gtk.Box(spacing=6)
        self.button(row, _("Abo hinzufügen …"), self.on_sub_add, suggested=True)
        self.sub_refresh_btn = self.button(row, _("Jetzt abrufen"), self.on_sub_refresh)
        self.sub_remove_btn = self.button(row, _("Abo entfernen"), self.on_sub_remove)
        self.button(row, _("Eigene Liste erstellen …"), self.on_build)
        page.pack_start(row, False, False, 0)
        self.sub_info = _wrap_label()
        page.pack_start(self.sub_info, False, False, 0)
        self.sub_entries = self.make_entries()
        page.pack_start(_scroller(self.sub_entries), True, True, 0)
        page.pack_start(self.make_alt_row(self.sub_entries), False, False, 0)
        row = Gtk.Box(spacing=8)
        self.sub_install = self.button(row, _("Fehlende installieren"), self.on_sub_install, suggested=True)
        self.sub_auto = Gtk.CheckButton(label=_("Pflicht-Addons automatisch installieren (nur wenn WoW nicht läuft)"))
        self.sub_auto.connect("toggled", lambda *_a: self.on_auto())
        row.pack_start(self.sub_auto, False, False, 0)
        page.pack_start(row, False, False, 0)
        self.sub_note = Gtk.Label(xalign=0, wrap=True)
        self.sub_note.get_style_context().add_class("wfa-dim")
        page.pack_start(self.sub_note, False, False, 0)
        return page

    def fmt_stand(self, sub):
        t = sub.get("last_fetch")
        return G.fmt_time(t) if t else _("noch nicht abgerufen")

    def fill_subs(self, keep=False):
        key = self.cur_sub[0].get("url") or self.cur_sub[0].get("path") if keep and self.cur_sub else None
        self.loading = True
        self.sub_store.clear()
        for s in P.list_subs(self.mgr):
            self.sub_store.append([s.get("name") or P.sub_key(s), self.fmt_stand(s),
                                   _("automatisch") if s.get("mode") == "auto" else _("nur melden"), P.sub_key(s)])
        self.loading = False
        sel = self.sub_tree.get_selection()
        for i, row in enumerate(self.sub_store):
            if key is None or row[S_KEY] == key:
                sel.select_path(Gtk.TreePath(i))
                break
        else:
            self.on_sub_select()
        if not len(self.sub_store):
            self.on_sub_select()

    def on_sub_select(self):
        if self.loading:
            return
        model, it = self.sub_tree.get_selection().get_selected()
        self.sub_entries._store.clear()
        self.cur_sub = None
        has = bool(it)
        for w in (self.sub_refresh_btn, self.sub_remove_btn, self.sub_install, self.sub_auto):
            w.set_sensitive(has)
        self.sub_info.set_text(_("Noch kein Abo. Mit „Abo hinzufügen …“ eine Liste abonnieren.") if not len(model) else "")
        self.sub_note.set_text("")
        if not it:
            return
        sub = P.get_sub(self.mgr, model[it][S_KEY])
        if sub is None:
            return
        pack = P.cached_pack(self.mgr, sub)
        self.loading = True
        self.sub_auto.set_active(sub.get("mode") == "auto")
        self.loading = False
        if pack is None:
            self.sub_info.set_text(_("Diese Liste ist noch nicht abgerufen. Klicke auf „Jetzt abrufen“."))
            self.sub_install.set_sensitive(False)
            return
        self.show_pack(sub, pack)

    def show_pack(self, sub, pack):
        self.cur_sub = (sub, pack)
        head = pack.name + (" – " + _("von {author}").format(author=pack.author) if pack.author else "")
        self.sub_info.set_text(head + ("\n" + pack.description if pack.description else ""))
        st = P.status(self.mgr, pack)
        self.fill_entries(self.sub_entries, pack, st, default_checked=False)
        miss = len(st.of("missing"))
        self.sub_install.set_sensitive(miss > 0)
        notes = []
        if st.of("browser"):
            notes.append(_("Nur bei CurseForge: {names}").format(names=", ".join(r.name for r in st.of("browser"))))
        if miss:
            notes.append(ngettext("{n} Eintrag fehlt noch.", "{n} Einträge fehlen noch.", miss).format(n=miss))
        else:
            notes.append(_("Alles aus dieser Liste ist vorhanden."))
        if st.unlisted:
            notes.append(ngettext(
                "{n} Eintrag steht nicht mehr in der Liste. Er bleibt installiert; entfernen kannst du ihn selbst.",
                "{n} Einträge stehen nicht mehr in der Liste. Sie bleiben installiert; entfernen kannst du sie selbst.",
                len(st.unlisted)).format(n=len(st.unlisted)))
        if st.of("fork_missing"):
            notes.append(_("WeakAuras brauchen ein unterstütztes WeakAuras-Addon (zum Beispiel Musca Auras)."))
        self.sub_note.set_text(" ".join(notes))

    def on_auto(self):
        if self.loading or not self.cur_sub:
            return
        if self.cur_sub[1] is None:          # ohne sichtbare Vorschau nicht umschalten
            self.loading = True
            self.sub_auto.set_active(False)
            self.loading = False
            return
        P.set_mode(self.mgr, P.sub_key(self.cur_sub[0]), "auto" if self.sub_auto.get_active() else "notify")
        self.fill_subs(keep=True)

    def on_sub_add(self):
        d = G.make_dialog(_("Abo hinzufügen"), self.parent, 520)
        d.add_button(_("Abbrechen"), Gtk.ResponseType.CANCEL)
        G.add_button(d, _("Hinzufügen"), Gtk.ResponseType.OK, suggested=True)
        box = d.get_content_area()
        box.pack_start(_wrap_label(_(
            "Link zur Liste (https://…, zum Beispiel ein GitHub-Gist) oder eine Datei auf deinem Rechner.")), False, False, 0)
        row = Gtk.Box(spacing=6)
        entry = Gtk.Entry(hexpand=True, activates_default=True)
        row.pack_start(entry, True, True, 0)
        pick = Gtk.Button(label=_("Datei wählen …"))

        def choose(*_a):
            f = G.choose_file(d, _("Paket-Datei wählen"), Gtk.FileChooserAction.OPEN, _("Öffnen"))
            if f:
                entry.set_text(f)
        pick.connect("clicked", choose)
        row.pack_start(pick, False, False, 0)
        box.pack_start(row, False, False, 0)
        d.set_default_response(Gtk.ResponseType.OK)
        d.show_all()
        ok = d.run() == Gtk.ResponseType.OK
        text = entry.get_text()
        d.destroy()
        if not ok or not text.strip():
            return
        self.work(lambda: P.add_sub(self.mgr, text), lambda res, err: self.after_add(res, err), _("Rufe Liste ab …"))

    def after_add(self, res, err):
        if not self.alive:
            return
        if err:
            self.fail(err)
            return
        self.cur_sub = (res, None)
        self.fill_subs(keep=True)
        self.nb.set_current_page(1)

    def on_sub_refresh(self):
        if not self.cur_sub:
            return
        sub = self.cur_sub[0]

        def job():
            return P.fetch_sub(self.mgr, sub, force=True)

        def done(res, err):
            if not self.alive:
                return
            if err:
                self.fail(err)
                return
            if res.error:
                self.sub_note.set_text(_("Abruf nicht gelungen, gezeigt wird der letzte Stand: {error}").format(error=res.error))
            self.fill_subs(keep=True)
            if res.changed:
                self.sub_note.set_text(_("Die Liste hat sich seit dem letzten Abruf geändert."))
        self.work(job, done, _("Rufe Liste ab …"))

    def on_sub_remove(self):
        if not self.cur_sub:
            return
        sub = self.cur_sub[0]
        name = sub.get("name") or P.sub_key(sub)
        if not G.ask(self.parent, _("Abo „{name}“ entfernen?").format(name=name),
                     _("Schon installierte Addons und WeakAuras bleiben unverändert."), _("Entfernen")):
            return
        P.remove_sub(self.mgr, P.sub_key(sub))
        self.cur_sub = None
        self.fill_subs()

    def on_sub_install(self):
        if not self.cur_sub or self.cur_sub[1] is None:
            return
        sub, pack = self.cur_sub
        chosen = self.chosen(self.sub_entries)
        # Abgewaehlte optionale Eintraege merken, damit sie nicht immer wieder als fehlend erscheinen
        skipped = [row[E_ID] for row in self.sub_entries._store
                   if row[E_OPT] and row[E_RAW] in ("missing", "declined") and not row[E_CHECK]]
        P.set_declined(self.mgr, P.sub_key(sub), skipped)
        self.install(pack, chosen, lambda: self.fill_subs(keep=True), [row[E_ID] for row in self.sub_entries._store])

    # -- Eigene Liste erstellen
    def on_build(self):
        BuildDialog(self.app, self).run()


class BuildDialog(_Base):
    """Eigene Liste aus den installierten Addons und WeakAuras zusammenstellen und als Datei speichern."""

    def __init__(self, app, parent_dialog):
        super().__init__(app, _("Eigene Liste erstellen"), 720, 600, parent=parent_dialog.d)
        self.body.pack_start(_wrap_label(_(
            "Wähle, was in deine Liste soll. „Pflicht“ bekommen alle Mitglieder automatisch vorgeschlagen, "
            "„Wunsch“ entscheiden sie selbst. Unter „Wofür“ kannst du kurz erklären, wozu ein Eintrag gut ist."), dim=True),
            False, False, 0)
        grid = Gtk.Grid(column_spacing=8, row_spacing=6)
        self.name = Gtk.Entry(hexpand=True, placeholder_text=_("zum Beispiel: Gilde Sternenlicht"))
        self.author = Gtk.Entry(hexpand=True)
        self.desc = Gtk.Entry(hexpand=True)
        for i, (label, w) in enumerate(((_("Name der Liste"), self.name), (_("Von"), self.author), (_("Beschreibung"), self.desc))):
            grid.attach(Gtk.Label(label=label, xalign=0), 0, i, 1, 1)
            grid.attach(w, 1, i, 1, 1)
        self.body.pack_start(grid, False, False, 0)
        # Spalten: dabei, Pflicht, Name, Art, Wofuer, Kennung, Kanal
        self.store = Gtk.ListStore(bool, bool, str, str, str, str, str)
        tree = Gtk.TreeView(model=self.store)
        for col, title in ((0, _("Aufnehmen")), (1, _("Pflicht"))):
            r = Gtk.CellRendererToggle()
            r.connect("toggled", lambda _r, path, c=col: self.store.set_value(self.store.get_iter(path), c, not self.store[path][c]))
            tree.append_column(Gtk.TreeViewColumn(title, r, active=col))
        _text_col(tree, _("Name"), 2, expand=True)
        _text_col(tree, _("Art"), 3)
        r = Gtk.CellRendererText(editable=True, ellipsize=Pango.EllipsizeMode.END)
        r.connect("edited", lambda _r, path, t: self.store.set_value(self.store.get_iter(path), 4, t))
        c = Gtk.TreeViewColumn(_("Wofür"), r, text=4)
        c.set_expand(True)
        c.set_min_width(200)
        tree.append_column(c)
        self.body.pack_start(_scroller(tree), True, True, 0)
        row = Gtk.Box(spacing=8)
        self.button(row, _("Als Datei speichern …"), self.on_save, suggested=True)
        self.hint = Gtk.Label(xalign=0, wrap=True)
        self.hint.get_style_context().add_class("wfa-dim")
        row.pack_start(self.hint, True, True, 0)
        self.body.pack_start(row, False, False, 0)
        try:
            for c_ in P.installed_choices(self.mgr, getattr(app, "pkgs", [])):
                self.store.append([False, True, c_["name"], _(KIND_TEXT["addon"]), "", c_["id"], c_["channel"]])
            for a in P.installed_auras(self.mgr):
                self.store.append([False, True, a["name"], _(KIND_TEXT["aura"]), "", "wa:" + a["wago"], ""])
        except Exception as e:  # noqa: BLE001 - eine leere Liste ist besser als ein Absturz
            self.hint.set_text(str(e))

    def on_save(self):
        name = self.name.get_text().strip()
        if not name:
            G.message(self.parent, _("Name fehlt"), _("Bitte gib deiner Liste einen Namen."), Gtk.MessageType.WARNING)
            return
        entries, auras = [], []
        for r in self.store:
            if not r[0]:
                continue
            if r[5].startswith("wa:"):
                auras.append(dict(wago=r[5][3:], name=r[2], why=r[4], optional=not r[1]))
            else:
                entries.append(dict(id=r[5], name=r[2], why=r[4], optional=not r[1], channel=r[6]))
        try:
            text = P.build_pack(self.mgr, name, self.desc.get_text(), self.author.get_text(), entries, auras)
        except Exception as e:  # noqa: BLE001
            G.message(self.parent, _("Das hat nicht geklappt"), G.err_text(e) if isinstance(e, P.ApiError) else str(e),
                      Gtk.MessageType.ERROR)
            return
        slug = P._slug(name, "addon-paket")
        path = G.choose_file(self.d, _("Liste speichern"), Gtk.FileChooserAction.SAVE, _("Speichern"), name=f"{slug}.json")
        if not path:
            return
        try:
            Path(path).write_text(text, "utf-8")
        except OSError as e:
            G.message(self.parent, _("Speichern fehlgeschlagen"), str(e), Gtk.MessageType.ERROR)
            return
        G.message(self.parent, _("Liste gespeichert"), _(
            "So teilst du sie: Lege die Datei als „Gist“ bei GitHub ab und gib deiner Gilde den „Raw“-Link, oder "
            "lege sie in einen gemeinsamen Ordner. Wer sie abonniert, bleibt automatisch auf dem Laufenden."))
        self.hint.set_text(_("Gespeichert: {path}").format(path=G.short_path(path)))


def open_packs(app, tab="starter"):
    """Menueeintrag „Addon-Pakete“; tab: "starter" | "subs"."""
    if not app.mgr.addons_dir:
        G.message(app.win, _("Kein AddOns-Ordner gewählt"), _("Bitte zuerst in den Einstellungen einen AddOns-Ordner wählen."))
        return
    dlg = PacksDialog(app, tab)
    dlg.run()
    if dlg.changed:
        app.rescan(quiet=True)
