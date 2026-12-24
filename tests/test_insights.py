"""Auswertungen zu den Charakteren: Reihenfolge, Tipps, Aufgaben, Tempo, Suche (ohne GUI und ohne Netz)."""
import time
import unittest

import helpers  # noqa: F401  (legt das Projekt in sys.path)
import wfa_arsenal as A
import wfa_i18n
import wfa_insights as N


def char(name, **kw):
    kw.setdefault("level", 30)
    kw.setdefault("class_file", "MAGE")
    return A.Character(key="-" + name, name=name, **kw)


def gear(ilvl=30, slots=(1, 2, 3, 5, 6, 7, 8, 9, 10, 11, 12, 15, 16, 18), **kw):
    return [A.GearItem(s, "Teil %d" % s, 100 + s, ilvl, 2, **kw) for s in slots]


def prof(name, line, rank, top, kind="primary"):
    return A.Profession(name, line, rank, top, kind)


def ids(c, *others):
    return {t.id for t in N.advise(c, [c, *others])}


class Base(unittest.TestCase):
    def setUp(self):
        wfa_i18n.setup("de")


class OrderTests(Base):
    def setUp(self):
        super().setUp()
        self.chars = [char("Zoe", last=30, level=10, money=5), char("anna", last=20, level=60, money=1), char("Mia", last=10, level=40, money=9)]

    def names(self, settings, hidden=False):
        return [c.name for c in N.arrange(self.chars, settings, hidden)]

    def test_modes(self):
        self.assertEqual(self.names({}), ["Zoe", "anna", "Mia"])
        self.assertEqual(self.names({"sort": "level"}), ["anna", "Mia", "Zoe"])
        self.assertEqual(self.names({"sort": "name"}), ["anna", "Mia", "Zoe"])
        self.assertEqual(self.names({"sort": "money"}), ["Mia", "Zoe", "anna"])
        for mode, _title in N.SORTS:
            self.assertEqual(len(self.names({"sort": mode})), 3)

    def test_manual_new_characters_last_and_hidden(self):
        s = {"sort": "manual", "order": ["-Mia", "-Zoe", "-Weg"], "hidden": ["-Zoe"]}
        self.assertEqual(self.names(s), ["Mia", "anna"])
        self.assertEqual(self.names(s, True), ["Mia", "Zoe", "anna"])

    def test_broken_settings(self):
        for bad in ({"sort": 5}, {"sort": ["x"] and "quatsch"}, {"order": "abc", "hidden": 3, "sort": "manual"}, {"order": [1, None, {}], "sort": "manual"}):
            self.assertEqual(len(self.names(bad)), 3)
        self.assertEqual(N.todos({"todos": ["x"]}, "a"), [])
        self.assertEqual(N.todos({"todos": {"a": [1, "b", "b"]}}, "a"), ["b"])

    def test_move_and_merge(self):
        self.assertEqual(N.move(["a", "b", "c"], "c", 0), ["c", "a", "b"])
        self.assertEqual(N.move(["a", "b", "c"], "a", 99), ["b", "c", "a"])
        self.assertEqual(N.move(["a"], "x", 0), ["a"])
        self.assertEqual(N.merge_order(["c", "a"], ["a", "h", "c"]), ["c", "a", "h"])      # Ausgeblendetes bleibt hinter „a“
        self.assertEqual(N.merge_order(["a"], ["h", "a"]), ["h", "a"])


class TipTests(Base):
    def test_no_data_no_tips(self):
        self.assertEqual(N.advise(char("Neu")), [])

    def test_gear(self):
        c = char("A", gear=gear(), ilvl=30, ilvl_max=30.1)
        self.assertEqual(ids(c), {"nobags"})
        c.ilvl_max = 31
        self.assertIn("better", ids(c))
        c.gear[0].ilvl = 18
        self.assertEqual([g.slot for g in N.weak_gear(c)], [1])
        c.gear = [g for g in c.gear if g.slot != 15]
        self.assertEqual(N.empty_slots(c), [15])
        c.level = 5                                  # auf niedriger Stufe ist ein fehlender Umhang normal
        self.assertEqual(N.empty_slots(c), [])

    def test_shirt_and_relic_do_not_count(self):
        c = char("D", class_file="DRUID", level=60, gear=gear(60) + [A.GearItem(4, "Hemd", 1, 1)])
        next(g for g in c.gear if g.slot == 18).ilvl = 16
        self.assertEqual(N.weak_gear(c), [])

    def test_enchants_need_data_and_name_helper(self):
        c = char("A", level=60, gear=gear(60))
        self.assertNotIn("enchant", ids(c))          # alte Daten ohne Verzauberungen: kein geratener Tipp
        c.gear = gear(60, icon=5)
        tip = next(t for t in N.advise(c, [c, char("Vera", professions=[prof("Verzauberkunst", 333, 200, 225)])]) if t.id == "enchant")
        self.assertIn("Vera", tip.text)
        self.assertIn("Waffenhand", tip.text)

    def test_professions(self):
        c = char("A", professions=[prof("Bergbau", 186, 150, 150), prof("Mining", 0, 300, 300), prof("Angeln", 356, 70, 75, "secondary")])
        got = ids(c)
        self.assertIn("cap186", got)
        self.assertIn("near356", got)
        self.assertNotIn("freeprof", got)
        c.professions = [prof("Kräuterkunde", 182, 20, 75)]
        self.assertIn("fehlt noch auf dem Konto", next(t.text for t in N.advise(c) if t.id == "freeprof"))
        other = char("B", professions=[prof("Alchemie", 171, 1, 75)])
        self.assertNotIn("fehlt noch", next(t.text for t in N.advise(c, [c, other]) if t.id == "freeprof"))

    def test_bags_materials_and_faction(self):
        box = A.Storage(1, 20, 18, [A.BagItem(2447, "Friedensblume", 25), A.BagItem(9, "Müll", 3, 0)])
        c = char("A", bags=box, faction="Horde")
        alch = char("Al", faction="Horde", professions=[prof("Alchemie", 171, 50, 75), prof("Kräuterkunde", 182, 50, 75)])
        self.assertTrue({"full", "junk", "nobank", "mats171"} <= ids(c, alch))
        alch.faction = "Alliance"
        self.assertNotIn("mats171", ids(c, alch))

    def test_cloth_for_first_aid_instead_of_tailor(self):
        c = char("A", bags=A.Storage(1, 50, 5, [A.BagItem(2592, "Wollstoff", 60)]), professions=[prof("Erste Hilfe", 129, 1, 75, "secondary")])
        tailor = char("T", professions=[prof("Schneiderei", 197, 50, 75)])
        self.assertIn("firstaid", ids(c, tailor))
        self.assertNotIn("mats197", ids(c, tailor))
        c.professions[0].rank = 75
        c.professions[0].max_rank = 300
        self.assertIn("mats197", ids(c, tailor))

    def test_sorted_and_dismissed(self):
        c = char("A", gear=gear(), ilvl=30, ilvl_max=35, professions=[prof("Bergbau", 186, 75, 75)])
        tips = N.advise(c, recs=[A.Recommendation("cf:1", "X", "", "class")])
        self.assertEqual([t.prio for t in tips], sorted(t.prio for t in tips))
        self.assertIn("addons", {t.id for t in tips})
        left = N.visible_tips(tips, {"tips_off": ["-A|better"]})
        self.assertEqual(len(left), len(tips) - 1)

    def test_todos(self):
        d = N.with_todos({}, "a", ["  Bank   leeren ", "Bank leeren", ""])
        self.assertEqual(d, {"a": ["Bank leeren"]})
        self.assertEqual(N.with_todos({"todos": d}, "a", []), {})


