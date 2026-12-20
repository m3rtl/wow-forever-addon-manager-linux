"""Arsenal (Manager-Seite, GUI-frei): Charaktere lesen, Arsenal-Link, Empfehlungen, Installieren. Alles offline."""
import json
import re
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

import wfa_arsenal as A
import wfa_companion as C
import wfa_packs as P
from helpers import OfflineCase, ROOT, make_wow, write

RULES = ROOT / "assets" / "recommend" / "rules.json"

FULL = {"name": "Aria", "realm": "Realm", "fullName": "Aria Sonnenwind", "class": "Kräuterhexe", "classFile": "MAGE",
        "level": 60, "spec": "Frost", "role": "DAMAGER", "race": "Mensch", "faction": "Alliance", "guild": "Die Gilde",
        "guildRank": "Offizier", "money": 1234567, "zone": "Sturmwind", "achievementPoints": 310, "ilvl": 52.4,
        "ilvlMax": 55, "last": 2000,
        "professions": [{"name": "Kräuterkunde", "skillLine": 182, "rank": 150, "max": 300, "kind": "primary"},
                        {"name": "Alchemy", "skillLine": 0, "rank": 20, "max": 75, "kind": "primary"},
                        {"name": "Angeln", "rank": 5, "max": 300, "kind": "secondary"}],
        "gear": [{"slot": 5, "id": 1234, "name": "Robe", "ilvl": 48, "quality": 3},
                 {"slot": 1, "id": 99, "name": "Hut", "ilvl": 50, "quality": 2}]}
OLD = {"name": "Alt", "realm": "Realm", "class": "PRIEST", "level": 30, "spec": "Heilig", "role": "HEALER", "last": 1000,
       "enabled": 4}


def lua(v):
    """Lua-Tabelle mit Klartext-Umlauten (wie das Spiel sie schreibt)."""
    if isinstance(v, dict):
        return "{" + ",".join(f"[{json.dumps(k, ensure_ascii=False)}]={lua(x)}" for k, x in v.items()) + "}"
    if isinstance(v, list):
        return "{" + ",".join(lua(x) for x in v) + "}"
    if isinstance(v, bool):
        return "true" if v else "false"
    if isinstance(v, (int, float)):
        return repr(v)
    return json.dumps(v, ensure_ascii=False)


def put(case, chars):
    wtf = case.addons.parent.parent / "WTF"
    db = {"schema": 1, "canary": 12, "lostSV": 0, "sessions": [], "usage": {}, "characters": chars, "errors": [], "requests": []}
    write(wtf / "Account" / "KONTO" / "SavedVariables" / "WFACompanion.lua", "WFACompanionDB = " + lua(db) + "\n")
    return wtf


class Base(OfflineCase):
    def setUp(self):
        super().setUp()
        self.addons = make_wow(self.tmp)
        self.wtf = self.addons.parent.parent / "WTF"


