import hashlib
import json
import shutil
import os
import stat
import threading
import time
import zipfile
from pathlib import Path
from unittest import mock

import wfa_core as core
import wfa_sync as sy
from helpers import OfflineCase, make_addon, make_wow, write


def pkg(name, cf=None, version="1.0", channel=None):
    p = core.Package(f"cf-{cf}", name, [name], version, "ok", "CF", None, core.UPDATE,
                     cf_mod_id=cf)
    p.channel = channel
    return p


class Rig:
    """Ein Rechner: eigene Installation, eigener Konfigurationsordner."""

    def __init__(self, case, name, machine, accounts=("ACC",)):
        self.root = case.tmp / name
        self.addons = make_wow(self.root)
        make_addon(self.addons, "Alpha")
        self.mgr = core.Manager(home=self.root / "cfg", addons_dir=self.addons)
        self.wtf = self.addons.parent.parent / "WTF"
        for a in accounts:
            write(self.wtf / "Account" / a / "SavedVariables" / "Alpha.lua", f"Alpha_{name} = 1")
            write(self.wtf / "Account" / a / "Realm" / "Bob" / "SavedVariables" / "Alpha.lua", f"Bob_{name} = 1")
        s = sy.load_settings(self.mgr)
        s["machine"] = machine
        s["folder"] = str(case.sync)
        sy.save_settings(self.mgr, s)
        mock.patch.object(self.mgr, "wow_running", return_value=False).start()
        case.addCleanup(mock.patch.stopall)
        self.pkgs = [pkg("Alpha", 111, "1.0"), pkg("Beta", 222, "2.0", "beta")]

    def export(self, **kw):
        return sy.export_state(self.mgr, pkgs=self.pkgs, **kw)


class SyncCase(OfflineCase):
    def setUp(self):
        super().setUp()
        self.sync = self.tmp / "syncfolder"
        self.sync.mkdir()
        self.a = Rig(self, "a", "PC-A")
        self.b = Rig(self, "b", "PC-B")


def names(path):
    with zipfile.ZipFile(path) as z:
        return sorted(z.namelist())


def forge(path, entries, manifest=None, links=()):
    """Zip mit frei gewaehlten Eintragsnamen (auch boesen) samt passendem Manifest."""
    files = [dict(path=n, size=len(d), sha256=hashlib.sha256(d.encode()).hexdigest(), mtime=1)
             for n, d in (entries.items() if isinstance(entries, dict) else ())]
    m = manifest or dict(format=1, machine="EVIL", machine_id="evil-id", created="2026-01-01T00:00:00Z", created_ts=1767225600, install="x",
                         accounts=[dict(name="ACC", characters=[])], files=files, packages=[])
    with zipfile.ZipFile(path, "w") as z:
        z.writestr("manifest.json", json.dumps(m))
        for n, data in entries.items() if isinstance(entries, dict) else ():
            zi = zipfile.ZipInfo(n)
            if n in links:
                zi.external_attr = (stat.S_IFLNK | 0o777) << 16
            z.writestr(zi, data)
    return path


class ExportTests(SyncCase):
    def test_companion_savedvars_never(self):
        import wfa_sync
        self.assertFalse(wfa_sync.allowed_name("WFACompanion.lua"))
        self.assertFalse(wfa_sync.allowed_name("wfacompanion.LUA"))
        self.assertTrue(wfa_sync.allowed_name("Details.lua"))

    def test_only_allowed_files_and_manifest(self):
        acc = self.a.wtf / "Account" / "ACC"
        for bad in ("Config.wtf", "bindings-cache.wtf", "macros-cache.txt", "layout-local.txt", "edit-mode-cache-account.txt",
                    "CUFProfiles.txt", "chat-cache.txt"):
            write(acc / bad, "x")
            write(acc / "Realm" / "Bob" / bad, "x")
        write(acc / "SavedVariables" / "Alpha.lua.bak", "x")
        write(acc / "SavedVariables" / "Alpha.lua.old", "x")
        write(acc / "SavedVariables" / "notes.txt", "x")
        write(self.a.wtf / "Config.wtf", "x")
        r = self.a.export()
        self.assertEqual(r.path.parent.parent, self.sync)
        n = names(r.path)
        self.assertEqual(n, sorted(["manifest.json", "addons.txt", "SavedVariables/ACC/Alpha.lua",
                                    "SavedVariables/ACC/Realm/Bob/Alpha.lua"]))
        with zipfile.ZipFile(r.path) as z:
            m = json.loads(z.read("manifest.json"))
            self.assertTrue(z.read("addons.txt").decode().startswith("WFA1 cf:111 cf:222@beta"))
            self.assertEqual(z.read("SavedVariables/ACC/Alpha.lua"), b"Alpha_a = 1")
        self.assertEqual((m["format"], m["machine"], m["manager"]), (1, "PC-A", core.__version__))
        self.assertEqual([p["source"] for p in m["packages"]], ["cf:111", "cf:222"])
        self.assertEqual(m["packages"][1]["channel"], "beta")
        self.assertTrue(m["created"].endswith("Z") and m["created_ts"] > 0)
        self.assertEqual(m["accounts"][0]["name"], "ACC")
        self.assertEqual({f["path"] for f in m["files"]}, {"SavedVariables/ACC/Alpha.lua", "SavedVariables/ACC/Realm/Bob/Alpha.lua"})
        self.assertTrue(all(len(f["sha256"]) == 64 for f in m["files"]))

    def test_atomic_no_leftovers_and_one_file_per_machine(self):
        self.a.export()
        self.b.export()
        self.a.export()
        d = sy.sync_dir(self.a.mgr)
        self.assertEqual(sorted(p.name for p in d.iterdir()), ["PC-A.wfasync", "PC-B.wfasync"])
        # Fehler beim Schreiben: keine halbe Datei, kein Rest
        before = (d / "PC-A.wfasync").read_bytes()
        write(self.a.wtf / "Account" / "ACC" / "SavedVariables" / "Alpha.lua", "neuer Inhalt")
        with mock.patch.object(sy.zipfile.ZipFile, "writestr", side_effect=OSError("voll")):
            with self.assertRaises(sy.SyncError):
                self.a.export()
        self.assertEqual((d / "PC-A.wfasync").read_bytes(), before)
        self.assertEqual(sorted(p.name for p in d.iterdir()), ["PC-A.wfasync", "PC-B.wfasync"])

    def test_install_key_is_not_path_based(self):
        self.assertEqual(sy.install_key(self.a.mgr), sy.install_key(self.b.mgr))
        self.assertNotIn(str(self.tmp), sy.install_key(self.a.mgr))

    def test_missing_folder_is_error_and_auto_never_raises(self):
        s = sy.load_settings(self.a.mgr)
        s.update(folder=str(self.tmp / "weg"), auto_export=True)
        sy.save_settings(self.a.mgr, s)
        with self.assertRaises(sy.SyncError):
            sy.export_state(self.a.mgr, pkgs=self.a.pkgs)
        self.assertIsNone(sy.maybe_auto_export(self.a.mgr, self.a.pkgs))
        with mock.patch.object(sy, "export_state", side_effect=RuntimeError("boom")):
            s["folder"] = str(self.sync)
            sy.save_settings(self.a.mgr, s)
            self.assertIsNone(sy.maybe_auto_export(self.a.mgr, self.a.pkgs))

    def test_auto_export_only_when_enabled_and_skips_unchanged(self):
        self.assertIsNone(sy.maybe_auto_export(self.a.mgr, self.a.pkgs))
        s = sy.load_settings(self.a.mgr)
        s["auto_export"] = True
        sy.save_settings(self.a.mgr, s)
        r = sy.maybe_auto_export(self.a.mgr, self.a.pkgs)
        self.assertFalse(r.unchanged)
        mt = r.path.stat().st_mtime_ns
        self.assertTrue(sy.maybe_auto_export(self.a.mgr, self.a.pkgs).unchanged)
        self.assertEqual(r.path.stat().st_mtime_ns, mt)
        write(self.a.wtf / "Account" / "ACC" / "SavedVariables" / "Alpha.lua", "geaendert")
        self.assertFalse(sy.maybe_auto_export(self.a.mgr, self.a.pkgs).unchanged)

    def test_wow_running_does_not_block_export(self):
        self.a.mgr.wow_running.return_value = True
        self.assertTrue(self.a.export().path.is_file())


