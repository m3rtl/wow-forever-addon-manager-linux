"""Forever Peril: Generatoren, Kampfmodell, Manager-Seite und (mit lupa) das Addon selbst."""
import contextlib
import io
import json
import types
import unittest
from pathlib import Path

from helpers import ROOT, OfflineCase, write

import sys  # noqa: E402

sys.path.insert(0, str(ROOT / "tools" / "peril"))

import combatlog  # noqa: E402
import deathlog_agg  # noqa: E402
import gen  # noqa: E402
import sqldump  # noqa: E402
import wfa_peril  # noqa: E402
from test_companion_lua import HAVE_LUPA, LUA_DIR, lupa_rt  # noqa: E402

ADDON = ROOT / "addons" / "ForeverPeril"


class TestData(OfflineCase):
    def test_shipped_tables(self):
        data = wfa_peril.load_data()
        self.assertGreater(len(data["mobs"]), 3000)
        self.assertEqual(len(data["refHp"]), 63)
        hogger = data["mobs"][448]
        self.assertEqual((hogger[0], hogger[8]), (11, 1))
        self.assertEqual(data["names"][448], "Hogger")
        self.assertTrue(data["quests"])
        self.assertGreater(sum(data["byLevel"][448].values()), 1000)
        self.assertEqual(sum(data["byLevel"][448].values()), hogger[13])
        self.assertTrue(all(z in wfa_peril.ZONES for z in data["zones"]))

    def test_licence_and_toc(self):
        self.assertIn("GNU GENERAL PUBLIC LICENSE", (ADDON / "LICENSE").read_text("utf-8"))
        toc = (ADDON / "ForeverPeril.toc").read_text("utf-8")
        self.assertIn("## Interface: 16001", toc)
        self.assertNotIn("Names.lua", toc)          # Namen braucht nur der Manager
        for line in toc.splitlines():
            if line.endswith(".lua"):
                self.assertTrue((ADDON / line).is_file(), line)

    def test_sql_reader(self):
        dump = write(self.tmp / "x.sql", "CREATE TABLE `t` (\n  `a` int,\n  `b` text,\n  KEY (`a`)\n) X;\n"
                     "INSERT INTO `t` VALUES (1,'O\\'Brien (x), y'),(2,NULL);\nINSERT INTO `u` VALUES (3);\n")
        self.assertEqual(sqldump.tables(dump, ["t"])["t"], [{"a": 1, "b": "O'Brien (x), y"}, {"a": 2, "b": None}])
        with self.assertRaises(ValueError):
            sqldump.tables(dump, ["fehlt"])

    def test_deathlog_drops_names_and_splits_stably(self):
        rows = {"Name%d" % i: {"source_id": 5, "level": 10, "class_id": 1, "map_id": 1429} for i in range(100)}
        rows["env"] = {"source_id": -1, "level": 10, "class_id": 1}
        f = write(self.tmp / "db_vanilla.json", json.dumps(rows))
        dev, test = deathlog_agg.aggregate([f], 30)
        self.assertEqual(dev[(5, 10, 1, 1429)] + test[(5, 10, 1, 1429)], 100)
        self.assertEqual(deathlog_agg.aggregate([f], 30), (dev, test))
        deathlog_agg.save(dev, self.tmp / "dev.json")
        self.assertNotIn("Name", (self.tmp / "dev.json").read_text())
        self.assertEqual(deathlog_agg.load(self.tmp / "dev.json"), dev)

    def test_quantile(self):
        self.assertEqual(gen.quantile({3: 1, 5: 2, 9: 1}, 0.75), 5)
        self.assertEqual(gen.quantile(None, 0.75), 0)


