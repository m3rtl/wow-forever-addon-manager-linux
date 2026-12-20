"""Dialog „Charaktere“ (Arsenal, Gtk): eigene Charaktere mit Berufen, Ausrüstung und empfohlenen Addons.
Die Arbeit steckt in wfa_arsenal; hier nur Anzeige und Bedienung."""
from __future__ import annotations

import gi

gi.require_version("Gtk", "3.0")
from gi.repository import Gtk, Pango  # noqa: E402

import wfa_arsenal as A  # noqa: E402
import wfa_companion as C  # noqa: E402
import wfa_expert as X  # noqa: E402
import wfa_gui as G  # noqa: E402
from wfa_i18n import _, ngettext  # noqa: E402

# Spalten der Charakterliste
L_KEY, L_NAME, L_LEVEL, L_CLASS, L_ILVL, L_COLOR = range(6)
# Spalten der Empfehlungsliste
R_CHECK, R_SENS, R_NAME, R_WHY, R_ID, R_STATE = range(6)


def _dim(text="", **kw):
    lab = Gtk.Label(xalign=0, yalign=0, wrap=True, max_width_chars=70, label=text, **kw)
    lab.get_style_context().add_class("wfa-dim")
    return lab


def _head(text):
    lab = Gtk.Label(xalign=0, margin_top=6)
    lab.set_markup("<b>%s</b>" % X.esc(text))
    return lab


def _reveal(widget):
    """Zeigt ein Widget samt Inhalt, obwohl es für show_all() des Dialogs gesperrt ist (no_show_all)."""
    widget.set_no_show_all(False)
    widget.show_all()
    widget.set_no_show_all(True)


