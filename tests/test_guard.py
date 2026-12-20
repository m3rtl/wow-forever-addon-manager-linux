"""Fehlerwaechter (Begleit-Addon-Quelle, Verdachtsfaelle, Zuruecksetzen mit Auslassen) und Wartezeit fuer neue Versionen."""
import json
import shutil
from datetime import datetime, timedelta, timezone
from unittest import mock

import wfa_bugs
import wfa_core as core
import wfa_guard as guard
import wfa_unattended as un
from helpers import OfflineCase, make_addon, make_wow, write

NOW = datetime(2026, 12, 20, 12, 0, 0)
UPD = "2026-12-18T09:00:00"


def lua_errors(db, entries):
    def one(e):
        parts = ", ".join(f'{k} = {json.dumps(v, ensure_ascii=False)}' for k, v in e.items())
        return "{ " + parts + " }"
    return f"{db} = {{ errors = {{ " + ", ".join(one(e) for e in entries) + " } }\n"


def err(folder, t, n=1, **kw):
    return dict(message=f"Interface\\AddOns\\{folder}\\a.lua:1: boom", stack="", time=t, counter=n, **kw)


class GuardCase(OfflineCase):
    def setUp(self):
        super().setUp()
        self.addons = make_wow(self.tmp)
        make_addon(self.addons, "Foo", version="2.0", files={"marker.txt": "neu"})
        self.mgr = core.Manager(addons_dir=self.addons)
        self.sv = self.mgr.wtf_dir() / "Account" / "ACC" / "SavedVariables"
        patch = mock.patch.object(self.mgr, "wow_running", return_value=False)
        patch.start()
        self.addCleanup(patch.stop)

    def bugs(self, entries, name="!BugGrabber.lua", db="BugGrabberDB"):
        write(self.sv / name, lua_errors(db, entries))

    def history(self, ts=UPD, backup="auto", **extra):
        """Update-Eintrag fuer Foo (mit Backup des alten Standes) direkt in den Verlauf schreiben."""
        if backup == "auto":
            bdir = self.mgr._new_backup_dir()
            old = bdir / "Foo"
            old.mkdir()
            write(old / "marker.txt", "alt")
            backup = bdir.name
        e = dict(ts=ts, kind="Update", key="foo", name="Foo", old="1.0", new="2.0", source="CF", backup=backup, sv=None,
                 install=str(self.addons), folders=["Foo"], **extra)
        hist = self.mgr.paths.history
        hist.parent.mkdir(parents=True, exist_ok=True)
        with open(hist, "a", encoding="utf-8") as f:
            f.write(json.dumps(e) + "\n")
        return backup

    def three_errors(self, folder="Foo"):
        self.bugs([err(folder, "2026/12/19 10:00:00", 2), err(folder, "2026/12/19 11:00:00", 1)])


class CompanionSourceTests(GuardCase):
    def test_merge_and_dedup(self):
        shared = err("Foo", "2026/12/19 10:00:00")
        self.bugs([shared, err("Bar", "2026/12/19 10:05:00")])
        self.bugs([shared, dict(message="Eine Aktion wurde blockiert", time="2026/12/19 10:06:00", kind="blocked",
                                addon="Baz"),
                   dict(message="Interface\\AddOns\\Foo\\x.lua:2: y", time="2026/12/19 10:07:00", addon="Qux")],
                  "WFACompanion.lua", "WFACompanionDB")
        errs = wfa_bugs.load_errors(self.mgr.wtf_dir())
        self.assertEqual(len(errs), 4)     # das gemeinsame (message, time) nur einmal
        by = {e.folders[0]: e for e in errs}
        self.assertEqual(set(by), {"Foo", "Bar", "Baz", "Qux"})
        self.assertEqual(by["Baz"].kind, "blocked")
        self.assertEqual(by["Baz"].message, "Eine Aktion wurde blockiert")
        self.assertIn("Qux", by)           # `addon` schlaegt den Pfad im Text (Foo)

    def test_source_installed(self):
        self.assertFalse(wfa_bugs.error_source_installed(self.addons))
        self.assertFalse(wfa_bugs.error_source_installed(None))
        (self.addons / "WFACompanion").mkdir()
        self.assertTrue(wfa_bugs.error_source_installed(self.addons))
        self.assertFalse(wfa_bugs.bug_grabber_installed(self.addons))

    def test_files_listing(self):
        self.bugs([err("Foo", "2026/12/19 10:00:00")], "WFACompanion.lua", "WFACompanionDB")
        self.assertEqual(wfa_bugs.bug_files(self.mgr.wtf_dir()), [])
        self.assertEqual(len(wfa_bugs.error_files(self.mgr.wtf_dir())), 1)


