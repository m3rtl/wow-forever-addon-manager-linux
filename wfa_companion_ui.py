"""Dialog „Spiel & Leistung“ (Gtk). Die Arbeit steckt in wfa_companion; hier nur Anzeige und Bedienung."""
from __future__ import annotations

import gi

gi.require_version("Gtk", "3.0")
from gi.repository import Gtk  # noqa: E402

import wfa_companion as C  # noqa: E402
import wfa_expert as X  # noqa: E402
import wfa_gui as G  # noqa: E402
from wfa_i18n import _  # noqa: E402

TABS = ("overview", "perf", "sessions", "chars")


def _page(nb, title):
    box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8, margin=10)
    nb.append_page(box, Gtk.Label(label=title))
    return box


def _dim(text, **kw):
    lab = Gtk.Label(xalign=0, yalign=0, wrap=True, max_width_chars=80, label=text, **kw)
    lab.get_style_context().add_class("wfa-dim")
    return lab


def _date(t):
    try:
        return G.fmt_time(t) if t else "–"
    except (OverflowError, OSError, ValueError):
        return "–"


def _dur(sec):
    sec = int(sec or 0)
    return f"{sec // 3600}:{sec % 3600 // 60:02d} h"


def _opt(x, digits=0, unit=""):
    return "–" if x is None else C.fmt_num(x, digits) + unit


def _num_cell(col, digits):
    def fn(_column, cell, model, it, _data=None):
        cell.set_property("text", C.fmt_num(model[it][col], digits))
    return fn