class CompareTests(SyncCase):
    def test_states_and_diff(self):
        self.b.pkgs = [pkg("Alpha", 111, "1.1"), pkg("Gamma", 333, "1")]
        self.b.export()
        self.a.export()
        states = sy.list_states(self.a.mgr)
        self.assertEqual([s.own for s in states].count(True), 1)
        other = sy.newest_foreign(states)
        self.assertEqual(other.machine, "PC-B")
        d = sy.compare(self.a.mgr, other, pkgs=self.a.pkgs)
        self.assertEqual([p["source"] for p in d.missing], ["cf:333"])
        self.assertEqual([p["source"] for p in d.extra], ["cf:222"])
        self.assertEqual(d.changed, [("Alpha", "1.0", "1.1")])
        self.assertEqual(d.sv_same, 0)
        self.assertEqual(len(d.sv_new) + len(d.sv_remote_newer) + len(d.sv_local_newer), 2)
        self.assertIn("Gamma", sy.describe(d))

    def test_sv_newer_older(self):
        sv = self.a.wtf / "Account" / "ACC" / "SavedVariables" / "Alpha.lua"
        os.utime(sv, (1_000_000_000, 1_000_000_000))
        self.b.export()
        d = sy.compare(self.a.mgr, sy.newest_foreign(sy.list_states(self.a.mgr)), pkgs=self.a.pkgs)
        self.assertIn("Alpha.lua", d.sv_remote_newer)
        os.utime(sv, (2_000_000_000, 2_000_000_000))
        d = sy.compare(self.a.mgr, sy.newest_foreign(sy.list_states(self.a.mgr)), pkgs=self.a.pkgs)
        self.assertIn("Alpha.lua", d.sv_local_newer)

    def test_check_newer(self):
        self.assertIsNone(sy.check_newer(self.a.mgr))
        self.b.export()
        hint = sy.check_newer(self.a.mgr)
        self.assertIn("PC-B", hint)
        time.sleep(1.1)
        self.a.export()          # eigener Stand ist jetzt juenger
        self.assertIsNone(sy.check_newer(self.a.mgr))

    def test_broken_files_ignored(self):
        self.b.export()
        write(sy.sync_dir(self.a.mgr) / "kaputt.wfasync", "kein zip")
        write(sy.sync_dir(self.a.mgr) / "x.txt", "x")
        self.assertEqual([s.machine for s in sy.list_states(self.a.mgr)], ["PC-B"])

    def test_future_format_is_refused(self):
        p = self.b.export().path
        with zipfile.ZipFile(p) as z:
            m = json.loads(z.read("manifest.json"))
        m["format"] = 99
        forge(p, {}, m)
        st = sy.list_states(self.a.mgr)[0]
        self.assertTrue(st.error)
        self.assertTrue(sy.apply_state(self.a.mgr, st).refused)


class AccountTests(SyncCase):
    def test_map_rules(self):
        m = sy.map_accounts(["A#1"], ["Z#9"])        # anderer Name: nie still zuordnen
        self.assertEqual((m.mapping, m.unresolved), ({}, ["A#1"]))
        m = sy.map_accounts(["A#1", "B#2"], ["b#2", "C#3"])
        self.assertEqual((m.mapping, m.unresolved), ({"B#2": "b#2"}, ["A#1"]))
        self.assertEqual(sy.map_accounts(["A#1", "B#2"], ["b#2", "C#3"], {"A#1": "C#3"}).unresolved, [])
        self.assertEqual(sy.map_accounts(["A#1", "B#2"], ["C#3", "D#4"], {"A#1": "../x"}).mapping, {})
        self.assertEqual(sy.map_accounts(["A#1"], []).mapping, {"A#1": "A#1"})    # frische Installation

    def test_single_other_name_is_not_mapped_silently(self):
        c = Rig(self, "c", "PC-C", accounts=("OTHER",))
        self.a.export()
        st = sy.newest_foreign(sy.list_states(c.mgr))
        d = sy.compare(c.mgr, st, pkgs=c.pkgs)
        self.assertEqual((d.skipped_accounts, d.accounts.mapping), (["ACC"], {}))
        r = sy.apply_state(c.mgr, st, install_missing=False, overwrite_newer=True)
        self.assertEqual(r.count("ok"), 0)
        self.assertEqual((c.wtf / "Account" / "OTHER" / "SavedVariables" / "Alpha.lua").read_text(), "Alpha_c = 1")
        self.assertFalse((c.wtf / "Account" / "ACC").exists())

    def test_chosen_mapping_flows_into_preview_and_description(self):
        c = Rig(self, "c", "PC-C", accounts=("OTHER",))
        self.a.export()
        st = sy.newest_foreign(sy.list_states(c.mgr))
        d = sy.compare(c.mgr, st, {"ACC": "OTHER"}, pkgs=c.pkgs)
        self.assertEqual(d.skipped_accounts, [])
        self.assertIn("Konto ACC (Rechner PC-A) → Konto OTHER (hier)", sy.describe(d))
        self.assertEqual(len(d.sv_new) + len(d.sv_remote_newer) + len(d.sv_local_newer), 2)
        r = sy.apply_state(c.mgr, st, {"ACC": "OTHER"}, install_missing=False, overwrite_newer=True)
        self.assertEqual((c.wtf / "Account" / "OTHER" / "SavedVariables" / "Alpha.lua").read_text(), "Alpha_a = 1")
        self.assertTrue(r.ok)

    def test_cli_skips_unmatched_account_and_reports(self):
        c = Rig(self, "c", "PC-C", accounts=("OTHER",))
        self.a.export()
        out = []
        with mock.patch.object(c.mgr, "scan", return_value=c.pkgs), \
                mock.patch.object(c.mgr, "import_preview", side_effect=lambda e: [dict(x, name=x["source"], installed=True) for x in e]):
            code = sy.cli_sync(c.mgr, "import", yes=True, out=out.append)
        self.assertEqual(code, 0)
        self.assertTrue(any("ACC" in x and "übersprungen" in x for x in out))
        self.assertEqual((c.wtf / "Account" / "OTHER" / "SavedVariables" / "Alpha.lua").read_text(), "Alpha_c = 1")

    def test_two_accounts_need_choice(self):
        c = Rig(self, "c", "PC-C", accounts=("X1", "X2"))
        self.a.export()
        st = sy.newest_foreign(sy.list_states(c.mgr))
        d = sy.compare(c.mgr, st, pkgs=c.pkgs)
        self.assertEqual(d.skipped_accounts, ["ACC"])
        r = sy.apply_state(c.mgr, st, install_missing=False, overwrite_newer=True)
        self.assertEqual(r.count("ok"), 0)
        self.assertEqual((c.wtf / "Account" / "X1" / "SavedVariables" / "Alpha.lua").read_text(), "Alpha_c = 1")
        r = sy.apply_state(c.mgr, st, account_map={"ACC": "X2"}, install_missing=False, overwrite_newer=True)
        self.assertEqual(r.count("ok"), 2)
        self.assertEqual((c.wtf / "Account" / "X2" / "SavedVariables" / "Alpha.lua").read_text(), "Alpha_a = 1")
        self.assertEqual((c.wtf / "Account" / "X1" / "SavedVariables" / "Alpha.lua").read_text(), "Alpha_c = 1")