class SuspectTests(GuardCase):
    def found(self, now=NOW):
        return guard.suspects(self.mgr, [], now)

    def test_candidate(self):
        self.history()
        self.three_errors()
        s, = self.found()
        self.assertEqual((s.key, s.name, s.count, s.old, s.new), ("foo", "Foo", 3, "1.0", "2.0"))
        self.assertEqual(s.folders, ["Foo"])
        self.assertTrue(s.backup and s.samples)
        self.assertIn("Foo", guard.summary([s]))
        self.assertIn("18. 12.", guard.summary([s]))
        self.assertIn("3 Fehler", guard.summary([s]))

    def test_thresholds(self):
        self.history()
        self.bugs([err("Foo", "2026/12/19 10:00:00", 2)])
        self.assertEqual(self.found(), [])                       # nur 2 Fehler
        self.bugs([err("Foo", "2026/12/19 10:00:00", 3), err("Foo", "2026/12/10 10:00:00")])
        self.assertEqual(self.found(), [])                       # schon vor dem Update aufgetreten
        self.three_errors()
        self.assertEqual(self.found(NOW + timedelta(days=30)), [])   # Update zu alt

    def test_backup_missing_or_addon_gone(self):
        self.history(backup=None)
        self.three_errors()
        self.assertEqual(self.found(), [])
        self.history(backup="gibts-nicht")
        self.assertEqual(self.found(), [])

    def test_addon_not_installed(self):
        self.history()
        self.three_errors()
        shutil.rmtree(self.addons / "Foo")
        self.assertEqual(self.found(), [])

    def test_dismissed_only_for_that_update(self):
        self.history()
        self.three_errors()
        s, = self.found()
        guard.dismiss(self.mgr, s)
        self.assertEqual(self.found(), [])
        self.history(ts="2026-12-19T20:00:00")          # neues Update: neuer Fall
        self.bugs([err("Foo", "2026/12/19 21:00:00", 4)])
        self.assertEqual(len(self.found()), 1)

    def test_notified_once(self):
        self.history()
        self.three_errors()
        found = self.found()
        self.assertEqual(len(guard.mark_notified(self.mgr, found)), 1)
        self.assertEqual(guard.mark_notified(self.mgr, found), [])

    def test_settings_keep_unknown_fields(self):
        write(guard.settings_path(self.mgr), json.dumps({"zukunft": {"a": 1}, "min_age_hours": 5}))
        guard.set_min_age_hours(self.mgr, 999)
        d = json.loads(guard.settings_path(self.mgr).read_text())
        self.assertEqual((d["zukunft"], d["min_age_hours"]), ({"a": 1}, 168))
        self.assertEqual(guard.set_min_age_hours(self.mgr, -3), 0)


