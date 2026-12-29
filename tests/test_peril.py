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
        self.assertEqual(rows, sorted(rows, key=lambda r: (-r["score"], r["name"])))
        self.assertTrue(all(9 <= r["hi"] <= 17 and r["hi"] - r["lo"] <= 5 and r["rank"] != 3 for r in rows))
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
            return r.ratio, r.rank, r.level
        end""")
        n = 0
        for i, cid in enumerate(ids):
            s = stats[i % len(stats)]
            count, group = 1 + i % 3, 1 + i % 4
            level = data["mobs"][cid][1] + (i % 5 == 0) * 4
            p = wfa_peril.player(data, s)
            want = wfa_peril.assess(p, [wfa_peril.mob(data, data["mobs"][cid], level)] * count, group)
            ratio, rank, lvl = check(a.lua.table_from(s), cid, level, count, group)
            self.assertAlmostEqual(ratio, want["ratio"], places=6, msg=(cid, s))
            self.assertAlmostEqual(rank, want["rank"], places=6)
            self.assertEqual(lvl, want["level"])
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

    def test_learns_from_own_fights(self):
        a = AddonRun()
        a.target(38, 3)
        a.run("mock.combat = true; mock.fire('PLAYER_REGEN_DISABLED'); mock.advance(4); peril.units.target.dead = true;"
              "mock.combat = false; mock.fire('PLAYER_REGEN_ENABLED')")
        self.assertEqual(a.ev("ForeverPerilCharDB.fights"), 1)
        self.assertNotEqual(a.ev("ForeverPerilCharDB.factor"), 1)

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