class ApplyTests(SyncCase):
    def test_roundtrip_a_to_folder_to_b(self):
        self.a.pkgs = [pkg("Alpha", 111), pkg("Beta", 222, "2.0", "beta")]
        write(self.a.wtf / "Account" / "ACC" / "Realm" / "Neu" / "SavedVariables" / "Gamma.lua", "Gamma = 1")
        self.a.export()
        self.b.pkgs = [pkg("Alpha", 111)]
        st = sy.newest_foreign(sy.list_states(self.b.mgr))
        self.assertEqual(st.machine, "PC-A")
        # lokal ist b aelter, sonst bliebe seine Datei
        for f in (self.b.wtf / "Account" / "ACC").rglob("*.lua"):
            os.utime(f, (1_000_000_000, 1_000_000_000))
        plans = []
        with mock.patch.object(self.b.mgr, "scan", return_value=self.b.pkgs), \
                mock.patch.object(self.b.mgr, "import_preview", side_effect=lambda e: [dict(x, name=x["source"], installed=x["source"] == "cf:111") for x in e]), \
                mock.patch.object(self.b.mgr, "plan_candidate", side_effect=lambda c, ch=None: plans.append((c.ident, ch)) or core.InstallPlan(
                    "cf-222", "Beta", "CF", None, "2.0", ["Beta"], [], [], False, None, {})), \
                mock.patch.object(self.b.mgr, "resolve_deps", return_value=[]), \
                mock.patch.object(self.b.mgr, "apply", return_value=[core.Result("cf-222", "Beta", True, "ok")]) as ap, \
                mock.patch.object(self.b.mgr, "discard"):
            r = sy.apply_state(self.b.mgr, st)
        self.assertTrue(r.ok, [(i.name, i.status, i.message) for i in r.items])
        self.assertEqual(plans, [(222, "beta")])
        ap.assert_called_once()
        self.assertEqual((self.b.wtf / "Account" / "ACC" / "SavedVariables" / "Alpha.lua").read_text(), "Alpha_a = 1")
        self.assertEqual((self.b.wtf / "Account" / "ACC" / "Realm" / "Neu" / "SavedVariables" / "Gamma.lua").read_text(), "Gamma = 1")
        self.assertEqual(r.count("ok", "sv"), 3)
        self.assertTrue(r.backup)
        # Sicherung enthaelt den alten Stand
        snap = self.b.mgr.paths.sv_backups / r.backup / "Account" / "ACC" / "SavedVariables" / "Alpha.lua"
        self.assertEqual(snap.read_text(), "Alpha_b = 1")
        self.assertFalse(list(self.b.wtf.rglob("*.wfa-new")))
        # nichts geloescht, Konfig unberuehrt
        self.assertTrue((self.b.addons / "Alpha").is_dir())
        # zweiter Lauf: nichts mehr zu tun, "uebernommen" gemerkt
        self.assertIsNone(sy.check_newer(self.b.mgr))
        d = sy.compare(self.b.mgr, st, pkgs=self.b.pkgs)
        self.assertEqual(d.sv_to_write, 0)
        self.assertEqual(d.sv_same, 3)

    def test_wow_running_blocks(self):
        self.a.export()
        self.b.mgr.wow_running.return_value = True
        before = (self.b.wtf / "Account" / "ACC" / "SavedVariables" / "Alpha.lua").read_text()
        with mock.patch.object(self.b.mgr, "snapshot_sv") as snap:
            r = sy.apply_state(self.b.mgr, sy.newest_foreign(sy.list_states(self.b.mgr)), install_missing=False, overwrite_newer=True)
        self.assertTrue(r.refused)
        self.assertFalse(r.items)
        snap.assert_not_called()
        self.assertEqual((self.b.wtf / "Account" / "ACC" / "SavedVariables" / "Alpha.lua").read_text(), before)
        # unbekannter Zustand: erst nach Bestaetigung
        self.b.mgr.wow_running.return_value = None
        st = sy.newest_foreign(sy.list_states(self.b.mgr))
        self.assertTrue(sy.apply_state(self.b.mgr, st, install_missing=False, overwrite_newer=True).refused)
        self.assertTrue(sy.apply_state(self.b.mgr, st, install_missing=False, overwrite_newer=True, wow_closed=True).ok)

    def test_local_newer_stays_unless_forced(self):
        self.a.export()
        sv = self.b.wtf / "Account" / "ACC" / "SavedVariables" / "Alpha.lua"
        os.utime(sv, (2_000_000_000, 2_000_000_000))
        st = sy.newest_foreign(sy.list_states(self.b.mgr))
        r = sy.apply_state(self.b.mgr, st, install_missing=False)
        self.assertEqual(sv.read_text(), "Alpha_b = 1")
        self.assertEqual(r.count("skipped"), 2)     # beide Dateien sind hier juenger
        sy.apply_state(self.b.mgr, st, install_missing=False, overwrite_newer=True)
        self.assertEqual(sv.read_text(), "Alpha_a = 1")

    def test_backup_failure_aborts(self):
        self.a.export()
        st = sy.newest_foreign(sy.list_states(self.b.mgr))
        with mock.patch.object(self.b.mgr, "snapshot_sv", return_value=None):
            r = sy.apply_state(self.b.mgr, st, install_missing=False, overwrite_newer=True)
        self.assertTrue(r.refused)
        self.assertEqual((self.b.wtf / "Account" / "ACC" / "SavedVariables" / "Alpha.lua").read_text(), "Alpha_b = 1")

    def test_checksum_mismatch_is_error_not_written(self):
        p = self.a.export().path
        with zipfile.ZipFile(p) as z:
            items = {n: z.read(n) for n in z.namelist()}
        items["SavedVariables/ACC/Alpha.lua"] = b"manipuliert"
        with zipfile.ZipFile(p, "w") as z:
            for n, d in items.items():
                z.writestr(n, d)
        st = sy.newest_foreign(sy.list_states(self.b.mgr))
        r = sy.apply_state(self.b.mgr, st, install_missing=False, overwrite_newer=True)
        self.assertEqual(r.count("error"), 1)
        self.assertEqual((self.b.wtf / "Account" / "ACC" / "SavedVariables" / "Alpha.lua").read_text(), "Alpha_b = 1")

    def test_install_missing_failure_is_reported(self):
        self.a.export()
        st = sy.newest_foreign(sy.list_states(self.b.mgr))
        with mock.patch.object(self.b.mgr, "scan", return_value=[]), \
                mock.patch.object(self.b.mgr, "import_preview", side_effect=lambda e: [dict(x, name=x["source"], installed=False) for x in e]), \
                mock.patch.object(self.b.mgr, "plan_many", return_value=([], [("Alpha", RuntimeError("kein Key"), None)])):
            r = sy.apply_state(self.b.mgr, st)
        self.assertFalse(r.ok)
        self.assertEqual(r.count("error", "addon"), 1)