class TestCharacters(Base):
    def test_full_and_old_data(self):
        wtf = put(self, {"Realm-Aria": FULL, "Realm-Alt": OLD})
        chars = A.characters(wtf)
        self.assertEqual([c.name for c in chars], ["Aria", "Alt"])      # zuletzt gespielte zuerst
        a, alt = chars
        self.assertEqual((a.full_name, a.class_file, a.race, a.guild, a.money, a.zone), ("Aria Sonnenwind", "MAGE", "Mensch",
                                                                                         "Die Gilde", 1234567, "Sturmwind"))
        self.assertEqual([(p.name, p.rank, p.max_rank, p.kind) for p in a.professions][:1], [("Kräuterkunde", 150, 300, "primary")])
        self.assertEqual([g.slot for g in a.gear], [1, 5])               # nach Platz sortiert
        self.assertEqual(a.gear[0].slot_name, "Kopf")
        # altes Begleit-Addon: keine neuen Felder, kein Absturz
        self.assertEqual((alt.professions, alt.gear, alt.full_name, alt.money, alt.ilvl), ([], [], "", 0, 0.0))
        self.assertEqual(alt.class_file, "PRIEST")
        self.assertEqual(alt.display_name, "Alt")

    def test_garbage_is_tolerated(self):
        bad = {"name": "X", "professions": "kaputt", "gear": [1, {"slot": "a"}, {"slot": 99999, "quality": 77}], "money": -5,
               "level": "x", "classFile": 5}
        wtf = put(self, {"Realm-X": bad, "Realm-Leer": {"realm": "R"}})
        chars = A.characters(wtf)
        self.assertEqual(len(chars), 1)
        c = chars[0]
        self.assertEqual((c.professions, c.money, c.level, c.class_file), ([], 0, 0, ""))
        self.assertEqual(len(c.gear), 1)
        self.assertEqual(c.gear[0].quality, 1)

    def test_companion_sample_file(self):
        sample = ROOT / "tests" / "data" / "sample-WFACompanion.lua"
        write(self.wtf / "Account" / "KONTO" / "SavedVariables" / "WFACompanion.lua", sample.read_text("utf-8"))
        chars = A.characters(self.wtf)
        self.assertTrue(chars)
        testa = A.find(chars, "Testa")
        self.assertEqual(testa.class_file, "MAGE")
        self.assertGreaterEqual(len(testa.professions), 2)
        self.assertTrue(testa.gear and testa.ilvl)
        self.assertTrue(A.recommend(testa, packs=[]))

    def test_no_data(self):
        self.assertEqual(A.characters(self.wtf), [])
        self.assertEqual(A.characters(None), [])

    def test_german_class_name(self):
        wtf = put(self, {"R-A": {"name": "A", "class": "Hexenmeisterin", "last": 1}})
        self.assertEqual(A.characters(wtf)[0].class_file, "WARLOCK")

    def test_find(self):
        wtf = put(self, {"Realm-Aria": FULL, "Realm-Alt": OLD})
        chars = A.characters(wtf)
        self.assertEqual(A.find(chars, "aria").name, "Aria")
        self.assertEqual(A.find(chars, "Realm-Alt").name, "Alt")
        self.assertEqual(A.find(chars, "aria son").name, "Aria")
        self.assertIsNone(A.find(chars, "nix"))

    def test_money(self):
        self.assertEqual(A.fmt_money(1234567), "123 Gold 45 Silber")
        self.assertEqual(A.fmt_money(12000000), "1.200 Gold 0 Silber")


class TestSpecLabel(unittest.TestCase):
    def test_spec_equal_to_class_is_hidden(self):
        # Forever meldet teils den Klassennamen als Spezialisierung („Priester – Priester“)
        c = A.Character(key="R-D", name="Deville", class_file="PRIEST", class_name="Priester", spec="Priester")
        self.assertEqual(c.spec_label, "")
        c = A.Character(key="R-D", name="Deville", class_file="PRIEST", class_name="PRIEST", spec="priest")
        self.assertEqual(c.spec_label, "")

    def test_real_spec_is_kept(self):
        c = A.Character(key="R-D", name="Deville", class_file="PRIEST", class_name="Priester", spec="Schatten")
        self.assertEqual(c.spec_label, "Schatten")
        self.assertEqual(A.Character(key="R-D", name="X").spec_label, "")


