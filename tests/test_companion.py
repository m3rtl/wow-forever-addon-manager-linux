"""Begleit-Addon (Manager-Seite): Einrichten, Data.lua, SavedVariables lesen, Auswertungen, CLI. Alles offline."""
import json
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

import wfa_companion as C
from helpers import OfflineCase, make_addon, make_wow, write
from wfa_base import HELD, UPDATE, Package, Remote
from wfa_bugs import parse_lua_assignments

TOC = "## Interface: 16001\n## Title: Test\n## Version: {v}\n## SavedVariables: WFACompanionDB\n\nCore.lua\n"
DAY = 86400


def pkg(name, folder, status=UPDATE, old="v1", new="v2", pin=None, ignored=False):
    r = Remote(new, new, "CF", None, 1, "f.zip")
    return Package(key="cf-" + folder, name=name, folders=[folder], local_version=old, status=status, remote=r,
                   pin=pin, ignored=ignored)


def addon_entry(cpu, peak=5.0, mem=1000, **kw):
    d = {"cpuAvg": cpu, "cpuPeak": peak, "cpuEnc": cpu, "over100": 0, "over500": 0, "memKB": mem,
         "memPeakKB": mem, "loadMs": 100}
    d.update(kw)
    return d


def session(i, start, addons, **kw):
    s = {"id": f"{start}-{i}", "start": start, "stop": start + 3600, "reload": False, "char": "Aria", "realm": "Realm",
         "class": "MAGE", "level": 60, "spec": "Frost", "role": "DAMAGER", "loginMs": 8000,
         "loading": {"count": 2, "totalMs": 20000, "maxMs": 9000}, "fps": {"avg": 74.2, "min": 31, "samples": 100},
         "latency": {"home": 38, "world": 52}, "combatSec": 800, "encounters": 3, "addons": addons}
    s.update(kw)
    return s


def lua_value(v, ind=0):
    pad = "  " * ind
    if isinstance(v, dict):
        inner = "".join(f"{pad}  [{json.dumps(k)}] = {lua_value(x, ind + 1)},\n" for k, x in v.items())
        return "{\n" + inner + pad + "}"
    if isinstance(v, list):
        return "{\n" + "".join(f"{pad}  {lua_value(x, ind + 1)},\n" for x in v) + pad + "}"
    if isinstance(v, bool):
        return "true" if v else "false"
    if isinstance(v, (int, float)):
        return repr(v)
    return json.dumps(v)


def db_text(**fields):
    d = {"schema": 1, "canary": 12, "lostSV": 0, "build": "1.60.1.71542", "settings": {}, "sessions": [],
         "usage": {}, "characters": {}, "errors": [], "requests": []}
    d.update(fields)
    return "WFACompanionDB = " + lua_value(d) + "\n"


class Base(OfflineCase):
    def setUp(self):
        super().setUp()
        self.addons = make_wow(self.tmp)
        self.wtf = self.addons.parent.parent / "WTF"
        cfg = self.wfa_home
        self.mgr = SimpleNamespace(addons_dir=self.addons, wtf_dir=lambda: self.wtf, log=lambda s: None,
                                   paths=SimpleNamespace(config_dir=cfg, cache=cfg / "cache", data_dir=cfg),
                                   read_history=lambda: [])
        self.assets = self.tmp / "assets"
        self.set_bundle("1.0.0")
        p = mock.patch.object(C, "asset_path", lambda name: self.assets / name)
        p.start()
        self.addCleanup(p.stop)

    def set_bundle(self, version):
        d = self.assets / "companion" / "WFACompanion"
        write(d / "WFACompanion.toc", TOC.format(v=version))
        write(d / "Core.lua", "-- core " + version)
        write(d / "Data.lua", "WFACompanionData = nil\n")

    def put_db(self, account="ACC", **fields):
        return write(self.wtf / "Account" / account / "SavedVariables" / "WFACompanion.lua", db_text(**fields))