class EvilZipTests(SyncCase):
    def _try(self, entries, links=()):
        p = sy.sync_dir(self.b.mgr) / "EVIL.wfasync"
        p.parent.mkdir(parents=True, exist_ok=True)
        forge(p, entries, links=links)
        outside = self.b.wtf.parent / "outside.lua"
        st = next(s for s in sy.list_states(self.b.mgr) if s.machine == "EVIL")
        before = sorted(str(x) for x in self.b.root.rglob("*"))
        r = sy.apply_state(self.b.mgr, st, install_missing=False, overwrite_newer=True)
        self.assertTrue(r.refused, entries)
        self.assertFalse(outside.exists())
        self.assertEqual(sorted(str(x) for x in self.b.root.rglob("*")), before)    # nichts angefasst, auch keine Sicherung
        with self.assertRaises(sy.SyncError):
            with zipfile.ZipFile(p) as z:
                sy.checked_entries(z)

    def test_traversal_and_absolute_and_odd_names(self):
        for bad in ("SavedVariables/../../../outside.lua", "../outside.lua", "/etc/passwd.lua", "SavedVariables/ACC/../../x.lua",
                    "SavedVariables//ACC/Alpha.lua", "SavedVariables/ACC/Alpha.lua/../../../../outside.lua",
                    "SavedVariables\\ACC\\Alpha.lua", "C:/x.lua", "SavedVariables/ACC/Config.wtf",
                    "SavedVariables/ACC/Alpha.lua.bak", "SavedVariables/ACC/edit-mode-cache-account.txt",
                    "SavedVariables/ACC/R/C/macros-cache.txt", "SavedVariables/ACC/R/Alpha.lua", "Other/ACC/Alpha.lua",
                    "SavedVariables/ACC/./Alpha.lua", "SavedVariables/ACC/R/../Alpha.lua"):
            with self.subTest(bad=bad):
                self._try({bad: "x"})

    def test_symlink_entry_rejected(self):
        self._try({"SavedVariables/ACC/Alpha.lua": "../../../outside.lua"}, links=("SavedVariables/ACC/Alpha.lua",))

    def test_one_bad_entry_rejects_all(self):
        self._try({"SavedVariables/ACC/Good.lua": "x", "SavedVariables/ACC/R/C/../../../../../outside.lua": "x"})

    def test_symlinked_target_dir_outside_wtf_is_not_followed(self):
        self.a.export()
        out = self.tmp / "elsewhere"
        out.mkdir()
        sv = self.b.wtf / "Account" / "ACC" / "SavedVariables"
        for f in sv.iterdir():
            f.unlink()
        sv.rmdir()
        sv.symlink_to(out, target_is_directory=True)
        st = sy.newest_foreign(sy.list_states(self.b.mgr))
        r = sy.apply_state(self.b.mgr, st, install_missing=False, overwrite_newer=True)
        self.assertFalse(list(out.iterdir()))
        self.assertGreaterEqual(r.count("error"), 1)


class CliTests(SyncCase):
    def run_cli(self, rig, action, **kw):
        out = []
        with mock.patch.object(rig.mgr, "scan", return_value=rig.pkgs), \
                mock.patch.object(rig.mgr, "export_data", wraps=rig.mgr.export_data):
            code = sy.cli_sync(rig.mgr, action, out=out.append, **kw)
        return code, "\n".join(out)

    def test_not_configured(self):
        s = sy.load_settings(self.a.mgr)
        s["folder"] = ""
        sy.save_settings(self.a.mgr, s)
        self.assertEqual(self.run_cli(self.a, "status")[0], 1)

    def test_export_status_import(self):
        code, out = self.run_cli(self.a, "export")
        self.assertEqual(code, 0)
        self.assertIn("PC-A.wfasync", out)
        code, out = self.run_cli(self.b, "status")
        self.assertEqual(code, 0)
        self.assertIn("PC-A", out)
        code, out = self.run_cli(self.b, "import")           # kein Terminal, kein --yes
        self.assertEqual(code, 1)
        self.b.mgr.wow_running.return_value = True
        self.assertEqual(self.run_cli(self.b, "import", yes=True)[0], 2)
        self.b.mgr.wow_running.return_value = False
        for f in (self.b.wtf / "Account" / "ACC").rglob("*.lua"):
            os.utime(f, (1_000_000_000, 1_000_000_000))
        with mock.patch.object(self.b.mgr, "import_preview", side_effect=lambda e: [dict(x, name=x["source"], installed=True) for x in e]):
            code, out = self.run_cli(self.b, "import", yes=True)
        self.assertEqual(code, 0, out)
        self.assertEqual((self.b.wtf / "Account" / "ACC" / "SavedVariables" / "Alpha.lua").read_text(), "Alpha_a = 1")
        self.assertEqual(self.run_cli(self.b, "nope")[0], 1)


