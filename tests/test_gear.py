"""wfa_gear: Werte aus Tooltips, Regeln zum Anlegen und Verschicken, exakte Suche gegen vollstaendiges Durchprobieren."""
import itertools
import random
from types import SimpleNamespace
from unittest import mock

from helpers import OfflineCase

import wfa_arsenal as A
import wfa_gear as G
import wfa_insights as N


def tip(name, *lines, quality=2):
    """Tooltip wie wfa_icons.parse_tooltip: Zeile = "text" oder ("links", "rechts") oder ein fertiges Dict."""
    rows = [{"l": [[name, "q%d" % quality, 0]], "r": []}]
    for line in lines:
        if isinstance(line, dict):
            rows.append(line)
            continue
        left, right = line if isinstance(line, tuple) else (line, "")
        rows.append({"l": [[left, "", 0]] if left else [], "r": [[right, "", 0]] if right else []})
    return {"name": name, "quality": quality, "lines": rows}


def info(**kw):
    kw.setdefault("slot", "chest")
    return G.ItemInfo(**kw)


def mk(name="Aria", cls="MAGE", level=60, **kw):
    kw.setdefault("realm", "R")
    kw.setdefault("faction", "Horde")
    return A.Character(key=kw["realm"] + "-" + name, name=name, class_file=cls, level=level, **kw)


def box(*items):
    return A.Storage(1, 100, len(items), list(items))


class TestParse(OfflineCase):
    def test_german(self):
        i = G.parse_item(tip("Robe", "Gegenstandsstufe 22", "Wird beim Anlegen gebunden", ("Brust", "Stoff"), "41 Rüstung",
                             "+10 Intelligenz", "Alle Werte +1", "Ausdauer +3 und Rüstung +24", "Benötigt Stufe 18", "Klassen: Magier, Priester",
                             "Anlegen: Erhöht durch sämtliche Zauber und magische Effekte verursachte Heilung um bis zu 11 und den verursachten Schaden um bis zu 4.",
                             "Anlegen: Verbessert Eure Trefferchance um 0,5%.", "Benutzen: Macht etwas Unbekanntes.",
                             {"l": [["Gewand (0/5)", "q", 0]], "r": []}, {"l": [["Gewand-Hose", "q0", 0]], "r": [], "indent": 1},
                             "(2) Set : +5 Schattenwiderstand.", "(3) Set : +10 Intelligenz."))
        self.assertEqual((i.slot, i.type, i.bind, i.level, i.classes), ("chest", "cloth", "boe", 18, ("MAGE", "PRIEST")))
        self.assertEqual(i.stats, {"armor": 65, "int": 11, "str": 1, "agi": 1, "sta": 4, "spi": 1, "heal": 11, "sd": 4, "hit": 0.5})
        self.assertEqual(i.set_name, "Gewand")
        self.assertEqual([(n, s) for n, s, _t in i.set_bonuses], [(2, {"res": 5}), (3, {"int": 10})])
        self.assertEqual(i.effects, ["Benutzen: Macht etwas Unbekanntes."])

    def test_english_weapon(self):
        i = G.parse_item(tip("Staff", "Binds when picked up", ("Two-Hand", "Staff"), ("31 - 47 Damage", "Speed 3.30"),
                             "(11.82 damage per second)", "+6 Agility", "Unique-Equipped",
                             "Equip: Increases damage and healing done by magical spells and effects by up to 18.",
                             "Equip: +22 Attack Power.", "Equip: Increases damage done by Shadow spells and effects by up to 7."))
        self.assertEqual((i.slot, i.type, i.bind, i.unique, i.dps, i.avg_hit), ("2h", "staff", "bop", True, 11.82, 39))
        self.assertEqual(i.stats, {"agi": 6, "sd": 18, "heal": 18, "ap": 22, "rap": 22, "shadow": 7})
        self.assertEqual(i.effects, [])

    def test_locked_and_random(self):
        self.assertTrue(G.parse_item(tip("X", ("Hals", ""), "Erfordert einen wohlwollenden Ruf beim Frostwolfklan")).locked)
        self.assertTrue(G.parse_item(tip("X", ("Hals", ""), "<Zufällige Verzauberung>")).random)
        self.assertEqual(G.parse_item(tip("X", ("Kopf", "Stoff"), "Benötigt Ingenieurskunst (150)")).skill, ("ingenieurskunst", 150))
        self.assertIsNone(G.parse_item({"lines": []}))


