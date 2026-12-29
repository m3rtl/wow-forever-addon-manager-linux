"""CLI 1.0: --no-wait, --patchday, --packs, --starter, --companion, --status --json, Kombinationsregeln (offline)."""
import contextlib
import io
import json
import os
import unittest
from pathlib import Path
from unittest import mock

import wfa_cli
import wfa_core as core
from helpers import OfflineCase, build_info, make_addon, make_wow, write


class Cli100Case(OfflineCase):
    def setUp(self):
        super().setUp()
        self.addons = make_wow(self.tmp, build_info(("wow_forever", "1.61.0.1")))
        make_addon(self.addons, "Alpha", interface=16100)
        make_addon(self.addons, "Old", interface=16001)
        for p in (mock.patch.object(core.Manager, "wow_running", return_value=False),
                  mock.patch.object(core.Manager, "check", lambda mgr, pkgs, *a, **k: None)):
            p.start()
            self.addCleanup(p.stop)

    def cli(self, *args, addons=True):
        argv = (["--addons-dir", str(self.addons)] if addons else []) + list(args)
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            try:
                code = wfa_cli.main(argv)
            except SystemExit as e:
                code = e.code
        return code, out.getvalue(), err.getvalue()


class Options(Cli100Case):
    def test_help_lists_new_options(self):
        code, out, _e = self.cli("--help")
        self.assertEqual(code, 0)
        for opt in ("--no-wait", "--patchday", "--packs", "--starter", "--companion", "--chars", "--status", "--json"):
            self.assertIn(opt, out)

    def test_no_wait_passed_to_run_update(self):
        res = mock.Mock(exit_code=0)
        with mock.patch("wfa_unattended.run_update", return_value=res) as ru:
            code, _o, _e = self.cli("--update", "--no-wait")
        self.assertEqual(code, 0)
        self.assertTrue(ru.call_args.kwargs["ignore_wait"])
        with mock.patch("wfa_unattended.run_update", return_value=res) as ru:
            self.cli("--update")
        self.assertFalse(ru.call_args.kwargs["ignore_wait"])

    def test_combination_rules(self):
        bad = [("--no-wait",), ("--json",), ("--apply",), ("--yes",), ("--starter", "--yes"),
               ("--patchday", "--packs"), ("--status", "--companion", "status"), ("--starter", "tank", "--patchday"),
               ("--packs", "apply", "--yes"), ("--patchday", "--yes"), ("--chars", "--patchday"),
               ("--chars", "--yes")]
        for args in bad:
            code, _o, _e = self.cli(*args)
            self.assertEqual(code, 2, args)

    def test_allowed_pairs_parse(self):
        with mock.patch("wfa_cli.patchday_cmd", return_value=0) as pc:
            self.assertEqual(self.cli("--patchday", "--apply")[0], 0)
            self.assertTrue(pc.call_args.args[1])
        with mock.patch("wfa_cli.starter_cmd", return_value=0) as sc:
            self.assertEqual(self.cli("--starter", "tank", "--yes")[0], 0)
            self.assertEqual(sc.call_args.args[1:], ("tank", True))
        with mock.patch("wfa_cli.status_cmd", return_value=0) as st:
            self.assertEqual(self.cli("--status", "--json")[0], 0)
            self.assertTrue(st.call_args.args[1])

    def test_errors_uses_neutral_source(self):
        code, out, _e = self.cli("--errors")
        self.assertEqual(code, 1)
        self.assertIn("Begleit-Addon auch nicht", out)
        make_addon(self.addons, "WFACompanion")
        code, out, _e = self.cli("--errors")
        self.assertEqual(code, 0)
        self.assertIn("Noch keine Fehlerdaten", out)


