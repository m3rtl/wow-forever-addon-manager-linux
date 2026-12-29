"""Hauptmenue (☰): Gliederung, Erreichbarkeit aller Funktionen und Tastenkuerzel.
Laeuft nur unter `WFA_GUI_TESTS=1 xvfb-run -a dbus-run-session -- python3 -m unittest ...`, sonst uebersprungen."""
import argparse
import os
import unittest
from unittest import mock

import wfa_core as core
from helpers import OfflineCase, make_wow

try:
    import wfa_gui
    from wfa_gui import Gdk, Gtk
    # Fenster nur unter xvfb-run (WFA_GUI_TESTS=1), nie auf dem echten Desktop
    HAVE_GUI = os.environ.get("WFA_GUI_TESTS") == "1" and Gdk.Display.get_default() is not None
except Exception:  # noqa: BLE001 - ohne GTK/Anzeige nicht pruefbar
    wfa_gui = None
    HAVE_GUI = False

# Alle Handler, die das Menue aufruft (Name -> erwartet genau einmal erreichbar)
HANDLERS = ("on_new_addon", "on_packs", "on_arsenal", "on_weakauras", "on_sync", "on_export", "on_import", "on_backups", "on_expert_snapshots",
            "on_history", "on_expert_chars", "on_expert_cleanup", "on_expert_errors", "on_patchday", "on_patchscan", "on_peril", "on_companion", "show_log", "on_settings",
            "on_changelog", "check_self_update", "on_desktop_entry", "on_about", "on_quit_item")


def label_of(item):
    child = item.get_child()
    return child.get_text() if child is not None and hasattr(child, "get_text") else item.get_label()


def leaves(menu, path=()):
    """Alle Eintraege (ohne Trenner) mit Pfad, Untermenues aufgeloest."""
    for it in menu.get_children():
        if isinstance(it, Gtk.SeparatorMenuItem):
            continue
        sub = it.get_submenu()
        if sub is not None:
            yield from leaves(sub, path + (label_of(it),))
        else:
            yield path + (label_of(it),), it