class InstallTests(Base):
    def test_install_update_remove(self):
        self.assertEqual(C.bundled_version(), "1.0.0")
        self.assertIsNone(C.installed_version(self.addons))
        self.assertFalse(C.update_if_needed(self.mgr))            # nicht eingeschaltet, nicht installiert
        dest = C.install(self.mgr)
        self.assertEqual(dest.name, "WFACompanion")
        self.assertEqual(C.installed_version(self.addons), "1.0.0")
        self.assertTrue(C.enabled(self.mgr))
        self.assertEqual(sorted(p.name for p in self.addons.iterdir()), ["WFACompanion"])  # keine Reste
        self.assertFalse(C.update_if_needed(self.mgr))            # gleich: nichts zu tun
        write(dest / "Data.lua", "WFACompanionData = { format = 1 }\n")
        self.set_bundle("1.1.0")
        self.assertTrue(C.update_if_needed(self.mgr))
        self.assertEqual(C.installed_version(self.addons), "1.1.0")
        self.assertIn("format = 1", (dest / "Data.lua").read_text())      # Data.lua blieb
        self.assertEqual(sorted(p.name for p in self.addons.iterdir()), ["WFACompanion"])
        self.assertTrue(C.remove(self.mgr))
        self.assertFalse(C.is_installed(self.addons))
        self.assertFalse(C.enabled(self.mgr))
        trash = list((self.wfa_home / "trash").glob("*/manifest.json"))
        self.assertEqual(len(trash), 1)
        self.assertFalse(C.remove(self.mgr))

    def test_update_only_when_enabled(self):
        C.install(self.mgr)
        C.update_settings(self.mgr, lambda s: s.__setitem__("enabled", False))
        self.set_bundle("2.0.0")
        self.assertFalse(C.update_if_needed(self.mgr))
        self.assertEqual(C.installed_version(self.addons), "1.0.0")

    def test_version_compare_numeric(self):
        C.install(self.mgr)
        self.set_bundle("1.10.0")
        self.assertTrue(C.update_if_needed(self.mgr))
        self.set_bundle("1.9.0")
        self.assertFalse(C.update_if_needed(self.mgr))

    def test_install_failure_keeps_old(self):
        C.install(self.mgr)
        self.set_bundle("1.5.0")
        real = C.os.rename

        def flaky(a, b):
            if Path(a).name == ".WFACompanion.new":
                raise OSError("voll")
            real(a, b)
        with mock.patch.object(C.os, "rename", flaky):
            with self.assertRaises(C.CompanionError):
                C.install(self.mgr)
        self.assertEqual(C.installed_version(self.addons), "1.0.0")
        self.assertEqual(sorted(p.name for p in self.addons.iterdir()), ["WFACompanion"])

    def test_no_bundle(self):
        import shutil
        shutil.rmtree(self.assets / "companion")
        with self.assertRaises(C.CompanionError):
            C.install(self.mgr)

    def test_settings_roundtrip_keeps_unknown(self):
        write(self.wfa_home / "companion.json", json.dumps({"enabled": True, "zukunft": [1], "handled": {"a": 5}}))
        C.mark_offered(self.mgr)
        s = json.loads((self.wfa_home / "companion.json").read_text())
        self.assertEqual(s["zukunft"], [1])
        self.assertTrue(s["enabled"])
        self.assertTrue(s["offered"])
        write(self.wfa_home / "companion.json", "{kaputt")
        self.assertFalse(C.load_settings(self.mgr)["enabled"])

    def test_real_assets_if_present(self):
        real = Path(__file__).resolve().parent.parent / "assets" / "companion" / "WFACompanion" / "WFACompanion.toc"
        if not real.exists():
            self.skipTest("Lua-Teil noch nicht da")
        mock.patch.stopall()
        self.assertRegex(C.bundled_version() or "", r"^\d+\.\d+")


