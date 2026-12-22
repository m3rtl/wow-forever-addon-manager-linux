"""Einbindung von Sicherheitsnetz, Addon-Paketen und Begleit-Addon in die Oberflaeche.
Die Logik laeuft ohne Fenster (Methoden mit einem einfachen Ersatz fuer self); Fenstertests nur mit WFA_GUI_TESTS=1."""
import argparse
import ast
import os
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

import wfa_companion as C
import wfa_core as core
import wfa_guard
import wfa_packs
import wfa_patchday
from helpers import ROOT, OfflineCase, make_addon, make_wow

try:
    import wfa_gui
    from wfa_gui import Gdk, Gtk
    HAVE_GUI = os.environ.get("WFA_GUI_TESTS") == "1" and Gdk.Display.get_default() is not None
except Exception:  # noqa: BLE001 - ohne GTK nicht pruefbar
    wfa_gui = None
    HAVE_GUI = False


def pkg(name, folders=None, status=core.CURRENT, **kw):
    p = core.Package(f"k:{name}", name, list(folders or [name]), "1", "ok", "CF", None, status)
    for k, v in kw.items():
        setattr(p, k, v)
    return p


class SourceTests(unittest.TestCase):
    """Quelltextpruefungen, die ohne GTK laufen."""

    @classmethod
    def setUpClass(cls):
        cls.src = (ROOT / "wfa_gui.py").read_text(encoding="utf-8")
        cls.tree = ast.parse(cls.src)
        app = next(n for n in cls.tree.body if isinstance(n, ast.ClassDef) and n.name == "App")
        cls.methods = {n.name for n in app.body if isinstance(n, ast.FunctionDef)}

    def test_hooks_exist(self):
        for name in ("open_errors_for", "set_guard_hint", "patchday_update", "companion_request", "companion_suspects",
                     "post_check", "apply_post_check", "first_run_offers", "on_packs", "on_patchday", "on_companion"):
            self.assertIn(name, self.methods)

    def test_menu_entries(self):
        for needle in ('_("Addon-Pakete …")', '_("Patch-Übersicht …")', '_("Spiel & Leistung …")'):
            self.assertIn(needle, self.src)

    def test_no_gtk_calls_in_worker(self):
        """post_check laeuft im Worker-Thread: keine Widgets, kein Dialog."""
        fn = next(n for n in ast.walk(self.tree) if isinstance(n, ast.FunctionDef) and n.name == "post_check")
        text = ast.get_source_segment(self.src, fn)
        for bad in ("Gtk.", "message(", "ask(", "self.win", "set_hint", "GLib"):
            self.assertNotIn(bad, text)

    def test_startup_paths_untouched(self):
        """Pakete/Abos nur in der GUI, nie im Spielstart- oder Hintergrundlauf ohne Fenster."""
        for name in ("wfa_unattended.py", "wfa_launch.py"):
            text = (ROOT / name).read_text(encoding="utf-8")
            self.assertNotIn("auto_apply", text)
            self.assertNotIn("check_subscriptions", text)

    def test_hint_order(self):
        if wfa_gui is None:
            self.skipTest("GTK nicht verfuegbar")
        self.assertEqual(wfa_gui.HINT_ORDER, ("guard", "patch", "subs", "requests", "starter"))


