"""Statistiken, Sitzungs-Highlights und Heldenbild im Arsenal (offline, GUI-frei)."""
import os
import time
import unittest
from datetime import date, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace

import wfa_arsenal as A
from helpers import OfflineCase, ROOT, make_wow, write
from test_arsenal import put

PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 64
JPG = b"\xff\xd8\xff\xe0" + b"\x00" * 64
TGA = bytes([0, 0, 2]) + bytes(9) + (4).to_bytes(2, "little") + (4).to_bytes(2, "little") + bytes([32, 0]) + b"\x00" * 64
NOW = 1_797_000_000
SESSION = {"start": NOW - 4000, "seconds": 3600, "open": False, "levelFrom": 33, "levelTo": 34, "moneyDelta": 123456,
           "quests": 7, "deaths": 2, "achievements": ["Entdecker"], "zones": ["Sturmwind", "Eisenschmiede"],
           "loot": [{"name": "Blaues Ding", "quality": 3, "id": 5}, {"name": "Klinge der Probe", "quality": 4, "id": 6}],
           "ilvlFrom": 30, "ilvlTo": 38.5}
CHAR = {"name": "Aria", "realm": "R", "class": "MAGE", "classFile": "MAGE", "level": 34, "last": NOW,
        "playedTotal": 90000, "playedLevel": 1200, "portraitShot": NOW - 100,
        "stats": {"sessions": 3, "seconds": 9000, "levels": 4, "quests": 20, "deaths": 5, "achievements": 2,
                  "moneyGained": 500000, "epicLoot": 3, "bestIlvl": 38.5, "firstSeen": NOW - 99999},
        "sessions": [SESSION, dict(SESSION, start=NOW - 90000, seconds=100, levelFrom=30, levelTo=30)]}


class Base(OfflineCase):
    def setUp(self):
        super().setUp()
        self.addons = make_wow(self.tmp)
        self.wtf = self.addons.parent.parent / "WTF"
        self.shots = self.addons.parent.parent / "Screenshots"
        self.cache = self.tmp / "cache"

    def chars(self, raw=None):
        put(self, {"R-Aria": raw if raw is not None else CHAR})
        return A.characters(self.wtf)

    def shot(self, name, data, mtime):
        p = write(self.shots / name, data)
        os.utime(p, (mtime, mtime))
        return p


class TestReading(Base):
    def test_fields(self):
        c = self.chars()[0]
        self.assertEqual((c.played_total, c.played_level, c.portrait_shot), (90000, 1200, NOW - 100))
        st = c.stats
        self.assertEqual((st.sessions, st.seconds, st.levels, st.quests, st.deaths, st.achievements), (3, 9000, 4, 20, 5, 2))
        self.assertEqual((st.money_gained, st.epic_loot, st.best_ilvl, st.first_seen), (500000, 3, 38.5, NOW - 99999))
        s = c.sessions[0]
        self.assertEqual((s.level_from, s.level_to, s.money_delta, s.quests, s.deaths), (33, 34, 123456, 7, 2))
        self.assertEqual((s.achievements, s.zones, s.ilvl_from, s.ilvl_to), (["Entdecker"], ["Sturmwind", "Eisenschmiede"], 30, 38.5))
        self.assertEqual(s.loot[1], {"name": "Klinge der Probe", "quality": 4, "id": 6})
        self.assertEqual(c.sessions[0].start, NOW - 4000)             # neueste zuerst

    def test_old_data_without_new_fields(self):
        c = self.chars({"name": "Alt", "realm": "R", "level": 5, "last": 1})[0]
        self.assertEqual((c.played_total, c.portrait_shot, c.sessions), (0, 0.0, []))
        self.assertEqual(c.stats, A.CharStats())

    def test_garbage_fields(self):
        raw = {"name": "X", "realm": "R", "last": 1, "stats": "kaputt", "sessions": [5, "a", {"start": "x"}, {"start": 10, "seconds": -4,
               "achievements": [1, "ok", "ok"], "loot": [{"name": "A", "quality": 99}, {"name": "B", "quality": 3, "id": "x"}, 7],
               "zones": "nix", "moneyDelta": 1e30, "levelFrom": -3, "open": "ja"}],
               "playedTotal": 1e30, "portraitShot": "x"}
        c = self.chars(raw)[0]
        self.assertEqual((c.played_total, c.portrait_shot, c.stats.sessions), (0, 0.0, 0))
        self.assertEqual(len(c.sessions), 1)
        s = c.sessions[0]
        self.assertEqual((s.seconds, s.achievements, s.zones, s.money_delta, s.level_from, s.open), (0, ["ok"], [], 0, 0, False))
        self.assertEqual(s.loot, [{"name": "B", "quality": 3, "id": 0}])

    def test_limits(self):
        raw = dict(CHAR, sessions=[dict(SESSION, start=NOW - i * 10, achievements=[f"E{j}" for j in range(30)],
                                        zones=[f"Z{j}" for j in range(30)],
                                        loot=[{"name": f"L{j}", "quality": 4, "id": j} for j in range(30)]) for i in range(40)])
        c = self.chars(raw)[0]
        self.assertEqual(len(c.sessions), 20)
        s = c.sessions[0]
        self.assertEqual((len(s.achievements), len(s.zones), len(s.loot)), (10, 10, 10))