class TestRules(OfflineCase):
    def test_armor_weapons_level(self):
        plate, leather = info(type="plate"), info(type="leather")
        self.assertFalse(G.can_use(plate, mk(cls="WARRIOR", level=39)))
        self.assertTrue(G.can_use(plate, mk(cls="WARRIOR", level=40)))
        self.assertFalse(G.can_use(leather, mk(cls="MAGE")))
        self.assertFalse(G.can_use(info(level=30), mk(level=29)))
        self.assertFalse(G.can_use(info(slot="2h", type="sword"), mk(cls="ROGUE")))
        self.assertFalse(G.can_use(info(slot="oh", type="shield"), mk(cls="MAGE")))
        self.assertTrue(G.can_use(info(slot="relic", type="idol"), mk(cls="DRUID")))
        self.assertFalse(G.can_use(info(classes=("PRIEST",)), mk()))

    def test_binding(self):
        me, alt = mk("A"), mk("B")
        copy = G.Copy((1, 0, ""), "x", G.BAGS, alt.key, True)
        self.assertEqual(G.binding(copy, info(bind="boe"), me, alt), (False, False))      # seelengebunden
        self.assertEqual(G.binding(copy, info(bind="boa"), me, alt), (True, False))       # kontogebunden
        self.assertEqual(G.binding(copy, info(bind="bop"), alt, alt), (True, False))      # eigenes
        copy.bound = None
        self.assertEqual(G.binding(copy, info(bind="boe"), me, alt), (True, True))
        self.assertEqual(G.binding(copy, info(bind="bop"), me, alt), (False, False))
        copy.bound = False
        other = mk("C", realm="Anderswo")
        self.assertFalse(G.binding(copy, info(bind="boe"), other, alt, account_bank=False)[0])
        self.assertTrue(G.binding(copy, info(bind="boe"), other, alt, account_bank=True)[0])
        made = G.Copy((1, 0, ""), "x", G.CRAFT, alt.key, False)
        self.assertFalse(G.binding(made, info(bind="bop"), me, alt)[0])


class TestPlan(OfflineCase):
    TIPS = {(1, 0, ""): tip("Alte Robe", ("Brust", "Stoff"), "+2 Intelligenz"),
            (2, 0, ""): tip("Neue Robe", "Wird beim Anlegen gebunden", ("Brust", "Stoff"), "+12 Intelligenz"),
            (3, 0, ""): tip("Stab", ("Zweihändig", "Stab"), "+20 Intelligenz"),
            (4, 0, ""): tip("Dolch", ("Einhändig", "Dolch"), "+3 Intelligenz")}

    def test_item_is_promised_once(self):
        high = mk("Hoch", level=60, gear=[A.GearItem(5, "Alte Robe", 1)])
        low = mk("Tief", level=50, gear=[A.GearItem(5, "Alte Robe", 1)])
        low.bags = box(A.BagItem(2, "Neue Robe", bound=False))
        plans = G.plan_account([low, high], [], self.TIPS)
        by = {p.name: p for p in plans}
        self.assertEqual([(c.name, c.source, c.owner) for c in by["Hoch"].changes], [("Neue Robe", G.OTHER, "Tief")])
        self.assertEqual(by["Tief"].changes, [])
        first = {p.name: p for p in G.plan_account([low, high], [], self.TIPS, first=low.key)}
        self.assertEqual([(c.name, c.source) for c in first["Tief"].changes], [("Neue Robe", G.BAGS)])
        self.assertEqual(first["Hoch"].changes, [])

    def test_two_hand_replaces_both_and_recipe(self):
        c = mk(gear=[A.GearItem(16, "Dolch", 4)])
        c.bank = box(A.BagItem(3, "Stab"))
        tailor = mk("Naeh", level=10)
        tailor.recipes = [A.Recipe(2, "Neue Robe", "Schneiderei")]
        plan = G.plan_account([c, tailor], [], self.TIPS)[0]
        self.assertEqual({(x.slot, x.name, x.source) for x in plan.changes}, {(16, "Stab", G.BANK), (5, "Neue Robe", G.CRAFT)})
        craft = next(x for x in plan.changes if x.source == G.CRAFT)
        self.assertEqual((craft.owner, craft.profession), ("Naeh", "Schneiderei"))

    def test_unknown_worn_item_stays(self):
        c = mk(gear=[A.GearItem(5, "Geheimnis", 99)])
        c.bags = box(A.BagItem(2, "Neue Robe"), A.BagItem(98, "Auch unbekannt"))
        plan = G.plan_account([c], [], self.TIPS)[0]
        self.assertEqual(plan.changes, [])
        self.assertEqual(plan.unknown, 2)

    def test_insight_names_item_and_reason(self):
        c = mk(gear=[A.GearItem(5, "Alte Robe", 1)], ilvl=10, ilvl_max=20)
        c.bags = box(A.BagItem(2, "Neue Robe"))
        plan = G.plan_account([c], [], self.TIPS)[0]
        t = next(t for t in N.advise(c, [c], gear=plan) if t.id == "better")
        for part in ("Neue Robe", "Brust", "Intelligenz", "aus deinen Taschen"):
            self.assertIn(part, t.text)
        self.assertIn("20", next(t for t in N.advise(c, [c]) if t.id == "better").text)     # ohne Werte wie bisher

    def test_hit_cap_and_talent_hit(self):
        prof = G.PROFILES["mage"]
        self.assertAlmostEqual(G.hit_value(20, prof), G.hit_value(17, prof))
        tips = {(1, 0, ""): tip("A", ("Brust", "Stoff"), "+10 Intelligenz"),
                (2, 0, ""): tip("B", ("Brust", "Stoff"), "Anlegen: Verbessert Eure Trefferchance um 2%.")}
        c = mk(gear=[A.GearItem(5, "A", 1)])
        c.bags = box(A.BagItem(2, "B"))
        self.assertEqual(len(G.plan_account([c], [], tips)[0].changes), 1)
        c.base = {"sphit": 17.0, "int": 100.0}          # Cap schon durch Talente erreicht
        self.assertEqual(G.plan_account([c], [], tips)[0].changes, [])