class SettingsTests(SyncCase):
    def test_settings_roundtrip_and_defaults(self):
        s = sy.load_settings(self.a.mgr)
        self.assertEqual((s["machine"], s["auto_export"]), ("PC-A", False))
        p = sy.settings_path(self.a.mgr)
        p.write_text("[kaputt")
        with self.assertRaises(sy.SettingsError):          # nie still eine neue ID erzeugen
            sy.load_settings(self.a.mgr)
        self.assertEqual(p.read_text(), "[kaputt")
        p.unlink()
        s = sy.load_settings(self.a.mgr)
        self.assertEqual((s["folder"], s["auto_export"], s["applied"]), ("", False, {}))
        self.assertTrue(s["machine"])
        self.assertEqual(sy.file_stem("Mein PC/../x"), "Mein_PC_.._x")
        self.assertEqual(sy.file_stem("///"), "pc")

    def test_key_override(self):
        s = sy.load_settings(self.a.mgr)
        s["keys"][str(self.a.addons)] = "Mein Ordner"
        sy.save_settings(self.a.mgr, s)
        self.assertEqual(sy.install_key(self.a.mgr), "Mein_Ordner")


def rewrite(path, fn, extra=None):
    """Zip neu schreiben: fn(manifest) darf das Manifest aendern, extra {Name: Inhalt} haengt Eintraege an."""
    with zipfile.ZipFile(path) as z:
        items = [(i, z.read(i)) for i in z.infolist()]
    with zipfile.ZipFile(path, "w") as z:
        for i, d in items:
            if i.filename == "manifest.json":
                m = json.loads(d)
                fn(m)
                d = json.dumps(m)
            z.writestr(i, d)
        for n, d in (extra or {}).items():
            z.writestr(n, d)