@unittest.skipIf(wfa_gui is None, "GTK nicht verfuegbar")
class LogicTests(OfflineCase):
    def setUp(self):
        super().setUp()
        self.addons = make_wow(self.tmp)
        make_addon(self.addons, "Alpha")
        self.mgr = core.Manager(addons_dir=self.addons)
        self.logs = []
        self.fake = SimpleNamespace(mgr=self.mgr, background=None, log=self.logs.append, pkgs=[pkg("Alpha")], ready=True,
                                    busy=False, pack_roles=[], _suspects=[], win=None)
        App = wfa_gui.App
        self.fake.pack_roles_from = App.pack_roles_from
        self.fake.find_known_pkg = App.find_known_pkg.__get__(self.fake)
        self.fake.companion_suspects = App.companion_suspects.__get__(self.fake)

    def test_companion_pkg_hidden(self):
        self.assertTrue(wfa_gui.is_companion_pkg(pkg("WFA", ["WFACompanion"])))
        self.assertTrue(wfa_gui.is_companion_pkg(pkg("WFA", ["wfacompanion"])))
        self.assertFalse(wfa_gui.is_companion_pkg(pkg("Mix", ["WFACompanion", "Other"])))
        self.assertFalse(wfa_gui.is_companion_pkg(pkg("Alpha")))

    def test_roles_from_companion_data(self):
        db = C.CompanionDB(characters={"a": {"name": "A", "role": "TANK", "last": 2}, "b": {"name": "B", "role": "DAMAGER", "last": 1},
                                       "c": {"name": "C", "role": "", "last": 0}})
        self.assertEqual(wfa_gui.App.pack_roles_from(db), ["tank", "dps"])
        self.assertEqual(wfa_gui.App.pack_roles_from(None), [])

    def test_post_check_runs_every_step_and_survives_errors(self):
        pkgs = self.fake.pkgs
        boom = mock.Mock(side_effect=RuntimeError("kaputt"))
        with mock.patch.object(wfa_patchday, "reenable_ready", boom), \
                mock.patch.object(wfa_packs, "check_subscriptions", return_value=[
                    wfa_packs.Change("changed", "L", "Die Liste „L“ wurde geändert.", [], "k"),
                    wfa_packs.Change("error", "L", "Abruf gescheitert", [], "k")]) as subs, \
                mock.patch.object(wfa_packs, "auto_apply", return_value=[]) as auto, \
                mock.patch.object(wfa_guard, "suspects", return_value=[]) as susp, \
                mock.patch("traceback.print_exc"):
            ex = wfa_wrap(self.fake, pkgs)
        self.assertTrue(boom.called)                       # Fehler in einem Schritt ...
        self.assertTrue(subs.called and auto.called and susp.called)   # ... stoppt die anderen nicht
        self.assertEqual(ex["changes"], ["Die Liste „L“ wurde geändert."])
        self.assertIn("Abruf gescheitert", self.logs)      # Abruffehler gehoeren ins Protokoll, nicht in die Infozeile
        self.assertEqual(ex["suspects"], [])
        self.assertEqual(ex["wait_hours"], 0)

    def test_post_check_order_subscriptions_before_auto_apply(self):
        calls = []
        with mock.patch.object(wfa_packs, "check_subscriptions", side_effect=lambda *a, **k: calls.append("check") or []), \
                mock.patch.object(wfa_packs, "auto_apply", side_effect=lambda *a, **k: calls.append("auto") or []):
            wfa_wrap(self.fake, self.fake.pkgs)
        self.assertEqual(calls, ["check", "auto"])

    def test_post_check_without_addons_dir_does_nothing(self):
        self.mgr.addons_dir = None
        with mock.patch.object(wfa_packs, "check_subscriptions") as subs:
            ex = wfa_wrap(self.fake, [])
        subs.assert_not_called()
        self.assertEqual(ex["changes"], [])

    def test_post_check_companion_only_when_enabled(self):
        with mock.patch.object(wfa_companion_module(), "write_data") as wd, \
                mock.patch.object(wfa_packs, "check_subscriptions", return_value=[]), \
                mock.patch.object(wfa_packs, "auto_apply", return_value=[]):
            wfa_wrap(self.fake, self.fake.pkgs)
            wd.assert_not_called()
            C.install(self.mgr)
            wfa_wrap(self.fake, self.fake.pkgs)
            wd.assert_called_once()

    def test_wait_hours_read_from_settings(self):
        wfa_guard.set_min_age_hours(self.mgr, 24)
        with mock.patch.object(wfa_packs, "check_subscriptions", return_value=[]), \
                mock.patch.object(wfa_packs, "auto_apply", return_value=[]):
            self.assertEqual(wfa_wrap(self.fake, []) ["wait_hours"], 24)

    # --- Wuensche aus dem Spiel
    def req(self, **kw):
        return C.Request(**{"id": "r1", "type": "skip", **kw})

    def request(self, **kw):
        return wfa_gui.App.companion_request(self.fake_with_request(), self.req(**kw))

    def fake_with_request(self):
        f = self.fake
        if hasattr(f, "update_packages"):
            return f
        f.update_packages = mock.Mock()
        f.on_new_addon = mock.Mock(return_value=True)
        f.recheck_pkg = mock.Mock()
        f.rollback_flow = mock.Mock(return_value=True)
        f.rescan = mock.Mock()
        return f

    def test_request_unknown_package_is_dropped(self):
        self.assertTrue(self.request(type="skip", key="x:nope", folder="Nope"))
        self.assertTrue(any("nicht bekannt" in line for line in self.logs))
        self.assertTrue(self.request(type="rollback", key="", folder=""))      # ohne Angabe nie ein Paket

    def test_request_waits_until_ready_and_idle(self):
        self.fake.ready = False
        self.assertFalse(self.request(type="update_all"))
        self.fake.ready, self.fake.busy = True, True
        self.assertFalse(self.request(type="update_all"))

    def test_request_update_all(self):
        up = pkg("Alpha", status=core.UPDATE, remote=SimpleNamespace(version="2", ident=1, display="2"))
        self.fake.pkgs = [up]
        self.assertTrue(self.request(type="update_all"))
        self.fake.update_packages.assert_called_once()
        self.assertEqual(self.fake.update_packages.call_args.args[0], [up])

    def test_request_skip_known_package(self):
        rem = SimpleNamespace(version="2", ident=7, display="2", file_date="")
        self.fake.pkgs = [pkg("Alpha", status=core.UPDATE, remote=rem)]
        with mock.patch.object(self.mgr, "skip_newer") as sk:
            self.assertTrue(self.request(type="skip", key="k:Alpha"))
        sk.assert_called_once_with("k:Alpha", rem)
        self.fake.recheck_pkg.assert_called_once()

    def test_request_skip_by_folder_name(self):
        rem = SimpleNamespace(version="2", ident=7, display="2", file_date="")
        self.fake.pkgs = [pkg("Alpha", ["AlphaFolder"], status=core.UPDATE, remote=rem)]
        with mock.patch.object(self.mgr, "skip_newer") as sk:
            self.assertTrue(self.request(type="skip", folder="alphafolder"))
        sk.assert_called_once()

    def test_request_install_uses_query_as_search_text_only(self):
        self.assertTrue(self.request(type="install", query="  Deadly\x00 Boss "))
        self.fake.on_new_addon.assert_called_once_with(query="Deadly Boss")
        self.fake.on_new_addon.reset_mock()
        self.assertFalse(self.request(type="install", query="   "))
        self.fake.on_new_addon.assert_not_called()
        self.fake.on_new_addon.return_value = False       # Dialog abgebrochen: Wunsch bleibt offen
        self.assertFalse(self.request(type="install", query="DBM"))

    def test_request_rollback_uses_matching_suspect(self):
        s = SimpleNamespace(key="k:Alpha", name="Alpha")
        self.fake.background = SimpleNamespace(guard_suspects=[s])
        self.assertTrue(self.request(type="rollback", key="k:Alpha"))
        self.fake.rollback_flow.assert_called_once_with(s)

    def test_request_rollback_without_case_is_not_done(self):
        self.fake.win = None
        with mock.patch.object(wfa_guard, "suspects", return_value=[]), \
                mock.patch.object(wfa_gui, "message") as msg:
            self.assertFalse(self.request(type="rollback", key="k:Alpha"))
        msg.assert_called_once()
        self.fake.rollback_flow.assert_not_called()

    def test_request_load_outdated_needs_value_and_wow_closed(self):
        self.assertFalse(self.request(type="load_outdated", value=None))
        import wfa_expert
        ok = SimpleNamespace(ok=True, message="ok")
        with mock.patch.object(wfa_expert, "wow_guard", return_value=False), \
                mock.patch.object(wfa_patchday, "set_load_outdated") as setter:
            self.assertFalse(self.request(type="load_outdated", value=True))
            setter.assert_not_called()
        with mock.patch.object(wfa_expert, "wow_guard", return_value=True), \
                mock.patch.object(wfa_patchday, "set_load_outdated", return_value=ok) as setter:
            self.assertTrue(self.request(type="load_outdated", value=True))
            setter.assert_called_once_with(self.mgr, True, wow_ok=True)