class CompanionDialog(X._Base):
    def __init__(self, app, tab="overview"):
        super().__init__(app, _("Spiel & Leistung"), 780, 600)
        self.db = None
        self.perf = None
        self.nb = Gtk.Notebook(vexpand=True)
        self.body.pack_start(self.nb, True, True, 0)
        self.build_overview(_page(self.nb, _("Übersicht")))
        self.build_perf(_page(self.nb, _("Leistung")))
        self.build_sessions(_page(self.nb, _("Sitzungen")))
        self.build_chars(_page(self.nb, _("Charaktere")))
        self.refresh()
        self.nb.set_current_page(TABS.index(tab) if tab in TABS else 0)

    def refresh(self):
        """Liest die Spieldaten im Hintergrund (viele Konten, grosse Dateien) und baut dann die Anzeige."""
        mgr = self.mgr
        wtf = mgr.wtf_dir() if mgr.addons_dir else None
        hist = mgr.read_history() if hasattr(mgr, "read_history") else []

        def load():
            return C.read_db(wtf) if wtf else None

        def done(db, err):
            if err:
                self.fail(err)
            elif self.alive:
                self.show(db, hist)
        self.work(load, done, _("Lese Spieldaten …"))

    # -- Aufbau
    def build_overview(self, box):
        box.pack_start(_dim(_(
            "Das Begleit-Addon läuft im Spiel mit. Es misst, welches Addon wie viel Leistung braucht, merkt sich "
            "deine Sitzungen und zeigt dir beim Anmelden, was im Manager ansteht. Alles bleibt auf diesem "
            "Rechner; es wird nichts ins Internet gesendet.")), False, False, 0)
        self.state = Gtk.Label(xalign=0, wrap=True, max_width_chars=80, selectable=True)
        box.pack_start(self.state, False, False, 0)
        row = Gtk.Box(spacing=6)
        self.install_btn = self.button(row, _("Einrichten"), self.on_install, suggested=True)
        self.remove_btn = self.button(row, _("Entfernen"), self.on_remove, destructive=True)
        box.pack_start(row, False, False, 0)
        self.check = Gtk.Label(xalign=0, wrap=True, max_width_chars=80)
        self.check.get_style_context().add_class("wfa-dim")
        box.pack_start(self.check, False, False, 0)
        self.last = Gtk.Label(xalign=0, wrap=True, max_width_chars=80)
        box.pack_start(self.last, False, False, 0)
        head = Gtk.Label(xalign=0, label=_("Wünsche aus dem Spiel"))
        head.get_style_context().add_class("wfa-dim")
        box.pack_start(head, False, False, 0)
        self.req_store = Gtk.ListStore(str, str, str)       # Kennung, Text, Zeit
        self.req_tree = Gtk.TreeView(model=self.req_store)
        X._text_col(self.req_tree, _("Wunsch"), 1, expand=True)
        X._text_col(self.req_tree, _("Wann"), 2)
        box.pack_start(X._scroller(self.req_tree), True, True, 0)
        row = Gtk.Box(spacing=6)
        self.run_btn = self.button(row, _("Ausführen"), self.on_run_request, suggested=True)
        self.drop_btn = self.button(row, _("Verwerfen"), self.on_drop_request)
        box.pack_start(row, False, False, 0)
        self.req_tree.get_selection().connect("changed", lambda *_a: self.sync_buttons())

    def build_perf(self, box):
        self.perf_note = _dim("")
        box.pack_start(self.perf_note, False, False, 0)
        # folder, cpu, peak, mem MB, load ms, trend (0 = unbekannt), Hinweis, schwer
        self.perf_store = Gtk.ListStore(str, float, float, float, float, float, str)
        tree = Gtk.TreeView(model=self.perf_store)
        self.perf_tree = tree
        X._text_col(tree, _("Addon"), 0, expand=True)
        for title, col, digits in ((_("CPU (ms)"), 1, 2), (_("Spitze (ms)"), 2, 1), (_("Speicher (MB)"), 3, 1),
                                   (_("Ladezeit (ms)"), 4, 0)):
            r = Gtk.CellRendererText(xalign=1.0)
            c = Gtk.TreeViewColumn(title, r)
            c.set_cell_data_func(r, _num_cell(col, digits))
            c.set_sort_column_id(col)
            c.set_resizable(True)
            tree.append_column(c)
        X._text_col(tree, _("Hinweis"), 6, expand=True)
        tree.get_column(0).set_sort_column_id(0)
        box.pack_start(X._scroller(tree), True, True, 0)
        self.unused = _dim("")
        box.pack_start(self.unused, False, False, 0)

    def build_sessions(self, box):
        self.sess_store = Gtk.ListStore(str, str, str, str, str, str, str)
        tree = Gtk.TreeView(model=self.sess_store)
        for i, (t, exp) in enumerate(((_("Beginn"), False), (_("Dauer"), False), (_("Charakter"), True),
                                      (_("FPS"), False), (_("Latenz"), False), (_("Anmeldung"), False),
                                      (_("Ende"), False))):
            X._text_col(tree, t, i, expand=exp)
        box.pack_start(X._scroller(tree), True, True, 0)
        box.pack_start(_dim(_("„Unterbrochen“ heißt: WoW hat die Sitzung ohne Abmelden gespeichert, meist nach /reload, "
                              "oder sie läuft noch. Abstürze kann das Spiel nicht speichern.")), False, False, 0)

    def build_chars(self, box):
        self.char_store = Gtk.ListStore(str, str, str, str, str, str, str)    # ... Zuletzt, Schluessel Realm-Name
        tree = Gtk.TreeView(model=self.char_store)
        self.char_tree = tree
        for i, (t, exp) in enumerate(((_("Name"), True), (_("Realm"), True), (_("Klasse"), False),
                                      (_("Stufe"), False), (_("Spezialisierung"), False), (_("Zuletzt"), False))):
            X._text_col(tree, t, i, expand=exp)
        box.pack_start(X._scroller(tree), True, True, 0)
        row = Gtk.Box(spacing=6)
        self.button(row, _("Im Arsenal ansehen …"), self.on_open_arsenal)
        box.pack_start(row, False, False, 0)

    def on_open_arsenal(self):
        model, it = self.char_tree.get_selection().get_selected()
        key = model[it][6] if it else None
        import wfa_arsenal_ui
        if hasattr(self.app, "show_view"):
            # Die Charaktere sind eine Seite des Hauptfensters: diesen Dialog schließen, damit sie sichtbar wird.
            self.d.response(Gtk.ResponseType.CLOSE)
        wfa_arsenal_ui.open_arsenal(self.app, key)

    # -- Daten
    def show(self, db, hist):
        mgr = self.mgr
        self.db = db
        cur, new = C.installed_version(mgr.addons_dir), C.bundled_version()
        on = C.enabled(mgr)
        if cur:
            state = _("Begleit-Addon: eingerichtet (Version {v}).").format(v=cur)
            if new and C._vkey(new) > C._vkey(cur):
                state += " " + _("Eine neuere Version ({v}) liegt bereit.").format(v=new)
        else:
            state = _("Begleit-Addon: nicht eingerichtet.")
        if cur and not on:
            state += " " + _("Es ist ausgeschaltet.")
        self.state.set_text(state)
        self.install_btn.set_label(_("Aktualisieren") if cur else _("Einrichten"))
        self.install_btn.set_sensitive(bool(new) and (not cur or C._vkey(new) > C._vkey(cur) or not on))
        self.remove_btn.set_sensitive(bool(cur))
        st = C.sv_state(self.db)
        self.check.set_text({
            "ok": _("Rücklese-Prüfung: Die Spieldaten sind angekommen."),
            "lost": _("Rücklese-Prüfung: Das Spiel hat die gespeicherten Daten verloren (ein Fehler des Spiels). "
                      "Die Messung beginnt von vorn."),
            "none": _("Rücklese-Prüfung: Noch keine Spieldaten. Sie entstehen nach dem ersten Spielen und Abmelden."),
        }[st])
        sess = C.sessions_report(self.db)
        if sess:
            s = sess[0]
            self.last.set_text(C.summary(self.db) or "")
        else:
            self.last.set_text("")
        self.fill_requests()
        self.fill_perf(hist)
        self.fill_sessions(sess)
        self.fill_chars()

    def fill_requests(self):
        self.req_store.clear()
        for r in C.pending_requests(self.mgr, self.db):
            self.req_store.append([r.id, C.request_text(r), _date(r.ts)])
        self.sync_buttons()

    def selected_request(self):
        model, it = self.req_tree.get_selection().get_selected()
        if not it:
            return None
        rid = model[it][0]
        return next((r for r in C.pending_requests(self.mgr, self.db) if r.id == rid), None)

    def sync_buttons(self):
        has = self.req_tree.get_selection().count_selected_rows() > 0
        self.run_btn.set_sensitive(has)
        self.drop_btn.set_sensitive(has)

    def fill_perf(self, hist):
        self.perf_store.clear()
        rep = C.perf_report(self.db, hist)
        self.perf = rep
        if rep is None:
            self.perf_note.set_text(_("Noch zu wenige Sitzungen mit Messwerten (mindestens zwei nötig)."))
            self.unused.set_text("")
            return
        self.perf_note.set_text(_("Mittel der letzten Sitzungen. „schwer“ heißt: braucht viel Rechenzeit oder "
                                  "Speicher oder hat das Spiel kurz ausgebremst."))
        for p in rep:
            notes = []
            if p.heavy:
                notes.append(_("schwer"))
            if p.trend is not None and abs(p.trend - 1) >= 0.2:
                notes.append(_("{p} % seit dem Update").format(p=f"{(p.trend - 1) * 100:+.0f}"))
            self.perf_store.append([p.folder, p.cpu_avg, p.cpu_peak, p.mem_kb / 1024, p.load_ms, p.trend or 0.0,
                                    ", ".join(notes)])
        self.perf_store.set_sort_column_id(1, Gtk.SortType.DESCENDING)
        try:
            folders = [p.name for p in self.mgr.addons_dir.iterdir() if p.is_dir() and not p.name.startswith(".")]
        except OSError:
            folders = []
        idle = C.unused_addons(self.db, folders)
        self.unused.set_text(
            _("In den letzten 30 Tagen nie geladen: {names}").format(
                names=", ".join(idle[:12]) + (" …" if len(idle) > 12 else "")) if idle else "")

    def fill_sessions(self, sess):
        self.sess_store.clear()
        for s in sess:
            end = _("Neuladen") if s.reload else _("sauber") if s.ended else _("unterbrochen")
            dur = _dur((s.stop - s.start) if s.stop else 0) if s.ended else "–"
            self.sess_store.append([_date(s.start), dur, f"{s.char} – {s.realm}" if s.char else "–",
                                    _opt(s.fps_avg), f"{_opt(s.home)} / {_opt(s.world)} ms", _opt(
                                        None if s.login_ms is None else s.login_ms / 1000, 1, " s"), end])

    def fill_chars(self):
        self.char_store.clear()
        for c in C.characters(self.db) if self.db else ():
            self.char_store.append([c["name"], c["realm"], c["class"].title(), str(c["level"] or "–"),
                                    c["spec"] or "–", _date(c["last"]),
                                    "{}-{}".format(c["realm"], c["name"])])

    # -- Aktionen
    def on_install(self):
        def done(res, err):
            if err:
                self.fail(err)
            elif self.alive:
                self.status.set_text(_("Das Begleit-Addon wirkt nach dem nächsten Spielstart."))
                self.write_data_now()
                self.refresh()
        self.work(lambda: C.install(self.mgr), done, _("Richte ein …"))

    def write_data_now(self):
        """Aktuellen Stand fuer das Spiel bereitstellen (nur wenn die App ihn kennt)."""
        pkgs = getattr(self.app, "pkgs", None)
        if pkgs and C.is_installed(self.mgr.addons_dir) and C.enabled(self.mgr):
            try:
                C.write_data(self.mgr, pkgs, getattr(self.app, "companion_suspects", lambda: ())())
            except C.CompanionError as e:
                self.fail(e)

    def on_remove(self):
        if not G.ask(self.parent, _("Begleit-Addon entfernen?"), _(
                "Der Ordner kommt in den Papierkorb des Managers und lässt sich von dort zurückholen. Die "
                "gesammelten Spieldaten bleiben erhalten."), _("Entfernen"), kind=Gtk.MessageType.WARNING):
            return

        def done(res, err):
            if err:
                self.fail(err)
            elif self.alive:
                self.refresh()
        self.work(lambda: C.remove(self.mgr), done, _("Entferne …"))

    def on_run_request(self):
        r = self.selected_request()
        if r is None:
            return
        fn = getattr(self.app, "companion_request", None)
        if fn is None:
            G.message(self.parent, _("Das geht hier noch nicht"),
                      _("Dieser Wunsch kann in dieser Version nicht direkt ausgeführt werden. Du kannst ihn im "
                        "Hauptfenster von Hand erledigen und dann „Verwerfen“ wählen."))
            return
        try:
            ok = fn(r)
        except Exception as e:  # noqa: BLE001
            self.fail(e)
            return
        if ok is not False:
            C.mark_handled(self.mgr, [r.id])
            self.write_data_now()
        self.refresh()

    def on_drop_request(self):
        r = self.selected_request()
        if r is not None:
            C.mark_handled(self.mgr, [r.id])
            self.write_data_now()
            self.refresh()


