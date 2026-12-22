"""Einbindung WeakAuras (--weakauras) und WoWInterface-Zuordnung in der Konsole (offline, gemockt)."""
import contextlib
import io
import re
import threading
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

import wfa_cli

try:
    import wfa_gui
except Exception:  # noqa: BLE001
    wfa_gui = None
import wfa_core as core
from helpers import OfflineCase, make_addon, make_wow


class WeakAurasCliTests(OfflineCase):
    def setUp(self):
        super().setUp()
        self.addons = make_wow(self.tmp)
        make_addon(self.addons, "Alpha")

    def cli(self, *args):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            try:
                code = wfa_cli.main(["--addons-dir", str(self.addons), *args])
            except SystemExit as e:
                code = e.code
        return code, out.getvalue(), err.getvalue()

    def test_weakauras_without_apply(self):
        with mock.patch("wfa_wago.cli_weakauras", return_value=0) as m:
            code, _o, _e = self.cli("--weakauras")
        self.assertEqual(code, 0)
        self.assertFalse(m.call_args.kwargs["apply"])

    def test_weakauras_with_apply_passes_exit_code(self):
        with mock.patch("wfa_wago.cli_weakauras", return_value=1) as m:
            code, _o, _e = self.cli("--weakauras", "--apply")
        self.assertEqual(code, 1)
        self.assertTrue(m.call_args.kwargs["apply"])

    def test_apply_alone_is_rejected(self):
        code, _o, err = self.cli("--apply")
        self.assertEqual(code, 2)
        self.assertIn("--cleanup oder --weakauras", err)

    def test_apply_with_cleanup_still_allowed(self):
        with mock.patch.object(wfa_cli, "cleanup_cmd", return_value=0) as m:
            code, _o, _e = self.cli("--cleanup", "--apply")
        self.assertEqual(code, 0)
        m.assert_called_once()
        self.assertTrue(m.call_args.args[1])

    def test_flag_known_to_launcher(self):
        import importlib.util
        spec = importlib.util.spec_from_file_location("wfa_main", core.Path(__file__).resolve().parent.parent
                                                      / "wow-forever-addon-manager.py")
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        self.assertIn("--weakauras", mod.CLI_FLAGS)
        # Jede Option der Kommandozeile muss hier stehen, sonst öffnet sie ein Fenster statt Text auszugeben.
        src = (Path(mod.__file__).parent / "wfa_cli.py").read_text(encoding="utf-8")
        self.assertEqual(set(re.findall(r'ap\.add_argument\("(--[a-z-]+)"', src)) - mod.CLI_FLAGS, set())
        self.assertTrue(mod._wants_cli(["--weakauras"]))


class SyncIntegrationTests(WeakAurasCliTests):
    def test_sync_actions_passed(self):
        for action in ("status", "export", "import"):
            with mock.patch("wfa_sync.cli_sync", return_value=2) as m:
                code, _o, _e = self.cli("--sync", action)
            self.assertEqual(code, 2)
            self.assertEqual(m.call_args.args[1], action)
            self.assertFalse(m.call_args.kwargs["yes"])

    def test_yes_passed_with_sync(self):
        with mock.patch("wfa_sync.cli_sync", return_value=0) as m:
            code, _o, _e = self.cli("--sync", "import", "--yes")
        self.assertEqual(code, 0)
        self.assertTrue(m.call_args.kwargs["yes"])

    def test_yes_alone_rejected(self):
        code, _o, err = self.cli("--yes")
        self.assertEqual(code, 2)
        self.assertIn("--yes gehört zu --sync", err)

    def test_invalid_action_rejected(self):
        code, _o, _e = self.cli("--sync", "foo")
        self.assertEqual(code, 2)

    def test_launcher_knows_flags(self):
        import importlib.util
        spec = importlib.util.spec_from_file_location("wfa_main2", core.Path(__file__).resolve().parent.parent
                                                      / "wow-forever-addon-manager.py")
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        self.assertTrue(mod._wants_cli(["--sync", "status"]))


class UnattendedSyncTests(OfflineCase):
    def run_update(self, updated):
        import wfa_unattended
        mgr = mock.Mock()
        mgr.needs_setup.return_value = False
        mgr.wow_running.return_value = False
        mgr.dl_cancel.is_set.return_value = False
        mgr.updatable.return_value = []
        res = wfa_unattended.UnattendedResult()
        res.updated = updated
        with mock.patch.object(wfa_unattended, "UnattendedResult", return_value=res), \
                mock.patch("wfa_wago.run_unattended"), mock.patch("wfa_sync.maybe_auto_export") as ex:
            wfa_unattended.run_update(mgr, log=lambda s: None, quiet=True)
        return ex

    def test_export_only_after_updates(self):
        self.assertTrue(self.run_update(["A"]).called)
        self.assertFalse(self.run_update([]).called)


