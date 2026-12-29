"""wfa_gear: Werte aus Tooltips, Regeln zum Anlegen und Verschicken, exakte Suche gegen vollstaendiges Durchprobieren."""
import argparse
import itertools
import os
import random
import time
import unittest
from types import SimpleNamespace
from unittest import mock

from helpers import OfflineCase

import wfa_arsenal as A
import wfa_gear as G
import wfa_insights as N

try:
    import gi
    gi.require_version("Gtk", "3.0")
    gi.require_version("Gdk", "3.0")
    from gi.repository import Gdk, Gtk

    import wfa_core as core
    import wfa_gear_ui as U
    import wfa_gui
    from helpers import make_wow
    HAVE_GUI = os.environ.get("WFA_GUI_TESTS") == "1" and Gdk.Display.get_default() is not None
except Exception:  # noqa: BLE001 - ohne GTK/Anzeige nicht pruefbar
    HAVE_GUI = False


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
    kw.setdefault("account", "k")
    kw.setdefault("realm", "R")
    kw.setdefault("faction", "Horde")
    return A.Character(key=kw["realm"] + "-" + name, name=name, class_file=cls, level=level, **kw)


def box(*items, **kw):
    return A.Storage(1, 100, len(items), list(items), **kw)


def weapon(name, hand, kind, dps, *extra):
    return tip(name, (hand, kind), ("%d - %d Schaden" % (dps * 2, dps * 2), "Tempo 2,00"),
               "(%d Schaden pro Sekunde)" % dps, *extra)


def plan_of(tips, char, others=(), banks=(), **kw):
    """Plan von `char`; Teile aus `tips` per Nummer."""
    plans = G.plan_account([char, *others], list(banks), {(n, 0, ""): t for n, t in tips.items()}, **kw)
    return next(p for p in plans if p.char == char.key)


def wearing(char, **slots):
    """wearing(c, s16=1) -> angelegt in Platz 16 das Teil Nummer 1."""
    char.gear = [A.GearItem(int(k[1:]), str(v), v) for k, v in slots.items()]
    return char


def carrying(char, *ids):
    char.bags = box(*[A.BagItem(i, str(i)) for i in ids])
    return char


def names(plan):
    return {(c.slot, c.name) for c in plan.changes}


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
        made = G.Copy((1, 0, ""), "x", G.CRAFT, alt.key, False)
        self.assertFalse(G.binding(made, info(bind="bop"), me, alt)[0])

    def test_send_only_within_realm_and_faction(self):
        """Verschicken nur auf demselben Realm und mit derselben Fraktion; Unbekanntes bietet nichts an."""
        alt = mk("B")
        copy = G.Copy((1, 0, ""), "x", G.BAGS, alt.key, False)
        made = G.Copy((1, 0, ""), "x", G.CRAFT, alt.key, False)
        for other in (mk("C", realm="Anderswo"), mk("C", faction="Alliance"), mk("C", faction="")):
            for what in (copy, made):
                for bind in ("boe", "boa"):
                    self.assertFalse(G.binding(what, info(bind=bind), other, alt)[0])
        self.assertTrue(G.binding(copy, info(bind="boe"), mk("C"), alt)[0])

    def test_forever_has_no_realms(self):
        """GetRealmName liefert in Forever ueberall "": Zweitcharaktere und Kontobank zaehlen trotzdem."""
        me, alt = mk("A", realm=""), mk("B", realm="")
        copy = G.Copy((1, 0, ""), "x", G.BAGS, alt.key, False)
        self.assertTrue(G.binding(copy, info(bind="boe"), me, alt)[0])
        self.assertFalse(G.binding(copy, info(bind="boe"), mk("C", realm="", faction=""), alt)[0])
        tips = {1: tip("Ring", ("Finger", ""), "+9 Intelligenz")}
        bank = box(A.BagItem(1, "Ring"), account="k", realm="", faction="Horde")
        self.assertEqual(names(plan_of(tips, mk(realm=""), banks=[bank])), {(11, "Ring")})

    def test_account_bank_only_same_account(self):
        tips = {1: tip("Ring", ("Finger", ""), "+9 Intelligenz")}
        bank = box(A.BagItem(1, "Ring"), account="k", realm="R", faction="Horde")
        self.assertEqual(names(plan_of(tips, mk(), banks=[bank])), {(11, "Ring")})
        for char in (mk(account="z"), mk(account=""), mk(realm="Anderswo"), mk(faction="Alliance")):
            self.assertEqual(plan_of(tips, char, banks=[bank]).changes, [])
        old = plan_of(tips, mk(), banks=[box(A.BagItem(1, "Ring"))])     # Kontobank ohne Kennung
        self.assertEqual((old.changes, "accountbank" in old.notes), ([], True))