class DataTests(Base):
    def parse(self, path):
        vals, complete = parse_lua_assignments(Path(path).read_text("utf-8"))
        self.assertTrue(complete)
        return vals["WFACompanionData"]

    def test_requires_install(self):
        with self.assertRaises(C.CompanionError):
            C.write_data(self.mgr, [])

    def test_write_and_readback(self):
        C.install(self.mgr)
        pk = [pkg("Details!", "Details"), pkg("Fest", "Fest", status=HELD, old="v7"),
              pkg("Ignoriert", "Ign", ignored=True), pkg("Aktuell", "Ok", status="aktuell")]
        susp = [{"key": "cf-1", "name": "Details!", "folder": "Details", "count": 47, "old": "v1", "new": "v2"}]
        dest = C.write_data(self.mgr, pk, susp, ["Hinweis eins", "Zeile\nzwei"], lang="de")
        d = self.parse(dest)
        self.assertEqual(d["format"], 1)
        self.assertEqual(d["lang"], "de")
        self.assertAlmostEqual(d["generated"], time.time(), delta=60)
        self.assertEqual(d["updates"][1], {"name": "Details!", "folder": "Details", "installed": "v1", "available": "v2"})
        self.assertEqual(len(d["updates"]), 1)
        self.assertEqual(d["held"][1]["version"], "v7")
        self.assertEqual(d["suspects"][1]["count"], 47)
        self.assertEqual(d["hints"][2], "Zeile zwei")
        self.assertEqual(d["defaults"]["memoryMinutes"], 15)
        self.assertIs(d["defaults"]["loginHint"], True)
        self.assertEqual(d["handled"], {})

    def test_limits(self):
        C.install(self.mgr)
        pk = [pkg(f"A{i}", f"A{i}") for i in range(100)] + [pkg(f"H{i}", f"H{i}", status=HELD) for i in range(100)]
        susp = [{"key": f"k{i}", "name": "n", "folder": "f", "count": i} for i in range(50)]
        d = self.parse(C.write_data(self.mgr, pk, susp, ["x" * 500] * 30))
        self.assertEqual((len(d["updates"]), len(d["held"]), len(d["suspects"]), len(d["hints"])), (60, 60, 20, 10))
        self.assertEqual(len(d["hints"][1]), 200)

    def test_size_cap(self):
        text = C.render_data([pkg("N" * 5000, "F" * 5000) for _i in range(60)], hints=["h"] * 10)
        self.assertLessEqual(len(text.encode()), 64 * 1024)
        # Namen sind je Feld auf 80 Zeichen begrenzt, also passt es ohne Kuerzen der Listen
        vals, ok = parse_lua_assignments(text)
        self.assertTrue(ok)
        self.assertEqual(len(vals["WFACompanionData"]["updates"]), 60)

    def test_special_characters(self):
        C.install(self.mgr)
        evil = 'Boese ]] ]=] "Quote" \\ \x00 \x07 Ende]'
        pk = [pkg(evil, "Ord]]ner", old="]=", new="x]")]
        d = self.parse(C.write_data(self.mgr, pk, [], [evil + "]"]))
        u = d["updates"][1]
        self.assertIn("Boese ]] ]=]", u["name"])
        self.assertNotIn("\x00", u["name"])
        self.assertEqual(u["folder"], "Ord]]ner")
        self.assertTrue(d["hints"][1].endswith("Ende]]"))

    def test_handled_included(self):
        C.install(self.mgr)
        C.mark_handled(self.mgr, ["1-1", "1-2"])
        d = self.parse(C.write_data(self.mgr, []))
        self.assertEqual(d["handled"], {"1-1": True, "1-2": True})

    def test_atomic_no_leftovers(self):
        C.install(self.mgr)
        C.write_data(self.mgr, [])
        names = sorted(p.name for p in (self.addons / "WFACompanion").iterdir())
        self.assertTrue(all(not n.endswith(".tmp") for n in names), names)


class ReadTests(Base):
    def test_none(self):
        self.assertIsNone(C.read_db(self.wtf))
        self.assertIsNone(C.read_db(None))
        self.assertEqual(C.sv_state(None), "none")
        self.assertIsNone(C.summary(None))
        self.assertEqual(C.sessions_report(None), [])
        self.assertEqual(C.characters(self.wtf), [])

    def test_two_accounts_merged(self):
        t = time.time()
        a = session(1, t - 5 * DAY, {"Details": addon_entry(1.0)})
        b = session(2, t - 2 * DAY, {"Details": addon_entry(2.0)}, char="Bob")
        self.put_db("A", sessions=[a], usage={"Details": {"last": t - 5 * DAY, "sessions": 3}},
                    characters={"Realm-Aria": {"name": "Aria", "realm": "Realm", "class": "MAGE", "level": 60,
                                               "last": t - 5 * DAY}},
                    requests=[{"id": "r1", "type": "update_all", "ts": 5}], errors=[{"message": "e"}])
        self.put_db("B", sessions=[b, a], usage={"Details": {"last": t - 2 * DAY, "sessions": 4}},
                    characters={"Realm-Bob": {"name": "Bob", "realm": "Realm", "class": "ROGUE", "level": 70,
                                              "last": t - 2 * DAY}},
                    requests=[{"id": "r1", "type": "update_all", "ts": 5}, {"id": "r2", "type": "rollback"}],
                    canary=3)
        db = C.read_db(self.wtf)
        self.assertEqual(db.files, 2)
        self.assertEqual([s["char"] for s in db.sessions], ["Aria", "Bob"])    # a nur einmal, nach Zeit sortiert
        self.assertEqual(db.usage["Details"]["sessions"], 7)
        self.assertEqual(len(db.requests), 2)
        self.assertEqual(len(db.errors), 1)
        self.assertEqual([c["name"] for c in C.characters(self.wtf)], ["Bob", "Aria"])
        self.assertEqual(C.characters(db)[0]["class"], "ROGUE")

    def test_broken_file(self):
        self.put_db("OK", sessions=[session(1, 1000, {})])
        write(self.wtf / "Account" / "BAD" / "SavedVariables" / "WFACompanion.lua", "WFACompanionDB = { sessions = {")
        write(self.wtf / "Account" / "WEIRD" / "SavedVariables" / "WFACompanion.lua", "x = 1\n")
        db = C.read_db(self.wtf)
        self.assertIsNotNone(db)
        self.assertEqual(len(db.sessions), 1)
        only_bad = self.tmp / "wtf2"
        write(only_bad / "Account" / "A" / "SavedVariables" / "WFACompanion.lua", "\x00\x01 kaputt")
        self.assertIsNone(C.read_db(only_bad))

    def test_sv_state(self):
        self.put_db(canary=1, lostSV=1)
        self.assertEqual(C.sv_state(C.read_db(self.wtf)), "lost")
        self.put_db(canary=40, lostSV=1)
        self.assertEqual(C.sv_state(C.read_db(self.wtf)), "ok")
        self.put_db(canary=2, lostSV=0)
        self.assertEqual(C.sv_state(C.read_db(self.wtf)), "ok")

    def test_case_insensitive_paths(self):
        write(self.wtf / "account" / "A" / "savedvariables" / "wfacompanion.LUA", db_text(sessions=[session(1, 1, {})]))
        self.assertEqual(len(C.read_db(self.wtf).sessions), 1)