class TestArmory(Base):
    def char(self, full="Aria Sonnenwind"):
        return A.Character(key="R-A", name="Aria", full_name=full)

    def test_url_regions_and_language(self):
        base = "https://worldofwarcraft.blizzard.com/"
        self.assertEqual(A.armory_url(self.char(), "eu", "de"), base + "de-de/forever/eu/armory/character/aria-sonnenwind")
        self.assertEqual(A.armory_url(self.char(), "eu", "en"), base + "en-gb/forever/eu/armory/character/aria-sonnenwind")
        self.assertEqual(A.armory_url(self.char(), "us", "de"), base + "en-us/forever/us/armory/character/aria-sonnenwind")

    def test_url_surname_field_and_separators(self):
        base = "https://worldofwarcraft.blizzard.com/de-de/forever/eu/armory/character/"
        c = A.Character(key="R-J", name="Jörg", surname="Müller", full_name="Jörg-Müller")
        self.assertEqual(A.armory_url(c, "eu", "de"), base + "j%C3%B6rg-m%C3%BCller")
        c = A.Character(key="R-J", name="Aria", full_name="Aria-Sonnenwind")
        self.assertEqual(A.armory_url(c, "eu", "de"), base + "aria-sonnenwind")
        c = A.Character(key="R-J", name="Anne-Marie", full_name="Anne-Marie Fels")
        self.assertEqual(A.armory_url(c, "eu", "de"), base + "anne-marie-fels")
        c = A.Character(key="R-J", name="Anne-Marie", full_name="Anne-Marie")
        self.assertIsNone(A.armory_url(c, "eu", "de"))

    def test_surname_is_read(self):
        wtf = put(self, {"R-A": {"name": "Aria", "surname": "Sonnenwind", "last": 1}})
        self.assertEqual(A.characters(wtf)[0].surname, "Sonnenwind")

    def test_url_needs_surname(self):
        self.assertIsNone(A.armory_url(self.char(""), "eu"))
        self.assertIsNone(A.armory_url(self.char("Aria"), "eu"))
        self.assertIsNone(A.armory_url(self.char(), "xx"))

    def test_url_umlaut_is_quoted(self):
        u = A.armory_url(self.char("Jörg Müller"), "eu", "de")
        self.assertTrue(u.endswith("/j%C3%B6rg-m%C3%BCller"))

    def test_config_wtf_portal(self):
        for text, want in (('SET portal "EU"\n', "eu"), ('SET realmList "x"\nSET portal "US"\n', "us"), ('SET portal "XX"\n', None),
                           ("", None)):
            write(self.wtf / "Config.wtf", text)
            self.assertEqual(A.config_region(self.wtf), want, text)
        (self.wtf / "Config.wtf").unlink()
        write(self.wtf / "config.WTF", 'SET portal "tw"\n')
        self.assertEqual(A.config_region(self.wtf), "tw")
        self.assertIsNone(A.config_region(self.tmp / "gibtsnicht"))

    def mgr(self):
        cfg = self.wfa_home
        return SimpleNamespace(addons_dir=self.addons, wtf_dir=lambda: self.wtf, paths=SimpleNamespace(config_dir=cfg))

    def test_region_fallbacks(self):
        mgr = self.mgr()
        self.assertEqual(A.region(mgr), "eu")
        A.save_settings(mgr, region="us", anderes=1)
        self.assertEqual(A.region(mgr), "us")
        write(self.wtf / "Config.wtf", 'SET portal "EU"\n')
        self.assertEqual(A.region(mgr), "eu")              # Config.wtf gewinnt
        d = A.save_settings(mgr, region="kr")
        self.assertEqual(d["anderes"], 1)                  # unbekannte Felder bleiben


def mk(**kw):
    d = dict(key="R-A", name="Aria", class_name="Magier", class_file="MAGE", role="DAMAGER")
    d.update(kw)
    return A.Character(**d)


def prof(name, line=0):
    return A.Profession(name, line, 10, 300, "primary")


class TestRecommend(Base):
    def test_profession_by_skill_line_and_by_name(self):
        by_line = A.recommend(mk(role="", class_file="", professions=[prof("Unbekannt", 182)]), packs=[])
        by_name = A.recommend(mk(role="", class_file="", professions=[prof("Herbalism")]), packs=[])
        by_de = A.recommend(mk(role="", class_file="", professions=[prof("kräuterkunde")]), packs=[])
        ids = lambda recs: {r.id for r in recs}                     # noqa: E731
        self.assertIn("cf:26120", ids(by_line))
        self.assertEqual(ids(by_line), ids(by_name))
        self.assertEqual(ids(by_line), ids(by_de))
        self.assertTrue(all(r.group == "profession" for r in by_line))
        self.assertIn("Kräuterkunde", [r for r in by_name if r.id == "cf:26120"][0].why.replace("Herbalism", "Kräuterkunde"))

    def test_unknown_profession_gives_only_general(self):
        recs = A.recommend(mk(role="", class_file="", professions=[prof("Gibtsnicht", 1)]), packs=[])
        self.assertEqual({r.id for r in recs}, {"cf:1749915", "cf:1171316"})

    def test_role_and_class(self):
        tank = A.recommend(mk(role="TANK", class_file="PALADIN", class_name="Paladin"), packs=[])
        self.assertEqual({r.id for r in tank}, {"cf:1704969", "cf:1371055", "cf:2703", "cf:1500692"})
        self.assertEqual({r.id: r.group for r in tank}["cf:2703"], "class")
        self.assertEqual({r.id: r.group for r in tank}["cf:1704969"], "role")
        dps = A.recommend(mk(), packs=[])
        self.assertIn("cf:1753387", {r.id for r in dps})
        self.assertEqual(A.recommend(mk(role="", class_file=""), packs=[]), [])

    def test_packs_by_role(self):
        pk = P.starter_packs()
        recs = A.recommend(mk(role="HEALER", class_file="", class_name=""), packs=pk)
        by = {r.id: r for r in recs}
        self.assertIn("cf:15226", by)                                # Grid2 aus dem Heiler-Paket
        self.assertEqual(by["cf:15226"].group, "pack")
        self.assertNotIn("cf:94855", by)                             # Einsteiger-Paket gehoert nicht zur Rolle
        tank = {r.id for r in A.recommend(mk(role="TANK", class_file=""), packs=pk)}
        self.assertIn("cf:100547", tank)

    def test_duplicates_merged_with_all_reasons(self):
        # Decursive steht im Heiler-Paket; GatherMate2 bei Kraeuterkunde und Bergbau
        c = mk(role="", class_file="", professions=[prof("Kräuterkunde", 182), prof("Bergbau", 186)])
        recs = A.recommend(c, packs=[])
        gm = [r for r in recs if r.id == "cf:26120"]
        self.assertEqual(len(gm), 1)
        self.assertEqual(len(gm[0].reasons), 2)
        self.assertIn("Kräuterkunde", gm[0].why)
        self.assertIn("Bergbau", gm[0].why)
        self.assertEqual(len({r.id.lower() for r in recs}), len(recs))
        both = A.recommend(mk(role="HEALER", class_file="", professions=[prof("Kräuterkunde", 182)]), packs=P.starter_packs())
        self.assertEqual(len({r.id for r in both}), len(both))

    def test_installed_marked_and_last(self):
        c = mk(role="TANK", class_file="PALADIN")
        recs = A.recommend(c, {"cf:1704969", "CF:2703"}, packs=[])
        flags = [r.installed for r in recs]
        self.assertEqual(sum(flags), 2)
        self.assertEqual(flags, sorted(flags))                       # alle installierten hinten
        self.assertTrue({r.id: r.installed for r in recs}["cf:2703"])

    def test_missing_rules_file_is_harmless(self):
        self.assertEqual(A.recommend(mk(), packs=[], rules={}), [])
        self.assertEqual(A.load_rules(self.tmp / "nix.json"), {})
        write(self.tmp / "kaputt.json", "{")
        self.assertEqual(A.load_rules(self.tmp / "kaputt.json"), {})