def wfa_companion_module():
    import wfa_companion
    return wfa_companion


def wfa_wrap(fake, pkgs):
    """post_check ohne Fenster aufrufen (die Methode braucht von self nur mgr, background, log, pack_roles_from)."""
    return wfa_gui.App.post_check(fake, pkgs)


@unittest.skipIf(wfa_gui is None or not HAVE_GUI, "GTK/Xvfb nicht verfuegbar (WFA_GUI_TESTS=1 unter xvfb-run setzen)")
class WindowTests(OfflineCase):
    def build(self):
        stack = [mock.patch.object(wfa_gui.App, "update_subtitle"), mock.patch.object(wfa_gui.GLib, "idle_add")]
        for s in stack:
            s.start()
            self.addCleanup(s.stop)
        mgr = core.Manager(addons_dir=make_wow(self.tmp))
        app = wfa_gui.App(mgr, argparse.Namespace(screenshot=None, screenshot_delay=1.0, screenshot_dialog=None, tray=False))
        self.addCleanup(app.win.destroy)
        return app

    def shown(self, app):
        kids = app.hint_holder.get_children()
        if not kids:
            return None
        return kids[0].get_content_area().get_children()[0].get_text()

    def test_one_message_with_priority(self):
        app = self.build()
        self.assertIsNone(self.shown(app))
        app.set_hint("requests", "1 Wunsch", app.on_companion)
        app.set_hint("subs", "Abos", lambda: None)
        self.assertEqual(self.shown(app), "Abos")
        app.set_guard_hint("Fehler nach Update", "k:Alpha")
        self.assertEqual(self.shown(app), "Fehler nach Update")
        self.assertEqual(len(app.hint_holder.get_children()), 1)
        app.set_guard_hint(None, None)
        self.assertEqual(self.shown(app), "Abos")
        app.set_hint("subs", None)
        self.assertEqual(self.shown(app), "1 Wunsch")

    def test_no_bar_for_mere_session_data(self):
        app = self.build()
        app.apply_post_check({"requests": 0, "summary": "Spiel-Daten: letzte Sitzung"})
        self.assertIsNone(self.shown(app))

    def test_guard_hint_opens_errors_for_key(self):
        app = self.build()
        calls = []
        with mock.patch.object(wfa_gui.App, "open_errors_for", lambda self, key: calls.append(key)):
            app.set_guard_hint("Fehler", "k:Alpha")
            bar = app.hint_holder.get_children()[0]
            bar.emit("response", 1)
        self.assertEqual(calls, ["k:Alpha"])

    def test_closed_message_stays_closed_but_new_text_shows(self):
        app = self.build()
        app.set_hint("patch", "Neue WoW-Version", lambda: None)
        app.hint_holder.get_children()[0].emit("response", Gtk.ResponseType.CLOSE)
        self.assertIsNone(self.shown(app))
        app.set_hint("patch", "Neue WoW-Version", lambda: None)
        self.assertIsNone(self.shown(app))
        app.set_hint("patch", "Neue WoW-Version 2", lambda: None)
        self.assertEqual(self.shown(app), "Neue WoW-Version 2")

    def test_wait_note_in_status_column(self):
        app = self.build()
        p = pkg("Alpha", status=core.UPDATE, remote=SimpleNamespace(version="2", ident=1, display="2", file_date="", date=None))
        with mock.patch.object(wfa_guard, "wait_note", return_value="automatisch ab 21. 12., 14:00"):
            self.assertEqual(app.wait_text(p), "")                      # 0 Stunden: keine Wartezeit
            app._wait_hours = 24
            self.assertEqual(app.wait_text(p), "automatisch ab 21. 12., 14:00")
            self.assertEqual(app.row_values(p)[wfa_gui.C_STATUS], "▲ Update (wartet)")
        with mock.patch.object(wfa_guard, "wait_note", return_value=None):
            self.assertEqual(app.row_values(p)[wfa_gui.C_STATUS], "▲ Update")

    def test_view_switch_and_shortcuts(self):
        app = self.build()
        app.win.show_all()
        ctrl = wfa_gui.Gdk.ModifierType.CONTROL_MASK
        self.assertEqual(app.view_stack.get_visible_child_name(), "addons")   # Start immer bei den Addons
        self.assertIsNone(app.arsenal)                                         # Charakterseite noch nicht gebaut
        titles = [app.view_stack.child_get_property(c, "title") for c in app.view_stack.get_children()]
        self.assertEqual(titles, ["Addons", "Charaktere"])
        with mock.patch("wfa_arsenal_ui.ArsenalView.load") as load:
            self.assertTrue(wfa_gui.Gtk.accel_groups_activate(app.win, wfa_gui.Gdk.KEY_2, ctrl))
            self.assertEqual(app.view_stack.get_visible_child_name(), "chars")
            self.assertIsNotNone(app.arsenal)
            self.assertEqual(load.call_count, 1)
            self.assertTrue(wfa_gui.Gtk.accel_groups_activate(app.win, wfa_gui.Gdk.KEY_1, ctrl))
            self.assertEqual(app.view_stack.get_visible_child_name(), "addons")

    def test_open_arsenal_switches_instead_of_dialog(self):
        import wfa_arsenal_ui
        app = self.build()
        with mock.patch("wfa_arsenal_ui.ArsenalView.load"), mock.patch.object(wfa_arsenal_ui, "ArsenalDialog") as dlg:
            wfa_arsenal_ui.open_arsenal(app, "Testrealm-Testa")
            dlg.assert_not_called()
            self.assertEqual(app.view_stack.get_visible_child_name(), "chars")
            self.assertEqual(app.arsenal.want_key, "Testrealm-Testa")

    def test_open_arsenal_dialog_without_main_view(self):
        import wfa_arsenal_ui
        app = SimpleNamespace(mgr=SimpleNamespace(addons_dir="x"), win=None)
        with mock.patch.object(wfa_arsenal_ui, "ArsenalDialog") as dlg:
            wfa_arsenal_ui.open_arsenal(app, "k")
            dlg.assert_called_once_with(app, "k")

    def test_chars_page_reloads_only_when_data_changed(self):
        app = self.build()
        view = app.ensure_arsenal()
        with mock.patch.object(view, "load") as load:
            view.reload_if_changed()                      # nie geladen
            self.assertEqual(load.call_count, 1)
            view.sig = view.data_sig()
            view.reload_if_changed()                      # unveraendert
            self.assertEqual(load.call_count, 1)
            sv = view.mgr.wtf_dir() / "Account" / "TEST" / "SavedVariables"
            sv.mkdir(parents=True)
            (sv / "WFACompanion.lua").write_text((ROOT / "tests" / "data" / "sample-WFACompanion.lua").read_text(encoding="utf-8"),
                                                 encoding="utf-8")
            view.reload_if_changed()                      # neue Spieldaten
            self.assertEqual(load.call_count, 2)

    def test_settings_pages_exist(self):
        text = Path(ROOT / "wfa_gui.py").read_text(encoding="utf-8")
        self.assertIn('page("safety", _("Sicherheit"))', text)
        self.assertIn('page("companion", _("Begleit-Addon"))', text)


if __name__ == "__main__":
    unittest.main()