class Commands(Cli100Case):
    def test_patchday_lists_and_apply_blocked_when_wow_runs(self):
        code, out, _e = self.cli("--patchday")
        self.assertEqual(code, 0)
        self.assertIn("veraltet", out)
        self.assertIn("Old", out)
        with mock.patch.object(core.Manager, "wow_running", return_value=True):
            code, _o, err = self.cli("--patchday", "--apply")
        self.assertEqual(code, 2)
        self.assertIn("WoW läuft", err)

    def test_patchday_apply_disables(self):
        for n in ("Aaa",):
            write(self.addons.parent.parent / "WTF" / "Account" / "ACC" / "Realm" / n / "AddOns.txt",
                  "Alpha: enabled\nOld: enabled\n")
        code, _o, _e = self.cli("--patchday", "--apply")
        self.assertEqual(code, 0)
        txt = (self.addons.parent.parent / "WTF" / "Account" / "ACC" / "Realm" / "Aaa" / "AddOns.txt").read_text()
        self.assertIn("Old: disabled", txt)
        self.assertIn("Alpha: enabled", txt)

    def test_starter_list_show_and_install_needs_yes(self):
        code, out, _e = self.cli("--starter")
        self.assertEqual(code, 0)
        self.assertGreaterEqual(len(out.strip().splitlines()), 8)
        first = out.split()[0]
        with mock.patch("wfa_packs.apply") as ap:
            code, out, _e = self.cli("--starter", first)
            self.assertEqual(code, 0)
            self.assertIn("--yes", out)
            ap.assert_not_called()
            ap.return_value = mock.Mock(ok=True, summary=lambda: "fertig")
            code, out, _e = self.cli("--starter", first, "--yes")
            self.assertEqual(code, 0)
            ap.assert_called_once()
            self.assertFalse(ap.call_args.kwargs["approve_chosen"])
        self.assertEqual(self.cli("--starter", "gibt-es-nicht")[0], 1)

    def test_packs_without_subs(self):
        code, out, _e = self.cli("--packs")
        self.assertEqual(code, 0)
        self.assertIn("Keine Abos", out)

    def test_packs_apply_installs_only_confirmed(self):
        import wfa_packs
        pack = wfa_packs.parse_pack(json.dumps({"format": "wfa-pack-1", "id": "x", "name": "Gilde", "addons": [
            {"id": "cf:111", "name": "Frei"}, {"id": "cf:222", "name": "Neu"}]}), "https://example.invalid/p.json")
        sub = {"url": "https://example.invalid/p.json", "name": "Gilde", "mode": "report", "approved": ["cf:111@"]}
        with mock.patch("wfa_packs.list_subs", return_value=[sub]), mock.patch("wfa_packs.cached_pack", return_value=pack), \
                mock.patch("wfa_packs.check_subscriptions", return_value=[]), \
                mock.patch("wfa_packs.apply", return_value=mock.Mock(ok=True, summary=lambda: "ok")) as ap, \
                mock.patch.dict(os.environ, {"CF_API_KEY": "test"}):   # ohne Schluessel waeren beide nur im Browser ladbar
            code, out, _e = self.cli("--packs", "status")
            self.assertEqual(code, 0)
            self.assertIn("2 fehlen", out)
            ap.assert_not_called()
            code, out, _e = self.cli("--packs", "apply")
            self.assertEqual(code, 0)
            self.assertEqual(ap.call_args.kwargs["only"], {"cf:111"})
            self.assertIn("Neu", out)   # unbestaetigt: nur genannt

    def test_companion_dispatch(self):
        code, out, _e = self.cli("--companion", "status")
        self.assertEqual(code, 0)
        self.assertIn("nicht eingerichtet", out)
        code, out, _e = self.cli("--companion", "install")
        self.assertEqual(code, 0)
        self.assertTrue((self.addons / "WFACompanion" / "WFACompanion.toc").is_file())
        self.assertEqual(self.cli("--companion", "remove")[0], 0)
        self.assertEqual(self.cli("--companion", "perf")[0], 1)

    def test_chars_dispatch(self):
        with mock.patch("wfa_arsenal.cli_arsenal", return_value=0) as ca:
            self.assertEqual(self.cli("--chars")[0], 0)
            self.assertIsNone(ca.call_args.args[1])
            self.assertEqual(self.cli("--chars", "Tank")[0], 0)
            self.assertEqual(ca.call_args.args[1], "Tank")

    def test_chars_list_from_sample(self):
        wtf = self.addons.parent.parent / "WTF" / "Account" / "KONTO" / "SavedVariables"
        wtf.mkdir(parents=True)
        (wtf / "WFACompanion.lua").write_text((Path(__file__).parent / "data" / "sample-WFACompanion.lua").read_text("utf-8"), "utf-8")
        code, out, _e = self.cli("--chars")
        self.assertEqual(code, 0, out)
        self.assertTrue(out.strip())
        self.assertEqual(self.cli("--chars", "GibtEsNicht")[0], 1)