def brute(groups, sets, profile, base_hit):
    """Unabhaengige Bewertung: jede Kombination einzeln ausrechnen."""
    best = None
    for combo in itertools.product(*groups):
        points, hit, pieces = 0.0, base_hit, {}
        for option in combo:
            points += option.lin
            hit += option.hit
            for name in option.sets:
                pieces[name] = pieces.get(name, 0) + 1
        for name, count in pieces.items():
            for need, stats, _text in sets.get(name, ()):
                if count >= need:
                    hit += stats.get("hit", 0)
                    points += sum(profile.weights.get(k, 0) * v for k, v in stats.items() if k != "hit")
        low, slope = 0.0, profile.weights["hit"]
        for limit, after in profile.hit_caps:
            points += slope * max(0.0, min(hit, limit) - low)
            low, slope = limit, after
        points += slope * max(0.0, hit - low)
        best = points if best is None else max(best, points)
    return best


class TestExact(OfflineCase):
    def random_case(self, rng):
        cls, prof = rng.choice((("MAGE", "mage"), ("ROGUE", "rogue-combat"), ("WARRIOR", "warrior-fury"), ("SHAMAN", "shaman-enh")))
        profile = G.PROFILES[prof]
        sets = {"S": [(2, {"hit": rng.choice((1, 4))}, ""), (3, {"int": rng.randint(5, 60), "str": rng.randint(0, 30)}, "")],
                "T": [(2, {"agi": rng.randint(1, 40), "sd": rng.randint(0, 40)}, "")]}
        kinds = rng.sample(["head", "chest", "legs", "finger", "trinket", "1h", "oh", "2h", "waist"], 6)

        def make(n, kind):
            stats = {k: rng.randint(1, 20) for k in rng.sample(["int", "agi", "str", "sd", "sta"], 2)}
            if rng.random() < 0.5:
                stats["hit"] = rng.choice((1, 3, 6, 9))
            i = G.ItemInfo(slot=kind, stats=stats, set_name=rng.choice(("", "", "S", "T")), unique=rng.random() < 0.2,
                           type={"1h": "dagger", "oh": "dagger", "2h": "staff"}.get(kind, ""))
            return G.Cand(i, (n, 0, ""), str(n), rng.choice((G.BAGS, G.OTHER, G.CRAFT)), copies=rng.choice((1, 1, 2)))
        cands = [make(n, rng.choice(kinds)) for n in range(rng.randint(4, 13))]
        worn = {}
        for n, (slot, kind) in enumerate(((1, "head"), (5, "chest"), (11, "finger"), (16, "1h")), 100):
            if rng.random() < 0.5 and kind in kinds:
                c = make(n, kind)
                c.source, c.copies = G.WORN, 1
                worn[slot] = c
        return mk(cls=cls), cands, worn, profile, sets

    def test_search_matches_brute_force(self):
        rng = random.Random(7)
        checked = 0
        for run in range(400):
            char, cands, worn, profile, sets = self.random_case(rng)
            groups = G.groups_for(cands, worn, char, profile)
            size = 1
            for g in groups:
                size *= len(g)
            if size > 60000:
                continue
            checked += 1
            base = rng.choice((0.0, 3.0, 15.0))
            value, chosen = G.optimize(groups, profile, sets, base)
            self.assertAlmostEqual(value, brute(groups, sets, profile, base), places=6, msg="Fall %d" % run)
            used = [(c.key, c.copies) for o in chosen for _s, c in o.items]
            for key, copies in used:
                self.assertLessEqual([k for k, _c in used].count(key), copies)
            slots = [s for o in chosen for s, _c in o.items]
            self.assertEqual(len(slots), len(set(slots)))
        self.assertGreater(checked, 300)

    def test_groups_cover_all_slot_assignments(self):
        """Die Platzgruppen selbst gegen alle Zuordnungen Teil -> Platz (kleine Bestaende, ohne Vorauswahl)."""
        rng = random.Random(11)
        allowed = {"head": (1,), "finger": (11, 12), "1h": (16, 17), "2h": (16,), "oh": (17,)}
        char, profile = mk(cls="ROGUE"), G.PROFILES["rogue-combat"]
        char.class_file = "WARRIOR"
        for run in range(150):
            cands = []
            for n in range(rng.randint(2, 6)):
                kind = rng.choice(list(allowed))
                i = G.ItemInfo(slot=kind, stats={"str": rng.randint(1, 30)}, type="sword", unique=rng.random() < 0.3)
                cands.append(G.Cand(i, (n, 0, ""), str(n), G.BAGS, copies=1))
            best = 0.0
            for places in itertools.product(*[(None,) + allowed[c.info.slot] for c in cands]):
                used = [p for p in places if p]
                two = any(c.info.slot == "2h" and p for c, p in zip(cands, places))
                if len(used) != len(set(used)) or (two and 17 in used):
                    continue
                best = max(best, sum(G._option([(p, c)], profile).lin for c, p in zip(cands, places) if p))
            value, _chosen = G.optimize(G.groups_for(cands, {}, char, profile), profile, {})
            self.assertAlmostEqual(value, best, places=6, msg="Fall %d" % run)