@unittest.skipIf(wfa_gui is None, "GTK nicht verfuegbar")
class QuitSyncTests(unittest.TestCase):
    def test_quit_exports(self):
        app = mock.Mock(pkgs=["x"])
        with mock.patch("wfa_sync.maybe_auto_export") as ex:
            wfa_gui.App.sync_export_on_quit(app)
        ex.assert_called_once_with(app.mgr, ["x"])

    def test_quit_survives_error(self):
        app = mock.Mock(pkgs=[])
        with mock.patch("wfa_sync.maybe_auto_export", side_effect=RuntimeError("x")):
            wfa_gui.App.sync_export_on_quit(app)


class HookTimingTests(OfflineCase):
    def mgr(self):
        addons = make_wow(self.tmp)
        make_addon(addons, "Alpha")
        mgr = core.Manager(addons_dir=addons)
        mgr.wow_running = lambda: False
        mgr.check = lambda pkgs, *a, **kw: None
        return mgr

    def test_slow_hook_does_not_delay_run_update(self):
        import wfa_unattended
        mgr = self.mgr()
        with mock.patch("wfa_wago.run_unattended", lambda m, log=None: time.sleep(5)):
            t0 = time.monotonic()
            wfa_unattended.run_update(mgr, log=lambda s: None, timeout=1)
        self.assertLess(time.monotonic() - t0, 2.5)

    def test_run_follows_never_exports(self):
        import wfa_unattended
        mgr = self.mgr()
        res = wfa_unattended.UnattendedResult()
        res.updated = ["A"]
        with mock.patch("wfa_wago.run_unattended"), mock.patch("wfa_sync.maybe_auto_export") as ex:
            wfa_unattended._after_update(mgr, res, lambda s: None, False, True, 5)
            wfa_unattended._after_update(mgr, res, lambda s: None, False, False, 5)
        self.assertEqual(ex.call_count, 1)

    def test_quiet_prints_hook_errors_to_stderr(self):
        import wfa_unattended
        mgr = self.mgr()
        res = wfa_unattended.UnattendedResult()
        err = io.StringIO()
        with mock.patch("wfa_wago.run_unattended", return_value=SimpleNamespace(errors=["kaputt"])), \
                contextlib.redirect_stderr(err):
            wfa_unattended._after_update(mgr, res, lambda s: None, True, False, 5)
        self.assertIn("kaputt", err.getvalue())

    def test_cli_passes_run_follows(self):
        mgr = mock.Mock()
        args = SimpleNamespace(quiet=False, run=["true"])
        with mock.patch("wfa_unattended.run_update", return_value=SimpleNamespace(exit_code=0)) as ru, \
                mock.patch("os.execvp"):
            wfa_cli.update_cmd(mgr, args)
        self.assertTrue(ru.call_args.kwargs["run_follows"])

    def test_concurrent_export_is_skipped(self):
        import wfa_sync
        mgr = self.mgr()
        started, release = threading.Event(), threading.Event()

        def slow(*a, **k):
            started.set()
            release.wait(5)
        with mock.patch.object(wfa_sync, "_export_state", slow):
            t = threading.Thread(target=lambda: wfa_sync.export_state(mgr), daemon=True)
            t.start()
            self.assertTrue(started.wait(5))
            with self.assertRaises(wfa_sync.ExportBusy):
                wfa_sync.export_state(mgr)
            release.set()
            t.join(5)
        with mock.patch.object(wfa_sync, "_export_state", return_value="ok"):
            self.assertEqual(wfa_sync.export_state(mgr), "ok")


class PartCleanupTests(OfflineCase):
    def test_only_own_old_parts_removed(self):
        import os
        import wfa_sync
        d = self.tmp / "sync"
        d.mkdir()
        target = d / "PC-A.wfasync"
        old_own, new_own, other = d / ".PC-A.wfasync.1.ab.part", d / ".PC-A.wfasync.2.cd.part", d / ".PC-B.wfasync.1.ab.part"
        for f in (old_own, new_own, other):
            f.write_text("x")
        age = time.time() - 2 * 3600
        for f in (old_own, other):
            os.utime(f, (age, age))
        wfa_sync._clean_parts(d, target)
        self.assertFalse(old_own.exists())
        self.assertTrue(new_own.exists())
        self.assertTrue(other.exists())