class ReportTests(Base):
    def make(self, per_session, start=None, **kw):
        t0 = start or time.time() - 20 * DAY
        sess = [session(i, t0 + i * DAY, a) for i, a in enumerate(per_session)]
        self.put_db(sessions=sess, **kw)
        return C.read_db(self.wtf), t0

    def test_perf_basic(self):
        db, _t = self.make([{"Details": addon_entry(1.0, peak=10, mem=2000, over100=1),
                             "Klein": addon_entry(0.1, mem=100)},
                            {"Details": addon_entry(2.0, peak=30, mem=3000, over100=2),
                             "Klein": addon_entry(0.3, mem=300)}])
        rep = C.perf_report(db)
        self.assertEqual([p.folder for p in rep], ["Details", "Klein"])
        d = rep[0]
        self.assertAlmostEqual(d.cpu_avg, 1.5)
        self.assertEqual((d.cpu_peak, d.over100, d.mem_kb, d.sessions), (30, 3, 3000, 2))
        self.assertTrue(d.heavy)
        self.assertFalse(rep[1].heavy)
        self.assertIsNone(d.trend)
        big = C.perf_report(self.make([{"X": addon_entry(0.1, mem=60 * 1024)}] * 2)[0])
        self.assertTrue(big[0].heavy)

    def test_perf_too_few(self):
        db, _t = self.make([{"A": addon_entry(1)}])
        self.assertIsNone(C.perf_report(db))
        self.assertIsNone(C.perf_report(None))
        db, _t = self.make([{}, {}, {}])
        self.assertIsNone(C.perf_report(db))

    def test_perf_window(self):
        db, _t = self.make([{"A": addon_entry(10.0)}] + [{"A": addon_entry(1.0)}] * 3)
        self.assertAlmostEqual(C.perf_report(db, sessions=3)[0].cpu_avg, 1.0)
        self.assertAlmostEqual(C.perf_report(db, sessions=4)[0].cpu_avg, 3.25)

    def test_trend(self):
        per = [{"Details": addon_entry(1.0)}] * 3 + [{"Details": addon_entry(1.8)}] * 3
        db, t0 = self.make(per)
        upd = time.strftime("%Y-%m-%dT%H:%M:%S", time.localtime(t0 + 2.5 * DAY))
        hist = [{"ts": upd, "kind": "Update", "folders": ["details"], "new": "v2"},
                {"ts": "2020-01-01T00:00:00", "kind": "Update", "folders": ["Details"], "new": "v1"}]
        p = C.perf_report(db, hist)[0]
        self.assertAlmostEqual(p.trend, 1.8)
        # zu wenige Sitzungen auf einer Seite
        upd2 = time.strftime("%Y-%m-%dT%H:%M:%S", time.localtime(t0 + 0.5 * DAY))
        self.assertIsNone(C.perf_report(db, [{"ts": upd2, "folders": ["Details"], "new": "v2"}])[0].trend)
        self.assertIsNone(C.perf_report(db, [{"ts": "kaputt", "folders": ["Details"], "new": "x"}])[0].trend)

    def test_unused(self):
        now = time.time()
        sess = [{"A": addon_entry(1), "B": addon_entry(1)}] * 5
        db, _t = self.make(sess, start=now - 10 * DAY)
        inst = ["A", "B", "C", "LibStub", "Blizzard_Foo", "WFACompanion", "LOD", "!BugGrabber"]
        self.assertEqual(C.unused_addons(db, inst, 30, now=now), ["C", "LOD"])
        self.assertEqual(C.unused_addons(db, inst, 30, now=now, skip=["lod"]), ["C"])
        self.assertEqual(C.unused_addons(db, inst, 5, now=now), [])           # < 5 Sitzungen im Zeitfenster
        db4, _t = self.make(sess[:4], start=now - 10 * DAY)
        self.assertEqual(C.unused_addons(db4, inst, 30, now=now), [])
        self.assertEqual(C.unused_addons(None, inst), [])

    def test_sessions_report(self):
        t = 1_700_000_000
        s2 = session(2, t + DAY, {}, reload=True)
        del s2["stop"]
        self.put_db(sessions=[session(1, t, {}), s2])
        rows = C.sessions_report(C.read_db(self.wtf))
        self.assertEqual([r.start for r in rows], [t + DAY, t])
        self.assertFalse(rows[0].ended)
        self.assertTrue(rows[0].reload)
        self.assertTrue(rows[1].ended)
        self.assertEqual((rows[1].fps_avg, rows[1].home, rows[1].loading_ms), (74.2, 38, 20000))

    def test_requests(self):
        self.put_db(requests=[{"id": "b", "type": "rollback", "key": "cf-1", "ts": 9},
                              {"id": "a", "type": "update_all", "ts": 3},
                              {"id": "c", "type": "unbekannt", "ts": 1}, {"type": "skip"}])
        db = C.read_db(self.wtf)
        reqs = C.pending_requests(self.mgr, db)
        self.assertEqual([r.id for r in reqs], ["a", "b"])
        C.mark_handled(self.mgr, ["a"])
        self.assertEqual([r.id for r in C.pending_requests(self.mgr, db)], ["b"])
        self.assertEqual(C.pending_requests(self.mgr, None), [])
        self.assertTrue(C.request_text(reqs[1]))

    def test_summary(self):
        db, _t = self.make([{"Details": addon_entry(1.2)}, {"Details": addon_entry(1.2)}], start=1_700_000_000)
        s = C.summary(db)
        self.assertIn("74 FPS", s)
        self.assertIn("Details (1,2 ms)", s)
        self.assertTrue(s.startswith("Spiel-Daten: letzte Sitzung "))
        db1 = C.read_db(self.wtf)
        db1.sessions = [{"start": 5}]
        self.assertTrue(C.summary(db1))