class RollbackTests(GuardCase):
    def suspect(self, **extra):
        self.history(**extra)
        self.three_errors()
        s, = guard.suspects(self.mgr, [], NOW)
        return s

    def test_not_while_wow_runs(self):
        s = self.suspect()
        for running in (True, None):
            self.mgr.wow_running.return_value = running
            r = guard.rollback_and_skip(self.mgr, s)
            self.assertFalse(r.ok)
            self.assertEqual((self.addons / "Foo" / "marker.txt").read_text(), "neu")
            self.assertIsNone(self.mgr.pin("foo"))
            self.assertEqual(guard.load_settings(self.mgr)["dismissed"], {})

    def test_roundtrip_with_ident(self):
        s = self.suspect(ident=222, file_date="2026-12-18T08:00:00Z")
        r = guard.rollback_and_skip(self.mgr, s)
        self.assertTrue(r.ok, r.message)
        self.assertEqual((self.addons / "Foo" / "marker.txt").read_text(), "alt")
        pin = self.mgr.pin("foo")
        self.assertEqual((pin["mode"], pin["ref"]["ident"]), ("skip", 222))
        kinds = [e["kind"] for e in self.mgr.read_history()]
        self.assertEqual(kinds[0], "Wiederherstellung")
        self.assertEqual(guard.load_settings(self.mgr)["dismissed"], {"foo": UPD})
        self.assertEqual(guard.suspects(self.mgr, [], NOW), [])
        # Die fehlerhafte Version bleibt ausgelassen, eine neuere wird wieder angeboten
        p = core.Package("foo", "Foo", ["Foo"])
        p.pin = pin
        same = core.Remote("2.0", "2.0", "CF", None, 222, "f.zip", file_date="2026-12-18T08:00:00Z")
        newer = core.Remote("2.1", "2.1", "CF", None, 223, "f.zip", file_date="2026-12-19T08:00:00Z")
        self.assertEqual(self.mgr._pinned(p, same, core.UPDATE), core.SKIPPED)
        self.assertEqual(self.mgr._pinned(p, newer, core.UPDATE), core.UPDATE)

    def test_without_skip_sets_no_pin(self):
        s = self.suspect(ident=222)
        self.assertTrue(guard.rollback_and_skip(self.mgr, s, skip=False).ok)
        self.assertIsNone(self.mgr.pin("foo"))
        self.assertEqual(guard.load_settings(self.mgr)["pending_skip"], {})

    def test_hold_pin_is_kept(self):
        s = self.suspect(ident=222)
        self.mgr.hold("foo", core.Remote("2.0", "2.0", "CF", None, 222, "f.zip"))
        self.assertTrue(guard.rollback_and_skip(self.mgr, s).ok)
        self.assertEqual(self.mgr.pin("foo")["mode"], "hold")

    def test_no_common_folder_aborts(self):
        s = self.suspect(ident=222)
        s.folders = ["Anderes"]
        r = guard.rollback_and_skip(self.mgr, s)
        self.assertFalse(r.ok)
        self.assertEqual((self.addons / "Foo" / "marker.txt").read_text(), "neu")
        self.assertIsNone(self.mgr.pin("foo"))

    def test_old_entry_without_folders_restores_all_package_folders(self):
        make_addon(self.addons, "FooOptions", files={"marker.txt": "neu"})
        bdir = self.mgr._new_backup_dir()
        for n in ("Foo", "FooOptions"):
            write(bdir / n / "marker.txt", "alt")
        e = dict(ts=UPD, kind="Update", key="foo", name="Foo", old="1.0", new="2.0", source="CF", backup=bdir.name,
                 sv=None, install=str(self.addons))
        write(self.mgr.paths.history, json.dumps(e) + "\n")
        self.three_errors()                                  # Fehler nur in Foo
        pk = core.Package("foo", "Foo", ["Foo", "FooOptions"])
        s, = guard.suspects(self.mgr, [pk], NOW)
        self.assertEqual(sorted(s.folders), ["Foo", "FooOptions"])
        self.assertTrue(guard.rollback_and_skip(self.mgr, s).ok)
        self.assertEqual((self.addons / "FooOptions" / "marker.txt").read_text(), "alt")

    def test_skip_undone_when_restore_fails(self):
        s = self.suspect(ident=222)
        with mock.patch.object(self.mgr, "restore", return_value=core.Result("x", "x", False, "kaputt")):
            self.assertFalse(guard.rollback_and_skip(self.mgr, s).ok)
        self.assertIsNone(self.mgr.pin("foo"))
        s2 = self.suspect()
        s2.update = dict(s2.update, ident=None)
        with mock.patch.object(self.mgr, "restore", return_value=core.Result("x", "x", False, "kaputt")):
            guard.rollback_and_skip(self.mgr, s2)
        self.assertEqual(guard.load_settings(self.mgr)["pending_skip"], {})

    def test_backup_gone(self):
        s = self.suspect(ident=1)
        shutil.rmtree(self.mgr.paths.backups / s.backup)
        self.assertFalse(guard.rollback_and_skip(self.mgr, s).ok)
        self.assertEqual((self.addons / "Foo" / "marker.txt").read_text(), "neu")

    def test_old_history_entry_uses_pending_skip(self):
        s = self.suspect()                       # kein ident im Verlauf
        self.assertTrue(guard.rollback_and_skip(self.mgr, s).ok)
        self.assertIsNone(self.mgr.pin("foo"))
        pend = guard.load_settings(self.mgr)["pending_skip"]
        self.assertEqual(pend["foo"]["bad"]["version"], "2.0")
        # Pruefung: Angebot ist die fehlerhafte Version -> Pin gesetzt, Vormerkung weg
        rem = core.Remote("2.0", "2.0", "CF", None, 222, "f.zip", file_date="2026-12-18T08:00:00Z")
        p = core.Package("foo", "Foo", ["Foo"], "1.0", remote=rem, status=core.UPDATE)
        self.assertEqual(guard.apply_pending(self.mgr, [p]), ["foo"])
        self.assertEqual(p.status, core.SKIPPED)
        self.assertEqual(self.mgr.pin("foo")["ref"]["ident"], 222)
        self.assertEqual(guard.load_settings(self.mgr)["pending_skip"], {})

    def test_pending_dropped_when_newer_version_appears(self):
        s = self.suspect()
        guard.rollback_and_skip(self.mgr, s)
        rem = core.Remote("2.1", "2.1", "CF", None, 333, "f.zip")
        p = core.Package("foo", "Foo", ["Foo"], "1.0", remote=rem, status=core.UPDATE)
        self.assertEqual(guard.apply_pending(self.mgr, [p]), [])
        self.assertEqual(p.status, core.UPDATE)
        self.assertIsNone(self.mgr.pin("foo"))
        self.assertEqual(guard.load_settings(self.mgr)["pending_skip"], {})

    def test_pending_kept_while_not_checkable(self):
        s = self.suspect()
        guard.rollback_and_skip(self.mgr, s)
        p = core.Package("foo", "Foo", ["Foo"], "1.0", status=core.ERROR)
        guard.apply_pending(self.mgr, [p])
        self.assertIn("foo", guard.load_settings(self.mgr)["pending_skip"])

    def test_history_records_remote_ident(self):
        self.mgr.add_history("Update", "foo", "Foo", "1", "2", "CF", None, None, ["Foo"], ident=7, file_date="d")
        self.mgr.add_history("Update", "bar", "Bar", "1", "2", "CF", None)
        hist = self.mgr.read_history()      # neueste zuerst
        self.assertEqual((hist[1]["ident"], hist[1]["file_date"]), (7, "d"))
        self.assertNotIn("ident", hist[0])