class MultiActionTests(WeakAurasCliTests):
    def test_two_actions_rejected(self):
        for args in (("--update", "--sync", "export"), ("--sync", "status", "--weakauras"), ("--cleanup", "--sets"),
                     ("--update", "--weakauras", "--apply")):
            code, _o, err = self.cli(*args)
            self.assertEqual(code, 2, args)
            self.assertIn("nur eine Aktion", err)

    def test_documented_combinations_allowed(self):
        with mock.patch("wfa_wago.cli_weakauras", return_value=0):
            self.assertEqual(self.cli("--weakauras", "--apply")[0], 0)
        with mock.patch.object(wfa_cli, "cleanup_cmd", return_value=0):
            self.assertEqual(self.cli("--cleanup", "--apply")[0], 0)
        with mock.patch("wfa_sync.cli_sync", return_value=0):
            self.assertEqual(self.cli("--sync", "import", "--yes")[0], 0)


@unittest.skipIf(wfa_gui is None, "GTK nicht verfuegbar")
class QuitEmptyListTests(unittest.TestCase):
    def test_empty_list_means_scan(self):
        app = mock.Mock(pkgs=[])
        with mock.patch("wfa_sync.maybe_auto_export") as ex:
            wfa_gui.App.sync_export_on_quit(app)
        ex.assert_called_once_with(app.mgr, None)


class AssignWowiCliTests(unittest.TestCase):
    """Eine WoWInterface-Kennung darf nie als CurseForge-ID oder GitHub-Repo zugeordnet werden."""

    def run_assign(self, answer, sugs=(), target=None):
        from wfa_base import Candidate, Suggestion  # noqa: F401
        pkg = SimpleNamespace(name="Meins", note=None, meta={"unassigned": True})
        mgr = mock.Mock()
        mgr.suggest_assignments.return_value = list(sugs)
        mgr.assign_target.return_value = target
        with mock.patch.object(wfa_cli, "ask", side_effect=["1", answer]), \
                contextlib.redirect_stdout(io.StringIO()) as out:
            wfa_cli.menu_assign(mgr, [pkg])
        return mgr, out.getvalue()

    def test_suggestion_assigned_with_wi(self):
        from wfa_base import Candidate, Suggestion
        cand = Candidate("WI", "7032", "Mein Addon")
        mgr, out = self.run_assign("v1", [Suggestion(cand, "Name passt")])
        mgr.assign_folders.assert_called_once_with(["Meins"], "Mein Addon", wi="7032")
        self.assertIn("WoWInterface 7032", out)

    def test_wi_text_goes_to_assign_target(self):
        from wfa_base import Candidate
        cand = Candidate("WI", "7032", "Mein Addon")
        mgr, _o = self.run_assign("wi:7032", target=cand)
        mgr.assign_target.assert_called_once_with("wi:7032")
        mgr.search.assert_not_called()
        mgr.assign_folders.assert_called_once_with(["Meins"], "Mein Addon", wi="7032")

    def test_wowi_url_goes_to_assign_target(self):
        from wfa_base import Candidate
        cand = Candidate("WI", "7032", "Mein Addon")
        url = "https://www.wowinterface.com/downloads/info7032-MeinAddon.html"
        mgr, _o = self.run_assign(url, target=cand)
        mgr.assign_target.assert_called_once_with(url)
        mgr.assign_folders.assert_called_once_with(["Meins"], "Mein Addon", wi="7032")

    def test_cf_suggestion_still_uses_cf_id(self):
        from wfa_base import Candidate, Suggestion
        mgr, _o = self.run_assign("v1", [Suggestion(Candidate("CF", 3358, "X"), "Treffer")])
        mgr.assign_folders.assert_called_once_with(["Meins"], "Meins", cf_id=3358)

    def test_github_text_uses_gh(self):
        from wfa_base import Candidate
        cand = Candidate("GH", "a/b", "b")
        mgr, _o = self.run_assign("gh:a/b", target=cand)
        mgr.assign_folders.assert_called_once_with(["Meins"], "Meins", gh="a/b")


if __name__ == "__main__":
    unittest.main()


class LaunchFollowsTest(unittest.TestCase):
    def test_update_launch_counts_as_game_start(self):
        # --update --launch startet das Spiel direkt danach: wie --run kein Sync-Export, WeakAuras nur kurz
        import argparse
        import wfa_cli
        import wfa_unattended
        args = argparse.Namespace(run=None, launch="wow", quiet=True)
        with mock.patch.object(wfa_unattended, "run_update",
                               return_value=wfa_unattended.UnattendedResult()) as ru, \
                mock.patch("sys.stdout"):
            try:
                wfa_cli.update_cmd(mock.MagicMock(), args)
            except Exception:  # noqa: BLE001 - nur der Aufruf von run_update zaehlt
                pass
        self.assertTrue(ru.call_args.kwargs["run_follows"])