class TestHighlights(Base):
    def test_order_and_texts(self):
        c = self.chars()[0]
        kinds = [k for k, _ in A.highlights(c.sessions[0], c)]
        self.assertEqual(kinds, ["level", "achievement", "loot", "loot", "ilvl", "quests", "money", "zones", "deaths", "time"])
        texts = dict((k, t) for k, t in A.highlights(c.sessions[0], c))
        self.assertEqual(texts["level"], "Stufe 33 → 34")
        self.assertEqual(A.highlights(c.sessions[0])[2], ("loot", "Episch: Klinge der Probe"))   # beste Beute zuerst
        self.assertEqual(A.highlights(c.sessions[0])[3], ("loot", "Selten: Blaues Ding"))
        self.assertIn("(Bestwert)", texts["ilvl"])
        self.assertEqual(texts["quests"], "7 Quests abgeschlossen")
        self.assertEqual(texts["deaths"], "2 Mal gestorben")
        self.assertIn("Sturmwind, Eisenschmiede", texts["zones"])
        self.assertIn("12 Gold", texts["money"])
        self.assertIn("verdient", texts["money"])
        self.assertEqual(texts["time"], "Gespielt: 1 Std. 0 Min.")

    def test_singular_and_negative_money(self):
        s = A.CharSession(start=1, quests=1, deaths=1, money_delta=-20000)
        d = dict(A.highlights(s))
        self.assertEqual((d["quests"], d["deaths"]), ("1 Quest abgeschlossen", "Einmal gestorben"))
        self.assertIn("ausgegeben", d["money"])

    def test_empty_and_broken_sessions(self):
        self.assertEqual(A.highlights(A.CharSession()), [])
        self.assertEqual(A.highlights(None), [])
        s = A.CharSession(loot=[None, {"quality": "x"}], achievements=[3])
        A.highlights(s)                                      # darf nicht werfen

    def test_no_best_mark_when_not_best(self):
        c = self.chars()[0]
        c.stats.best_ilvl = 99
        self.assertNotIn("(Bestwert)", dict(A.highlights(c.sessions[0], c))["ilvl"])


