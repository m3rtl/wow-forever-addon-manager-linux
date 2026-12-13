"""Einbindung WeakAuras (--weakauras) und WoWInterface-Zuordnung in der Konsole (offline, gemockt)."""
import contextlib
import io
import unittest
from types import SimpleNamespace
from unittest import mock

import wfa_cli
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
        self.assertTrue(mod._wants_cli(["--weakauras"]))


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