def pkg(name, date, source="CF", ident=5, status=core.UPDATE):
    rem = core.Remote("2", "2", source, None, ident, "f.zip", file_date=date)
    return core.Package(f"k-{name}", name, [name], "1", "ok", source, rem, status)


class WaitTests(OfflineCase):
    def test_mature_per_source(self):
        now = datetime(2026, 12, 20, 12, 0, tzinfo=timezone.utc)
        cases = {"CF": "2026-12-20T10:00:00.000Z", "GH": "2026-12-20T10:00:00Z", "WI": "2026-12-20T10:00:00Z"}
        for src, date in cases.items():
            p = pkg("A", date, src)
            self.assertFalse(guard.mature(p, 4, now), src)
            self.assertTrue(guard.mature(p, 2, now), src)
            self.assertTrue(guard.mature(p, 0, now), src)
            self.assertEqual(guard.ready_at(p, 4), datetime(2026, 12, 20, 14, 0, tzinfo=timezone.utc))
        self.assertTrue(guard.mature(pkg("A", "2026-12-20T10:00:00+02:00"), 3, now))   # = 08:00 UTC

    def test_odd_fraction_digits(self):
        for d in ("2026-12-20T10:00:00.5Z", "2026-12-20T10:00:00.1234567Z", "2026-12-20T10:00:00.12+00:00"):
            self.assertEqual(guard._utc(d).hour, 10, d)

    def test_without_date_is_mature(self):
        for date in ("", "kein datum"):
            p = pkg("A", date)
            self.assertTrue(guard.mature(p, 100))
            self.assertIsNone(guard.ready_at(p, 100))
            self.assertIsNone(guard.wait_note(p, 100))
        self.assertTrue(guard.mature(core.Package("x", "x", []), 5))

    def test_wait_note(self):
        now = datetime(2026, 12, 20, 12, 0, tzinfo=timezone.utc)
        note = guard.wait_note(pkg("A", "2026-12-20T10:00:00Z"), 4, now)
        self.assertTrue(note.startswith("automatisch ab 20. 12., "), note)
        self.assertIsNone(guard.wait_note(pkg("A", "2026-12-20T10:00:00Z"), 1, now))

    def test_split(self):
        old = (datetime.now(timezone.utc) - timedelta(days=3)).strftime("%Y-%m-%dT%H:%M:%SZ")
        new = (datetime.now(timezone.utc) - timedelta(minutes=5)).strftime("%Y-%m-%dT%H:%M:%SZ")
        ready, waiting = guard.split_mature([pkg("Old", old), pkg("New", new)], 24)
        self.assertEqual(([p.name for p in ready], [p.name for p in waiting]), (["Old"], ["New"]))