class TestSummary(Base):
    def test_account_summary(self):
        put(self, {"R-Aria": CHAR, "R-Zwei": dict(CHAR, name="Zwei", last=NOW + 500, playedTotal=10)})
        d = A.account_summary(A.characters(self.wtf))
        self.assertEqual((d["chars"], d["played_total"], d["levels"], d["sessions"]), (2, 90010, 8, 6))
        self.assertEqual(d["last"], NOW + 500)
        self.assertEqual(A.account_summary([]), {"chars": 0, "played_total": 0, "levels": 0, "sessions": 0, "last": 0.0})

    def test_playtime_by_day(self):
        c = self.chars()[0]
        rows = A.playtime_by_day(c, days=14, now=NOW)
        self.assertEqual(len(rows), 14)
        self.assertEqual(rows[-1][0], datetime.fromtimestamp(NOW).date())
        self.assertEqual(rows[0][0], rows[-1][0] - timedelta(days=13))
        self.assertEqual(sum(s for _, s in rows), 3600 + 100)
        self.assertTrue(all(isinstance(d, date) for d, _ in rows))

    def test_session_over_midnight_is_split(self):
        mid = datetime.combine(datetime.fromtimestamp(NOW).date(), datetime.min.time()).timestamp()
        ch = A.Character("k", "n", sessions=[A.CharSession(start=mid - 600, seconds=1800)])
        rows = dict(A.playtime_by_day([ch], days=3, now=NOW))
        today = datetime.fromtimestamp(NOW).date()
        self.assertEqual((rows[today], rows[today - timedelta(days=1)]), (1200, 600))

    def test_sessions_outside_range_and_bad_values_ignored(self):
        ch = A.Character("k", "n", sessions=[A.CharSession(start=1, seconds=500), A.CharSession(start=float("inf"), seconds=5)])
        self.assertEqual(sum(s for _, s in A.playtime_by_day(ch, days=7, now=NOW)), 0)


class TestRobustness(Base):
    def test_long_session_is_capped_and_window_limited(self):
        now = NOW
        ch = A.Character("k", "n", sessions=[A.CharSession(start=now - 30 * 86400, seconds=10 ** 9)])
        self.assertEqual(sum(s for _, s in A.playtime_by_day(ch, days=14, now=now)), 0)
        ch = A.Character("k", "n", sessions=[A.CharSession(start=now - 3 * 86400, seconds=10 ** 9)])
        total = sum(s for _, s in A.playtime_by_day(ch, days=14, now=now))
        self.assertLessEqual(total, 7 * 86400)
        raw = dict(CHAR, sessions=[dict(SESSION, seconds=10 ** 9)])
        self.assertEqual(self.chars(raw)[0].sessions[0].seconds, A.MAX_SESSION_SECONDS)

    def test_bad_candidate_then_next_and_remembered(self):
        char = A.Character("R-Aria", "Aria", portrait_shot=NOW - 100)
        self.shot("a_bad.jpg", b"GIF89a" + b"\x00" * 40, NOW - 100)
        self.assertIsNone(A.import_portrait(self.wtf, char, self.cache))
        calls = []
        orig = A._store_portrait
        A._store_portrait = lambda *a, **k: (calls.append(a), orig(*a, **k))[1]
        try:
            A.import_portrait(self.wtf, char, self.cache)
            self.assertEqual(calls, [])                  # geprueft und gemerkt: nicht erneut gelesen
        finally:
            A._store_portrait = orig
        good = self.shot("b_good.png", PNG, NOW - 100 + 5)
        p = A.import_portrait(self.wtf, char, self.cache)
        self.assertEqual(p.read_bytes(), good.read_bytes())

    def test_bad_closer_candidate_does_not_block_good_one(self):
        char = A.Character("R-Aria", "Aria", portrait_shot=NOW - 100)
        self.shot("near_bad.png", b"nix" * 30, NOW - 100)
        good = self.shot("far_good.jpg", JPG, NOW - 100 + 20)
        self.assertEqual(A.import_portrait(self.wtf, char, self.cache).read_bytes(), good.read_bytes())