class TestModel(OfflineCase):
    def setUp(self):
        super().setUp()
        self.data = wfa_peril.load_data()

    def assess(self, stats, cid, n=1, group=1):
        m = wfa_peril.mob(self.data, self.data["mobs"][cid])
        return wfa_peril.assess(wfa_peril.player(self.data, stats), [m] * n, group)

    def test_more_danger_with_more_enemies_less_with_group_and_potion(self):
        stats = {"class": 1, "level": 11}
        one = self.assess(stats, 448)
        self.assertGreater(self.assess(stats, 448, n=2)["ratio"], one["ratio"])
        self.assertLess(self.assess(stats, 448, group=3)["ratio"], one["ratio"])
        self.assertLess(self.assess(dict(stats, potion=300), 448)["ratio"], one["ratio"])
        self.assertLess(self.assess(dict(stats, level=20), 448)["level"], one["level"])

    def test_history_fades(self):
        self.assertGreater(wfa_peril.history(1000, 11, 11), 0)
        self.assertEqual(wfa_peril.history(1000, 11, 30), 0)

    def test_lists(self):
        stats = {"class": 8, "level": 12}
        rows = wfa_peril.danger_list(self.data, stats, limit=10)
        self.assertEqual(len(rows), 10)
        self.assertTrue(all((r["deaths_here"] or 9 <= r["hi"] <= 17) and r["hi"] - r["lo"] <= 5 and r["rank"] != 3
                            for r in rows))
        zones = wfa_peril.zone_list(self.data, stats)
        self.assertTrue(zones)
        quests = wfa_peril.quest_list(self.data, stats)
        for q in quests:
            if q["safe_from"] is not None:
                self.assertGreater(q["safe_from"], 12)
                self.assertGreater(q["level"], 2)

    def test_parse_character(self):
        self.assertEqual(wfa_peril.parse_character("Magier:23"), {"class": 8, "level": 23})
        self.assertEqual(wfa_peril.parse_character("mage:23"), {"class": 8, "level": 23})
        for bad in ("mage", "mage:99", "bard:3"):
            with self.assertRaises(wfa_peril.PerilError):
                wfa_peril.parse_character(bad)


class TestManager(OfflineCase):
    def mgr(self):
        addons = self.tmp / "wow" / "Interface" / "AddOns"
        addons.mkdir(parents=True)
        paths = types.SimpleNamespace(config_dir=self.tmp / "cfg", data_dir=self.tmp / "data")
        return types.SimpleNamespace(addons_dir=str(addons), paths=paths, wtf_dir=lambda: self.tmp / "wow" / "WTF")

    def test_install_update_remove(self):
        mgr = self.mgr()
        folder = wfa_peril.install(mgr)
        self.assertEqual(wfa_peril.installed_version(mgr.addons_dir), wfa_peril.bundled_version())
        self.assertTrue(wfa_peril.enabled(mgr))
        self.assertFalse(wfa_peril.update_if_needed(mgr))
        toc = folder / "ForeverPeril.toc"
        toc.write_text(toc.read_text().replace("## Version: 1.0.0", "## Version: 0.9"))
        self.assertTrue(wfa_peril.update_if_needed(mgr))
        self.assertTrue(wfa_peril.remove(mgr))
        self.assertFalse(folder.exists())
        self.assertFalse(wfa_peril.enabled(mgr))
        self.assertFalse(wfa_peril.remove(mgr))

    def test_characters_and_cli(self):
        mgr = self.mgr()
        write(self.tmp / "wow" / "WTF" / "Account" / "A" / "SavedVariables" / "ForeverPeril.lua",
              'ForeverPerilDB = { ["format"] = 1, ["chars"] = { ["Testa-Realm"] = { ["name"] = "Testa", '
              '["class"] = 8, ["level"] = 12, ["hp"] = 260, ["time"] = 1800000000 }, ["x"] = { ["level"] = 3 } } }\n')
        chars = wfa_peril.characters(mgr.wtf_dir())
        self.assertEqual([(c["name"], c["level"], c["hp"]) for c in chars], [("Testa", 12, 260)])
        for what in ("list", "status", "rogue:30", "install", "remove"):
            out = []
            self.assertEqual(wfa_peril.cli_peril(mgr, what, out=out.append), 0, what)
            self.assertTrue(out)
        with contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(wfa_peril.cli_peril(mgr, "unsinn", out=lambda _s: None), 1)