class FindingTests(SyncCase):
    def foreign(self, rig):
        return sy.newest_foreign(sy.list_states(rig.mgr))

    def test_conflict_copies_are_ignored_and_counted(self):
        self.a.export()
        self.b.export()
        d = sy.sync_dir(self.a.mgr)
        for n in ("PC-A.sync-conflict-20260101-000000-ABC.wfasync", "PC-A (conflicted copy).wfasync", "PC-A (1).wfasync"):
            shutil.copy(d / "PC-A.wfasync", d / n)
        write(d / ".PC-A.wfasync.part", "halb")
        states = sy.list_states(self.a.mgr)
        self.assertEqual(sorted(s.machine for s in states), ["PC-A", "PC-B"])
        self.assertEqual(len(states.ignored), 3)
        self.assertEqual(sy.newest_foreign(states).machine, "PC-B")
        self.assertEqual(sy.conflict_note(1), "1 Konfliktkopie ignoriert")
        self.assertIn("3 Konfliktkopien", sy.conflict_note(3))

    def test_same_machine_name_other_id_is_not_overwritten(self):
        s = sy.load_settings(self.b.mgr)
        s["machine"] = "PC-A"
        sy.save_settings(self.b.mgr, s)
        self.assertNotEqual(sy.load_settings(self.a.mgr)["machine_id"], sy.load_settings(self.b.mgr)["machine_id"])
        self.a.export()
        f = sy.sync_dir(self.a.mgr) / "PC-A.wfasync"
        before = f.read_bytes()
        with self.assertRaises(sy.SyncError) as cm:
            self.b.export()
        self.assertIn("bereits von einem anderen Rechner", str(cm.exception))
        self.assertEqual(f.read_bytes(), before)
        self.assertFalse([p for p in f.parent.iterdir() if p.name.startswith(".")])
        # B sieht die Datei als fremd; A erkennt sie als eigen
        self.assertFalse(self.foreign(self.b) is None or self.foreign(self.b).own)
        self.assertTrue(sy.list_states(self.a.mgr)[0].own)
        # Auto-Ablage wirft nie, CLI meldet Fehler
        s["auto_export"] = True
        sy.save_settings(self.b.mgr, s)
        self.assertIsNone(sy.maybe_auto_export(self.b.mgr, self.b.pkgs))
        out = []
        with mock.patch.object(self.b.mgr, "scan", return_value=self.b.pkgs):
            self.assertEqual(sy.cli_sync(self.b.mgr, "export", out=out.append), 1)

    def test_machine_id_is_stable(self):
        a = sy.load_settings(self.a.mgr)["machine_id"]
        self.assertEqual(len(a), 32)
        self.assertEqual(sy.load_settings(self.a.mgr)["machine_id"], a)
        self.a.export()
        self.assertTrue(sy.list_states(self.a.mgr)[0].own)

    def test_zip_entry_without_manifest_row_rejects_whole_state(self):
        p = self.a.export().path
        rewrite(p, lambda m: None, {"SavedVariables/ACC/Extra.lua": "evil=1"})
        st = self.foreign(self.b)
        with self.assertRaises(sy.SyncError):
            sy.compare(self.b.mgr, st, pkgs=self.b.pkgs)
        r = sy.apply_state(self.b.mgr, st, install_missing=False, overwrite_newer=True)
        self.assertTrue(r.refused)
        self.assertFalse((self.b.wtf / "Account" / "ACC" / "SavedVariables" / "Extra.lua").exists())
        self.assertEqual((self.b.wtf / "Account" / "ACC" / "SavedVariables" / "Alpha.lua").read_text(), "Alpha_b = 1")

    def test_missing_or_bad_sha_marks_state_broken(self):
        p = self.a.export().path
        for bad in (None, "", "xyz", 5):
            with self.subTest(bad=bad):
                rewrite(p, lambda m: m["files"][0].update(sha256=bad))
                st = sy.list_states(self.b.mgr)[0]
                self.assertTrue(st.error)
                self.assertTrue(sy.apply_state(self.b.mgr, st, install_missing=False).refused)

    def test_broken_numbers_never_raise(self):
        p = self.a.export().path
        cases = [lambda m: m.update(created_ts="x", created="kaputt"), lambda m: m["files"][0].update(mtime="abc"),
                 lambda m: m["files"][0].update(size=-1), lambda m: m["files"][0].update(mtime=float("nan")),
                 lambda m: m["files"][0].update(size=None), lambda m: m.update(accounts=5), lambda m: m.update(files=[5])]
        for fn in cases:
            with self.subTest(fn=fn):
                self.a.export()
                rewrite(p, fn)
                states = sy.list_states(self.b.mgr)
                self.assertTrue(states[0].error)
                self.assertIsNone(sy.newest_foreign(states))
                self.assertIsNone(sy.check_newer(self.b.mgr))
                self.assertTrue(sy.apply_state(self.b.mgr, states[0]).refused)
                with self.assertRaises(sy.SyncError):
                    sy.compare(self.b.mgr, states[0])

    def test_num_helper(self):
        self.assertEqual((sy._num(3), sy._num(2.5), sy._num("3"), sy._num(True), sy._num(None, 7), sy._num(float("inf"))),
                         (3.0, 2.5, None, None, 7, None))

    def test_created_ts_falls_back_to_iso(self):
        p = self.a.export().path
        rewrite(p, lambda m: m.pop("created_ts"))
        st = self.foreign(self.b)
        self.assertFalse(st.error)
        self.assertGreater(st.created_ts, 1_700_000_000)

    def test_accounts_only_same_name_automatic(self):
        self.assertEqual(sy.map_accounts(["X"], ["Y"]).unresolved, ["X"])
        self.assertEqual(sy.map_accounts(["x#1"], ["X#1"]).mapping, {"x#1": "X#1"})

    def test_auto_export_checks_signature_before_reading_files(self):
        s = sy.load_settings(self.a.mgr)
        s["auto_export"] = True
        sy.save_settings(self.a.mgr, s)
        real = sy._stream_into_zip
        with mock.patch.object(sy, "_stream_into_zip", wraps=real) as m:
            self.assertFalse(sy.maybe_auto_export(self.a.mgr, self.a.pkgs).unchanged)
            self.assertEqual(m.call_count, 2)
            self.assertTrue(sy.maybe_auto_export(self.a.mgr, self.a.pkgs).unchanged)
            self.assertEqual(m.call_count, 2)            # keine Datei angefasst
            sv = self.a.wtf / "Account" / "ACC" / "SavedVariables" / "Alpha.lua"
            write(sv, "anders")
            self.assertFalse(sy.maybe_auto_export(self.a.mgr, self.a.pkgs).unchanged)
            self.assertEqual(m.call_count, 4)
            self.a.pkgs = [pkg("Alpha", 111, "9.9")]       # Addon-Liste geaendert
            self.assertFalse(sy.maybe_auto_export(self.a.mgr, self.a.pkgs).unchanged)
        # Datei aus dem Ordner weg: wieder ablegen
        sy.list_states(self.a.mgr)[0].path.unlink()
        self.assertFalse(sy.maybe_auto_export(self.a.mgr, self.a.pkgs).unchanged)

    def test_export_and_import_stream_instead_of_reading_whole_files(self):
        with mock.patch.object(Path, "read_bytes", side_effect=AssertionError("read_bytes")):
            self.a.export()
        st = self.foreign(self.b)
        real_read = sy.zipfile.ZipFile.read
        with mock.patch.object(sy.zipfile.ZipFile, "read",
                               lambda self, n, *a: real_read(self, n, *a) if getattr(n, "filename", n) == "manifest.json" else (_ for _ in ()).throw(AssertionError("z.read"))):
            r = sy.apply_state(self.b.mgr, st, install_missing=False, overwrite_newer=True)
        self.assertTrue(r.ok, r.items)
        self.assertEqual((self.b.wtf / "Account" / "ACC" / "SavedVariables" / "Alpha.lua").read_text(), "Alpha_a = 1")

    def test_future_mtime_is_capped(self):
        p = self.a.export().path
        rewrite(p, lambda m: [f.update(mtime=4102444800) for f in m["files"]])     # 2100
        for f in (self.b.wtf / "Account" / "ACC").rglob("*.lua"):
            os.utime(f, (1_000_000_000, 1_000_000_000))
        st = self.foreign(self.b)
        d = sy.compare(self.b.mgr, st, pkgs=self.b.pkgs)
        self.assertEqual(len(d.sv_remote_newer), 2)
        r = sy.apply_state(self.b.mgr, st, install_missing=False)
        self.assertTrue(r.ok)
        for f in (self.b.wtf / "Account" / "ACC").rglob("*.lua"):
            self.assertLessEqual(f.stat().st_mtime, time.time() + 61)
        # lokal bearbeitet (jetzt) ist danach neuer als ein Zukunftswert aus fremdem Manifest
        sv = self.b.wtf / "Account" / "ACC" / "SavedVariables" / "Alpha.lua"
        write(sv, "lokal neu")
        os.utime(sv, (time.time() + 120, time.time() + 120))
        d = sy.compare(self.b.mgr, st, pkgs=self.b.pkgs)
        self.assertIn("Alpha.lua", d.sv_local_newer)

    def test_filename_case_insensitive(self):
        self.a.export()
        sv = self.b.wtf / "Account" / "ACC" / "SavedVariables"
        (sv / "Alpha.lua").rename(sv / "ALPHA.LUA")
        os.utime(sv / "ALPHA.LUA", (1_000_000_000, 1_000_000_000))
        st = self.foreign(self.b)
        d = sy.compare(self.b.mgr, st, pkgs=self.b.pkgs)
        self.assertNotIn("Alpha.lua", d.sv_new)
        r = sy.apply_state(self.b.mgr, st, install_missing=False)
        self.assertTrue(r.ok)
        self.assertEqual(sorted(x.name for x in sv.iterdir()), ["ALPHA.LUA"])
        self.assertEqual((sv / "ALPHA.LUA").read_text(), "Alpha_a = 1")

    def test_history_entry_exists_before_writing_and_temp_cleaned(self):
        self.a.export()
        st = self.foreign(self.b)
        for f in (self.b.wtf / "Account" / "ACC").rglob("*.lua"):
            os.utime(f, (1_000_000_000, 1_000_000_000))
        real, n = os.replace, {"c": 0}

        def boom(a, b):
            n["c"] += 1
            if n["c"] == 2:
                raise KeyboardInterrupt
            return real(a, b)
        with mock.patch.object(sy.os, "replace", boom):
            with self.assertRaises(KeyboardInterrupt):
                sy.apply_state(self.b.mgr, st, install_missing=False)
        entries = [json.loads(l) for l in self.b.mgr._hist_lines()]
        self.assertTrue(entries and entries[-1]["sv"])
        self.assertTrue((self.b.mgr.paths.sv_backups / entries[-1]["sv"]).is_dir())
        self.assertFalse(list(self.b.wtf.rglob("*.wfa-new")))

    def test_check_newer_by_stamp_not_clock(self):
        self.assertIsNone(sy.check_newer(self.b.mgr))
        p = self.a.export().path
        rewrite(p, lambda m: m.update(created_ts=1_000_000_000, created="2001-09-09T01:46:40Z"))   # falsche Uhr: weit in der Vergangenheit
        self.assertIn("PC-A", sy.check_newer(self.b.mgr))
        sy.mark_seen(self.b.mgr, sy.list_states(self.b.mgr))
        self.assertIsNone(sy.check_newer(self.b.mgr))
        write(self.a.wtf / "Account" / "ACC" / "SavedVariables" / "Alpha.lua", "neu")
        self.a.export()                                # neue Ablage, gleiche Sekunde moeglich
        self.assertIn("PC-A", sy.check_newer(self.b.mgr))
        sy.apply_state(self.b.mgr, self.foreign(self.b), install_missing=False)
        self.assertIsNone(sy.check_newer(self.b.mgr))

    def test_check_newer_only_for_states_after_own_export(self):
        self.a.export()
        self.b.export()                                # A kennt B's Stand noch nicht ...
        self.assertIn("PC-B", sy.check_newer(self.a.mgr))
        self.a.export()                                # ... legt selbst ab: B's Stand ist nicht „seit dem Ablegen“
        self.assertIsNone(sy.check_newer(self.a.mgr))
        write(self.b.wtf / "Account" / "ACC" / "SavedVariables" / "Alpha.lua", "neu")
        self.b.export()
        self.assertIn("PC-B", sy.check_newer(self.a.mgr))

    def test_install_keys_listed_and_overridable(self):
        self.a.export()
        keys = sy.list_install_keys(self.sync)
        self.assertEqual(keys, [sy.install_key(self.a.mgr)])
        s = sy.load_settings(self.a.mgr)
        s["keys"][str(self.a.addons)] = keys[0]
        sy.save_settings(self.a.mgr, s)
        self.assertEqual(sy.install_key(self.a.mgr), sy.file_stem(keys[0]))
        self.assertEqual(sy.default_key(self.a.mgr), keys[0])


