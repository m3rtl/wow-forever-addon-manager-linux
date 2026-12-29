#!/usr/bin/env python3
"""Erzeugt die Tabellen des Addons ForeverPeril aus cmangos/classic-db (GPL-3.0) und den Deathlog-Summen.

  python3 -I -c "import sys; sys.path.insert(0, 'tools/peril'); import gen; gen.main()" \\
      ClassicDB.sql.gz --deaths all.json --out addons/ForeverPeril
oder einfach: python3 tools/peril/gen.py ClassicDB.sql.gz --deaths all.json --out addons/ForeverPeril
(all.json erzeugt deathlog_agg.py)
"""
from __future__ import annotations

import argparse
import collections
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import deathlog_agg  # noqa: E402
import sqldump  # noqa: E402

TABLES = ("creature_template", "creature", "creature_spawn_entry", "spawn_group_entry",
          "creature_template_classlevelstats", "creature_spell_list", "creature_template_spells",
          "creature_ai_scripts", "spell_template", "item_template", "quest_template", "creature_loot_template",
          "player_classlevelstats", "player_levelstats")

# Faehigkeiten (Bitmaske, dieselben Werte wie in Model.lua und wfa_peril.py)
STUN, FEAR, SLEEP, SNARE, SILENCE, HEAL, SUMMON, FLEE, ENRAGE, CASTER, DOT, CHARM = (1 << i for i in range(12))
UNKNOWN = 1 << 12      # Boss, dessen Faehigkeiten im Servercode stecken und hier fehlen
LEVEL_DOUBT = 1 << 13  # beschworen und weit ueber den Opfern: die Stufe der Vorlage ist nicht belegt
DOUBT_GAP = 15
AURA_FLAGS = {12: STUN, 7: FEAR, 5: SLEEP, 26: SNARE, 33: SNARE, 27: SILENCE, 2: CHARM, 6: CHARM}
DOT_TICKS = 4          # Dauer steht nicht in der Datenbank; vier Ticks sind ein mittlerer Wert
CRITTER = 8


def _n(row, key, default=0):
    v = row.get(key)
    return default if v is None else v


def spell_info(sp, level):
    """-> (Direktschaden, Schaden ueber Zeit, Faehigkeiten) eines Zaubers bei Gegnerstufe level."""
    direct = dot = 0.0
    flags = 0
    if not sp:
        return 0, 0, 0
    for i in "123":
        eff, aura = _n(sp, "Effect" + i), _n(sp, "EffectApplyAuraName" + i)
        val = _n(sp, "EffectBasePoints" + i) + (_n(sp, "EffectBaseDice" + i) + _n(sp, "EffectDieSides" + i)) / 2
        val += _n(sp, "EffectRealPointsPerLevel" + i) * max(0, level - _n(sp, "SpellLevel", level))
        target = _n(sp, "EffectImplicitTargetA" + i)
        if eff in (2, 9) and target != 1:
            direct += max(0, val)
        elif eff in (17, 58, 121):          # zusaetzlicher Waffenschaden
            direct += max(0, val)
        elif eff == 10 or (eff == 6 and aura == 8):
            flags |= HEAL
        elif eff in (28, 41, 42, 56, 73, 74):
            flags |= SUMMON
        elif eff == 6:
            if aura in (3, 53, 89) and target != 1:
                amp = _n(sp, "EffectAmplitude" + i) or 3000
                dot += max(0, val) * (DOT_TICKS if amp >= 1000 else 1)
                flags |= DOT
            elif aura in AURA_FLAGS and target != 1:
                flags |= AURA_FLAGS[aura]
            elif aura in (79, 138, 99) and val > 0 and target == 1:
                flags |= ENRAGE
    return direct, dot, flags