class StatusJson(Cli100Case):
    def test_structure(self):
        code, out, _e = self.cli("--status", "--json")
        self.assertEqual(code, 0)
        d = json.loads(out)   # stdout ist reines JSON
        self.assertEqual(set(d), {"version", "install", "wow_running", "updates", "held", "suspects", "patch", "packs", "companion"})
        self.assertEqual(d["version"], core.__version__)
        self.assertIs(d["wow_running"], False)
        self.assertEqual(d["updates"], [])
        self.assertEqual(set(d["patch"]), {"client", "outdated", "fixable"})
        self.assertEqual(d["patch"]["outdated"], 1)
        self.assertEqual(set(d["companion"]), {"installed", "enabled", "summary"})
        self.assertFalse(d["companion"]["installed"])

    def test_any_exception_gives_json(self):
        with mock.patch("wfa_cli.status_cmd", side_effect=RuntimeError("kaputt")):
            code, out, _e = self.cli("--status", "--json")
        self.assertEqual(code, 1)
        d = json.loads(out)
        self.assertEqual(set(d), {"version", "error"})
        self.assertIn("kaputt", d["error"])

    def test_updates_and_wait(self):
        from wfa_base import Package, Remote, UPDATE
        rem = Remote("2.0", "2.0", "CF", None, 1, "a.zip", file_date="2999-01-01T00:00:00Z")
        pkg = Package("cf:1", "Alpha", ["Alpha"], local_version="1.0", remote=rem, status=UPDATE)
        with mock.patch.object(core.Manager, "scan", return_value=[pkg]), \
                mock.patch("wfa_guard.min_age_hours", return_value=24):
            code, out, _e = self.cli("--status", "--json")
        d = json.loads(out)
        self.assertEqual(d["updates"][0]["key"], "cf:1")
        self.assertEqual(d["updates"][0]["installed"], "1.0")
        self.assertEqual(d["updates"][0]["available"], "2.0")
        self.assertTrue(d["updates"][0]["waiting_until"].startswith("2999-01-02"))

    def test_wow_unknown_is_null_and_no_setup(self):
        with mock.patch.object(core.Manager, "wow_running", return_value=None):
            d = json.loads(self.cli("--status", "--json")[1])
        self.assertIsNone(d["wow_running"])
        code, out, _e = self.cli("--status", "--json", addons=False, )
        # ohne Einrichtung (Temp-Konfiguration ist leer): trotzdem gueltiges JSON, Exit 1
        self.assertEqual(code, 1)
        self.assertIsNone(json.loads(out)["install"])

    def test_network_error_does_not_break_json(self):
        with mock.patch.object(core.Manager, "check", side_effect=core.ApiError("kein Netz", "net")):
            code, out, err = self.cli("--status", "--json")
        self.assertEqual(code, 0)
        json.loads(out)
        self.assertIn("kein Netz", err)


if __name__ == "__main__":
    unittest.main()


class CompanionHidden(Cli100Case):
    def test_core_ignores_companion_folder(self):
        make_addon(self.addons, "WFACompanion", interface=16100)
        mgr = core.Manager(addons_dir=self.addons)
        folders = {f for p in mgr.scan() for f in p.folders}
        self.assertNotIn("WFACompanion", folders)
        self.assertIn("Alpha", folders)
        import wfa_cleanup
        self.assertEqual([f for f in wfa_cleanup.scan(self.addons, None) if f.path.name == "WFACompanion"], [])