class TestSettings(OfflineCase):
    def test_roundtrip_and_data(self):
        mgr = SimpleNamespace(paths=SimpleNamespace(config_dir=self.wfa_home))
        self.assertEqual(G.load_settings(mgr), {"profile": {}, "first": ""})
        G.save_settings(mgr, {"profile": {"a": "mage", "b": "quatsch"}, "first": "a"})
        self.assertEqual(G.load_settings(mgr), {"profile": {"a": "mage"}, "first": "a"})

    def test_new_companion_fields(self):
        raw = {"bags": {"at": 1, "slots": 1, "used": 1, "items": [{"id": 5, "link": "item:5::1", "bound": True}]},
               "recipes": {"197": {"name": "Schneiderei", "items": [{"id": 9, "name": "Robe"}]}},
               "talents": [0, 3, 1], "base": {"str": 10, "hit": 2, "quatsch": 1}, "name": "Aria", "realm": "R"}
        db = A.C.CompanionDB()
        db.characters = {"R-Aria": raw}
        c = A.characters(db)[0]
        self.assertEqual((c.bags.items[0].bound, c.bags.items[0].link, c.talents, c.base), (True, "item:5::1", [0, 3, 1], {"str": 10, "hit": 2}))
        self.assertEqual([(r.item_id, r.profession) for r in c.recipes], [(9, "Schneiderei")])
        self.assertEqual(G.default_profile(mk(cls="SHAMAN", talents=[0, 30, 1])).id, "shaman-enh")
        self.assertEqual(G.default_profile(mk(cls="WARRIOR", role="TANK")).id, "warrior-prot")

    def test_cli(self):
        chars = [mk(gear=[A.GearItem(5, "Alte Robe", 1)], bags=box(A.BagItem(2, "Neue Robe")))]
        mgr = SimpleNamespace(addons_dir=self.tmp, wtf_dir=lambda: self.tmp,
                              paths=SimpleNamespace(config_dir=self.wfa_home, cache=self.tmp / "cache"))
        out = []
        with mock.patch.object(A, "characters", lambda _w: chars), mock.patch.object(G.I, "cached_tooltip",
                                                                                    lambda _c, i, e, b, _l: TestPlan.TIPS.get((i, e, b))):
            self.assertEqual(G.cli_gear(mgr, "aria", out.append), 0)
            self.assertEqual(G.cli_gear(mgr, "niemand", out.append), 1)
        text = "\n".join(out)
        for part in ("Aria – Schaden", "Brust: Neue Robe – aus deinen Taschen", "+10 Intelligenz"):
            self.assertIn(part, text)
