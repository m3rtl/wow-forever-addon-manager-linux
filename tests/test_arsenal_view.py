"""Charakteransicht: Auswahlkarten, Reiter, Heldenbild, Statistik, Kontoübersicht.
Läuft nur mit `WFA_GUI_TESTS=1` unter `xvfb-run -a dbus-run-session -- python3 -m unittest ...`, sonst übersprungen."""
import argparse
import os
import time
import unittest
from types import SimpleNamespace
from unittest import mock

import wfa_core as core
from helpers import OfflineCase, make_wow

try:
    import gi
    gi.require_version("Gtk", "3.0")
    gi.require_version("Gdk", "3.0")
    from gi.repository import Gdk, GdkPixbuf, GLib, Gtk
    import wfa_arsenal as A
    import wfa_arsenal_ui as U
    import wfa_gui
    HAVE_GUI = os.environ.get("WFA_GUI_TESTS") == "1" and Gdk.Display.get_default() is not None
except Exception:  # noqa: BLE001 - ohne GTK/Anzeige nicht prüfbar
    U = None
    HAVE_GUI = False


def pump(until=lambda: False, timeout=8.0):
    end = time.time() + timeout
    while time.time() < end and not until():
        while Gtk.events_pending():
            Gtk.main_iteration()
        time.sleep(0.01)
    while Gtk.events_pending():
        Gtk.main_iteration()


def make_chars():
    out = []
    for key, name, cf in (("R-Anna", "Anna", "MAGE"), ("R-Bert", "Bert", "PRIEST"), ("R-Cora", "Cora", "ROGUE")):
        c = A.Character(key=key, name=name, class_file=cf, class_name="", level=30, race="Mensch", zone="Elwynn-Wald", last=1.0)
        c.stats = SimpleNamespace(sessions=3, seconds=7200, levels=4, quests=20, deaths=1, achievements=2, money_gained=123456,
                                  epic_loot=1, best_ilvl=30.0, first_seen=1.0e9)
        c.sessions = [SimpleNamespace(start=time.time() - 3600, seconds=1800, open=True, level_from=29, level_to=30, money_delta=100,
                                      quests=2, deaths=0, achievements=[], loot=[], zones=["Elwynn-Wald"], ilvl_from=0.0, ilvl_to=0.0)]
        c.played_total = 7300
        c.portrait_shot = 0.0
        out.append(c)
    return out