class AddonRun:
    def __init__(self, pre="", locale="deDE", class_id=1, level=11):
        self.lua = lupa_rt.LuaRuntime(unpack_returned_tuples=True)
        g = self.lua.globals()
        g.WFA_TEST_DIR = str(LUA_DIR)
        load = self.lua.eval("function(p) return dofile(p) end")
        g.mock = load(str(LUA_DIR / "wowmock.lua"))
        g.peril = load(str(LUA_DIR / "perilmock.lua"))
        self.run("mock.locale = '%s'; peril.classId = %d; mock.player.level = %d" % (locale, class_id, level))
        self.run(pre)
        self.ns = g.peril.load(str(ADDON))
        g.ns = self.ns

    def run(self, code):
        return self.lua.execute(code)

    def ev(self, expr):
        return self.lua.eval(expr)

    def target(self, cid, level, cls="normal", extra=""):
        self.run("peril.units.target = { id = %d, level = %d, class = '%s', name = 'X' %s }" % (cid, level, cls, extra))
        self.run("mock.fire('PLAYER_TARGET_CHANGED')")


@unittest.skipUnless(HAVE_LUPA, "lupa nicht installiert")
class TestAddon(unittest.TestCase):
    def test_lua_and_python_model_agree(self):
        a = AddonRun()
        data = wfa_peril.load_data()
        ids = sorted(data["mobs"])[::37]
        stats = [{"class": c, "level": lv} for c in wfa_peril.CLASSES for lv in (1, 14, 37, 60)]
        stats.append({"class": 1, "level": 20, "hp": 900, "armor": 800, "dmgMin": 30, "dmgMax": 50, "speed": 2.8,
                      "dodge": 7, "parry": 5, "block": 5, "potion": 160, "stone": 250, "factor": 1.3})
        check = a.ev("""function(s, id, level, n, group)
            local M = ns.Model
            local p = M.player(ns, s)
            local list = {}
            for i = 1, n do list[i] = M.mob(ns, ns.mobs[id], level) end
            local r = M.assess(p, list, group)
            return r.ratio, r.rank, r.level, r.lowered
        end""")
        n = 0
        for i, cid in enumerate(ids):
            s = stats[i % len(stats)]
            count, group = 1 + i % 3, 1 + i % 4
            level = data["mobs"][cid][1] + (i % 5 == 0) * 4
            p = wfa_peril.player(data, s)
            want = wfa_peril.assess(p, [wfa_peril.mob(data, data["mobs"][cid], level)] * count, group)
            ratio, rank, lvl, lowered = check(a.lua.table_from(s), cid, level, count, group)
            self.assertAlmostEqual(ratio, want["ratio"], places=6, msg=(cid, s))
            self.assertAlmostEqual(rank, want["rank"], places=6)
            self.assertEqual(lvl, want["level"], (cid, s))
            self.assertEqual(lowered, want["lowered"])
            n += 1
        self.assertGreater(n, 100)

    def test_target_display_and_tooltip(self):
        a = AddonRun()
        a.target(448, 11, "elite")
        head = a.ev("ForeverPerilFrame and ForeverPerilFrame._shown")
        self.assertTrue(head)
        text = a.run("local r = ns.Core.evaluate('target'); local h, _, l = ns.UI.text(r); "
                     "return h .. '|' .. table.concat(l, '|')")
        self.assertIn("Gefahr:", text)
        self.assertIn("Schätzung", text)
        self.assertIn("Elite", text)
        self.assertNotIn("%", text)
        a.run("peril.units.mouseover = peril.units.target; GameTooltip.GetUnit = function() return 'X', 'mouseover' end;"
              "peril.tooltipCall(GameTooltip)")
        self.assertIn("Forever Peril", a.ev("GameTooltip._lines[#GameTooltip._lines]"))

    def test_unknown_skull_player_and_friendly(self):
        a = AddonRun(locale="enUS")
        kind = "local r = ns.Core.evaluate('target'); return r and r.kind"
        a.target(999999, 11)
        self.assertEqual(a.run(kind), "unknown")
        self.assertIn("no estimate", a.run("return (ns.UI.text(ns.Core.evaluate('target')))"))
        a.target(448, 11, "normal")          # in der Tabelle Elite, im Spiel nicht: nicht raten
        self.assertEqual(a.run(kind), "unknown")
        a.target(448, -1, "elite")
        self.assertEqual(a.run(kind), "skull")
        a.target(448, 11, "elite", ", player = true")
        self.assertEqual(a.run(kind), "player")
        a.target(448, 11, "elite", ", hostile = false")
        self.assertIsNone(a.run(kind))
        a.target(448, 11, "elite", ", guid = peril.secret")
        self.assertEqual(a.run(kind), "secret")

    def test_secret_stats_use_last_reading(self):
        a = AddonRun()
        self.assertEqual(a.ev("ForeverPerilCharDB.stats.hp"), 1200)
        a.run("peril.secretStats = true; mock.combat = true")
        a.target(448, 11, "elite")
        self.assertEqual(a.run("return ns.Core.evaluate('target').stats.hp"), 1200)
        self.assertIn("außerhalb", a.run("local _, _, l = ns.UI.text(ns.Core.evaluate('target')); "
                                         "return table.concat(l, ' ')"))
        fresh = AddonRun(pre="peril.secretStats = true")
        fresh.target(448, 11, "elite")
        self.assertIn("Durchschnitt", fresh.run("local _, _, l = ns.UI.text(ns.Core.evaluate('target')); "
                                                "return table.concat(l, ' ')"))

    def test_attackers_potions_and_saved_character(self):
        a = AddonRun(pre="peril.items[858] = 2")
        self.assertEqual(a.ev("ForeverPerilCharDB.stats.potion"), 160)
        self.assertEqual(a.ev("ForeverPerilDB.chars['Testa-Testrealm'].level"), 11)
        a.target(448, 11, "elite")
        a.run("mock.combat = true; peril.units.nameplate1 = { id = 38, level = 3, name = 'Y', threat = 3 };"
              "peril.units.nameplate2 = { id = 38, level = 3, name = 'Z', spawn = 'z' }")
        self.assertEqual(a.run("return ns.Core.evaluate('target').count"), 2)

    def test_old_learned_factor_is_ignored(self):
        data = wfa_peril.load_data()
        stats = {"class": 1, "level": 11}
        self.assertEqual(wfa_peril.player(data, dict(stats, factor=2.5)), wfa_peril.player(data, stats))
        old = "ForeverPerilCharDB = { factor = 2.5, fights = 30, stats = { level = 11, factor = 2.5 } }"
        a, b = AddonRun(pre=old), AddonRun()
        ratio = "ns.Core.evaluate('target').result.ratio"
        for run in (a, b):
            run.target(448, 11, "elite")
        self.assertEqual(a.ev(ratio), b.ev(ratio))
        # ein eigener Kampf aendert die Einschaetzung nicht mehr
        b.run("mock.combat = true; mock.fire('PLAYER_REGEN_DISABLED'); mock.advance(4); peril.units.target.dead = true;"
              "mock.combat = false; mock.fire('PLAYER_REGEN_ENABLED')")
        self.assertIsNone(b.ev("ForeverPerilCharDB.factor"))
        a.run("SlashCmdList.FOREVERPERIL('quests')")
        self.assertNotIn("angepasst", a.ev("mock.printedText()"))
        a = AddonRun()
        a.target(38, 3)
        a.run("mock.combat = true; mock.fire('PLAYER_REGEN_DISABLED'); mock.advance(4); peril.units.target.dead = true;"
              "mock.combat = false; mock.fire('PLAYER_REGEN_ENABLED')")
    def test_quests_and_commands(self):
        data = wfa_peril.load_data()
        qid = next(q for q, row in sorted(data["quests"].items()) if 10 <= row[1] <= 12)
        a = AddonRun(pre="peril.quests = { { questID = %d, title = 'Auftrag' }, { isHeader = true } }" % qid)
        a.run("SlashCmdList.FOREVERPERIL('quests')")
        self.assertIn("Auftrag", a.ev("mock.printedText()"))
        for cmd in ("", "", "lock", "lock", "reset", "hilfe"):
            a.run("SlashCmdList.FOREVERPERIL('%s')" % cmd)

    def test_both_languages_complete(self):
        a = AddonRun()
        self.assertEqual(a.run("local miss = {} for k in pairs(ns.LOCALES.en) do if not ns.LOCALES.de[k] then "
                               "miss[#miss + 1] = k end end for k in pairs(ns.LOCALES.de) do if not ns.LOCALES.en[k] "
                               "then miss[#miss + 1] = k end end return table.concat(miss, ',')"), "")