class AnalysisTests(Base):
    def sess(self, a, b, sec=3600, start=1000.0):
        return A.CharSession(start=start, seconds=sec, level_from=a, level_to=b)

    def test_repair_levels_only_when_sum_matches(self):
        c = char("A", level=23, sessions=[self.sess(23, 23), self.sess(21, 21), self.sess(20, 20)])
        c.stats.sessions, c.stats.levels = 3, 3
        N.repair_levels(c)
        self.assertEqual([(s.level_from, s.level_to) for s in c.sessions], [(23, 23), (21, 23), (20, 21)])
        c.sessions = [self.sess(23, 23), self.sess(20, 20)]
        c.stats.sessions, c.stats.levels = 2, 1               # zwei Aufstiege fehlen in der Summe: anderswo gespielt
        N.repair_levels(c)
        self.assertEqual(c.sessions[1].level_to, 20)

    def test_pace_and_forecast(self):
        c = char("A", level=23, sessions=[self.sess(21, 23, 7200)])
        self.assertEqual(N.pace(c), 3600)
        self.assertEqual(N.forecast(c), (30, 7 * 3600))
        c.level = 60
        self.assertIsNone(N.forecast(c))
        self.assertEqual(N.pace(char("B", sessions=[self.sess(5, 6)])), 0)

    def test_rates_and_weeks(self):
        c = char("A")
        self.assertEqual(N.rates(c), {})
        c.stats.seconds, c.stats.quests, c.stats.money_gained = 7200, 10, 5000
        self.assertEqual(N.rates(c), {"quests": 5, "money": 2500})
        now = time.time()
        c.sessions = [self.sess(1, 1, 600, now - 700), self.sess(1, 1, 60, now - 9 * 86400)]
        self.assertEqual(N.weeks([c], now), (600, 60))

    def test_find_items(self):
        c = char("A", gear=[A.GearItem(5, "Lederweste", 1, 5, 3)], bags=A.Storage(1, 9, 1, [A.BagItem(2, "Leichtes Leder", 20)]))
        bank = A.Storage(1, 9, 1, [A.BagItem(2, "Leichtes Leder", 5)])
        got = N.find_items([c], [bank], "LEDER")
        self.assertEqual([(f.place, f.count) for f in got], [("gear", 1), ("bags", 20), ("account", 5)])
        self.assertEqual(N.find_items([c], [bank], "gold"), [])

    def test_professions_overview(self):
        have, missing = N.professions_overview([char("A", professions=[prof("Bergbau", 186, 5, 75)]), char("B", professions=[prof("Mining", 0, 50, 75)])])
        self.assertEqual([[c.name for c, _p in who] for _l, _n, who in have], [["B", "A"]])
        self.assertEqual(len(missing), 8)

    def test_ago_and_summary(self):
        now = time.mktime((2026, 12, 24, 0, 30, 0, 0, 0, -1))
        self.assertEqual([N.ago(now - 60, now), N.ago(now - 3600, now), N.ago(now - 5 * 86400, now), N.ago(0)], ["heute", "gestern", "vor 5 Tagen", ""])
        text = N.summary_text(char("A", gear=gear(), professions=[prof("Bergbau", 186, 5, 75)]))
        self.assertIn("Bergbau 5/75", text)
        self.assertIn("Kopf: Teil 1 (30)", text)

    def test_small_money(self):
        self.assertEqual([A.fmt_money(7812), A.fmt_money(45), A.fmt_money(0)], ["78 Silber", "45 Kupfer", "0 Kupfer"])


if __name__ == "__main__":
    unittest.main()