class TestSafety(OfflineCase):
    """Lieber keine Empfehlung als eine falsche."""

    def test_dagger_style_keeps_good_worn_weapon(self):
        tips = {1: weapon("Gutes Schwert", "Einhändig", "Schwert", 20, "+8 Beweglichkeit"),
                2: weapon("Schrottdolch", "Einhändig", "Dolch", 2)}
        c = carrying(wearing(mk(cls="ROGUE", level=15, talents=[5, 0, 0]), s16=1), 2)
        self.assertNotIn(16, {x.slot for x in plan_of(tips, c).changes})

    def test_tank_without_shield_keeps_two_hander(self):
        tips = {1: weapon("Große Axt", "Zweihändig", "Axt", 30, "+15 Stärke"), 2: tip("Schrottschild", ("Schildhand", "Schild"), "5 Rüstung"),
                3: weapon("Schrottschwert", "Einhändig", "Schwert", 2)}
        for level in (18, 60):
            c = carrying(wearing(mk(cls="WARRIOR", level=level, talents=[0, 0, 6]), s16=1), 2, 3)
            self.assertEqual(plan_of(tips, c).changes, [])

    def test_weapon_damage_drop_is_named(self):
        tips = {1: weapon("Keule", "Zweihändig", "Stab", 30), 2: weapon("Stab", "Zweihändig", "Stab", 5, "+40 Intelligenz")}
        c = carrying(wearing(mk(), s16=1), 2)
        plan = plan_of(tips, c)
        self.assertIn("Waffenschaden je Sek. 30 → 5", "\n".join(G.plan_lines(plan)))
        self.assertIn("Waffenschaden", next(t for t in N.advise(c, [c], gear=plan) if t.id == "better").text)

    def test_unique_family_with_limit_two_and_empty_groups(self):
        ring = ("Finger", "")
        tips = {n: tip("Ring%d" % n, ring, "Einzigartig anlegbar: Zwillinge (%d)" % limit, "+%d Intelligenz" % (10 * n))
                for n, limit in ((1, 2), (2, 2), (3, 2))}
        plan = plan_of(tips, carrying(wearing(mk(), s11=1, s12=2), 3))
        self.assertEqual(names(plan), {(11, "3")})
        broken = {n: tip("Ring%d" % n, ring, "Einzigartig anlegbar: Zwillinge (1)", "+5 Intelligenz") for n in (1, 2)}
        self.assertEqual(plan_of(broken, wearing(mk(), s11=1, s12=2)).changes, [])   # unmoeglich angelegt: kein Absturz

    def test_family_across_slots(self):
        tips = {1: tip("Kopf", ("Kopf", "Stoff"), "Einzigartig anlegbar: Satz (1)", "+20 Intelligenz"),
                2: tip("Brust", ("Brust", "Stoff"), "Einzigartig anlegbar: Satz (1)", "+20 Intelligenz")}
        self.assertLess(len(plan_of(tips, carrying(mk(), 1, 2)).changes), 2)

    def test_one_broken_character_does_not_stop_the_others(self):
        real = G.plan_char

        def fail(char, *args):
            if char.name == "Kaputt":
                raise ValueError("kaputt")
            return real(char, *args)
        tips = {1: tip("Ring", ("Finger", ""), "+9 Intelligenz")}
        with mock.patch.object(G, "plan_char", fail):
            plans = G.plan_account([mk("Kaputt"), carrying(mk("Gut"), 1)], [], {(n, 0, ""): t for n, t in tips.items()})
        by = {p.name: p for p in plans}
        self.assertEqual((by["Kaputt"].notes, names(by["Gut"])), (["error"], {(11, "1")}))

    def test_unknown_style_computes_nothing(self):
        tips = {1: tip("Ring", ("Finger", ""), "+9 Beweglichkeit")}
        c = carrying(mk(cls="ROGUE", ilvl=10, ilvl_max=20), 1)
        plan = plan_of(tips, c)
        self.assertEqual((plan.guess, plan.changes, plan.notes), (True, [], ["choose"]))
        self.assertIn("Spielweise ist unbekannt", "\n".join(G.hint_lines(plan)))
        self.assertEqual(next(t for t in N.advise(c, [c], gear=plan) if t.id == "better").prio, N.MEDIUM)
        chosen = plan_of(tips, c, chosen={c.key: "rogue-combat"})
        self.assertEqual((chosen.guess, names(chosen)), (False, {(11, "1")}))

    def set_piece(self, name, slot, bonus, agi):
        return tip(name, (slot, "Leder"), "+%d Beweglichkeit" % agi, {"l": [["Wolf (2/2)", "q", 0]], "r": []}, bonus)

    def test_lost_set_bonus_and_enchant_are_named(self):
        bonus = "(2) Set : +3 Beweglichkeit."
        tips = {1: self.set_piece("Kopf", "Kopf", bonus, 5), 2: self.set_piece("Brust", "Brust", bonus, 5),
                3: tip("Neu", ("Brust", "Leder"), "+40 Beweglichkeit")}
        c = carrying(mk(cls="ROGUE", talents=[0, 9, 0]), 3)
        c.gear = [A.GearItem(1, "Kopf", 1), A.GearItem(5, "Brust", 2, ench=7)]
        data = {(1, 0, ""): tips[1], (2, 7, ""): tips[2], (3, 0, ""): tips[3]}
        plan = G.plan_account([c], [], data)[0]
        text = "\n".join(G.plan_lines(plan))
        self.assertIn("Setbonus geht verloren: Wolf: +3 Beweglichkeit.", text)
        self.assertIn("Verzauberung geht verloren: Brust", text)
        tipp = next(t for t in N.advise(c, [c], gear=plan) if t.id == "better").text
        self.assertIn("Setbonus geht verloren", tipp)

    def test_unrated_set_bonus_is_not_given_up_for_little(self):
        bonus = "(2) Set : Beschwört beim Treffen einen Wolf."
        tips = {1: self.set_piece("Kopf", "Kopf", bonus, 100), 2: self.set_piece("Brust", "Brust", bonus, 100),
                3: tip("Kaum", ("Brust", "Leder"), "+103 Beweglichkeit"), 4: tip("Viel", ("Brust", "Leder"), "+160 Beweglichkeit")}
        worn = dict(s1=1, s5=2)
        rogue = lambda: mk(cls="ROGUE", talents=[0, 9, 0])
        self.assertEqual(plan_of(tips, carrying(wearing(rogue(), **worn), 3)).changes, [])
        plan = plan_of(tips, carrying(wearing(rogue(), **worn), 4))
        self.assertEqual((names(plan), len(plan.lost)), ({(5, "4")}, 1))

    def test_tip_falls_back_without_reliable_calculation(self):
        tips = {1: tip("Ring", ("Finger", ""), "+9 Intelligenz")}

        def better(c, plan):
            return [t.text for t in N.advise(c, [c], gear=plan) if t.id == "better"]
        no_bags = wearing(mk(ilvl=10, ilvl_max=20), s11=1)
        self.assertIn("Gegenstandsstufe", better(no_bags, plan_of(tips, no_bags))[0])
        unknown = carrying(mk(ilvl=10, ilvl_max=20), 99)
        self.assertIn("Gegenstandsstufe", better(unknown, plan_of(tips, unknown))[0])
        known = carrying(wearing(mk(ilvl=10, ilvl_max=20), s11=1, s12=1), 1)
        self.assertEqual(better(known, plan_of(tips, known)), [])

    def test_below_level_60_only_clear_upgrades(self):
        tips = {1: tip("Alt", ("Brust", "Stoff"), "+10 Intelligenz"),
                2: tip("Tausch", ("Brust", "Stoff"), "Anlegen: Erhöht durch magische Zauber und Effekte verursachten Schaden und "
                       "Heilung um bis zu 4."),
                3: tip("Klar", ("Brust", "Stoff"), "+30 Intelligenz")}
        at = lambda level, n: plan_of(tips, carrying(wearing(mk(level=level, ilvl=10, ilvl_max=20), s5=1), n))
        self.assertEqual(names(at(60, 2)), {(5, "2")})          # auf Stufe 60 ein Gewinn (4 gegen 2,3 Punkte)
        low = at(30, 2)
        self.assertEqual((low.changes, low.unsure), ([], True))
        self.assertIn("Stufe 60", G.hint_lines(low)[0])
        clear = at(30, 3)
        self.assertEqual(names(clear), {(5, "3")})
        c = mk(level=30)
        tipp = next(t for t in N.advise(c, [c], gear=clear) if t.id == "better").text
        self.assertIn("Richtwert", tipp)

    def test_below_level_60_stamina_and_armor_are_not_traded_away(self):
        tips = {1: tip("Fest", ("Brust", "Leder"), "200 Rüstung", "+15 Ausdauer"),
                2: tip("Duenn", ("Brust", "Leder"), "20 Rüstung", "+2 Beweglichkeit"),
                3: tip("Stark", ("Brust", "Leder"), "20 Rüstung", "+90 Beweglichkeit")}
        at = lambda n: plan_of(tips, carrying(wearing(mk(cls="ROGUE", level=20, talents=[0, 9, 0]), s5=1), n))
        self.assertEqual((at(2).changes, at(2).unsure), ([], True))
        self.assertEqual(names(at(3)), {(5, "3")})

    def test_empty_off_hand_needs_proof_of_dual_wield(self):
        tips = {1: weapon("Schwert", "Einhändig", "Schwert", 20), 2: weapon("Dolch", "Einhändig", "Dolch", 9)}
        rogue = lambda **kw: carrying(wearing(mk(cls="ROGUE", talents=[0, 9, 0], **kw), s16=1), 2)
        self.assertEqual(plan_of(tips, rogue()).changes, [])
        self.assertEqual(names(plan_of(tips, rogue(dual_wield=True))), {(17, "2")})

    def test_mail_needs_a_noticeable_gain(self):
        tips = {1: tip("Kaum", ("Finger", ""), "+3 Beweglichkeit"), 2: tip("Deutlich", ("Finger", ""), "+20 Beweglichkeit")}
        for n, expected in ((1, set()), (2, {(11, "2")})):
            me = mk(cls="ROGUE", talents=[0, 9, 0])
            alt = carrying(mk("Alt", level=10), n)
            self.assertEqual(names(plan_of(tips, me, [alt])), expected)
        own = carrying(mk(cls="ROGUE", talents=[0, 9, 0]), 1)       # in den eigenen Taschen reicht wenig
        self.assertEqual(names(plan_of(tips, own)), {(11, "1")})

    def test_points_are_whole_numbers(self):
        tips = {1: tip("Ring", ("Finger", ""), "+9 Intelligenz")}
        head = G.plan_lines(plan_of(tips, carrying(mk(), 1)))[0]
        self.assertRegex(head, r"\+\d+ Punkte$")