class Abilities:
    """Sammelt je Gegner (Zauber, Wiederholzeit in s oder 0 = einmalig)."""

    def __init__(self, db):
        self.spells = {s["Id"]: s for s in db["spell_template"]}
        self.lists = collections.defaultdict(list)
        for r in db["creature_spell_list"]:
            period = (r["RepeatMin"] + r["RepeatMax"]) / 2000 if r["RepeatMax"] > 0 else 0
            self.lists[r["Id"]].append((r["SpellId"], period))
        self.template = collections.defaultdict(list)
        for r in db["creature_template_spells"]:
            for i in range(1, 11):
                if r.get("spell%d" % i):
                    self.template[r["entry"]].append((r["spell%d" % i], 0))
        self.ai = collections.defaultdict(list)
        self.flee = set()
        for r in db["creature_ai_scripts"]:
            period = 0
            if r["event_type"] in (0, 9):   # Zeitgeber im Kampf bzw. Reichweite
                lo, hi = (r["event_param3"], r["event_param4"])
                period = (lo + hi) / 2000 if hi > 0 else 0
            for i in (1, 2, 3):
                action, p1 = r["action%d_type" % i], r["action%d_param1" % i]
                if action == 11:
                    self.ai[r["creature_id"]].append((p1, period))
                elif action in (25, 39):    # fliehen / Hilfe rufen
                    self.flee.add(r["creature_id"])

    def of(self, tpl, level):
        """-> (Zauberschaden je Sekunde, groesster Einzelschlag, Faehigkeiten)"""
        cid = tpl["Entry"]
        casts = self.ai.get(cid, []) + self.template.get(cid, []) + self.lists.get(_n(tpl, "SpellList"), [])
        best = {}
        for sid, period in casts:
            best[sid] = max(period, best.get(sid, 0))
        dps = burst = 0.0
        flags = FLEE if cid in self.flee else 0
        for sid, period in best.items():
            direct, dot, f = spell_info(self.spells.get(sid), level)
            flags |= f
            burst = max(burst, direct)
            total = direct + dot
            if total > 0:
                # einmalige Zauber: ueber einen mittleren Kampf von 20 s verteilt
                dps += total / max(3.0, period or 20.0)
                if direct > 0:
                    flags |= CASTER
        return dps, burst, flags


def level_stats(tpl, level, cls):
    """Leben, mittlerer Treffer und Ruestung bei einer Stufe, so wie cmangos sie berechnet."""
    base = cls.get((level, tpl["UnitClass"]))
    speed = (tpl["MeleeBaseAttackTime"] or 2000) / 1000
    mult = tpl["DamageMultiplier"]
    if base and mult >= 0 and base["BaseDamageExp0"] > 0:
        dmg = base["BaseDamageExp0"] * (tpl["DamageVariance"] or 1) * 1.25 + base["BaseMeleeAttackPower"] / 14
        hit = dmg * speed * mult
        hp = base["BaseHealthExp0"] * tpl["HealthMultiplier"]
        armor = base["BaseArmor"] * tpl["ArmorMultiplier"]
        if hp > 0:
            return hp, hit, armor
    lo, hi = tpl["MinLevel"], tpl["MaxLevel"]
    t = (level - lo) / (hi - lo) if hi > lo else 0
    hp = tpl["MinLevelHealth"] + (tpl["MaxLevelHealth"] - tpl["MinLevelHealth"]) * t
    return hp, (tpl["MinMeleeDmg"] + tpl["MaxMeleeDmg"]) / 2, tpl["Armor"]


def quantile(counter, share):
    """Stufe, unter der der Anteil share der Todesfaelle liegt (0 ohne Daten)."""
    left = sum(counter.values()) * share if counter else 0
    for level in sorted(counter or ()):
        left -= counter[level]
        if left <= 0:
            return level
    return 0


def creatures(db, deaths):
    spawned = {r["id"] for r in db["creature"]} | {r["entry"] for r in db["creature_spawn_entry"]}
    spawned |= {r.get("Entry", r.get("entry")) for r in db["spawn_group_entry"]}
    killers = collections.Counter()
    for (src, _l, _c, _a), n in deaths.items():
        killers[src] += n
    victims = collections.defaultdict(collections.Counter)
    for (src, level, _c, _a), n in deaths.items():
        victims[src][level] += n
    cls = {(r["Level"], r["Class"]): r for r in db["creature_template_classlevelstats"]}
    ab = Abilities(db)
    out, names = {}, {}
    for t in db["creature_template"]:
        cid = t["Entry"]
        killer = killers.get(cid, 0) >= 3
        if not killer and (cid not in spawned or t["NpcFlags"] or t["Faction"] == 35):
            continue
        if t["CreatureType"] == CRITTER or t["UnitFlags"] & 0x2 or not 1 <= t["MinLevel"] <= 63:
            continue
        lo, hi = t["MinLevel"], max(t["MinLevel"], min(63, t["MaxLevel"]))
        hp1, hit1, _a = level_stats(t, lo, cls)
        hp2, hit2, armor = level_stats(t, hi, cls)
        if hp2 <= 1:
            continue
        sdps, burst, flags = ab.of(t, hi)
        script = t.get("ScriptName") or ""
        if script.startswith("boss_") or (t["Rank"] == 3 and (script or not (sdps or burst or flags))):
            flags |= UNKNOWN
        seen_at = quantile(victims.get(cid), 0.75)
        if cid not in spawned and seen_at and lo - seen_at >= DOUBT_GAP:
            flags |= LEVEL_DOUBT
        out[cid] = [lo, hi, round(hp1), round(hp2), round(hit1), round(hit2),
                    round((t["MeleeBaseAttackTime"] or 2000) / 100), round(armor), t["Rank"], t["CreatureType"],
                    round(sdps, 1), round(burst), flags, killers.get(cid, 0), quantile(victims.get(cid), 0.75)]
        names[cid] = t["Name"]
    return out, names


