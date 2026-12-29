"""Fenster „Beste Ausrüstung“ (Gtk): je Charakter, welches Teil wohin gehoert, was es bringt und wer es schicken oder
herstellen muss. Gerechnet wird in wfa_gear; hier nur Anzeige und Bedienung."""
from __future__ import annotations

import gi

gi.require_version("Gtk", "3.0")
gi.require_version("Gdk", "3.0")
from gi.repository import Gdk, GLib, Gtk, Pango  # noqa: E402

import wfa_arsenal as A  # noqa: E402
import wfa_gear as E  # noqa: E402
import wfa_gui as G  # noqa: E402
from wfa_expert import _Base, _scroller, _text_col  # noqa: E402
from wfa_i18n import _, ngettext  # noqa: E402


class GearDialog(_Base):
    def __init__(self, app, chars, banks, char_key=None, parent=None):
        super().__init__(app, _("Beste Ausrüstung"), 1180, 660, parent)
        self.chars, self.banks = E.priority(chars), banks
        self.res = None
        self.filling = False
        top = Gtk.Box(spacing=8)
        self.who = Gtk.ComboBoxText()
        for c in self.chars:
            self.who.append(c.key, _("{name} (Stufe {level})").format(name=c.display_name, level=c.level))
        top.pack_start(self.who, False, False, 0)
        top.pack_start(Gtk.Label(label=_("Spielweise:")), False, False, 0)
        self.style = Gtk.ComboBoxText()
        top.pack_start(self.style, False, False, 0)
        self.first = Gtk.CheckButton(label=_("Diesen Charakter zuerst versorgen"))
        self.first.set_tooltip_text(_("Ein Teil kann nur ein Charakter bekommen. Sonst wählt der mit der höchsten Stufe zuerst."))
        top.pack_start(self.first, False, False, 0)
        self.copy_btn = Gtk.Button(label=_("Liste kopieren"))
        self.copy_btn.connect("clicked", lambda *_a: self.on_copy())
        top.pack_end(self.copy_btn, False, False, 0)
        self.body.pack_start(top, False, False, 0)
        self.consent = Gtk.Box(spacing=8, no_show_all=True)
        note = Gtk.Label(xalign=0, wrap=True, max_width_chars=70, label=_(
            "Für die Rechnung braucht es die Werte der Gegenstände. Sie werden von Wowhead geladen; gesendet werden nur "
            "Gegenstandsnummern."))
        self.consent.pack_start(note, True, True, 0)
        self.button(self.consent, _("Gegenstandswerte laden"), self.on_consent, suggested=True)
        note.show()
        for w in self.consent.get_children():
            w.show()
        self.body.pack_start(self.consent, False, False, 0)
        self.total = Gtk.Label(xalign=0, wrap=True, max_width_chars=110)
        self.total.get_style_context().add_class("title-4")
        self.body.pack_start(self.total, False, False, 0)
        self.store = Gtk.ListStore(str, str, str, str, str, str, str)   # Platz, Neu, Statt, Woher, Punkte, Werte, alle Werte
        self.tree = Gtk.TreeView(model=self.store)
        self.tree.set_tooltip_column(6)
        for i, title in enumerate((_("Platz"), _("Anlegen"), _("Statt"), _("Woher"), _("Punkte"), _("Was es bringt"))):
            _text_col(self.tree, title, i, expand=i == 5, xalign=1.0 if i == 4 else 0.0)
        for i in (1, 2, 3):
            col = self.tree.get_column(i)
            col.get_cells()[0].set_property("ellipsize", Pango.EllipsizeMode.END)
            col.set_min_width(200 if i < 3 else 170)
            col.set_max_width(260)
        self.body.pack_start(_scroller(self.tree), True, True, 0)
        self.extra = Gtk.Label(xalign=0, yalign=0, wrap=True, max_width_chars=120, selectable=True)
        sw = Gtk.ScrolledWindow(min_content_height=120, hscrollbar_policy=Gtk.PolicyType.NEVER)
        sw.add(self.extra)
        self.body.pack_start(sw, False, False, 0)
        self.who.connect("changed", lambda *_a: self.fill())
        self.style.connect("changed", lambda *_a: self.on_style())
        self.first.connect("toggled", lambda *_a: self.on_first())
        keys = [c.key for c in self.chars]
        self.want = char_key if char_key in keys else (keys[0] if keys else None)
        if self.want:
            self.who.set_active_id(self.want)
        self.load()

    def char(self):
        key = self.who.get_active_id()
        return next((c for c in self.chars if c.key == key), None)

    def load(self):
        """Werte holen (nur mit Zustimmung aus dem Netz) und im Hintergrund rechnen."""
        mgr, chars, banks = self.mgr, self.chars, self.banks
        self.consent.set_visible(A.icons_choice(mgr) is not True)

        def progress(n, total):
            GLib.idle_add(lambda: self.alive and self.busy and self.status.set_text(
                _("Lade Gegenstandswerte: {n} von {total}").format(n=n, total=total)) and False)

        def done(res, err):
            if not self.alive:
                return
            if err:
                self.fail(err)
                return
            self.res = res
            self.fill()
        self.work(lambda: E.compute(mgr, chars, banks, progress=progress), done, _("Rechne …"))

    def fill(self):
        c = self.char()
        if c is None or self.res is None:
            return
        plan = self.res.plan(c.key)
        self.filling = True
        settings = E.load_settings(self.mgr)
        self.style.remove_all()
        for p in E.profiles_for(c.class_file):
            self.style.append(p.id, _(p.label))
        if plan and not plan.guess:
            self.style.set_active_id(plan.profile.id)
        self.first.set_active(settings["first"] == c.key)
        self.filling = False
        self.store.clear()
        self.copy_btn.set_sensitive(bool(plan))
        if plan is None:
            self.total.set_text(_("Für diesen Charakter ist die Klasse unbekannt."))
            self.extra.set_text("")
            return
        for ch in plan.changes:
            reason = E.reason_text(ch, plan.profile, 4)
            full = E.reason_text(ch, plan.profile, 20)
            if ch.set_name:
                reason = _("Set „{name}“").format(name=ch.set_name) + (", " + reason if reason else "")
            self.store.append([_(A.SLOT_NAMES[ch.slot]), ch.name or _("(ablegen)"), ch.old or "–",
                               E.source_text(ch) if ch.name else "–",
                               f"{ch.gain:+.0f}" if abs(ch.gain) >= 0.5 else "±0", reason,
                               GLib.markup_escape_text(full)])
        if plan.changes:
            text = ngettext("1 Teil wechseln: +{points} Punkte", "{n} Teile wechseln: +{points} Punkte", len(plan.changes)).format(
                n=len(plan.changes), points=f"{plan.gain:.0f}")
            total = E.stats_text(plan.diff, plan.profile, 6)
            self.total.set_text(text + (f"  ({total})" if total else ""))
        elif plan.guess:
            self.total.set_text(_("Bitte zuerst die Spielweise wählen."))
        elif "error" in plan.notes:
            self.total.set_text(_(E.NOTES["error"]))
        elif self.res.missing and A.icons_choice(self.mgr) is not True:
            self.total.set_text(_("Ohne die Gegenstandswerte lässt sich nichts vergleichen."))
        else:
            self.total.set_text(_("Nichts Besseres gefunden."))
        lines = []
        for k in plan.after:
            if k in E.STAT_NAMES:
                lines.append(_("{stat}: {a} → {b} (errechnet)").format(stat=_(E.STAT_NAMES[k]), a=f"{plan.before[k]:g}",
                                                                      b=f"{plan.after[k]:g}"))
        lines += [_("Setbonus: {text}").format(text=t) for t in plan.sets]
        lines += E.loss_lines(plan)
        for name, effect, what in plan.effects:
            tmpl = _("Geht verloren ({name}): {effect}") if what == "old" else _("Nicht mitgerechnet ({name}): {effect}")
            lines.append(tmpl.format(name=name, effect=effect))
        lines += E.hint_lines(plan)
        self.extra.set_text("\n".join(lines))

    def on_style(self):
        c, ident = self.char(), self.style.get_active_id()
        if self.filling or c is None or not ident:
            return
        s = E.load_settings(self.mgr)
        s["profile"][c.key] = ident
        self.save(s)

    def on_first(self):
        c = self.char()
        if self.filling or c is None:
            return
        s = E.load_settings(self.mgr)
        s["first"] = c.key if self.first.get_active() else ""
        self.save(s)

    def save(self, settings):
        try:
            E.save_settings(self.mgr, settings)
        except OSError as e:
            self.fail(e)
            return
        self.load()

    def on_consent(self):
        try:
            A.save_settings(self.mgr, icons=True)
        except OSError as e:
            self.fail(e)
            return
        self.load()

    def on_copy(self):
        plan = self.res.plan(self.char().key) if self.res and self.char() else None
        if plan:
            text = "\n".join(E.plan_lines(plan) + E.hint_lines(plan))
            Gtk.Clipboard.get(Gdk.SELECTION_CLIPBOARD).set_text(text, -1)
            self.status.set_text(_("Kopiert."))


def open_gear(app, chars, banks, char_key=None):
    if not chars:
        G.message(app.win, _("Noch keine Charaktere bekannt. Das Begleit-Addon schreibt sie nach dem ersten Spielen und Abmelden."))
        return None
    d = GearDialog(app, chars, banks, char_key)
    d.run()
    return d