class HardeningTests(Base):
    def test_surrogates_do_not_crash(self):
        C.install(self.mgr)
        dest = C.write_data(self.mgr, [pkg("Bad\ud800Name", "F\udc80")], [], ["h\ud800"])
        vals, ok = parse_lua_assignments(dest.read_text("utf-8"))
        self.assertTrue(ok)

    def test_cpu_missing_not_zero(self):
        a = {"Det": addon_entry(2.0)}
        b = {"Det": {"memKB": 10}}
        self.put_db(sessions=[session(1, time.time() - 9 * DAY, a), session(2, time.time() - 8 * DAY, b)])
        p = C.perf_report(C.read_db(self.wtf))[0]
        self.assertAlmostEqual(p.cpu_avg, 2.0)

    def test_bad_numbers(self):
        s = session(1, 1e300, {"X": addon_entry(float("inf"), peak=1e308, mem=float("nan"))}, fps={"avg": 1e999})
        s2 = session(2, 1000, {"X": addon_entry(1.0)})
        write(self.wtf / "Account" / "A" / "SavedVariables" / "WFACompanion.lua",
              db_text(sessions=[s, s2]).replace("inf", "1e999").replace("nan", "0"))
        db = C.read_db(self.wtf)
        C.perf_report(db)
        C.sessions_report(db)
        C.summary(db)
        self.assertEqual(C._num(float("inf")), 0.0)
        self.assertEqual(C._num(float("nan")), 0.0)
        self.assertEqual(C._num(1e30, None), None)

    def test_perf_headers_translated(self):
        t0 = time.time() - 5 * DAY
        self.put_db(sessions=[session(i, t0 + i * DAY, {"A": addon_entry(1)}) for i in range(3)])
        with mock.patch.object(C, "_", lambda s: "<" + s + ">"):
            lines = C._perf_lines(C.read_db(self.wtf), [])
        self.assertIn("<Addon>", lines[0])
        self.assertIn("<CPU (ms)>", lines[0])

    def test_remove_failure_keeps_enabled(self):
        C.install(self.mgr)
        with mock.patch("wfa_cleanup.apply", return_value=[(None, False, "kaputt")]):
            with self.assertRaises(C.CompanionError):
                C.remove(self.mgr)
        self.assertTrue(C.enabled(self.mgr))
        self.assertTrue(C.is_installed(self.addons))

    def test_seen_written(self):
        C.install(self.mgr)
        d = C.write_data(self.mgr, [])
        self.assertNotIn("seen =", d.read_text())
        self.put_db(canary=7)
        d = C.write_data(self.mgr, [])
        vals, _ok = parse_lua_assignments(d.read_text())
        self.assertEqual(vals["WFACompanionData"]["seen"], 7)

    def test_requests_sanitized(self):
        self.put_db(requests=[{"id": "a", "type": "install", "query": "x" * 500 + "\n\x00", "name": "n\x07" * 100,
                               "key": "k", "value": "kein bool", "ts": 1},
                              {"id": "b", "type": "rm -rf", "ts": 2}])
        reqs = C.pending_requests(self.mgr, C.read_db(self.wtf))
        self.assertEqual([r.id for r in reqs], ["a"])
        self.assertLessEqual(len(reqs[0].query), 120)
        self.assertLessEqual(len(reqs[0].name), 80)
        self.assertNotIn("\x00", reqs[0].query)
        self.assertIsNone(reqs[0].value)