def by_level(deaths, table):
    """Gegner -> [Stufe, Tode, Stufe, Tode, ...]: woran Charaktere dieser Stufe gestorben sind."""
    per = collections.defaultdict(collections.Counter)
    for (src, level, _c, _a), n in deaths.items():
        if src in table:
            per[src][level] += n
    return {src: [x for level in sorted(c) for x in (level, c[level])] for src, c in per.items()}


def zones(deaths, table, minimum=15):
    """Gebiet (uiMapID) -> Gegner, an denen dort Spieler gestorben sind (haeufigste zuerst)."""
    per = collections.Counter()
    for (src, _l, _c, area), n in deaths.items():
        if src in table:
            per[(area, src)] += n
    out = collections.defaultdict(list)
    for (area, src), n in per.most_common():
        if 1411 <= area <= 1458 and area not in (1414, 1415) and n >= minimum:
            out[area].append(src)
    return dict(out)


def quests(db, table):
    """Quests mit Toetungs- oder Beuteziel: [Mindeststufe, Queststufe, Gegner...]."""
    drops = collections.defaultdict(list)
    for r in db["creature_loot_template"]:
        if r["ChanceOrQuestChance"] < 0 and r["entry"] in table:    # nur waehrend der Quest
            drops[r["item"]].append((abs(r["ChanceOrQuestChance"]), r["entry"]))
    loot = {r["Entry"]: r for r in db["creature_template"]}
    by_loot = collections.defaultdict(list)
    for cid in table:
        by_loot[loot[cid]["LootId"]].append(cid)
    out, titles = {}, {}
    for q in db["quest_template"]:
        mobs = []
        for i in "1234":
            target = q["ReqCreatureOrGOId" + i]
            if target > 0 and target in table:
                mobs.append(target)
            item = q["ReqItemId" + i]
            if item and item in drops:
                best = sorted(drops[item], reverse=True)[:3]
                for _chance, entry in best:
                    mobs.extend(by_loot.get(entry, [])[:2])
        level = q["QuestLevel"]
        if not mobs or not 1 <= level <= 63 or not q["Title"]:
            continue
        out[q["entry"]] = [q["MinLevel"], level, *sorted(set(mobs))[:8]]
        titles[q["entry"]] = q["Title"]
    return out, titles


def potions(db):
    """Heiltraenke und Gesundheitssteine: Gegenstand -> (mittlere Heilung, Mindeststufe)."""
    spells = {s["Id"]: s for s in db["spell_template"]}
    out = {}
    for it in db["item_template"]:
        name = it["name"] or ""
        if it["class"] != 0 or not ("Healing Potion" in name or "Healthstone" in name
                                    or "Rejuvenation Potion" in name):
            continue
        sp = spells.get(it["spellid_1"])
        if not sp:
            continue
        for i in "123":
            if _n(sp, "Effect" + i) == 10:
                heal = _n(sp, "EffectBasePoints" + i) + (_n(sp, "EffectBaseDice" + i) + _n(sp, "EffectDieSides" + i)) / 2
                if heal > 0:
                    out[it["entry"]] = (round(heal), it["RequiredLevel"])
    return out