class TestRules(unittest.TestCase):
    """rules.json: gueltiges Format und nur Kennungen, die in R3/R4 belegt sind."""

    @classmethod
    def setUpClass(cls):
        cls.rules = json.loads(RULES.read_text("utf-8"))
        # Recherche-Notizen liegen nur lokal (nicht im Repository); ohne sie wird der Abgleich uebersprungen.
        cls.known = set()
        for scratch in (ROOT / ".claude" / "scratch" / "wfa-100" / "research",
                        ROOT.parent.parent / "scratch" / "wfa-100" / "research"):
            files = [scratch / n for n in ("R3-packs.md", "R4-arsenal.md")]
            if all(f.exists() for f in files):
                for f in files:
                    cls.known |= {m.lower() for m in re.findall(r"cf:\d+", f.read_text("utf-8"))}
        if cls.known:
            # Ackis-Module stehen in R4 nur als „cf:13392xx“ mit Beispielen
            cls.known |= {"cf:1339204", "cf:1339210", "cf:1339208"}

    def entries(self):
        for sect in ("professions", "roles", "classes"):
            for key, block in self.rules[sect].items():
                for a in block["addons"]:
                    yield sect, key, a

    def test_format(self):
        self.assertEqual(self.rules["format"], A.RULES_FORMAT)
        for sect, key, a in self.entries():
            self.assertRegex(a["id"], r"^cf:\d+$")
            self.assertTrue(a["name"] and a["why"], (sect, key, a))
        for key, block in self.rules["professions"].items():
            self.assertTrue(key == "all" or key.isdigit())
            self.assertIsInstance(block["names"], list)
        self.assertLessEqual(set(self.rules["classes"]), set(A.CLASS_FILES))
        self.assertLessEqual(set(self.rules["roles"]), set(A.ROLE_TEXT))

    def test_ids_are_sourced(self):
        if not self.known:
            self.skipTest("Recherche-Dateien nicht vorhanden")
        unknown = {a["id"] for _s, _k, a in self.entries()} - self.known
        self.assertEqual(unknown, set())

    def test_every_forever_profession_has_rules(self):
        names = {n.lower() for b in self.rules["professions"].values() for n in b["names"]}
        for n in ("alchemie", "schmiedekunst", "verzauberkunst", "ingenieurskunst", "kräuterkunde", "lederverarbeitung",
                  "bergbau", "kürschnerei", "schneiderei", "kochen", "erste hilfe", "angeln"):
            self.assertIn(n, names)