class TestPlan(OfflineCase):
    TIPS = {(1, 0, ""): tip("Alte Robe", ("Brust", "Stoff"), "+2 Intelligenz"),
            (2, 0, ""): tip("Neue Robe", "Wird beim Anlegen gebunden", ("Brust", "Stoff"), "+42 Intelligenz"),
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
        char.class_file, char.dual_wield = "WARRIOR", True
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


def reference(char, profile, sets, infos, worn, bags, base_hit):
    """Unabhaengig von der Suche: jede erlaubte Ausruestung einzeln. -> (Punkte abzueglich Wechsel, {Platz: Nummer})"""
    weights = profile.weights
    level_60 = char.level >= 60

    def values(gear):
        out = {}
        for slot, n in gear.items():
            stats = dict(infos[n].stats)
            pre = {16: "mh", 17: "oh"}.get(slot)
            if pre and infos[n].dps:
                stats[pre + "_dps"], stats[pre + "_hit"] = infos[n].dps, infos[n].avg_hit
            for k, v in stats.items():
                out[k] = out.get(k, 0) + v
        return out

    def with_sets(gear):
        out, pieces = values(gear), {}
        for n in set(gear.values()):
            pieces[infos[n].set_name] = pieces.get(infos[n].set_name, 0) + 1
        for name, count in pieces.items():
            for need, stats, _text in sets.get(name, ()):
                if count >= need:
                    for k, v in stats.items():
                        out[k] = out.get(k, 0) + v
        return out

    def capped_hit(hit):
        total, low, slope = 0.0, 0.0, weights.get("hit", 0)
        for limit, after in profile.hit_caps:
            total += slope * max(0.0, min(hit, limit) - low)
            low, slope = limit, after
        return total + slope * max(0.0, hit - low)

    def worth(k, v):
        if k == "hit":
            return capped_hit(base_hit + v)
        if k == "exp":
            return weights.get("exp", 0) * (min(v, profile.exp_cap) if profile.exp_cap else v)
        return weights.get(k, 0) * v

    def points(stats):
        return sum(worth(k, v) for k, v in stats.items()) + (0 if "hit" in stats else capped_hit(base_hit))

    def clear(new, old):
        deltas = [worth(k, new.get(k, 0)) - worth(k, old.get(k, 0)) for k in set(new) | set(old)]
        win, loss = sum(d for d in deltas if d > 0), -sum(d for d in deltas if d < 0)
        lost = old.get("sta", 0) - new.get("sta", 0) + (old.get("armor", 0) - new.get("armor", 0)) / 10
        loss += max(0, lost) * max(weights.get(k, 0) for k in ("str", "agi", "int", "sd", "heal"))
        return win > 0 and win >= 2 * loss

    def fits(a, b):
        x, y = infos[a], infos[b]
        return a != b and not (x.family and x.family == y.family and x.family_limit < 2)

    free = lambda *kinds: [n for n in bags if infos[n].slot in kinds]
    groups = []
    for slot, kind in ((1, "head"), (5, "chest")):
        groups.append([{slot: n} for n in free(kind)] + [{slot: worn[slot]} if slot in worn else {}])
    have = {s: worn[s] for s in (11, 12) if s in worn}
    pool = list(have.values()) + free("finger")
    rings = [dict(have)]
    for size in range(len(have), 3):
        for combo in itertools.combinations(range(len(pool)), size):
            chosen = [pool[i] for i in combo]
            if size == 2 and not fits(*chosen):
                continue
            places, out, rest = [11, 12], {}, []
            for n in chosen:
                home = next((s for s in places if have.get(s) == n), None)
                if home:
                    out[home] = n
                    places.remove(home)
                else:
                    rest.append(n)
            for n in rest:
                out[places.pop(0)] = n
            rings.append(out)
    groups.append(rings)
    now = {s: worn[s] for s in (16, 17) if s in worn}
    mh, oh = now.get(16), now.get(17)
    dual = char.dual_wield or bool(oh and infos[oh].type != "shield")
    mains = free("1h", "2h") + ([mh] if mh else [])
    offs = free("oh") + (free("1h") if dual else []) + ([oh] if oh else [])
    hands = [now]
    for m in mains + ([] if mh else [None]):
        two = bool(m) and infos[m].slot == "2h"              # raeumt auch die Nebenhand
        for o in [None] if two else offs + ([] if oh else [None]):
            if m and o and not fits(m, o):
                continue
            if profile.daggers and mh and infos[mh].type == "dagger" and m != mh and (not m or infos[m].type != "dagger"):
                continue
            if (profile.kind == "tank" and char.class_file != "DRUID" and oh and infos[oh].type == "shield"
                    and (not o or infos[o].type != "shield")):
                continue
            hands.append({k: v for k, v in ((16, m), (17, o)) if v})
    groups.append(hands)
    if not level_60:
        groups = [[g for g in group if g == {s: n for s, n in worn.items() if s in slots} or
                   clear(values(g), values({s: n for s, n in worn.items() if s in slots}))]
                  for group, slots in zip(groups, ((1,), (5,), (11, 12), (16, 17)))]
    best = None
    for combo in itertools.product(*groups):
        gear = {s: n for part in combo for s, n in part.items()}
        families = {}
        for n in gear.values():
            if infos[n].family:
                families.setdefault(infos[n].family, []).append(infos[n].family_limit)
        if any(len(v) > min(v) for v in families.values()):
            continue
        value = points(with_sets(gear)) - sum(G.MIN_GAIN for s, n in gear.items() if n not in worn.values())
        if best is None or value > best[0] + 1e-9:
            best = (value, gear)
    value, gear = best
    old, new = with_sets(worn), with_sets(gear)
    kept = points(old)
    if points(new) - kept < G.MIN_GAIN or (not level_60 and not clear(new, old)):
        return kept, dict(worn)
    return value, gear


class TestRulesExact(OfflineCase):
    def random_case(self, rng):
        cls, ident = rng.choice((("WARRIOR", "warrior-prot"), ("WARRIOR", "warrior-fury"), ("ROGUE", "rogue-combat"),
                                 ("ROGUE", "rogue-daggers"), ("SHAMAN", "shaman-enh"), ("PALADIN", "paladin-ret")))
        sets = {name: [(2, {rng.choice(("str", "agi", "hit", "crit")): rng.randint(1, 30)}, "t")] for name in ("S", "T")}
        infos, worn, bags = {}, {}, []

        def make(kind):
            n = len(infos) + 1
            i = G.ItemInfo(name=str(n), slot=kind, stats={k: rng.randint(1, 15) for k in
                                                          rng.sample(["str", "agi", "sta", "int", "hit", "exp", "armor"], 2)})
            if kind in ("1h", "2h", "oh"):
                i.type = rng.choice({"1h": ("sword", "dagger"), "2h": ("axe", "mace"), "oh": ("shield", "sword")}[kind])
                if i.type != "shield":
                    i.dps, i.avg_hit = rng.randint(1, 30), rng.randint(1, 60)
            if rng.random() < 0.3:
                i.set_name = rng.choice("ST")
                i.set_bonuses = sets[i.set_name]
            elif rng.random() < 0.2:
                i.family, i.family_limit = "F", rng.choice((1, 2))
            i.unique = kind in ("finger", "1h") and rng.random() < 0.2
            infos[n] = i
            return n
        for slot, kind in ((1, "head"), (5, "chest"), (11, "finger"), (12, "finger"), (16, rng.choice(("1h", "1h", "2h")))):
            if rng.random() < 0.7:
                worn[slot] = make(kind)
        if (16 not in worn or infos[worn[16]].slot != "2h") and rng.random() < 0.6:
            worn[17] = make("oh")
        for _ in range(rng.randint(1, 8)):
            bags.append(make(rng.choice(("head", "chest", "finger", "finger", "1h", "2h", "oh"))))
        if worn.get(11) and worn.get(12):
            infos[worn[12]].family = "" if infos[worn[12]].family == infos[worn[11]].family else infos[worn[12]].family
        fam = [n for n in worn.values() if infos[n].family]
        for n in fam[1:]:
            infos[n].family = ""            # angelegt ist immer etwas Erlaubtes
        level = rng.choice((60, 60, 45))
        char = mk(cls=cls, level=level, dual_wield=rng.random() < 0.5)
        off = infos[worn[17]] if 17 in worn else None
        if not all(G.can_use(infos[n], char, off) for n in list(worn.values()) + bags):
            bags = [n for n in bags if G.can_use(infos[n], char, off)]
            worn = {s: n for s, n in worn.items() if G.can_use(infos[n], char, off)}
        if rng.random() < 0.5:
            char.base = {"hit": float(rng.randint(0, 30))}
        char.gear = [A.GearItem(s, str(n), n) for s, n in worn.items()]
        return char, G.PROFILES[ident], sets, infos, worn, bags

    def test_plan_matches_every_allowed_outfit(self):
        rng = random.Random(23)
        changed = 0
        for run in range(1500):
            char, profile, sets, infos, worn, bags = self.random_case(rng)
            keyed = {(n, 0, ""): i for n, i in infos.items()}
            items = [G.Copy((n, 0, ""), str(n), G.BAGS, char.key) for n in bags]
            plan = G.plan_char(char, items, keyed, profile)
            gear = dict(worn)
            for x in plan.changes:
                if x.name:
                    gear[x.slot] = int(x.name)
                else:
                    gear.pop(x.slot, None)
            changed += bool(plan.changes)
            worn_hit = sum(infos[n].stats.get("hit", 0) for n in worn.values())
            pieces = {}
            for n in worn.values():
                pieces[infos[n].set_name] = pieces.get(infos[n].set_name, 0) + 1
            worn_hit += sum(st.get("hit", 0) for name, c in pieces.items() for need, st, _t in sets.get(name, ()) if c >= need)
            base_hit = max(0.0, char.base["hit"] - worn_hit) if char.base else 0.0
            value, best = reference(char, profile, sets, infos, worn, bags, base_hit)
            mine = self.value_of(char, profile, sets, infos, worn, gear, base_hit)
            self.assertAlmostEqual(mine, value, places=6, msg="Fall %d: %r statt %r (angelegt %r)" % (run, gear, best, worn))
        self.assertGreater(changed, 400)

    def value_of(self, char, profile, sets, infos, worn, gear, base_hit):
        counts = {}
        for n in set(gear.values()):
            if infos[n].set_name:
                counts[infos[n].set_name] = counts.get(infos[n].set_name, 0) + 1
        total = {}
        for slot, n in gear.items():
            for k, v in G.item_stats(infos[n], slot).items():
                total[k] = total.get(k, 0) + v
        points = G.score(G.linear(total, profile), total.get("hit", 0), total.get("exp", 0), counts, sets, profile, base_hit)
        if gear == worn:
            return points
        return points - sum(G.MIN_GAIN for n in gear.values() if n not in worn.values())


class TestSettings(OfflineCase):
    def test_roundtrip_and_data(self):
        mgr = SimpleNamespace(paths=SimpleNamespace(config_dir=self.wfa_home))
        self.assertEqual(G.load_settings(mgr), {"profile": {}, "first": ""})
        G.save_settings(mgr, {"profile": {"a": "mage", "b": "quatsch"}, "first": "a"})
        self.assertEqual(G.load_settings(mgr), {"profile": {"a": "mage"}, "first": "a"})

    def test_new_companion_fields(self):
        raw = {"bags": {"at": 1, "slots": 1, "used": 1, "items": [{"id": 5, "bound": True}]},
               "recipes": {"197": {"name": "Schneiderei", "items": [{"id": 9, "name": "Robe"}]}},
               "talents": [0, 3, 1], "base": {"str": 10, "hit": 2, "quatsch": 1}, "name": "Aria", "realm": "R"}
        db = A.C.CompanionDB()
        db.characters = {"R-Aria": raw}
        c = A.characters(db)[0]
        self.assertEqual((c.bags.items[0].bound, c.talents, c.base), (True, [0, 3, 1], {"str": 10, "hit": 2}))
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
        for part in ("Aria – Schaden", "Brust: Neue Robe – aus deinen Taschen", "+40 Intelligenz"):
            self.assertIn(part, text)


@unittest.skipUnless(HAVE_GUI, "GTK/Xvfb nicht verfuegbar (WFA_GUI_TESTS=1 unter xvfb-run setzen)")
class TestGearWindow(OfflineCase):
    TIPS = {(1, 0, ""): tip("Alter Ring", ("Finger", ""), "+1 Intelligenz"),
            (2, 0, ""): tip("Neuer Ring", ("Finger", ""), "+30 Intelligenz"),
            (3, 0, ""): {"name": "kaputt", "lines": [None]}}

    def setUp(self):
        super().setUp()
        mgr = core.Manager(addons_dir=make_wow(self.tmp))
        A.save_settings(mgr, icons=False)
        with mock.patch.object(wfa_gui.App, "update_subtitle"):
            self.app = wfa_gui.App(mgr, argparse.Namespace(screenshot=None, screenshot_delay=1.0, screenshot_dialog=None, tray=False))
        self.addCleanup(self.app.win.destroy)
        patch = mock.patch.object(G.I, "cached_tooltip", lambda _c, i, e, b, _l: self.TIPS.get((i, e, b)))
        patch.start()
        self.addCleanup(patch.stop)

    def pump(self, until, timeout=8.0):
        end = time.time() + timeout
        while time.time() < end and not until():
            while Gtk.events_pending():
                Gtk.main_iteration()
            time.sleep(0.01)
        self.assertTrue(until())

    def open(self, chars, banks=(), key=None):
        dialog = U.GearDialog(self.app, chars, list(banks), key)
        self.addCleanup(dialog.d.destroy)
        dialog.d.show_all()
        self.pump(lambda: not dialog.busy and dialog.res is not None)
        return dialog

    def test_open_select_and_choose_style(self):
        mage = carrying(wearing(mk("Anna"), s11=1, s12=1), 2)
        rogue = carrying(mk("Bert", cls="ROGUE", level=50), 2)
        d = self.open([mage, rogue], key=mage.key)
        self.assertEqual([(r[0], r[1], r[3]) for r in d.store],            # eigener Ring und der des Zweitcharakters
                         [("Finger 1", "2", "aus deinen Taschen"), ("Finger 2", "2", "Bert schickt es")])
        self.assertIn("+", d.total.get_text())
        self.assertNotIn(".", d.store[0][4])
        d.who.set_active_id(rogue.key)
        self.assertEqual((d.style.get_active_id(), len(d.store)), (None, 0))
        self.assertEqual(d.total.get_text(), "Bitte zuerst die Spielweise wählen.")
        self.assertIn("Spielweise ist unbekannt", d.extra.get_text())
        d.style.set_active_id("rogue-combat")
        self.pump(lambda: not d.busy and not d.res.plan(rogue.key).guess)
        self.assertEqual(G.load_settings(self.app.mgr)["profile"], {rogue.key: "rogue-combat"})
        self.assertEqual(d.style.get_active_id(), "rogue-combat")
        d.first.set_active(True)
        self.pump(lambda: not d.busy)
        self.assertEqual(G.load_settings(self.app.mgr)["first"], rogue.key)

    def test_empty_and_broken_data(self):
        empty = mk("Leer")
        broken = carrying(wearing(mk("Kaputt"), s11=3), 3, 99)
        unknown = mk("Ohne", cls="")
        d = self.open([empty, broken, unknown], [box()], key=empty.key)
        for char in (empty, broken, unknown):
            d.who.set_active_id(char.key)
            self.assertEqual(len(d.store), 0)
            self.assertTrue(d.total.get_text())
        self.assertIn("Klasse unbekannt", d.total.get_text())
        self.assertFalse(d.copy_btn.get_sensitive())
        d.on_copy()

    def test_no_characters(self):
        with mock.patch.object(wfa_gui, "message") as message:
            self.assertIsNone(U.open_gear(self.app, [], []))
        message.assert_called_once()