class ArsenalDialog(X._Base):
    def __init__(self, app, char_key=None):
        super().__init__(app, _("Charaktere"), 980, 720)
        self.want_key = char_key
        self.chars = []
        self.cur = None
        self.recs = []
        self.loading = False
        self.empty = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8, margin=12, no_show_all=True)
        self.empty_text = Gtk.Label(xalign=0, yalign=0, wrap=True, max_width_chars=80)
        self.empty.pack_start(self.empty_text, False, False, 0)
        self.setup_btn = self.button(self.empty, _("Begleit-Addon einrichten …"), self.on_setup, suggested=True)
        self.body.pack_start(self.empty, True, True, 0)
        self.main = Gtk.Paned(orientation=Gtk.Orientation.HORIZONTAL, no_show_all=True)
        self.main.pack1(self.build_list(), False, False)
        self.main.pack2(self.build_detail(), True, False)
        self.body.pack_start(self.main, True, True, 0)
        self.refresh()

    # -- Aufbau
    def build_list(self):
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
        sub = _dim(_("Arsenal"))
        box.pack_start(sub, False, False, 0)
        self.list_store = Gtk.ListStore(str, str, int, str, str, str)
        self.tree = Gtk.TreeView(model=self.list_store)
        for title, col, expand in ((_("Name"), L_NAME, True), (_("Stufe"), L_LEVEL, False),
                                   (_("Klasse"), L_CLASS, False), (_("Gegenst."), L_ILVL, False)):
            r = Gtk.CellRendererText(ellipsize=Pango.EllipsizeMode.END if expand else Pango.EllipsizeMode.NONE)
            c = Gtk.TreeViewColumn(title, r, text=col)
            if col == L_CLASS:
                c.add_attribute(r, "foreground", L_COLOR)
            c.set_expand(expand)
            c.set_resizable(True)
            self.tree.append_column(c)
        self.tree.get_selection().connect("changed", lambda *_a: self.on_select())
        sw = X._scroller(self.tree)
        sw.set_min_content_width(300)
        box.pack_start(sw, True, True, 0)
        return box

    def build_detail(self):
        sw = Gtk.ScrolledWindow(hscrollbar_policy=Gtk.PolicyType.NEVER, vexpand=True, hexpand=True)
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6, margin=8)
        sw.add(box)
        self.title = Gtk.Label(xalign=0, wrap=True)
        box.pack_start(self.title, False, False, 0)
        self.sub = Gtk.Label(xalign=0, wrap=True, max_width_chars=70)
        box.pack_start(self.sub, False, False, 0)
        self.facts = _dim()
        box.pack_start(self.facts, False, False, 0)
        row = Gtk.Box(spacing=6)
        self.armory_btn = self.button(row, _("Im Arsenal öffnen"), self.on_armory)
        box.pack_start(row, False, False, 0)
        self.note = _dim()
        box.pack_start(self.note, False, False, 0)
        box.pack_start(_head(_("Berufe")), False, False, 0)
        self.prof_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
        box.pack_start(self.prof_box, False, False, 0)
        box.pack_start(_head(_("Ausrüstung")), False, False, 0)
        self.gear_store = Gtk.ListStore(str, str, str, str)       # Platz, Name, Stufe, Farbe
        gear = Gtk.TreeView(model=self.gear_store, headers_visible=False)
        for col, expand in ((0, False), (1, True), (2, False)):
            r = Gtk.CellRendererText(ellipsize=Pango.EllipsizeMode.END if expand else Pango.EllipsizeMode.NONE)
            c = Gtk.TreeViewColumn("", r, text=col)
            if col == 1:
                c.add_attribute(r, "foreground", 3)
            c.set_expand(expand)
            gear.append_column(c)
        self.gear_sw = X._scroller(gear)
        self.gear_sw.set_min_content_height(150)
        box.pack_start(self.gear_sw, False, True, 0)
        self.gear_note = _dim()
        box.pack_start(self.gear_note, False, False, 0)
        box.pack_start(_head(_("Empfohlene Addons")), False, False, 0)
        self.rec_store = Gtk.ListStore(bool, bool, str, str, str, str)
        rec = Gtk.TreeView(model=self.rec_store)
        tg = Gtk.CellRendererToggle()
        tg.connect("toggled", self.on_toggle)
        c = Gtk.TreeViewColumn("", tg, active=R_CHECK, activatable=R_SENS, sensitive=R_SENS)
        rec.append_column(c)
        for title, col in ((_("Addon"), R_NAME), (_("Warum"), R_WHY), ("", R_STATE)):
            r = Gtk.CellRendererText(ellipsize=Pango.EllipsizeMode.END if col == R_WHY else Pango.EllipsizeMode.NONE)
            cc = Gtk.TreeViewColumn(title, r, text=col, sensitive=R_SENS)
            cc.set_expand(col == R_WHY)
            cc.set_resizable(True)
            rec.append_column(cc)
        self.rec_tree = rec
        sw2 = X._scroller(rec)
        sw2.set_min_content_height(200)
        box.pack_start(sw2, True, True, 0)
        row = Gtk.Box(spacing=6)
        self.all_btn = self.button(row, _("Alle fehlenden wählen"), self.on_all)
        self.install_btn = self.button(row, _("Ausgewählte installieren"), self.on_install, suggested=True)
        box.pack_start(row, False, False, 0)
        self.rec_note = _dim()
        box.pack_start(self.rec_note, False, False, 0)
        return sw

    # -- Daten
    def refresh(self):
        """Liest die Spieldaten im Hintergrund und baut danach die Anzeige."""
        mgr = self.mgr
        wtf = mgr.wtf_dir() if mgr.addons_dir else None

        def load():
            return A.characters(wtf) if wtf else []

        def done(chars, err):
            if not self.alive:
                return
            if err:
                self.fail(err)
            else:
                self.show(chars)
        self.work(load, done, _("Lese Spieldaten …"))

    def show(self, chars):
        self.chars = chars
        if not chars:
            self.show_empty()
            return
        self.empty.hide()
        _reveal(self.main)
        self.armory_btn.set_no_show_all(True)
        self.list_store.clear()
        for c in chars:
            self.list_store.append([c.key, c.display_name, c.level, c.class_label,
                                    f"{c.ilvl:.0f}" if c.ilvl else "–", A.CLASS_COLORS.get(c.class_file, "")])
        pick = 0
        for i, c in enumerate(chars):
            if self.want_key and self.want_key in (c.key, c.name):
                pick = i
        self.tree.get_selection().select_path(Gtk.TreePath(pick))

    def show_empty(self):
        self.main.hide()
        self.empty_text.set_text(_(
            "Hier erscheinen deine Charaktere mit Berufen, Ausrüstung und passenden Addon-Empfehlungen. Die Daten "
            "kommen vom Begleit-Addon im Spiel. Es schreibt sie, wenn du dich abmeldest. Alles bleibt auf diesem "
            "Rechner."))
        have = bool(self.mgr.addons_dir and C.is_installed(self.mgr.addons_dir))
        self.setup_btn.set_visible(not have)
        if have:
            self.empty_text.set_text(self.empty_text.get_text() + "\n\n" + _(
                "Das Begleit-Addon ist eingerichtet. Spiele einmal mit einem Charakter und melde dich ab, dann "
                "erscheint er hier."))
        self.setup_btn.set_no_show_all(True)
        _reveal(self.empty)
        self.setup_btn.set_visible(not have)

    def on_select(self):
        model, it = self.tree.get_selection().get_selected()
        if it is None:
            return
        key = model[it][L_KEY]
        self.cur = next((c for c in self.chars if c.key == key), None)
        if self.cur is not None:
            self.show_char(self.cur)

    def show_char(self, c):
        self.title.set_markup('<span size="large" weight="bold">%s</span>  <span>%s</span>' % (
            X.esc(c.display_name), X.esc("– " + c.realm if c.realm else "")))
        color = A.CLASS_COLORS.get(c.class_file)
        bits = [b for b in (_(A.FACTION_TEXT[c.faction]) if c.faction in A.FACTION_TEXT else c.faction, c.race,
                            c.class_label, c.spec, _(A.ROLE_TEXT[c.role]) if c.role in A.ROLE_TEXT else "") if b]
        text = _("Stufe {level}").format(level=c.level) + (" " + " ".join(bits) if bits else "")
        self.sub.set_markup(('<span foreground="%s">%s</span>' % (color, X.esc(text))) if color else X.esc(text))
        facts = []
        if c.guild:
            facts.append(_("Gilde: {guild}").format(guild=c.guild + (f" ({c.guild_rank})" if c.guild_rank else "")))
        if c.money:
            facts.append(_("Gold: {money}").format(money=A.fmt_money(c.money)))
        if c.zone:
            facts.append(_("Ort: {zone}").format(zone=c.zone))
        if c.last:
            facts.append(_("Zuletzt gespielt: {when}").format(when=G.fmt_time(c.last)))
        if c.achievement_points:
            facts.append(_("Erfolgspunkte: {n}").format(n=c.achievement_points))
        if c.ilvl:
            facts.append(_("Gegenstandsstufe: {ilvl}").format(ilvl=f"{c.ilvl:.0f}"))
        self.facts.set_text("\n".join(facts))
        self.url = A.armory_url(c, A.region(self.mgr))
        self.armory_btn.set_visible(bool(self.url))
        self.fill_professions(c)
        self.fill_gear(c)
        self.note.set_text("" if (c.professions or c.gear or c.full_name) else _(
            "Berufe und Ausrüstung kennt das Begleit-Addon erst in der neuen Version. Aktualisiere es unter "
            "„Spiel & Leistung“ und spiele danach einmal mit diesem Charakter."))
        self.fill_recs(c)

    def fill_professions(self, c):
        for w in self.prof_box.get_children():
            self.prof_box.remove(w)
        if not c.professions:
            self.prof_box.pack_start(_dim(_("Keine Berufe bekannt.")), False, False, 0)
        for p in c.professions:
            bar = Gtk.ProgressBar(show_text=True)
            bar.set_fraction(min(1.0, p.rank / p.max_rank) if p.max_rank else 0.0)
            bar.set_text(f"{p.name}  {p.rank}/{p.max_rank}" if p.max_rank else p.name)
            self.prof_box.pack_start(bar, False, False, 0)
        self.prof_box.show_all()

    def fill_gear(self, c):
        self.gear_store.clear()
        for g in c.gear:
            self.gear_store.append([_(g.slot_name), g.name or "?", str(g.ilvl) if g.ilvl else "",
                                    A.QUALITY_COLORS.get(g.quality, "")])
        self.gear_sw.set_visible(bool(c.gear))
        self.gear_note.set_text("" if c.gear else _("Keine Ausrüstung bekannt."))

    def fill_recs(self, c):
        self.recs = A.recommend(c, A.installed_keys(self.mgr))
        self.rec_store.clear()
        for r in self.recs:
            self.rec_store.append([False, not r.installed, r.name, r.why, r.id, _("schon installiert") if r.installed else ""])
        missing = sum(1 for r in self.recs if not r.installed)
        self.install_btn.set_sensitive(missing > 0)
        self.all_btn.set_sensitive(missing > 0)
        self.rec_note.set_text(_("Keine Empfehlungen für diesen Charakter.") if not self.recs else ngettext(
            "{n} empfohlenes Addon fehlt noch.", "{n} empfohlene Addons fehlen noch.", missing).format(n=missing)
            if missing else _("Alle empfohlenen Addons sind schon installiert."))

    # -- Bedienung
    def on_toggle(self, _cell, path):
        row = self.rec_store[path]
        if row[R_SENS]:
            row[R_CHECK] = not row[R_CHECK]

    def on_all(self):
        for row in self.rec_store:
            row[R_CHECK] = bool(row[R_SENS])

    def on_armory(self):
        if getattr(self, "url", None):
            self.app.open_uri(self.url)

    def on_setup(self):
        """Begleit-Addon einrichten (die Frage kommt hier immer, weil der Nutzer es ausdrücklich möchte)."""
        mgr = self.mgr
        if not mgr.addons_dir or not C.bundled_version():
            G.message(self.parent, _("Kein AddOns-Ordner eingerichtet."))
            return
        if not G.ask(self.parent, _("Begleit-Addon einrichten?"), _(
                "Ein kleines Addon im Spiel merkt sich deine Charaktere mit Berufen und Ausrüstung. Der Manager "
                "liest die Daten danach aus den Spieldateien. Alles bleibt lokal auf diesem Rechner."), _("Einrichten"),
                _("Nicht jetzt")):
            return
        try:
            C.install(mgr)
            pkgs = getattr(self.app, "pkgs", None)
            if pkgs:
                C.write_data(mgr, pkgs)
        except C.CompanionError as e:
            G.message(self.parent, _("Das hat nicht geklappt"), str(e), Gtk.MessageType.ERROR)
            return
        C.mark_offered(mgr)
        self.show_empty()

    def on_install(self):
        c = self.cur
        ids = [row[R_ID] for row in self.rec_store if row[R_CHECK] and row[R_SENS]]
        if c is None or not ids:
            G.message(self.parent, _("Nichts ausgewählt"), _("Setze zuerst Häkchen bei den Addons, die du möchtest."))
            return
        if not X.wow_guard(self.parent, self.mgr):
            return
        recs, lines = list(self.recs), []

        def job():
            return A.install(self.mgr, c, recs, ids, log=lines.append, wow_ok=True)

        def done(res, err):
            if err:
                if self.alive:
                    self.fail(err)
                return
            if self.alive:
                if self.cur is not None:
                    self.fill_recs(self.cur)
                G.message(self.parent, _("Fertig") if res.ok else _("Fertig, aber nicht alles hat geklappt"),
                          self.describe(res), Gtk.MessageType.INFO if res.ok else Gtk.MessageType.WARNING)
        self.work(job, done, _("Installiere …"))

    @staticmethod
    def describe(res):
        lines = [res.summary()]
        for i in res.items:
            mark = {"ok": "✓", "skipped": "–", "error": "✗"}.get(i.status, "–")
            lines.append(f"{mark} {i.name}" + (f": {i.message}" if i.message else ""))
        return "\n".join(lines)


def open_arsenal(app, char_key=None):
    """Öffnet den Dialog „Charaktere“ (Arsenal); char_key wählt einen Charakter vor (Schlüssel oder Name)."""
    if not app.mgr.addons_dir:
        G.message(app.win, _("Kein AddOns-Ordner eingerichtet."))
        return None
    dlg = ArsenalDialog(app, char_key)
    dlg.run()
    return dlg