class RunUpdateWaitTests(OfflineCase):
    def setUp(self):
        super().setUp()
        self.addons = make_wow(self.tmp)
        make_addon(self.addons, "Alpha")
        self.mgr = core.Manager(addons_dir=self.addons)
        self.out = []
        for obj, name, kw in ((self.mgr, "wow_running", dict(return_value=False)), (self.mgr, "discard", {}),
                              (self.mgr, "check", {}), (self.mgr, "resolve_deps", dict(return_value=[]))):
            p = mock.patch.object(obj, name, **kw)
            p.start()
            self.addCleanup(p.stop)
        fresh = (datetime.now(timezone.utc) - timedelta(hours=1)).strftime("%Y-%m-%dT%H:%M:%SZ")
        old = (datetime.now(timezone.utc) - timedelta(days=5)).strftime("%Y-%m-%dT%H:%M:%SZ")
        self.pkgs = [pkg("Alpha", fresh), pkg("Beta", old)]
        for name, ret in (("scan", self.pkgs),):
            p = mock.patch.object(self.mgr, name, return_value=ret)
            p.start()
            self.addCleanup(p.stop)
        self.planned = []

        def plan(p):
            self.planned.append(p.name)
            return core.InstallPlan(p.key, p.name, "CF", "1", "2", [p.name], [], [], False, None, {})
        for name, kw in (("plan_update", dict(side_effect=plan)),
                         ("apply", dict(side_effect=lambda plans, origin=None: [core.Result(x.key, x.name, True, "") for x in plans]))):
            p = mock.patch.object(self.mgr, name, **kw)
            p.start()
            self.addCleanup(p.stop)

    def test_no_wait_by_default(self):
        r = un.run_update(self.mgr, log=self.out.append)
        self.assertEqual(sorted(self.planned), ["Alpha", "Beta"])
        self.assertEqual(r.waiting, [])

    def test_immature_skipped(self):
        guard.set_min_age_hours(self.mgr, 24)
        r = un.run_update(self.mgr, log=self.out.append)
        self.assertEqual(self.planned, ["Beta"])
        self.assertEqual((r.updated, r.waiting, r.exit_code), (["Beta"], ["Alpha"], 0))
        self.assertTrue(any("1 Update wartet noch (Wartezeit)" in l for l in self.out), self.out)

    def test_only_waiting(self):
        guard.set_min_age_hours(self.mgr, 24)
        self.pkgs.pop()
        r = un.run_update(self.mgr, log=self.out.append)
        self.assertEqual((self.planned, r.updated, r.exit_code), ([], [], 0))
        self.assertNotIn("Alle Addons aktuell.", self.out)
        self.assertIn("1 Update wartet noch (Wartezeit)", self.out)

    def test_ignore_wait(self):
        guard.set_min_age_hours(self.mgr, 24)
        r = un.run_update(self.mgr, log=self.out.append, ignore_wait=True)
        self.assertEqual(sorted(self.planned), ["Alpha", "Beta"])
        self.assertEqual(r.waiting, [])
