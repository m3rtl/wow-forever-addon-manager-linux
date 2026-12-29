"""Ansicht „Todesgefahr“: gefaehrliche Gegner, Gebiete und Quests je Charakter. GTK 3, Muster wie wfa_patchday_ui."""
from __future__ import annotations

import gi

gi.require_version("Gtk", "3.0")
from gi.repository import Gtk  # noqa: E402

import wfa_gui as G  # noqa: E402
import wfa_peril as P  # noqa: E402
from wfa_expert import _Base, _scroller, _text_col  # noqa: E402
from wfa_i18n import _  # noqa: E402


def level_range(lo, hi):
    return str(lo) if lo == hi else "%d–%d" % (lo, hi)


class PerilDialog(_Base):
    def __init__(self, app):
        super().__init__(app, _("Todesgefahr"), 760, 640)
        self.data = None
        self.chars = P.characters(self.mgr.wtf_dir()) if getattr(self.mgr, "wtf_dir", None) else []
        intro = Gtk.Label(xalign=0, wrap=True, max_width_chars=80, label=_(
            "Das Addon „Forever Peril“ zeigt dir im Spiel vor dem Kampf, wie gefährlich ein Gegner für deinen "
            "Charakter ist. Hier siehst du die Übersicht. Alle Angaben sind Schätzungen mit Werten aus Classic "
            "und gelten bei vollem Leben."))
        self.body.pack_start(intro, False, False, 0)

        row = Gtk.Box(spacing=8)
        self.state = Gtk.Label(xalign=0, wrap=True, max_width_chars=50)
        row.pack_start(self.state, True, True, 0)
        self.install_btn = self.button(row, _("Addon einrichten"), self.on_install, suggested=True)
        self.remove_btn = self.button(row, _("Addon entfernen"), self.on_remove)
        self.body.pack_start(row, False, False, 0)

        pick = Gtk.Box(spacing=8)
        self.who = Gtk.ComboBoxText()
        for c in self.chars:
            self.who.append_text(_("{name} – {realm}").format(name=c["name"], realm=c["realm"]).rstrip(" –"))
        self.who.append_text(_("Ohne Charakter"))
        self.klass = Gtk.ComboBoxText()
        for cls in P.CLASSES:
            self.klass.append(str(cls), P.class_name(cls))
        self.level = Gtk.SpinButton.new_with_range(1, 60, 1)
        self.order = Gtk.ComboBoxText()
        self.order.append("deaths", _("Aufgezeichnete Tode"))
        self.order.append("danger", _("Gefahrenstufe"))
        self.order.set_active_id("deaths")
        for label, widget in ((_("Charakter"), self.who), (_("Klasse"), self.klass), (_("Stufe"), self.level),
                              (_("Sortierung"), self.order)):
            pick.pack_start(Gtk.Label(label=label), False, False, 0)
            pick.pack_start(widget, False, False, 0)
        self.body.pack_start(pick, False, False, 0)

        self.book = Gtk.Notebook()
        self.mobs = self._page(_("Gegner"), [_("Gefahr"), _("Stufe"), _("Gegner"), _("Tode auf der Stufe"),
                                             _("Warum")], expand=4)
        self.zones = self._page(_("Gebiete"), [_("Gebiet"), _("Gegnerstufen"), _("Gefährliche normale Gegner"),
                                               _("Elite-Gegner")], expand=0)
        self.quests = self._page(_("Quests"), [_("Gefahr"), _("Queststufe"), _("Quest"), _("Sicher ab")], expand=2)
        self.body.pack_start(self.book, True, True, 0)
        self.note = Gtk.Label(xalign=0, wrap=True, max_width_chars=80)
        self.note.get_style_context().add_class("wfa-dim")
        self.body.pack_start(self.note, False, False, 0)

        self._setting = True
        self.who.set_active(0)
        self._show_character()
        self._setting = False
        self.who.connect("changed", self.on_who)
        self.klass.connect("changed", self.on_pick)
        self.level.connect("value-changed", self.on_pick)
        self.order.connect("changed", self.on_pick)
        self.refresh_state()
        self.work(P.load_data, self.on_loaded, _("Gegnertabelle wird gelesen …"))

    def _page(self, title, columns, expand):
        store = Gtk.ListStore(*[str] * len(columns))
        tree = Gtk.TreeView(model=store)
        for i, name in enumerate(columns):
            _text_col(tree, name, i, expand=i == expand)
        self.book.append_page(_scroller(tree), Gtk.Label(label=title))
        return store

    def selected(self):
        i = self.who.get_active()
        return self.chars[i] if 0 <= i < len(self.chars) else None

    def _show_character(self):
        c = self.selected()
        self.klass.set_active_id(str(c["class"] if c else 1))
        self.level.set_value(c["level"] if c else 1)
        self.klass.set_sensitive(c is None)

    def stats(self):
        """Werte fuer die Rechnung: die des Charakters, sonst Durchschnitte der gewaehlten Klasse."""
        c = self.selected()
        return c if c else {"class": int(self.klass.get_active_id()), "level": self.level.get_value_as_int()}

    def on_who(self, *_a):
        self._setting = True
        self._show_character()
        self._setting = False
        self.fill()

    def on_pick(self, *_a):
        if not self._setting:
            self.fill()

    def on_loaded(self, data, err):
        if not self.alive:
            return
        if err:
            self.fail(err)
            return
        self.data = data
        self.fill()

    def fill(self):
        for store in (self.mobs, self.zones, self.quests):
            store.clear()
        if not self.data:
            return
        stats, level = self.stats(), self.level.get_value_as_int()
        for r in P.danger_list(self.data, stats, level=level, limit=100, sort=self.order.get_active_id()):
            self.mobs.append([P.level_word(r["level"]), level_range(r["lo"], r["hi"]) + ("?" if r["doubt"] else ""),
                              r["name"],
                              str(r["deaths_here"]), ", ".join(r["reasons"])])
        for z in P.zone_list(self.data, stats, level=level):
            self.zones.append([z["name"], level_range(z["lo"], z["hi"]),
                               _("{n} %").format(n=round(z["risky"] * 100)),
                               _("{n}, davon gefährlich: {m}").format(n=z["elites"], m=z["elites_risky"])
                               if z["elites"] else "–"])
        for q in P.quest_list(self.data, stats, level=level):
            safe = "" if q["level"] <= 2 else (_("Stufe {n}").format(n=q["safe_from"]) if q["safe_from"]
                                               else "–")
            self.quests.append([P.level_word(q["level"]), str(q["qlevel"]), q["title"], safe])
        c = self.selected()
        if c and level == c["level"]:
            note = _("Gerechnet mit den Werten deines Charakters, Stand {when}.").format(when=P.when(c))
        else:
            note = _("Gerechnet mit Durchschnittswerten für diese Klasse und Stufe.")
        if not self.chars:
            note += " " + _("Deine eigenen Werte erscheinen hier, nachdem du einmal mit dem Addon gespielt hast.")
        self.note.set_text(note + " " + P.deaths_note())

    def refresh_state(self):
        have = P.state(self.mgr.addons_dir)
        self.state.set_text(P.summary(self.mgr))
        offer = have in ("none", "older", "foreign")     # nie ein Downgrade anbieten
        self.install_btn.set_label(_("Ordner ersetzen …") if have == "foreign" else _("Addon einrichten"))
        self.install_btn.set_visible(offer)
        self.install_btn.set_no_show_all(not offer)
        self.install_btn.set_sensitive(P.bundled_version() is not None)
        self.remove_btn.set_sensitive(have != "none")

    def _change(self, fn, text):
        try:
            fn(self.mgr)
        except (P.PerilError, OSError) as e:
            self.fail(e)
            return False
        self.app.log(text)
        self.refresh_state()
        self.status.set_text(text)
        return True

    def _foreign_ok(self, question, yes):
        """False: es liegt ein fremder Ordner da und er soll bleiben."""
        if P.state(self.mgr.addons_dir) != "foreign":
            return True
        return G.ask(self.d, question, _("Der Ordner „ForeverPeril“ stammt nicht von diesem Programm. Er kommt in "
                                         "den Papierkorb des Managers und lässt sich von dort zurückholen."), yes,
                     kind=Gtk.MessageType.WARNING)

    def on_install(self):
        if not self._foreign_ok(_("Fremden Ordner ersetzen?"), _("Ersetzen")):
            return
        new = P.state(self.mgr.addons_dir) in ("none", "foreign")
        text = (_("Forever Peril ist eingerichtet.") if new
                else _("Forever Peril ist eingerichtet. Im Spiel: /reload oder neu anmelden."))
        changed = P.modified(self.mgr.addons_dir)
        done = self._change(lambda mgr: P.install(mgr, replace_foreign=True), text)
        if done and changed:
            self.state.set_text(P.summary(self.mgr) + " " + P.restore_hint())
            self.app.log(P.restore_hint())
        if done and new:
            # oben statt in der Statuszeile: dort wuerde der Hinweis abgeschnitten
            hint = P.restart_hint() + (" " + P.restore_hint() if changed else "")
            self.state.set_text(P.summary(self.mgr) + " " + hint)
            self.app.log(P.restart_hint())

    def on_remove(self):
        if not self._foreign_ok(_("Fremden Ordner entfernen?"), _("Entfernen")):
            return
        self._change(lambda mgr: P.remove(mgr, replace_foreign=True),
                     _("Forever Peril wurde entfernt (liegt im Papierkorb des Managers).")
                     if P.modified(self.mgr.addons_dir) else _("Forever Peril wurde entfernt."))


def open_peril(app):
    if not app.mgr.addons_dir:
        G.message(app.win, _("Kein AddOns-Ordner eingerichtet."))
        return
    PerilDialog(app).run()