class TestPortrait(Base):
    def char(self, shot=NOW - 100):
        return A.Character("R-Aria", "Aria", portrait_shot=shot)

    def test_import_picks_closest_within_tolerance(self):
        self.shot("far.jpg", JPG, NOW - 100 + 25)
        near = self.shot("near.png", PNG, NOW - 100 + 3)
        self.shot("outside.jpg", JPG, NOW - 100 + 40)
        p = A.import_portrait(self.wtf, self.char(), self.cache)
        self.assertEqual(p.suffix, ".png")
        self.assertEqual(p.read_bytes(), near.read_bytes())
        self.assertEqual(A.portrait_path(self.cache, "R-Aria"), p)
        self.assertEqual(p.parent, self.cache / "portraits")

    def test_none_without_shot_or_screenshots_or_match(self):
        self.assertIsNone(A.import_portrait(self.wtf, self.char(0), self.cache))
        self.assertIsNone(A.import_portrait(self.wtf, self.char(), self.cache))            # kein Ordner
        self.shot("x.jpg", JPG, NOW + 5000)
        self.assertIsNone(A.import_portrait(self.wtf, self.char(), self.cache))
        self.assertIsNone(A.import_portrait(None, self.char(), self.cache))

    def test_idempotent_and_no_recopy(self):
        self.shot("a.jpg", JPG, NOW - 100)
        p1 = A.import_portrait(self.wtf, self.char(), self.cache)
        mt = p1.stat().st_mtime_ns
        self.shot("a.jpg", JPG + b"1", NOW - 100)      # Quelle aendert sich: wird nicht noch einmal uebernommen
        p2 = A.import_portrait(self.wtf, self.char(), self.cache)
        self.assertEqual((p1, p1.stat().st_mtime_ns, p2.read_bytes()), (p2, mt, JPG))

    def test_new_shot_replaces_and_manual_survives_old_shot(self):
        self.shot("a.jpg", JPG, NOW - 100)
        A.import_portrait(self.wtf, self.char(), self.cache)
        mine = write(self.tmp / "mein.png", PNG)
        A.set_portrait(self.cache, "R-Aria", mine)
        p = A.import_portrait(self.wtf, self.char(), self.cache)               # alte Aufnahme: bleibt bei meinem Bild
        self.assertEqual(p.suffix, ".png")
        self.shot("b.jpg", JPG + b"2", time.time() + 5)
        p = A.import_portrait(self.wtf, self.char(time.time() + 5), self.cache)
        self.assertEqual((p.suffix, p.read_bytes()), (".jpg", JPG + b"2"))
        self.assertEqual(len(list((self.cache / "portraits").glob("*.png"))), 0)   # nur ein Bild je Charakter

    def test_magic_bytes_and_size(self):
        bad = write(self.tmp / "bild.jpg", b"GIF89a" + b"\x00" * 40)
        with self.assertRaises(ValueError):
            A.set_portrait(self.cache, "k", bad)
        with self.assertRaises(ValueError):
            A.set_portrait(self.cache, "k", write(self.tmp / "leer.png", b""))
        with self.assertRaises(OSError):
            A.set_portrait(self.cache, "k", self.tmp / "gibtsnicht.png")
        big = write(self.tmp / "gross.png", PNG)
        with open(big, "ab") as f:
            f.truncate(A.PORTRAIT_MAX_BYTES + 1)
        with self.assertRaises(ValueError):
            A.set_portrait(self.cache, "k", big)
        self.assertIsNone(A.portrait_path(self.cache, "k"))
        self.assertEqual(A.set_portrait(self.cache, "k", write(self.tmp / "ok.tga", TGA)).suffix, ".tga")
        with self.assertRaises(ValueError):                                       # TGA nur mit Endung und stimmigem Kopf
            A.set_portrait(self.cache, "k", write(self.tmp / "ok2.png", TGA))

    def test_safe_file_name(self):
        key = "../../Evil/Réalm-Na/me\x00"
        p = A.set_portrait(self.cache, key, write(self.tmp / "a.png", PNG))
        self.assertEqual(p.parent, self.cache / "portraits")
        self.assertNotIn("/", p.name)
        self.assertNotEqual(A.portrait_path(self.cache, key + "x"), p)
        self.assertEqual(A.portrait_path(self.cache, key), p)

    def test_clear(self):
        A.set_portrait(self.cache, "k", write(self.tmp / "a.png", PNG))
        A.clear_portrait(self.cache, "k")
        self.assertIsNone(A.portrait_path(self.cache, "k"))
        A.clear_portrait(self.cache, "nichts")             # kein Fehler

    def test_no_temp_files_left(self):
        A.set_portrait(self.cache, "k", write(self.tmp / "a.png", PNG))
        self.assertFalse([p for p in (self.cache / "portraits").iterdir() if p.name.endswith(".tmp")])

    def test_screenshots_folder_case_insensitive(self):
        root = self.addons.parent.parent
        p = write(root / "screenshots" / "a.jpg", JPG)
        os.utime(p, (NOW - 100, NOW - 100))
        self.assertIsNotNone(A.import_portrait(self.wtf, self.char(), self.cache))