# ---------------------------------------------------------------- Befunde der Gegenpruefung

LEVEL = "return ns.Core.evaluate('target').level"
HEAD = "return (ns.UI.text(ns.Core.evaluate('target')))"
PARTY = "".join("peril.units.party%d = { name = 'P%d' };" % (i, i) for i in range(1, 5))


def named(data, name):
    return next(c for c, n in data["names"].items() if n == name and c in data["mobs"])


class TestFindings(OfflineCase):
    def setUp(self):
        super().setUp()
        self.data = wfa_peril.load_data()

    def assess(self, cid, level, cls=8, group=1):
        m = wfa_peril.mob(self.data, self.data["mobs"][cid])
        return wfa_peril.assess(wfa_peril.player(self.data, {"class": cls, "level": level}), [m], group)

    def mgr(self):
        return TestManager.mgr(self)

    def foreign(self, mgr, toc="## Title: Anderes\n## Version: 9.0\n"):
        folder = Path(mgr.addons_dir) / "ForeverPeril"
        write(folder / "ForeverPeril.toc", toc)
        write(folder / "eigenes.lua", "-- meins")
        return folder

    def trashed(self):
        return list((self.tmp / "data" / "trash").rglob("eigenes.lua"))

    def test_s1_foreign_folder_stays_without_consent(self):
        mgr = self.mgr()
        folder = self.foreign(mgr)
        for fn in (wfa_peril.install, wfa_peril.remove):
            with self.assertRaises(wfa_peril.ForeignFolder):
                fn(mgr)
        with contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(wfa_peril.cli_peril(mgr, "install", out=lambda _s: None), 1)
        wfa_peril._set_enabled(mgr, True)
        self.assertFalse(wfa_peril.update_if_needed(mgr))
        self.assertTrue((folder / "eigenes.lua").is_file())
        wfa_peril.install(mgr, replace_foreign=True)
        self.assertEqual(wfa_peril.state(mgr.addons_dir), "same")
        self.assertEqual(len(self.trashed()), 1)
        self.assertEqual(self.trashed()[0].read_text(), "-- meins")

    def test_s1_own_copy_is_backed_up_and_never_downgraded(self):
        mgr = self.mgr()
        folder = wfa_peril.install(mgr)
        toc = folder / "ForeverPeril.toc"
        original = toc.read_text()
        toc.write_text(original.replace("## Version: 1.0.0", "## Version: 0.9"))
        write(folder / "eigenes.lua", "-- meins")
        self.assertTrue(wfa_peril.update_if_needed(mgr))
        self.assertEqual(len(self.trashed()), 1)
        toc.write_text(original.replace("## Version: 1.0.0", "## Version: 7.0"))
        self.assertEqual(wfa_peril.state(mgr.addons_dir), "newer")
        self.assertFalse(wfa_peril.update_if_needed(mgr))
        with self.assertRaises(wfa_peril.PerilError):
            wfa_peril.install(mgr)
        self.assertIn("7.0", toc.read_text())
        write(folder / "eigenes.lua", "-- meins")
        self.assertTrue(wfa_peril.remove(mgr))
        self.assertEqual(len(self.trashed()), 2)

    def test_s2_group_lowers_at_most_one_step(self):
        hogger = named(self.data, "Hogger")
        solo = self.assess(hogger, 9)
        group = self.assess(hogger, 9, group=5)
        self.assertEqual(solo["level"], 4)
        self.assertEqual((group["level"], group["lowered"]), (3, True))
        for cid in sorted(self.data["mobs"])[::11]:
            for level in (10, 30, 60):
                one, five = self.assess(cid, level), self.assess(cid, level, group=5)
                self.assertGreaterEqual(five["level"], one["level"] - 1, cid)
                self.assertLessEqual(five["level"], one["level"], cid)

    def test_m3_deathlog_counts_each_death_once(self):
        rec = {"source_id": 5, "level": 10, "class_id": 1, "map_id": 1429, "map_pos": "1,2"}
        rows = {}
        for i in range(60):       # gildenlos mit Zusatz und Ziffern, dazu unter dem Namen mit Gilde
            name = "N%s%s" % (chr(97 + i % 26), chr(97 + i // 26))
            rows["%sZusatz4711-2||10|%d|1|1429|" % (name, i)] = rec
            rows["%s|Gilde|10|%d|1|1429|" % (name, i)] = rec
        for i in range(10):       # gleiche Felder und Position, aber unverwandte Namen: zwei Tode
            rows["Anna||10|%d|1|1429|" % (100 + i)] = rec
            rows["Bert|Gilde|10|%d|1|1429|" % (100 + i)] = rec
        rows["Cleo|Gilde|10|200|1|1429|"] = rec      # Anfang gleich, aber nicht gildenlos kuerzer als das Gegenstueck
        rows["Cleopatra|Gilde|10|200|1|1429|"] = rec
        stats = {}
        f = write(self.tmp / "db_vanilla.json", json.dumps(rows))
        dev, test = deathlog_agg.aggregate([f], 30, stats)
        self.assertEqual(sum(dev.values()) + sum(test.values()), 60 + 20 + 2)
        self.assertEqual(stats["unrelated"], 11)
        self.assertEqual(deathlog_agg.merge_names([("Ab12", ""), ("Abcde", "g")]), [[0], [1]])
        self.assertEqual(deathlog_agg.merge_names([("Abcde99-1", ""), ("Abc", "g")]), [[0, 1]])

    def test_m4_wording_names_the_source(self):
        page = (ROOT / "docs" / "peril" / "index.html").read_text("utf-8")
        po = (ROOT / "assets" / "locale" / "en.po").read_text("utf-8")
        for text in (page, wfa_peril.deaths_note(), (ADDON / "Locale.lua").read_text("utf-8")):
            self.assertIn("aufgezeichnete Tode", text)
            self.assertIn("Classic-Hardcore-Aufzeichnungen", text)
            self.assertIn("Deathlog", text)
            self.assertNotIn("indestens", text)
        self.assertNotIn("insgesamt mindestens", po)

    def test_n2_doubtful_level_is_marked(self):
        cid = named(self.data, "Voidwalker Minion")
        self.assertTrue(self.data["mobs"][cid][12] & wfa_peril.LEVEL_DOUBT)
        self.assertFalse(self.data["mobs"][named(self.data, "Stitches")][12] & wfa_peril.LEVEL_DOUBT)
        row = next(r for r in wfa_peril.danger_list(self.data, {"class": 1, "level": 22}, limit=500)
                   if r["id"] == cid)
        self.assertTrue(row["doubt"])
        self.assertEqual(row["reasons"][0], "Stufe in den Daten unsicher")
        self.assertFalse(any("über dir" in t for t in row["reasons"]))

    def test_n3_unchanged_copy_needs_no_trash_set(self):
        mgr = self.mgr()
        folder = wfa_peril.install(mgr)
        sets = lambda: list((self.tmp / "data" / "trash").glob("*"))
        toc = folder / "ForeverPeril.toc"
        toc.write_text(toc.read_text().replace("## Version: 1.0.0", "## Version: 0.9"))
        wfa_peril.wfa_companion._atomic_write(folder / wfa_peril.MANIFEST, json.dumps(wfa_peril._hashes(folder)))
        self.assertFalse(wfa_peril.modified(mgr.addons_dir))      # aeltere Fassung, unveraendert
        self.assertTrue(wfa_peril.update_if_needed(mgr))
        wfa_peril.install(mgr)
        self.assertEqual(sets(), [])
        write(folder / "eigenes.lua", "-- meins")
        self.assertTrue(wfa_peril.modified(mgr.addons_dir))
        out = []
        self.assertEqual(wfa_peril.cli_peril(mgr, "install", out=out.append), 0)
        self.assertIn(wfa_peril.restore_hint(), out)
        self.assertEqual(len(sets()), 1)
        # der beschriebene Weg: erst entfernen, dann zuruecklegen
        import wfa_cleanup
        self.assertTrue(wfa_peril.remove(mgr))
        self.assertEqual(len(sets()), 1)
        self.assertEqual(wfa_cleanup.restore_set(sets()[0]), [])
        self.assertEqual((folder / "eigenes.lua").read_text(), "-- meins")

    def test_m5_list_sorted_by_deaths_on_this_level(self):
        stats = {"class": 8, "level": 22}
        rows = wfa_peril.danger_list(self.data, stats, limit=40)
        self.assertEqual([r["deaths_here"] for r in rows], sorted((r["deaths_here"] for r in rows), reverse=True))
        self.assertEqual(rows[0]["deaths_here"], wfa_peril.deaths_at(self.data, rows[0]["id"], 22))
        by_danger = wfa_peril.danger_list(self.data, stats, limit=40, sort="danger")
        self.assertEqual([r["level"] for r in by_danger], sorted((r["level"] for r in by_danger), reverse=True))
        out = []
        self.assertEqual(wfa_peril.cli_peril(self.mgr(), "mage:22:gefahr", out=out.append), 0)
        self.assertIn(by_danger[0]["name"], out[2])
        out2 = []
        self.assertEqual(wfa_peril.cli_peril(self.mgr_again(), "mage:22", out=out2.append), 0)
        self.assertIn(rows[0]["name"], out2[2])
        self.assertIn(wfa_peril.deaths_note(), out2)

    def mgr_again(self):
        return types.SimpleNamespace(wtf_dir=lambda: None, addons_dir=None)

    def test_m7_zones_show_elites(self):
        zones = wfa_peril.zone_list(self.data, {"class": 8, "level": 10})
        self.assertTrue(any(z["elites"] for z in zones))
        for z in zones:
            self.assertLessEqual(z["elites_risky"], z["elites"])
        elwynn = next(z for z in zones if z["area"] == 1429)
        self.assertGreaterEqual(elwynn["elites_risky"], 1)       # Hogger

    def test_m8_floors(self):
        seen = set()
        for cid, row in self.data["mobs"].items():
            m = wfa_peril.mob(self.data, row)
            for offset in (0, 3, 5):
                level = row[1] - offset
                if not 1 <= level <= 60:
                    continue
                res = wfa_peril.assess(wfa_peril.player(self.data, {"class": 1, "level": level, "potion": 9999,
                                                                    "hp": 10 ** 7}), [m])
                want = 1 if offset == 0 else 2 if offset == 3 else 3
                if row[8] in (1, 2, 3):
                    want = 3
                if row[13] >= wfa_peril.MANY_DEATHS and wfa_peril.history(row[13], row[14], level) > 0:
                    want = max(want, 2)
                    seen.add("deaths")
                self.assertGreaterEqual(res["level"], want, (cid, offset))
        self.assertIn("deaths", seen)

    def test_k1_restart_hint_only_for_new_folder(self):
        mgr = self.mgr()
        first, second = [], []
        wfa_peril.cli_peril(mgr, "install", out=first.append)
        wfa_peril.cli_peril(mgr, "install", out=second.append)
        self.assertIn(wfa_peril.restart_hint(), first)
        self.assertNotIn(wfa_peril.restart_hint(), second)

    def test_k2_scripted_bosses_never_below_high(self):
        bosses = [c for c, r in self.data["mobs"].items() if r[12] & wfa_peril.UNKNOWN]
        self.assertGreater(len(bosses), 50)
        self.assertIn(named(self.data, "Mr. Smite"), bosses)
        for cid in bosses:
            self.assertGreaterEqual(self.assess(cid, 60, cls=1, group=5)["level"], 3, cid)
        m = wfa_peril.mob(self.data, self.data["mobs"][named(self.data, "Mr. Smite")])
        self.assertEqual(wfa_peril.reasons(wfa_peril.player(self.data, {"class": 1, "level": 60}), m)[0],
                         "Fähigkeiten unbekannt")

    def test_reported_cases(self):
        for name, level in (("Hogger", 9), ("Son of Arugal", 22), ("Mor'Ladim", 32)):
            cid = named(self.data, name)
            self.assertGreaterEqual(self.assess(cid, level)["level"], 3, name)
            self.assertGreaterEqual(self.assess(cid, level, group=5)["level"], 3, name)


@unittest.skipUnless(HAVE_LUPA, "lupa nicht installiert")
class TestAddonFindings(unittest.TestCase):
    def test_s2_only_members_on_the_same_enemy_count(self):
        a = AddonRun(class_id=8, level=9, pre=PARTY + "peril.stats.hp = 220; peril.stats.armor = 60")
        a.target(448, 11, "elite")
        a.run("mock.combat = true")
        solo = a.run(LEVEL)
        self.assertEqual(solo, 4)
        self.assertNotIn("Gruppe", a.run(HEAD))
        a.run("for i = 1, 4 do peril.units['party' .. i].fights = { nameplate9 = true } end")
        self.assertEqual(a.run(LEVEL), solo)             # anderer Gegner
        a.run("for i = 1, 4 do peril.units['party' .. i].fights = { target = true } end")
        self.assertEqual(a.run(LEVEL), solo - 1)
        self.assertIn("Gefahr: hoch in der Gruppe (", a.run(HEAD))

    def test_m1_full_health_next_to_level(self):
        for locale, text in (("deDE", "volles Leben"), ("enUS", "full health")):
            a = AddonRun(locale=locale)
            a.target(448, 11, "elite")
            self.assertIn(text, a.run(HEAD))
            a.run("peril.units.mouseover = peril.units.target; GameTooltip.GetUnit = function() return 'X', "
                  "'mouseover' end; peril.tooltipCall(GameTooltip)")
            self.assertIn(text, a.ev("GameTooltip._lines[#GameTooltip._lines]"))

    def test_k2_hint_is_never_cut_off(self):
        data = wfa_peril.load_data()
        cid = named(data, "Mr. Smite")
        a = AddonRun()
        a.target(cid, data["mobs"][cid][1], "elite")
        self.assertIn("Fähigkeiten unbekannt", a.run("local _, _, l = ns.UI.text(ns.Core.evaluate('target')); "
                                                     "return l[1]"))

    def test_m6_secret_values_are_checked_first(self):
        a = AddonRun()
        for code in ("return peril.secret + 1", "return peril.secret < 1", "return peril.secret .. ''"):
            with self.assertRaises(lupa_rt.LuaError):
                a.run(code)
        for field in ("level", "name", "guid", "class", "dead", "hostile", "threat"):
            a.target(448, 11, "elite", ", %s = peril.secret" % field)
            a.run("mock.combat = true; peril.units.nameplate1 = peril.units.target; ns.Core.evaluate('target');"
                  "ns.UI.update(); mock.combat = false")
        a.run("peril.secretStats = true; ns.Core.readStats(); ns.Core.quests()")
        # "== nil" laesst sich im Nachbau nicht abfangen: im Quelltext steht die Geheim-Pruefung zuerst
        body = (ADDON / "Core.lua").read_text("utf-8").split("local function safe(v)")[1].split("\nend")[0]
        self.assertIn("isSecret(v)", body)
        self.assertNotIn("== nil", body)


class TestWebPage(OfflineCase):
    def test_page_is_selfcontained(self):
        page = (ROOT / "docs" / "peril" / "index.html").read_text("utf-8")
        self.assertNotIn("/*DATA*/", page)
        for banned in ("http://", "https://", "<link", "src=", "fetch(", "localStorage"):
            self.assertNotIn(banned, page)
        self.assertIn("GPL-3.0", page)
        self.assertTrue((ROOT / "docs" / "peril" / "LICENSE").is_file())


class TestCombatLog(OfflineCase):
    """Kuenstliche Zeilen: dienen nur der Fehlersuche, nicht als Messung."""
    ME, MOB = 'Player-1-1,"Ich-Realm",0x511,0x0', 'Creature-0-1-0-1-38-0001,"Dieb",0xa48,0x0'

    def test_fights_and_comparison(self):
        adv = "Player-1-1,0000,90,100,0,0,0,0,0,100,100,0,-8900.50,-150.25,1429,3.1415,70"
        lines = [
            "12/29 10:00:00.000  SWING_DAMAGE,%s,%s,12,12,-1,1,0,0,0,nil,nil,nil" % (self.ME, self.MOB),
            "12/29 10:00:01.000  SWING_DAMAGE,%s,%s,%s,7,7,-1,1,0,0,0,nil,nil,nil" % (self.MOB, self.ME, adv),
            "12/29 10:00:02.000  SPELL_DAMAGE,%s,%s,1,\"Biss, scharf\",0x1,5,5,-1,1,0,0,0,nil,nil,nil"
            % (self.MOB, self.ME),
            "12/29 10:00:06.000  UNIT_DIED,0000000000000000,nil,0x80000000,0x80000000,%s" % self.MOB,
            "kaputt",
        ]
        found = combatlog.fights(lines)
        self.assertEqual([(f["seconds"], f["taken"], f["died"], list(f["mobs"].values())) for f in found],
                         [(6.0, 12, False, [38])])
        _rows, s = combatlog.compare(wfa_peril.load_data(), {"class": 1, "level": 3}, found)
        self.assertEqual(s["known"], 1)
        self.assertIsNotNone(s["seconds_error"])


if __name__ == "__main__":
    unittest.main()