@unittest.skipIf(wfa_gui is None or not HAVE_GUI, "GTK/Xvfb nicht verfuegbar (WFA_GUI_TESTS=1 unter xvfb-run setzen)")
class MenuTests(OfflineCase):
    def build(self, managed=False, expert=False):
        patches = [mock.patch.object(wfa_gui.App, n, create=True) for n in HANDLERS]
        mocks = {n: p.start() for n, p in zip(HANDLERS, patches)}
        for p in patches:
            self.addCleanup(p.stop)
        stack = [mock.patch.object(core, "managed_install", return_value=managed),
                 mock.patch.object(wfa_gui.App, "update_subtitle"),
                 mock.patch.object(wfa_gui.GLib, "idle_add")]
        for s in stack:
            s.start()
            self.addCleanup(s.stop)
        mgr = core.Manager(addons_dir=make_wow(self.tmp))
        mgr.cfg["expert"] = expert
        app = wfa_gui.App(mgr, argparse.Namespace(screenshot=None, screenshot_delay=1.0, screenshot_dialog=None, tray=False))
        self.addCleanup(app.win.destroy)
        return app, mocks

    def test_top_level_order(self):
        app, _m = self.build()
        top = [None if isinstance(i, Gtk.SeparatorMenuItem) else label_of(i) for i in app.main_menu.get_children()]
        self.assertEqual(top, ["Neues Addon …", "Addon-Pakete …", "Charaktere", "WeakAuras-Updates …", "Abgleich zwischen Rechnern …", "Addon-Liste", None,
                               "Sichern & Wiederherstellen", "Werkzeuge", None, "Einstellungen …", "Hilfe", "Beenden"])

    def test_submenus(self):
        app, _m = self.build()
        paths = [p for p, _i in leaves(app.main_menu)]
        self.assertIn(("Addon-Liste", "Exportieren …"), paths)
        self.assertIn(("Addon-Liste", "Importieren …"), paths)
        self.assertEqual([p[1] for p in paths if p[0] == "Sichern & Wiederherstellen"], ["Backups …", "Gesamtstände …", "Verlauf …"])
        self.assertEqual([p[1] for p in paths if p[0] == "Werkzeuge"],
                         ["Addons je Charakter und Sets …", "Aufräumen …", "Fehleranalyse …", "Patch-Übersicht …", "Patch-Vorhersage …", "Spiel & Leistung …",
                          "Todesgefahr …", "Protokoll …"])
        self.assertEqual([p[1] for p in paths if p[0] == "Hilfe"],
                         ["Neuigkeiten …", "Nach Programm-Updates suchen …", "Startmenü-Eintrag anlegen", "Über"])

    def test_managed_hides_self_update_entries(self):
        app, _m = self.build(managed=True)
        self.assertEqual([p[1] for p, _i in leaves(app.main_menu) if p[0] == "Hilfe"], ["Neuigkeiten …", "Über"])

    def test_every_function_reachable_once(self):
        app, mocks = self.build()
        for _p, item in leaves(app.main_menu):
            item.emit("activate")
        for name in HANDLERS:
            self.assertEqual(mocks[name].call_count, 1, name)

    def test_tools_visible_without_expert_setting(self):
        app, _m = self.build(expert=False)
        item = next(i for i in app.main_menu.get_children() if not isinstance(i, Gtk.SeparatorMenuItem)
                    and label_of(i) == "Werkzeuge")
        self.assertTrue(item.get_visible())
        self.assertTrue(all(i.get_visible() for i in item.get_submenu().get_children()))
        self.assertFalse(hasattr(app, "expert_item"))

    def test_accelerators(self):
        app, mocks = self.build()
        app.win.show_all()   # Kuerzel von Menueeintraegen greifen erst bei gezeigtem Fenster
        ctrl = Gdk.ModifierType.CONTROL_MASK
        for key, name in ((Gdk.KEY_n, "on_new_addon"), (Gdk.KEY_comma, "on_settings"), (Gdk.KEY_q, "on_quit_item")):
            self.assertTrue(Gtk.accel_groups_activate(app.win, key, ctrl), name)
            self.assertEqual(mocks[name].call_count, 1, name)
        # Bestehende Kuerzel bleiben belegt
        with mock.patch.object(app, "rescan") as rescan:
            self.assertTrue(Gtk.accel_groups_activate(app.win, Gdk.KEY_F5, 0))
            self.assertTrue(Gtk.accel_groups_activate(app.win, Gdk.KEY_r, ctrl))
            self.assertEqual(rescan.call_count, 2)

    def test_accelerators_attached_to_menu_entries(self):
        """Das Kuerzel haengt am Menueeintrag selbst (so zeigt GTK es im Menue an) und liegt in der Fenster-AccelGroup."""
        app, _m = self.build()
        ctrl = Gdk.ModifierType.CONTROL_MASK
        group = Gtk.accel_groups_from_object(app.win)[0]
        for text, key in (("Neues Addon …", Gdk.KEY_n), ("Einstellungen …", Gdk.KEY_comma), ("Beenden", Gdk.KEY_q)):
            item = next(i for i in app.main_menu.get_children() if not isinstance(i, Gtk.SeparatorMenuItem)
                        and label_of(i) == text)
            self.assertIsInstance(item.get_child(), Gtk.AccelLabel)
            self.assertIs(item.get_child().get_accel_widget(), item)
            self.assertTrue(group.query(key, ctrl), text)

    def test_action_buttons_only_active_when_useful(self):
        app, mocks = self.build()
        def pkg(key, status):
            p = core.Package(key=key, name=key, folders=[key])
            p.status = status
            if status == core.UPDATE:
                p.remote = mock.Mock(version="2", page_url=None)
            return p
        state = lambda: tuple(b.get_sensitive() for b in (app.mark_btn, app.uninstall_btn, app.browser_btn))
        self.assertEqual(state(), (False, False, False))
        app.ready = True
        app.pkgs = [pkg("A", core.CURRENT)]
        with mock.patch.object(app.mgr, "updatable", side_effect=lambda ps: [p for p in ps if p.status == core.UPDATE]):
            app.render()
            app.tree.get_selection().unselect_all()
            self.assertEqual(state(), (False, False, False))
            app.on_toggled(None, "0")
            self.assertEqual(state(), (False, True, False))
            app.on_toggled(None, "0")
            app.tree.get_selection().select_path(Gtk.TreePath.new_from_string("0"))
            self.assertEqual(state(), (False, False, True))
            app.pkgs = [pkg("A", core.CURRENT), pkg("B", core.UPDATE)]
            app.render()
            self.assertEqual(state(), (True, False, False))
            app.on_mark_all()
            self.assertEqual(state(), (False, True, False))
            app.set_busy(True)
            self.assertEqual(state(), (False, False, False))
            self.assertFalse(app.add_btn.get_sensitive())
            app.set_busy(False)
            app.add_btn.clicked()
            self.assertEqual(mocks["on_new_addon"].call_count, 1)


if __name__ == "__main__":
    unittest.main()