class TestCli(Base):
    def run_cli(self, name):
        out = []
        mgr = SimpleNamespace(addons_dir=self.addons, wtf_dir=lambda: self.wtf, paths=SimpleNamespace(config_dir=self.wfa_home),
                              scan=lambda: None, _installed_ids=set(), _installed_wi=set(), _installed_gh=set())
        return A.cli_arsenal(mgr, name, out.append), "\n".join(out)

    def test_details_show_stats(self):
        put(self, {"R-Aria": CHAR})
        rc, text = self.run_cli("Aria")
        self.assertEqual(rc, 0)
        for part in ("Spielzeit: 1 T. 1 Std.", "auf dieser Stufe: 20 Min.", "3 Sitzungen", "4 Stufenaufstiege",
                     "Gold verdient: 50 Gold", "Epische Funde: 3", "Beste Gegenstandsstufe: 38.5", "Letzte Sitzung",
                     "Stufe 33 → 34", "Episch: Klinge der Probe"):
            self.assertIn(part, text)

    def test_details_without_stats(self):
        put(self, {"R-Alt": {"name": "Alt", "realm": "R", "level": 5, "last": 1}})
        rc, text = self.run_cli("Alt")
        self.assertEqual(rc, 0)
        self.assertNotIn("Letzte Sitzung", text)
        self.assertNotIn("Spielzeit", text)

    def test_sample_file_has_stats(self):
        sample = ROOT / "tests" / "data" / "sample-WFACompanion.lua"
        write(self.wtf / "Account" / "KONTO" / "SavedVariables" / "WFACompanion.lua", sample.read_text("utf-8"))
        chars = A.characters(self.wtf)
        with_stats = [c for c in chars if c.sessions and c.stats.sessions]
        self.assertGreaterEqual(len(with_stats), 2)
        for c in with_stats:
            self.assertTrue(A.highlights(c.sessions[0], c))
            self.assertGreater(c.played_total, 0)
        self.assertTrue(any(c.portrait_shot for c in chars))



class StorageTests(unittest.TestCase):
    def test_bags_bank_and_account(self):
        raw = {"at": 1.0e9, "slots": 16, "used": 3, "money": 5, "items": [
            {"id": 1, "name": "Stoff", "count": 20, "quality": 1}, {"id": 2, "name": "Schwert", "quality": 4, "bonus": "12:3", "ench": 9},
            {"id": "x"}, {"name": "ohne Nummer"}, 7]}
        db = A.C.CompanionDB(characters={"R-A": {"name": "A", "bags": raw, "bank": "kaputt", "gear": [
            {"slot": 1, "id": 5, "bonus": "1;rm", "icon": 7}]}}, account_banks=[raw, {}])
        c = A.characters(db)[0]
        self.assertEqual([(i.item_id, i.count, i.bonus) for i in c.bags.items], [(2, 1, "12:3"), (1, 20, "")])
        self.assertIsNone(c.bank)
        self.assertEqual((c.gear[0].bonus, c.gear[0].icon), ("", 7))
        self.assertEqual([b.money for b in A.account_banks(db)], [5])


if __name__ == "__main__":
    unittest.main()