def open_companion(app, tab="overview"):
    """Oeffnet den Dialog „Spiel & Leistung“ (tab: overview, perf, sessions, chars)."""
    if not app.mgr.addons_dir:
        G.message(app.win, _("Kein AddOns-Ordner eingerichtet."))
        return None
    dlg = CompanionDialog(app, tab)
    dlg.run()
    return dlg


def offer_install(app) -> bool:
    """Einmalige Rueckfrage, ob das Begleit-Addon eingerichtet werden soll. Gefragt wird nie, wenn es schon
    eingerichtet ist oder die Frage schon einmal kam. -> True, wenn eingerichtet."""
    mgr = app.mgr
    if not mgr.addons_dir or C.load_settings(mgr)["offered"] or C.is_installed(mgr.addons_dir) or not C.bundled_version():
        return False
    yes = G.ask(app.win, _("Begleit-Addon einrichten?"), _(
        "Ein kleines Addon im Spiel kann messen, welche Addons viel Leistung brauchen, und dir beim Anmelden "
        "sagen, welche Updates anstehen. Der Manager liest die Messwerte danach aus den Spieldateien. Alles "
        "bleibt lokal auf diesem Rechner. Du kannst es jederzeit im Menü unter „Spiel & Leistung“ wieder "
        "entfernen."), _("Einrichten"), _("Nicht jetzt"))
    C.mark_offered(mgr)
    if not yes:
        return False
    try:
        C.install(mgr)
        pkgs = getattr(app, "pkgs", None)
        if pkgs:
            C.write_data(mgr, pkgs)
    except C.CompanionError as e:
        G.message(app.win, _("Das hat nicht geklappt"), str(e), Gtk.MessageType.ERROR)
        return False
    return True