def reference(db, table):
    """Vergleichswerte je Stufe: Leben eines normalen Gegners (Median) und Grundleben je Klasse."""
    hps = collections.defaultdict(list)
    for v in table.values():
        if v[8] == 0 and v[0] <= 60:
            for level, hp in ((v[0], v[2]), (v[1], v[3])):
                if level <= 60:
                    hps[level].append(hp)
    ref, last = {}, 40
    for level in range(1, 64):
        vals = sorted(hps.get(level, ()))
        if vals:
            last = max(last, vals[len(vals) // 2])      # monoton, einzelne Ausreisser-Stufen glaetten
        ref[level] = last
    sta = collections.defaultdict(list)
    for r in db["player_levelstats"]:
        sta[(r["class"], r["level"])].append(r["sta"])
    hp = collections.defaultdict(dict)
    for r in db["player_classlevelstats"]:
        stam = sta.get((r["class"], r["level"]))
        if stam and r["level"] <= 60:
            s = sum(stam) / len(stam)
            # die ersten 20 Ausdauer geben je 1, jede weitere 10 Lebenspunkte
            hp[r["class"]][r["level"]] = round(r["basehp"] + min(s, 20) + max(0, s - 20) * 10)
    return ref, {c: [v[i] for i in sorted(v)] for c, v in hp.items()}


HEADER = """-- ForeverPeril: erzeugt von tools/peril/gen.py, nicht von Hand aendern.
-- Daten: cmangos/classic-db (GPL-3.0), Todeszahlen: aaronma37/Deathlog (GPL-3.0, nur Summen). Siehe LICENSE.
"""


def lua_str(s: str) -> str:
    return '"' + s.replace("\\", "\\\\").replace('"', '\\"').replace("\n", " ") + '"'


def _num(v) -> str:
    return str(int(v)) if float(v).is_integer() else str(v)


def _block(name, rows):
    return ["ns.%s = {" % name] + ["[%d]={%s}," % (k, v) for k, v in sorted(rows.items())] + ["}"]


def write(out_dir, table, names, zone, quest, titles, potion, ref, levels):
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    data = [HEADER + "local _, ns = ...", "-- {minL,maxL,hpMin,hpMax,hitMin,hitMax,speed*10,armor,rank,type,"
            "spellDps,burst,flags,deaths,victimLevel}"]
    data += _block("mobs", {k: ",".join(_num(x) for x in v) for k, v in table.items()})
    data += _block("zones", {k: ",".join(map(str, v)) for k, v in zone.items()})
    data += ["-- {Heilung, Mindeststufe}"] + _block("potions", {k: "%d,%d" % v for k, v in potion.items()})
    data += ["-- Leben eines normalen Gegners je Stufe; Grundleben je Klasse und Stufe"]
    data += ["ns.refHp = {%s}" % ",".join(str(ref[0][i]) for i in sorted(ref[0]))]
    data += _block("classHp", {c: ",".join(map(str, v)) for c, v in ref[1].items()})
    (out / "Data.lua").write_text("\n".join(data) + "\n", "utf-8", newline="\n")
    q = [HEADER + "local _, ns = ...", "-- {Mindeststufe, Queststufe, Gegner...}"]
    q += _block("quests", {k: ",".join(map(str, v)) for k, v in quest.items()})
    (out / "Quests.lua").write_text("\n".join(q) + "\n", "utf-8", newline="\n")
    d = [HEADER + "-- Tode je Gegnerstufe des Opfers: {Stufe,Tode,...}; das Addon laedt diese Datei nicht.",
         "local _, ns = ..."]
    d += _block("byLevel", {k: ",".join(map(str, v)) for k, v in levels.items()})
    (out / "Deaths.lua").write_text("\n".join(d) + "\n", "utf-8", newline="\n")
    n = [HEADER + "-- Englische Namen fuer Manager und Webseite; das Addon laedt diese Datei nicht.",
         "local _, ns = ...", "ns.names = {"]
    n += ["[%d]=%s," % (k, lua_str(v)) for k, v in sorted(names.items())] + ["}", "ns.titles = {"]
    n += ["[%d]=%s," % (k, lua_str(v)) for k, v in sorted(titles.items())] + ["}"]
    (out / "Names.lua").write_text("\n".join(n) + "\n", "utf-8", newline="\n")


def build(sql, deaths_file, out_dir):
    db = sqldump.tables(sql, TABLES)
    deaths = deathlog_agg.load(deaths_file)
    table, names = creatures(db, deaths)
    zone = zones(deaths, table)
    quest, titles = quests(db, table)
    write(out_dir, table, names, zone, quest, titles, potions(db), reference(db, table),
          by_level(deaths, table))
    return {"mobs": len(table), "zones": len(zone), "quests": len(quest)}


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("sql")
    ap.add_argument("--deaths", required=True)
    ap.add_argument("--out", required=True)
    a = ap.parse_args(argv)
    print(build(a.sql, a.deaths, a.out))


if __name__ == "__main__":
    main()