class TestInstall(Base):
    def mgr(self, running=False):
        return SimpleNamespace(addons_dir=self.addons, wtf_dir=lambda: self.wtf, paths=SimpleNamespace(config_dir=self.wfa_home),
                               wow_running=lambda: running, scan=lambda: None, _installed_ids={26120}, _installed_wi=set(),
                               _installed_gh=set(), log=lambda s: None)

    def recs(self):
        return A.recommend(mk(role="", class_file="", professions=[prof("Kräuterkunde", 182)]), {"cf:26120"}, packs=[])

    def test_installs_only_chosen_without_subscription(self):
        mgr = self.mgr()
        seen = {}

        def fake(m, todo, res, log, wow_ok=False):
            seen["ids"] = [a.ident for a in todo]
            seen["wow_ok"] = wow_ok
            return [(a.ident, a.name) for a in todo]
        with mock.patch.object(P, "_install_addons", fake):
            res = A.install(mgr, mk(), self.recs(), ["cf:1806499", "cf:26120", "cf:99999999"], wow_ok=True)
        self.assertEqual(seen["ids"], ["cf:1806499"])               # nur gewaehlt und noch nicht installiert
        self.assertTrue(res.ok)
        self.assertFalse((self.wfa_home / "packs.json").exists())   # kein Abo, keine Freigaben
        self.assertEqual(P.list_subs(mgr), [])

    def test_never_while_wow_runs(self):
        mgr = self.mgr(running=True)
        mgr.plan_many = mock.Mock(side_effect=AssertionError("darf nicht planen"))
        res = A.install(mgr, mk(), self.recs(), ["cf:1806499"], wow_ok=True)
        self.assertTrue(all(i.status == "skipped" for i in res.items))
        self.assertIn("läuft", res.items[0].message)
        mgr.plan_many.assert_not_called()

    def test_unknown_state_needs_confirmation(self):
        mgr = self.mgr(running=None)
        mgr.plan_many = mock.Mock(side_effect=AssertionError("darf nicht planen"))
        res = A.install(mgr, mk(), self.recs(), ["cf:1806499"], wow_ok=False)
        self.assertTrue(all(i.status == "skipped" for i in res.items))


class TestCli(Base):
    def mgr(self):
        return SimpleNamespace(addons_dir=self.addons, wtf_dir=lambda: self.wtf, paths=SimpleNamespace(config_dir=self.wfa_home),
                               scan=lambda: None, _installed_ids={26120}, _installed_wi=set(), _installed_gh=set())

    def run_cli(self, name=None, mgr=None):
        out = []
        rc = A.cli_arsenal(mgr or self.mgr(), name, out.append)
        return rc, "\n".join(out)

    def test_list_and_details(self):
        put(self, {"Realm-Aria": FULL, "Realm-Alt": OLD})
        rc, text = self.run_cli()
        self.assertEqual(rc, 0)
        self.assertIn("Aria Sonnenwind", text)
        self.assertIn("Alt", text)
        rc, text = self.run_cli("aria")
        self.assertEqual(rc, 0)
        for s in ("Kräuterkunde 150/300", "Hut", "Robe", "123 Gold", "armory/character/aria-sonnenwind", "Herbsense"):
            self.assertIn(s, text)
        self.assertNotIn("GatherMate2 (cf", text)                   # schon installiert: nicht mehr als fehlend gelistet

    def test_errors(self):
        rc, text = self.run_cli()
        self.assertEqual(rc, 1)
        self.assertIn("Noch keine Charaktere", text)
        put(self, {"Realm-Alt": OLD})
        rc, text = self.run_cli("nix")
        self.assertEqual(rc, 1)
        rc, text = A.cli_arsenal(SimpleNamespace(addons_dir=None), None, lambda s: None), ""
        self.assertEqual(rc, 1)

class TestGfxHelpers(Base):
    def test_icons_choice_and_profession_recs(self):
        mgr = SimpleNamespace(paths=SimpleNamespace(config_dir=self.tmp / "cfg"), addons_dir=self.addons)
        self.assertIsNone(A.icons_choice(mgr))
        A.save_settings(mgr, icons=True)
        self.assertIs(A.icons_choice(mgr), True)
        A.save_settings(mgr, icons="ja")
        self.assertIsNone(A.icons_choice(mgr))
        c = A.characters(put(self, {"Realm-Aria": FULL}))[0]
        recs = A.recommend(c, rules=A.load_rules(RULES), packs=[])
        herb = A.recs_for_profession(recs, c.professions[0])
        self.assertTrue(all("Kräuterkunde" in r.why for r in herb))
        self.assertEqual(A.QUALITY_NAMES[7], "Erbstück")



if __name__ == "__main__":
    unittest.main()