class SampleTests(Base):
    SAMPLE = Path(__file__).resolve().parent / "data" / "sample-WFACompanion.lua"

    def test_sample_from_game(self):
        """Echte Ausgabe des Begleit-Addons (vom Lua-Teil erzeugt) muss sich lesen und auswerten lassen."""
        if not self.SAMPLE.exists():
            self.skipTest("tests/data/sample-WFACompanion.lua fehlt")
        write(self.wtf / "Account" / "ACC" / "SavedVariables" / "WFACompanion.lua", self.SAMPLE.read_text("utf-8"))
        db = C.read_db(self.wtf)
        self.assertIsNotNone(db)
        self.assertTrue(db.complete)
        self.assertTrue(db.sessions)
        self.assertTrue(C.sessions_report(db)[0].start)
        self.assertIn(C.sv_state(db), ("ok", "lost"))
        C.characters(db)
        C.pending_requests(self.mgr, db)
        C.summary(db)


class CliTests(Base):
    def run_cli(self, action):
        lines = []
        rc = C.cli_companion(self.mgr, action, out=lines.append)
        return rc, "\n".join(lines)

    def test_flow(self):
        rc, out = self.run_cli("status")
        self.assertEqual(rc, 0)
        self.assertIn("nicht eingerichtet", out)
        rc, out = self.run_cli("perf")
        self.assertEqual(rc, 1)
        rc, _o = self.run_cli("install")
        self.assertEqual(rc, 0)
        self.assertTrue(C.is_installed(self.addons))
        t0 = time.time() - 5 * DAY
        self.put_db(sessions=[session(i, t0 + i * DAY, {"Details": addon_entry(1.5)}) for i in range(3)])
        rc, out = self.run_cli("status")
        self.assertIn("Spiel-Daten", out)
        rc, out = self.run_cli("perf")
        self.assertEqual(rc, 0)
        self.assertIn("Details", out)
        rc, out = self.run_cli("remove")
        self.assertEqual(rc, 0)
        self.assertFalse(C.is_installed(self.addons))
        self.assertEqual(self.run_cli("quatsch")[0], 1)

    def test_no_addons_dir(self):
        self.mgr.addons_dir = None
        for a in ("status", "install", "remove", "perf"):
            self.assertEqual(self.run_cli(a)[0], 1)

    def test_perf_few_sessions(self):
        self.put_db(sessions=[session(1, 1000, {"A": addon_entry(1)})])
        rc, out = self.run_cli("perf")
        self.assertEqual(rc, 0)
        self.assertIn("zu wenige", out)


if __name__ == "__main__":
    unittest.main()