@unittest.skipIf(U is None or not HAVE_GUI, "GTK/Xvfb nicht verfuegbar (WFA_GUI_TESTS=1 unter xvfb-run setzen)")
class ArsenalViewTests(OfflineCase):
    def build(self, chars=None, portrait=None):
        self.chars = make_chars() if chars is None else chars
        stack = [mock.patch.object(wfa_gui.App, "update_subtitle"), mock.patch.object(wfa_gui.GLib, "idle_add", wraps=GLib.idle_add),
                 mock.patch.object(A, "characters", lambda _src: list(self.chars)),
                 mock.patch.object(A, "portrait_path", lambda _cache, key: portrait if key == "R-Anna" else None, create=True)]
        for s in stack:
            s.start()
            self.addCleanup(s.stop)
        mgr = core.Manager(addons_dir=make_wow(self.tmp))
        app = wfa_gui.App(mgr, argparse.Namespace(screenshot=None, screenshot_delay=1.0, screenshot_dialog=None, tray=False))
        self.addCleanup(app.win.destroy)
        view = U.ArsenalView(app)
        self.addCleanup(view.destroy)
        win = Gtk.Window()
        self.addCleanup(win.destroy)
        win.add(view)
        win.show_all()
        view.load()
        pump(lambda: bool(view.rows))
        return app, view

    def test_cards_account_first_and_selection(self):
        _app, view = self.build()
        rows = view.listbox.get_children()
        self.assertEqual([r.key for r in rows], [U.ACCOUNT_KEY, "R-Anna", "R-Bert", "R-Cora"])
        self.assertEqual(view.listbox.get_selection_mode(), Gtk.SelectionMode.BROWSE)   # Pfeiltasten wählen direkt
        self.assertEqual(view.cur.key, "R-Anna")
        self.assertEqual(view.detail.get_visible_child_name(), "one")
        view.listbox.select_row(rows[0])
        self.assertTrue(view.account)
        self.assertIsNone(view.cur)
        self.assertEqual(view.detail.get_visible_child_name(), "account")
        view.listbox.select_row(rows[2])
        self.assertEqual(view.cur.key, "R-Bert")
        self.assertEqual(view.detail.get_visible_child_name(), "one")

    def test_tabs_and_footer(self):
        _app, view = self.build()
        titles = [view.stack.child_get_property(c, "title") for c in view.stack.get_children()]
        self.assertEqual(titles, ["Charakter", "Tipps", "Inventar", "Statistik", "Berufe & Addons"])
        view.show_tab("stats")
        self.assertFalse(view.install_btn.get_visible())          # Installieren gehört nur zum Reiter Addons
        view.show_tab("addons")
        self.assertTrue(view.install_btn.get_visible())

    def test_want_key_survives_reload_and_account(self):
        _app, view = self.build()
        view.select("Cora")
        self.assertEqual(view.cur.key, "R-Cora")
        view.select_account()
        self.assertEqual(view.want_key, U.ACCOUNT_KEY)
        view.show(self.chars)
        self.assertTrue(view.account)

    def test_stats_with_and_without_data(self):
        _app, view = self.build()
        texts = []

        def walk(w):
            if isinstance(w, Gtk.Label):
                texts.append(w.get_text())
            if isinstance(w, Gtk.Container):
                for ch in w.get_children():
                    walk(ch)
        walk(view.stats_box)
        self.assertIn("Letzte Sitzung", texts)
        self.assertIn("unterbrochen", texts)
        self.assertIn("davon erfasst: 2 Std. 0 Min.", texts)
        empty = make_chars()[1]
        empty.stats = SimpleNamespace(sessions=0, seconds=0, levels=0, quests=0, deaths=0, achievements=0, money_gained=0, epic_loot=0,
                                      best_ilvl=0.0, first_seen=0)
        empty.sessions, empty.played_total = [], 0
        view.fill_stats(empty)
        texts.clear()
        walk(view.stats_box)
        self.assertIn("Noch keine Statistik", texts)
        older = A.Character(key="R-Alt", name="Alt")           # Daten ohne Statistikfelder (älteres Begleit-Addon)
        view.fill_stats(older)
        view.fill_doll(older)

    def test_hero_loaded_in_worker_and_cached(self):
        pic = self.tmp / "hero.png"
        GdkPixbuf.Pixbuf.new(GdkPixbuf.Colorspace.RGB, False, 8, 1200, 700).fill(0x3366aaff)
        pb = GdkPixbuf.Pixbuf.new(GdkPixbuf.Colorspace.RGB, False, 8, 1200, 700)
        pb.fill(0x3366aaff)
        pb.savev(str(pic), "png", [], [])
        _app, view = self.build(portrait=pic)
        self.assertIn("R-Anna", view.portraits)
        pump(lambda: "R-Anna" in view.heroes)
        self.assertIn("R-Anna", view.heroes)
        self.assertIsNotNone(view.hero.pix)
        self.assertIsNotNone(view.crests.get("R-Anna"))
        self.assertEqual(view.crests["R-Anna"].get_width(), 128)
        s1 = view.hero.cover(400, 300)
        self.assertIs(view.hero.cover(400, 300), s1)           # gleiche Größe: kein erneutes Skalieren
        self.assertIs(view.hero.cover(500, 300), s1)           # Größenänderung wird gebündelt: erst die alte Fläche
        self.assertIsNot(view.hero.cover(500, 300, now=True), s1)
        view.hero.cache = ((400, 300), s1)
        pump(lambda: view.hero.ready)
        self.assertIsNot(view.hero.cover(500, 300), s1)
        view.listbox.select_row(view.rows["R-Bert"])           # ohne Bild: gezeichneter Hintergrund
        self.assertIsNone(view.hero.pix)

    def test_builds_without_cairo(self):
        with mock.patch.object(U, "HAVE_CAIRO", False):
            _app, view = self.build()
            view.select_account()
            view.select("Anna")
            view.show_tab("stats")
        self.assertEqual(view.cur.key, "R-Anna")

    def test_changed_portrait_replaces_cached_hero(self):
        pic = self.tmp / "hero.png"
        pb = GdkPixbuf.Pixbuf.new(GdkPixbuf.Colorspace.RGB, False, 8, 600, 400)
        pb.fill(0x3366aaff)
        pb.savev(str(pic), "png", [], [])
        _app, view = self.build(portrait=pic)
        pump(lambda: "R-Anna" in view.heroes)
        old = view.heroes["R-Anna"][1]
        pb.fill(0xaa3333ff)
        pb.savev(str(pic), "png", [], [])
        os.utime(pic, (time.time() + 5, time.time() + 5))
        self.assertIsNone(view.hero_pix("R-Anna"))
        view.load_hero(view.cur)
        pump(lambda: view.hero_pix("R-Anna") is not None)
        self.assertIsNot(view.hero_pix("R-Anna"), old)

    def test_inventory_search_and_missing_bank(self):
        chars = make_chars()
        chars[0].bags = A.Storage(at=1.0e9, slots=16, used=2, items=[A.BagItem(1, "Leinenstoff", 27, 1), A.BagItem(2, "Schwert", 1, 3)])
        chars[0].money = 12345
        _app, view = self.build(chars)
        view.show_tab("bags")
        flow = view.flows["bags"][0]
        self.assertEqual(len(flow.get_children()), 2)
        self.assertNotIn("bank", view.flows)
        shown = [c.get_child().item.name for c in flow.get_children() if c.get_child_visible()]
        self.assertEqual(shown, ["Leinenstoff", "Schwert"])
        view.bag_search.set_text("schw")
        view.filter_bags()
        self.assertEqual([c.get_child().item.name for c in flow.get_children() if view.bag_match(c)], ["Schwert"])
        view.select("Bert")                                    # Reiter bleibt offen und zeigt den neuen Charakter
        self.assertEqual((view.inv_for, view.flows), ("R-Bert", {}))

    def test_figure_scene_and_alpha_box(self):
        pb = GdkPixbuf.Pixbuf.new(GdkPixbuf.Colorspace.RGB, True, 8, 800, 600)
        pb.fill(0)
        pb.new_subpixbuf(300, 100, 200, 400).fill(0xff0000ff)
        box = U.alpha_box(pb)
        self.assertLess(abs(box.get_width() - 200), 20)
        self.assertLess(abs(box.get_height() - 400), 20)
        pb.fill(0)
        self.assertEqual(U.alpha_box(pb).get_width(), 800)     # leeres Bild bleibt, wie es ist
        _app, view = self.build()
        view.hero.set_scene(box, None)
        view.refresh_center()
        self.assertFalse(view.tiles[("crest",)].get_visible())
        self.assertIsNotNone(view.hero.cover(700, 500, now=True))

    def test_tip_rows(self):
        lines = [{"l": [["[Sword]", "q3", 0]], "r": []}, {"l": [["Set", "q", 0], [" (0/2)", "q", 0]], "r": []},
                 {"l": [["Gürtel", "q0", 5]], "r": [], "indent": 1}, {"l": [["Hut", "q0", 6]], "r": [], "indent": 1},
                 {"l": [["(1) Set: +8", "q0", 0]], "r": []}, {"l": [["(2) Set: +9", "q0", 0]], "r": []}]
        rows = U.tip_rows(lines, "Schwert <x>", 3, [5])
        self.assertIn("Schwert &lt;x&gt;", rows[0][0])         # Name aus dem Spiel, maskiert
        self.assertIn("(1/2)", rows[1][0])
        self.assertIn(U.WORN, rows[2][0])
        self.assertNotIn(U.WORN, rows[3][0])
        self.assertIn(U.TIP_COLORS["q2"], rows[4][0])
        self.assertIn(U.TIP_COLORS["q0"], rows[5][0])

    def test_tooltip_without_network_consent(self):
        _app, view = self.build()
        with mock.patch.object(U.I, "tooltip") as net:
            tip = mock.Mock()
            self.assertTrue(view.on_item_tip(view.hero, 0, 0, False, tip, A.GearItem(5, "Robe", 77, 20, 2)))
            tip.set_custom.assert_called_once()
            net.assert_not_called()

    def test_undecodable_file(self):
        bad = self.tmp / "bad.png"
        bad.write_bytes(b"\x89PNG\r\n\x1a\n" + b"x" * 20)
        self.assertFalse(U.ArsenalView.decodable(bad))

    def test_account_overview(self):
        _app, view = self.build()
        view.select_account()
        self.assertTrue(view.account_box.get_children())
        view.show_tab("char")

    def order(self, view):
        return [r.key for r in view.listbox.get_children() if r.key in view.rank and r.key != U.ACCOUNT_KEY]

    def test_sorting_moving_and_hiding(self):
        chars = make_chars()
        for c, lv in zip(chars, (10, 60, 40)):
            c.level = lv
        _app, view = self.build(chars)
        view.set_sort("level")
        self.assertEqual(self.order(view), ["R-Bert", "R-Cora", "R-Anna"])
        self.assertEqual(view.cur.key, "R-Anna")                       # die Auswahl bleibt beim Sortieren
        view.move_char("R-Anna", 0)
        self.assertEqual(self.order(view), ["R-Anna", "R-Bert", "R-Cora"])
        self.assertEqual(A.load_settings(view.mgr)["sort"], "manual")
        view.hide_char("R-Anna")
        self.assertEqual(self.order(view), ["R-Bert", "R-Cora"])
        self.assertEqual(view.cur.key, "R-Bert")
        view.move_char("R-Cora", 0)                                    # der Platz des Ausgeblendeten geht nicht verloren
        view.select("Anna")                                            # ausdrücklich verlangt: wieder zu sehen
        self.assertEqual(view.cur.key, "R-Anna")
        self.assertEqual(self.order(view), ["R-Anna", "R-Cora", "R-Bert"])
        view.show(chars)                                               # Neuladen behält alles
        self.assertEqual(self.order(view), ["R-Anna", "R-Cora", "R-Bert"])

    def test_all_hidden(self):
        _app, view = self.build()
        for c in list(self.chars):
            view.hide_char(c.key)
        self.assertTrue(view.account)
        view.show(self.chars)
        self.assertTrue(view.account)

    def test_todo_undo_and_dismissed_tip(self):
        chars = make_chars()
        chars[0].professions = [A.Profession("Bergbau", 186, 75, 75, "primary")]
        _app, view = self.build(chars)
        page = view.stack.get_child_by_name("tips")
        title = lambda: view.stack.child_get_property(page, "title")   # noqa: E731
        self.assertEqual(title(), "Tipps (2)")
        view.add_todo("Bank leeren")
        self.assertEqual(title(), "Tipps (3)")
        self.assertEqual(view.rows["R-Anna"].badge_label.get_text(), "3")
        view.finish_todo("R-Anna", "Bank leeren")
        pump(lambda: title() == "Tipps (2)")
        view.undo_todo()
        self.assertEqual(A.load_settings(view.mgr)["todos"], {"R-Anna": ["Bank leeren"]})
        view.dismiss_tip(view.advice["R-Anna"][0])
        self.assertEqual(title(), "Tipps (2)")
        view.restore_tips("R-Anna")
        self.assertEqual(title(), "Tipps (3)")

    def test_search_everywhere_and_jump(self):
        chars = make_chars()
        chars[2].bags = A.Storage(at=1.0e9, slots=16, used=1, items=[A.BagItem(1, "Leinenstoff", 27, 1)])
        _app, view = self.build(chars)
        view.search_all("leinen")
        self.assertEqual([(r[0], r[2], r[4]) for r in view.item_store], [("Leinenstoff", 27, "Cora")])
        view.on_item_row(None, Gtk.TreePath.new_first(), None)
        self.assertEqual((view.cur.key, view.stack.get_visible_child_name(), view.bag_search.get_text()), ("R-Cora", "bags", "Leinenstoff"))

    def test_footer_only_where_needed(self):
        _app, view = self.build()
        for tab, want in (("tips", False), ("stats", False), ("addons", True), ("char", True)):
            view.show_tab(tab)
            self.assertEqual(view.footer.get_visible(), want, tab)

    def test_duration_format(self):
        self.assertEqual(U.fmt_duration(0), "0 Min.")
        self.assertEqual(U.fmt_duration(59 * 60), "59 Min.")
        self.assertEqual(U.fmt_duration(3600 * 5 + 720), "5 Std. 12 Min.")
        self.assertEqual(U.fmt_duration(86400 * 2 + 3600 * 3), "2 T. 3 Std.")

    def test_money_big(self):
        big, small = U.money_big(1234567)
        self.assertIn("123 Gold", big)
        self.assertIn("45 Silber", small)
        self.assertEqual(U.money_big(50)[1], "")


if __name__ == "__main__":
    unittest.main()