class Round3Tests(SyncCase):
    def foreign(self, rig):
        return sy.newest_foreign(sy.list_states(rig.mgr))

    def touch_sv(self, rig, text="neu"):
        write(rig.wtf / "Account" / "ACC" / "SavedVariables" / "Alpha.lua", text)

    def test_auto_export_does_not_swallow_the_hint(self):
        s = sy.load_settings(self.a.mgr)
        s["auto_export"] = True
        sy.save_settings(self.a.mgr, s)
        self.b.export()
        self.assertIn("PC-B", sy.check_newer(self.a.mgr))
        self.touch_sv(self.a)
        sy.maybe_auto_export(self.a.mgr, self.a.pkgs)
        self.assertIn("PC-B", sy.check_newer(self.a.mgr))
        self.touch_sv(self.a, "noch neuer")
        self.a.export()                       # manuell: gilt als Kenntnisnahme
        self.assertIsNone(sy.check_newer(self.a.mgr))

    def test_settings_parallel_writers_and_readers(self):
        errors, stop = [], threading.Event()

        def writer(i):
            try:
                for j in range(15):
                    sy.update_settings(self.a.mgr, lambda s: s["keys"].update({f"k{i}-{j}": "x"}))
            except Exception as e:  # noqa: BLE001
                errors.append(repr(e))

        def reader():
            try:
                while not stop.is_set():
                    sy.load_settings(self.a.mgr)
            except Exception as e:  # noqa: BLE001
                errors.append(repr(e))
        mid = sy.load_settings(self.a.mgr)["machine_id"]
        rs = [threading.Thread(target=reader) for _ in range(3)]
        ws = [threading.Thread(target=writer, args=(i,)) for i in range(5)]
        for th in rs + ws:
            th.start()
        for th in ws:
            th.join()
        stop.set()
        for th in rs:
            th.join()
        self.assertEqual(errors, [])
        s = sy.load_settings(self.a.mgr)
        self.assertEqual(len([k for k in s["keys"] if k.startswith("k")]), 75)
        self.assertEqual(s["machine_id"], mid)
        self.assertFalse(list(sy.settings_path(self.a.mgr).parent.glob("sync.json.*.tmp")))

    def test_unreadable_settings_never_get_a_new_id(self):
        self.a.export()
        p = sy.settings_path(self.a.mgr)
        p.write_text("{kaputt")
        for call in (lambda: sy.load_settings(self.a.mgr), lambda: sy.list_states(self.a.mgr),
                     lambda: sy.export_state(self.a.mgr, pkgs=self.a.pkgs)):
            with self.assertRaises(sy.SettingsError) as cm:
                call()
            self.assertIn("beschädigt", str(cm.exception))
        self.assertEqual(p.read_text(), "{kaputt")
        self.assertEqual(len(list(p.parent.glob("sync.json.broken-*"))), 1)
        self.assertEqual(next(p.parent.glob("sync.json.broken-*")).read_text(), "{kaputt")
        self.assertIsNone(sy.check_newer(self.a.mgr))
        self.assertIsNone(sy.maybe_auto_export(self.a.mgr, self.a.pkgs))
        out = []
        self.assertEqual(sy.cli_sync(self.a.mgr, "status", out=out.append), 1)
        self.assertIn("beschädigt", "\n".join(out))
        p.write_text("[1, 2]")                  # gueltiges JSON, aber kein Objekt
        with self.assertRaises(sy.SettingsError):
            sy.load_settings(self.a.mgr)

    def test_name_taken_offers_adopting_the_state(self):
        s = sy.load_settings(self.b.mgr)
        s["machine"] = "PC-A"
        sy.save_settings(self.b.mgr, s)
        self.a.export()
        with self.assertRaises(sy.NameTaken) as cm:
            self.b.export()
        self.assertIn("als eigenen übernehmen", str(cm.exception))
        self.assertEqual(cm.exception.state.machine, "PC-A")
        out = []
        with mock.patch.object(self.b.mgr, "scan", return_value=self.b.pkgs):
            self.assertEqual(sy.cli_sync(self.b.mgr, "export", out=out.append), 1)
        self.assertIn("als eigenen übernehmen", "\n".join(out))
        sy.adopt_machine_id(self.b.mgr, cm.exception.state)
        self.assertEqual(sy.load_settings(self.b.mgr)["machine_id"], sy.load_settings(self.a.mgr)["machine_id"])
        self.touch_sv(self.b)
        self.assertFalse(self.b.export().unchanged)
        self.assertTrue(sy.list_states(self.b.mgr)[0].own)

    def test_same_id_other_name_is_warned_and_not_auto_written(self):
        with mock.patch.object(sy, "machine_host", return_value="hostA"):
            self.a.export()
        s = sy.load_settings(self.b.mgr)
        s.update(machine_id=sy.load_settings(self.a.mgr)["machine_id"], auto_export=True)       # kopierte Einstellungen
        sy.save_settings(self.b.mgr, s)
        with mock.patch.object(sy, "machine_host", return_value="hostB"):
            states = sy.list_states(self.b.mgr)
            self.assertEqual([(x.machine, x.own, x.dup_id) for x in states], [("PC-A", False, True)])
            self.assertIs(sy.newest_foreign(states), states[0])
            self.assertIsNone(sy.maybe_auto_export(self.b.mgr, self.b.pkgs))
            self.assertFalse((sy.sync_dir(self.b.mgr) / "PC-B.wfasync").exists())
            with self.assertRaises(sy.SyncError):
                sy.export_state(self.b.mgr, pkgs=self.b.pkgs, auto=True)
            sy.regenerate_machine_id(self.b.mgr)
            self.assertFalse(sy.list_states(self.b.mgr)[0].dup_id)
            self.assertIsNotNone(sy.maybe_auto_export(self.b.mgr, self.b.pkgs))

    def test_own_needs_same_id_and_file_name(self):
        self.a.export()
        self.assertTrue(sy.list_states(self.a.mgr)[0].own)
        self.assertFalse(sy.list_states(self.b.mgr)[0].own)

    def test_rename_removes_old_own_file(self):
        self.a.export()
        s = sy.load_settings(self.a.mgr)
        s["machine"] = "PC-A2"
        sy.save_settings(self.a.mgr, s)
        st = sy.list_states(self.a.mgr)
        self.assertTrue(st[0].old_own and not st[0].dup_id)
        self.assertIsNone(sy.newest_foreign(st))
        self.a.export()
        self.assertEqual([p.name for p in sy.sync_dir(self.a.mgr).iterdir()], ["PC-A2.wfasync"])
        self.assertTrue(sy.list_states(self.a.mgr)[0].own)

    def test_extreme_numbers_are_broken_states_not_exceptions(self):
        p = self.a.export().path
        cases = [lambda m: m.update(created_ts=1e20), lambda m: m.update(created_ts=-5), lambda m: m.update(created_ts=1e300),
                 lambda m: m.update(created_ts=time.time() + 400 * 86400),
                 lambda m: m["files"][0].update(mtime=-1e300), lambda m: m["files"][0].update(mtime=1e300),
                 lambda m: m["files"][0].update(mtime=-1), lambda m: m["files"][0].update(size=float("inf")),
                 lambda m: m["files"][0].update(mtime=float("-inf"))]
        for fn in cases:
            with self.subTest(fn=fn):
                self.a.export()
                self.touch_sv(self.a, str(time.time()))
                self.a.export()
                rewrite(p, fn)
                states = sy.list_states(self.b.mgr)
                self.assertTrue(states[0].error)
                self.assertTrue(sy.apply_state(self.b.mgr, states[0]).refused)
                self.assertEqual(sy.fmt_ts(states[0].created_ts), "–")
                out = []
                self.assertIn(sy.cli_sync(self.b.mgr, "status", out=out.append), (0, 1))
        self.assertEqual(sy.fmt_ts(1e20), "–")
        self.assertEqual(sy._num(1e300, None, 0, sy.MAX_TIME), None)

    def test_manifest_row_without_zip_entry_rejects_state(self):
        p = self.a.export().path
        rewrite(p, lambda m: m["files"].append(dict(path="SavedVariables/ACC/Ghost.lua", size=1, sha256="a" * 64, mtime=1)))
        st = self.foreign(self.b)
        with self.assertRaises(sy.SyncError):
            sy.compare(self.b.mgr, st, pkgs=self.b.pkgs)
        r = sy.apply_state(self.b.mgr, st, install_missing=False, overwrite_newer=True)
        self.assertIn("fehlt", r.refused)
        self.assertEqual((self.b.wtf / "Account" / "ACC" / "SavedVariables" / "Alpha.lua").read_text(), "Alpha_b = 1")

    def test_account_choice_is_remembered_and_texts_consistent(self):
        c = Rig(self, "c", "PC-C", accounts=("OTHER",))
        self.a.export()
        st = self.foreign(c)
        d = sy.compare(c.mgr, st, pkgs=c.pkgs)
        txt = sy.describe(d)
        self.assertIn("zuordnen", txt)
        self.assertNotIn("nichts zu übernehmen", txt)
        sy.apply_state(c.mgr, st, {"ACC": "OTHER"}, install_missing=False, overwrite_newer=True)
        self.touch_sv(self.a, "wieder neu")
        self.a.export()
        d = sy.compare(c.mgr, self.foreign(c), pkgs=c.pkgs)       # ohne erneute Auswahl
        self.assertEqual((d.skipped_accounts, d.accounts.mapping), ([], {"ACC": "OTHER"}))
        self.assertNotIn("zuordnen", sy.describe(d))
        r = sy.apply_state(c.mgr, self.foreign(c), install_missing=False, overwrite_newer=True)
        self.assertEqual((c.wtf / "Account" / "OTHER" / "SavedVariables" / "Alpha.lua").read_text(), "wieder neu")
        self.assertTrue(r.ok)

    def test_state_replaced_between_preview_and_apply(self):
        self.a.export()
        st = self.foreign(self.b)
        self.touch_sv(self.a, "inzwischen anders")
        self.a.export()                                  # Sync-Programm ersetzt die Datei
        before = (self.b.wtf / "Account" / "ACC" / "SavedVariables" / "Alpha.lua").read_text()
        r = sy.apply_state(self.b.mgr, st, install_missing=False, overwrite_newer=True)
        self.assertIn("inzwischen geändert", r.refused)
        self.assertFalse(r.items)
        self.assertEqual((self.b.wtf / "Account" / "ACC" / "SavedVariables" / "Alpha.lua").read_text(), before)
        self.assertFalse(self.b.mgr._hist_lines())
        with self.assertRaises(sy.SyncError):
            sy.compare(self.b.mgr, st, pkgs=self.b.pkgs)
        # neu geladen klappt es
        self.assertTrue(sy.apply_state(self.b.mgr, self.foreign(self.b), install_missing=False, overwrite_newer=True).ok)

    def test_manual_export_without_change_writes_nothing(self):
        r1 = self.a.export()
        stamp1 = sy.list_states(self.a.mgr)[0].manifest["export_id"]
        mt = r1.path.stat().st_mtime_ns
        r2 = self.a.export()
        self.assertTrue(r2.unchanged)
        self.assertEqual(r1.path.stat().st_mtime_ns, mt)
        self.assertEqual(sy.list_states(self.a.mgr)[0].manifest["export_id"], stamp1)
        out = []
        with mock.patch.object(self.a.mgr, "scan", return_value=self.a.pkgs):
            self.assertEqual(sy.cli_sync(self.a.mgr, "export", out=out.append), 0)
        self.assertIn("schon aktuell", "\n".join(out))

    def test_apply_fsyncs_before_replace(self):
        self.a.export()
        with mock.patch.object(sy.os, "fsync", wraps=os.fsync) as fs:
            sy.apply_state(self.b.mgr, self.foreign(self.b), install_missing=False, overwrite_newer=True)
        self.assertGreaterEqual(fs.call_count, 2)
