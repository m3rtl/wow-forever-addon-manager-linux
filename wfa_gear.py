"""Staerkste Ausruestung aus allem, was das Konto besitzt (GUI-frei): Werte aus den Tooltips lesen, Regeln zum
Anlegen und Verschicken, Bewertung mit Werte-Gewichten und eine exakte Suche je Charakter.

Die Gewichte stammen aus den Voreinstellungen von wowsims/forever (MIT, https://github.com/wowsims/forever,
ui/specs/<Klasse>/<Spielweise>/presets.ts) samt der dortigen Caps. Sie gelten fuer Stufe 60; darunter sind sie
ein Richtwert. Wo die Quelle keine Gewichte hat, werden die einer verwandten Spielweise genommen und so
gekennzeichnet. Waffentempo bleibt unbewertet: die Tempo-Gewichte der Quelle gelten nur nahe ihrer Endausruestung
und wuerden bei kleinen Stufen schwache schnelle Waffen bevorzugen.

Gerechnet wird nur hier auf dem Rechner. Werte, die ein Tooltip nicht zeigt, gibt es nicht: unbekannte Teile
bleiben unangetastet."""
from __future__ import annotations

import json
import os
import re
import tempfile
from dataclasses import dataclass, field

import wfa_arsenal as A
import wfa_i18n
import wfa_icons as I
import wfa_insights as N
from wfa_i18n import N_, _, ngettext

# ---------------------------------------------------------------- Werte aus dem Tooltip

# Waehrend der Suche zaehlen Prozentwerte (Treffer, Krit, Tempo, Waffenkunde, Ausweichen, Parieren) als Prozent.
STAT_NAMES = {
    "str": N_("Stärke"), "agi": N_("Beweglichkeit"), "sta": N_("Ausdauer"), "int": N_("Intelligenz"), "spi": N_("Willenskraft"),
    "armor": N_("Rüstung"), "ap": N_("Angriffskraft"), "rap": N_("Distanzangriffskraft"), "fap": N_("Angriffskraft in Tiergestalt"),
    "sd": N_("Zauberschaden"), "heal": N_("Heilung"), "arcane": N_("Arkanschaden"), "fire": N_("Feuerschaden"),
    "frost": N_("Frostschaden"), "holy": N_("Heiligschaden"), "nature": N_("Naturschaden"), "shadow": N_("Schattenschaden"),
    "pen": N_("Zauberdurchschlag"), "hit": N_("Trefferchance %"), "crit": N_("Kritische Treffer %"), "haste": N_("Tempo %"),
    "exp": N_("Waffenkunde %"), "arp": N_("Rüstungsdurchschlag"), "def": N_("Verteidigung"), "dodge": N_("Ausweichen %"),
    "parry": N_("Parieren %"), "block": N_("Blockchance %"), "blockv": N_("Blockwert"), "mp5": N_("Mana je 5 Sek."),
    "hp5": N_("Leben je 5 Sek."), "res": N_("Widerstand"),
}
_WORDS = {
    "stärke": "str", "strength": "str", "beweglichkeit": "agi", "agility": "agi", "ausdauer": "sta", "stamina": "sta",
    "intelligenz": "int", "intellect": "int", "willenskraft": "spi", "spirit": "spi", "rüstung": "armor", "armor": "armor",
    "angriffskraft": "ap", "attack power": "ap", "distanzangriffskraft": "rap", "ranged attack power": "rap",
    "verteidigung": "def", "defense": "def", "blockwert": "blockv", "block value": "blockv",
}
_SCHOOLS = {"arkan": "arcane", "arcane": "arcane", "feuer": "fire", "fire": "fire", "frost": "frost", "heilig": "holy", "holy": "holy",
            "natur": "nature", "nature": "nature", "schatten": "shadow", "shadow": "shadow"}
_PRIMARY = ("str", "agi", "sta", "int", "spi")

_NUM = r"(\d+(?:[.,]\d+)?)"


def _f(s) -> float:
    return float(s.replace(",", "."))


def _rx(*pairs):
    return [(re.compile(p, re.I), k) for p, k in pairs]


# Saetze hinter „Anlegen:“ bzw. in Setboni und Verzauberungen. Schluessel: Liste der Werte je Zahl im Satz.
_SENTENCES = _rx(
    (r"^erhöht durch sämtliche zauber und magische effekte verursachte heilung um bis zu (\d+) und den verursachten schaden um bis zu (\d+)\.?$",
     ("heal", "sd")),
    (r"^erhöht durch magische zauber und effekte verursachte heilung um bis zu (\d+) und den verursachten schaden um bis zu (\d+)\.?$", ("heal", "sd")),
    (r"^increases healing done by up to (\d+) and damage done by up to (\d+) for all magical spells and effects\.?$", ("heal", "sd")),
    (r"^erhöht durch magische zauber und effekte verursachten schaden und heilung um bis zu (\d+)\.?$", (("heal", "sd"),)),
    (r"^increases damage and healing done by magical spells and effects by up to (\d+)\.?$", (("heal", "sd"),)),
    (r"^erhöht die durch magische zauber und effekte verursachte heilung um bis zu (\d+)\.?$", ("heal",)),
    (r"^increases healing done by (?:spells and effects|magical spells and effects) by up to (\d+)\.?$", ("heal",)),
    (r"^erhöht den (?:von|durch) magische[nr]? zauber[n]? und effekte[n]? verursachten schaden um bis zu (\d+)\.?$", ("sd",)),
    (r"^increases damage done by magical spells and effects by up to (\d+)\.?$", ("sd",)),
    (r"^(?:verbessert|erhöht) eure trefferchance um " + _NUM + r" ?%\.?$", ("hit",)),
    (r"^improves your chance to hit by " + _NUM + r"%\.?$", ("hit",)),
    (r"^erhöht eure chance, mit zaubern zu treffen, um " + _NUM + r" ?%\.?$", ("hit",)),
    (r"^improves your chance to hit with (?:all )?spells by " + _NUM + r"%\.?$", ("hit",)),
    (r"^erhöht eure kritische trefferchance um " + _NUM + r" ?%\.?$", ("crit",)),
    (r"^improves your chance to get a critical strike by " + _NUM + r"%\.?$", ("crit",)),
    (r"^erhöht eure chance, einen kritischen treffer durch zauber zu erzielen, um " + _NUM + r" ?%\.?$", ("crit",)),
    (r"^improves your chance to get a critical strike with spells by " + _NUM + r"%\.?$", ("crit",)),
    (r"^erhöht euer angriffs- und zaubertempo um " + _NUM + r" ?%\.?$", ("haste",)),
    (r"^increases your attack(?: speed)? and casting speed by " + _NUM + r"%\.?$", ("haste",)),
    (r"^verringert die chance, dass gegner euren angriffen ausweichen oder sie parieren, um " + _NUM + r" ?%\.?$", ("exp",)),
    (r"^reduces (?:the )?chance (?:for your attacks )?to be dodged or parried by " + _NUM + r"%\.?$", ("exp",)),
    (r"^erhöht eure chance, einem angriff auszuweichen, um " + _NUM + r" ?%\.?$", ("dodge",)),
    (r"^increases your chance to dodge an attack by " + _NUM + r"%\.?$", ("dodge",)),
    (r"^erhöht eure chance, (?:einen )?angriffe? zu parieren, um " + _NUM + r" ?%\.?$", ("parry",)),
    (r"^increases your chance to parry an attack by " + _NUM + r"%\.?$", ("parry",)),
    (r"^erhöht eure chance, angriffe mit einem schild zu blocken, um " + _NUM + r" ?%\.?$", ("block",)),
    (r"^increases your chance to block attacks with a shield by " + _NUM + r"%\.?$", ("block",)),
    (r"^erhöht den blockwert eures schildes um (\d+)\.?$", ("blockv",)),
    (r"^increases the block value of your shield by (\d+)\.?$", ("blockv",)),
    (r"^(?:verteidigung|erhöht verteidigung) \+(\d+)\.?$", ("def",)),
    (r"^increased defense \+(\d+)\.?$", ("def",)),
    (r"^stellt alle 5 sek\. \+?(\d+) mana wieder her\.?$", ("mp5",)),
    (r"^restores \+?(\d+) mana per 5 sec\.?$", ("mp5",)),
    (r"^stellt alle 5 sek\. \+?(\d+) (?:punkt\(e\) )?gesundheit wieder her\.?$", ("hp5",)),
    (r"^restores \+?(\d+) health (?:per|every) 5 sec\.?$", ("hp5",)),
    (r"^eure zauber durchdringen (\d+) zauberwiderstände\.?$", ("pen",)),
    (r"^your spells pierce (\d+) (?:spell|magical) resistances?\.?$", ("pen",)),
    (r"^(?:increases your spell piercing by|spell piercing \+?) ?(\d+)\.?$", ("pen",)),
    (r"^\+(\d+) angriffskraft in katzen-, bären-.*$", ("fap",)),
    (r"^\+(\d+) attack power in cat, bear.*$", ("fap",)),
)
_SCHOOL_DMG = (
    re.compile(r"^erhöht den (?:von|durch) (\w+?)(?:-?zaubern?)? und -effekten? verursachten schaden um bis zu (\d+)\.?$", re.I),
    re.compile(r"^increases damage done by (\w+) spells and effects by up to (\d+)\.?$", re.I),
)
_PART = (re.compile(r"^\+" + _NUM + r" ([^+]+?)\.?$"), re.compile(r"^([^+]+?) \+" + _NUM + r"\.?$"))


def parse_stat_line(text) -> dict | None:
    """Ein Satz oder eine Wertzeile -> {Wert: Zahl}; None, wenn nichts Bewertbares erkannt wird."""
    t = " ".join(str(text).split())
    for rx, keys in _SENTENCES:
        m = rx.match(t)
        if m:
            out = {}
            for i, key in enumerate(keys):
                for k in (key if isinstance(key, tuple) else (key,)):
                    out[k] = out.get(k, 0) + _f(m.group(i + 1))
            return out
    for rx in _SCHOOL_DMG:
        m = rx.match(t)
        if m:
            school = m.group(1).lower()
            key = next((v for k, v in _SCHOOLS.items() if school.startswith(k)), None)
            return {key: _f(m.group(2))} if key else None
    out = {}
    for part in re.split(r" und | and |, |/", t):
        got = None
        for i, rx in enumerate(_PART):
            m = rx.match(part.strip())
            if not m:
                continue
            num, word = (m.group(1), m.group(2)) if i == 0 else (m.group(2), m.group(1))
            word = word.strip().lower()
            if word in ("alle werte", "all stats"):
                got = {k: _f(num) for k in _PRIMARY}
            elif word in _WORDS:
                got = {_WORDS[word]: _f(num)}
                if _WORDS[word] == "ap":
                    got["rap"] = _f(num)
            elif "widerstand" in word or "resist" in word or "widerstandsarten" in word:
                got = {"res": _f(num)}
        if got is None:
            return None
        for k, v in got.items():
            out[k] = out.get(k, 0) + v
    return out or None


# Plaetze laut linker Tooltip-Spalte
_SLOT_WORDS = {
    "kopf": "head", "head": "head", "hals": "neck", "neck": "neck", "schulter": "shoulder", "shoulder": "shoulder",
    "rücken": "back", "back": "back", "brust": "chest", "chest": "chest", "handgelenke": "wrist", "wrist": "wrist",
    "hände": "hands", "hands": "hands", "taille": "waist", "waist": "waist", "beine": "legs", "legs": "legs", "füße": "feet",
    "feet": "feet", "finger": "finger", "schmuck": "trinket", "trinket": "trinket", "einhändig": "1h", "one-hand": "1h",
    "zweihändig": "2h", "two-hand": "2h", "waffenhand": "mh", "main hand": "mh", "schildhand": "oh", "off hand": "oh",
    "nebenhand": "oh", "in schildhand geführt": "held", "held in off-hand": "held", "distanz": "ranged", "ranged": "ranged",
    "wurfwaffe": "ranged", "thrown": "ranged", "relikt": "relic", "relic": "relic",
}
_TYPE_WORDS = {
    "stoff": "cloth", "cloth": "cloth", "leder": "leather", "leather": "leather", "kette": "mail", "schwere rüstung": "mail",
    "mail": "mail", "platte": "plate", "plate": "plate", "schild": "shield", "shield": "shield", "axt": "axe", "axe": "axe",
    "dolch": "dagger", "dagger": "dagger", "faustwaffe": "fist", "fist weapon": "fist", "streitkolben": "mace", "mace": "mace",
    "stangenwaffe": "polearm", "polearm": "polearm", "stab": "staff", "staff": "staff", "schwert": "sword", "sword": "sword",
    "bogen": "bow", "bow": "bow", "armbrust": "crossbow", "crossbow": "crossbow", "schusswaffe": "gun", "gun": "gun",
    "zauberstab": "wand", "wand": "wand", "wurfwaffe": "thrown", "thrown": "thrown", "götze": "idol", "idol": "idol",
    "buchband": "libram", "libram": "libram", "totem": "totem",
}
_CLASS_WORDS = {
    "krieger": "WARRIOR", "warrior": "WARRIOR", "paladin": "PALADIN", "jäger": "HUNTER", "hunter": "HUNTER", "schurke": "ROGUE",
    "rogue": "ROGUE", "priester": "PRIEST", "priest": "PRIEST", "schamane": "SHAMAN", "shaman": "SHAMAN", "magier": "MAGE",
    "mage": "MAGE", "hexenmeister": "WARLOCK", "warlock": "WARLOCK", "druide": "DRUID", "druid": "DRUID",
}


@dataclass
class ItemInfo:
    name: str = ""
    quality: int = 1
    slot: str = ""                      # head, ..., 1h, 2h, mh, oh, held, ranged, relic; leer = nicht anlegbar
    type: str = ""                      # cloth..plate, axe..totem
    stats: dict = field(default_factory=dict)
    dps: float = 0.0
    avg_hit: float = 0.0
    bind: str = ""                      # bop | boe | boa | quest | ""
    unique: bool = False
    family: str = ""                    # „Einzigartig anlegbar: …“
    family_limit: int = 1               # so viele Teile der Familie duerfen gleichzeitig angelegt sein
    classes: tuple = ()
    level: int = 0
    skill: tuple = ()                   # (Beruf-Name, Rang)
    faction: str = ""
    locked: bool = False                # verlangt Ruf oder Rang, die der Manager nicht kennt
    set_name: str = ""
    set_bonuses: list = field(default_factory=list)   # [(Anzahl, {Wert: Zahl}, Text)]
    effects: list = field(default_factory=list)       # Sonderwirkungen ohne Bewertung
    random: bool = False                # Zufallswerte noch nicht ausgewuerfelt


def _join(segments) -> str:
    return " ".join("".join(s[0] for s in segments).split())


def parse_item(tip) -> ItemInfo | None:
    """Strukturierte Werte aus einem gemerkten Tooltip (wfa_icons.tooltip), Deutsch und Englisch."""
    if not isinstance(tip, dict) or not tip.get("lines"):
        return None
    it = ItemInfo(name=str(tip.get("name") or ""), quality=tip.get("quality", 1))
    for n, row in enumerate(tip["lines"]):
        left, right = _join(row.get("l") or ()), _join(row.get("r") or ())
        low = left.lower()
        if n == 0:
            it.name = it.name or left
            continue
        if row.get("indent"):
            continue                    # Teileliste eines Sets
        if low in _SLOT_WORDS:
            it.slot = _SLOT_WORDS[low]
            it.type = _TYPE_WORDS.get(right.lower(), it.type)
            continue
        if low in ("wird beim aufheben gebunden", "binds when picked up", "seelengebunden", "soulbound"):
            it.bind = "bop"
            continue
        if low in ("wird beim anlegen gebunden", "binds when equipped", "binds when used", "wird bei benutzung gebunden"):
            it.bind = "boe"
            continue
        if re.match(r"(accountgebunden|an den account|an die kriegsmeute|kriegsmeutengebunden|binds to (battle\.net )?(account|warband))", low):
            it.bind = "boa"
            continue
        if low in ("questgegenstand", "quest item"):
            it.bind = "quest"
            continue
        if low.startswith(("einzigartig", "unique")):
            m = re.match(r"(?:einzigartig anlegbar|unique-equipped): (.+?) \((\d+)\)", low)
            if m:
                it.family, it.family_limit = m.group(1), max(1, int(m.group(2)))
            elif not re.search(r"\((?:[2-9]|\d\d)\)", low):
                it.unique = True
            continue
        m = re.match(r"(?:klassen|classes): (.+)", low)
        if m:
            it.classes = tuple(_CLASS_WORDS[w.strip()] for w in m.group(1).split(",") if w.strip() in _CLASS_WORDS)
            continue
        m = re.match(r"(?:benötigt stufe|requires level) (\d+)", low)
        if m:
            it.level = int(m.group(1))
            continue
        m = re.match(r"(?:benötigt|requires) (.+?) \((\d+)\)$", low)
        if m and not m.group(1).startswith(("rang", "rank")):
            if m.group(1) in N._LINE_BY_NAME:
                it.skill = (m.group(1), int(m.group(2)))
            else:
                it.locked = True
            continue
        if re.match(r"(benötigt|requires) (eine? )?(horde|allianz|alliance)", low):
            it.faction = "Horde" if "horde" in low else "Alliance"
            continue
        if re.match(r"(benötigt|requires|erfordert) .*( - | ruf |rang|rank|reputation)", low):
            it.locked = True
            continue
        m = re.match(_NUM + r" - " + _NUM + r" .*?(?:schaden|damage)", low)
        if m and right:
            it.avg_hit = (_f(m.group(1)) + _f(m.group(2))) / 2
            continue
        m = re.match(r"\(" + _NUM + r" (?:schaden pro sekunde|damage per second)\)", low)
        if m:
            it.dps = _f(m.group(1))
            continue
        m = re.match(r"(\d+) (rüstung|armor|blocken|block)$", low)
        if m:
            _add(it.stats, {"armor" if m.group(2) in ("rüstung", "armor") else "blockv": float(m.group(1))})
            continue
        m = re.match(r"(.+) \(\d+/\d+\)$", left)
        if m and any(re.match(r"q\d*$", s[1]) for s in row.get("l") or ()):
            it.set_name = m.group(1)
            continue
        m = re.match(r"\((\d+)\) set ?: (.+)$", left, re.I)
        if m:
            it.set_bonuses.append((int(m.group(1)), parse_stat_line(m.group(2)) or {}, m.group(2)))
            continue
        if low in ("<zufällige verzauberung>", "<random enchantment>"):
            it.random = True
            continue
        m = re.match(r"(anlegen|equip): (.+)", left, re.I)
        if m:
            got = parse_stat_line(m.group(2))
            if got is None:
                it.effects.append(left)
            else:
                _add(it.stats, got)
            continue
        if re.match(r"(benutzen|use|trefferchance|chance on hit):", low):
            it.effects.append(left)
            continue
        got = parse_stat_line(left)
        if got:
            _add(it.stats, got)
    return it


def _add(into, more):
    for k, v in more.items():
        into[k] = into.get(k, 0) + v


# ---------------------------------------------------------------- Spielweisen und Gewichte

SIM, BORROWED = "sim", "borrowed"


@dataclass(frozen=True)
class Profile:
    id: str
    cls: str
    label: str
    weights: dict                       # Punkte je Wert (Prozentwerte je 1 %)
    hit_caps: tuple = ()                # ((Grenze %, Punkte je % darueber), ...)
    exp_cap: float = 0.0
    kind: str = "dps"                   # dps | tank | heal
    source: str = SIM
    daggers: bool = False               # Waffenhand braucht einen Dolch


_RATING = {"hit": 10, "crit": 14, "haste": 10, "exp": 10, "dodge": 12, "parry": 15, "block": 5}   # Wertung je 1 %


def _weights(raw, kind):
    w = {k: v * _RATING.get(k, 1) for k, v in raw.items()}
    if kind != "heal":          # Stichentscheid: sonst zaehlt Ausdauer/Ruestung bei niedrigen Stufen gar nicht
        w.setdefault("sta", 0.02)
        w.setdefault("armor", 0.002)
    return w


def _p(ident, cls, label, raw, caps=(), exp=0.0, kind="dps", source=SIM, daggers=False):
    return Profile(ident, cls, label, _weights(raw, kind), caps, exp, kind, source, daggers)


_MELEE8 = ((8, 0.0),)
_SPELL17 = ((17, 0.0),)
_HEAL_PRIEST_DISC = {"heal": 1.0, "crit": 0.7, "haste": 0.15, "int": 0.2, "spi": 0.15, "mp5": 0.4}
_HEAL_PRIEST_HOLY = {"heal": 1.0, "crit": 0.3, "haste": 0.5, "int": 0.35, "spi": 0.3, "mp5": 0.6}
_HEAL_RAID = {"heal": 1.0, "crit": 0.23, "haste": 0.48, "int": 0.3, "spi": 0.25, "mp5": 0.6}
_PROT = {"sta": 1.15, "hp5": 0.07, "str": 0.63, "agi": 0.66, "ap": 0.27, "hit": 0.68, "crit": 0.49, "haste": 0.28, "exp": 0.79,
         "arp": 0.12, "def": 0.5, "blockv": 0.95, "dodge": 0.2, "parry": 0.22, "armor": 0.08, "mh_dps": 1.32}
_SHADOW = {"int": 0.26, "sd": 1.0, "shadow": 1.0, "pen": 2.49, "hit": 1.2, "crit": 0.99, "haste": -0.09, "mp5": 0.01}
_BALANCE = {"int": 0.23, "spi": 0.02, "sd": 1, "arcane": 0.62, "nature": 0.38, "hit": 1.15, "crit": 0.72, "haste": 1, "mp5": 0.08}

PROFILES = {p.id: p for p in (
    _p("warrior-arms", "WARRIOR", N_("Waffen"), dict(str=2.2, agi=1.92, ap=1, arp=0.5, hit=4.88, haste=1.32, crit=2.54, exp=1.78,
       mh_dps=17.24), caps=((8, 5.7), (27, 0.0)), exp=6.5),
    _p("warrior-fury", "WARRIOR", N_("Furor"), dict(str=2.2, agi=1.49, ap=1, arp=0.44, hit=2.41, haste=2.11, crit=1.98, exp=2.62,
       mh_dps=10.52, oh_dps=4.2), caps=((8, 5.7), (27, 0.0)), exp=6.5),
    _p("warrior-prot", "WARRIOR", N_("Schutz (Tank)"), _PROT, caps=_MELEE8, exp=6.5, kind="tank"),
    _p("paladin-ret", "PALADIN", N_("Vergeltung"), {"str": 2.4, "agi": 1.79, "int": 1.11, "sd": 1.46, "holy": 1.46, "pen": 0.17, "ap": 1,
       "hit": 6.726, "crit": 2.458, "haste": 2.067, "arp": 0.25, "exp": 5.341, "mp5": 0.03, "mh_dps": 14.25}, caps=_MELEE8, exp=6.5),
    _p("paladin-prot", "PALADIN", N_("Schutz (Tank)"), _PROT, caps=_MELEE8, exp=6.5, kind="tank", source=BORROWED),
    _p("paladin-holy", "PALADIN", N_("Heilig (Heiler)"), _HEAL_PRIEST_HOLY, kind="heal", source=BORROWED),
    _p("hunter-range", "HUNTER", N_("Fernkampf"), {"agi": 1, "int": 0.81, "spi": 0.21, "rap": 0.34, "arp": 0.12, "hit": 1.32, "crit": 0.87,
       "haste": 0.84, "mp5": 0.66, "r_dps": 2.63, "r_hit": 0.21}, caps=_MELEE8),
    _p("hunter-melee", "HUNTER", N_("Nahkampf"), {"agi": 1, "str": 0.38, "int": 0.69, "ap": 0.34, "rap": 0.14, "arp": 0.15, "hit": 2.32,
       "crit": 1.13, "haste": 1.14, "exp": 1.84, "mp5": 0.22, "mh_dps": 2.28, "mh_hit": 0.72, "oh_dps": 1.11, "r_dps": 0.06, "r_hit": 0.1},
       caps=_MELEE8, exp=6.5),
    _p("rogue-combat", "ROGUE", N_("Kampf"), {"sta": 0.01, "agi": 1.96, "str": 1.1, "crit": 1.7, "haste": 1.72, "hit": 2.42, "exp": 2.55,
       "arp": 0.41, "pen": 0.19, "ap": 1.0, "mh_dps": 10.57, "oh_dps": 2.93}, caps=((8, 30.6), (27, 0.0)), exp=6.5),
    _p("rogue-daggers", "ROGUE", N_("Kampf mit Dolchen"), {"sta": 0.01, "agi": 1.95, "str": 1.1, "crit": 1.68, "haste": 1.7, "hit": 2.35,
       "exp": 2.21, "arp": 0.43, "pen": 0.21, "ap": 1.0, "mh_dps": 10.18, "oh_dps": 2.97}, caps=((8, 30.6), (27, 0.0)), exp=6.5, daggers=True),
    _p("rogue-assassin", "ROGUE", N_("Meucheln"), {"sta": 0.01, "agi": 2.06, "str": 1.1, "crit": 2.02, "haste": 1.93, "hit": 2.8, "exp": 2.77,
       "arp": 0.4, "pen": 0.65, "ap": 1.0, "mh_dps": 8.44, "oh_dps": 4.16}, caps=((8, 30.6), (27, 0.0)), exp=6.5, daggers=True),
    _p("rogue-subtlety", "ROGUE", N_("Täuschung"), {"sta": 0.01, "agi": 1.93, "str": 1.1, "crit": 1.63, "haste": 1.43, "hit": 2.12,
       "exp": 2.42, "arp": 0.33, "pen": 0.16, "ap": 1.0, "mh_dps": 10.47, "oh_dps": 2.27}, caps=((8, 30.6), (27, 0.0)), exp=6.5),
    _p("priest-shadow", "PRIEST", N_("Schatten"), _SHADOW, caps=_SPELL17),
    _p("priest-smite", "PRIEST", N_("Heiligschaden"), {"int": 0.58, "sd": 1.0, "holy": 0.81, "shadow": 0.19, "spi": 0.57, "hit": 0.37,
       "crit": 0.32, "haste": 0.43, "mp5": 1.46}, caps=_SPELL17),
    _p("priest-disc", "PRIEST", N_("Disziplin (Heiler)"), _HEAL_PRIEST_DISC, kind="heal"),
    _p("priest-holy", "PRIEST", N_("Heilig (Heiler)"), _HEAL_PRIEST_HOLY, kind="heal"),
    _p("shaman-ele", "SHAMAN", N_("Elementar"), {"int": 0.19, "spi": 0.02, "sd": 1, "fire": 0.31, "nature": 0.69, "pen": 1.81, "hit": 1.18,
       "crit": 0.61, "haste": 1.23, "mp5": 0.04}, caps=_SPELL17),
    _p("shaman-enh", "SHAMAN", N_("Verstärkung"), {"str": 2.2, "agi": 1.54, "int": 2.21, "spi": 0.28, "ap": 1, "hit": 7.7, "crit": 2.91,
       "haste": 2.52, "exp": 5.02, "arp": 0.39, "sd": 1.38, "fire": 0.69, "nature": 0.69, "pen": 3.09, "mh_dps": 14.44},
       caps=((8, 22.4), (20, 17.3), (27, 0.0)), exp=6.5),
    _p("shaman-resto", "SHAMAN", N_("Wiederherstellung (Heiler)"), _HEAL_RAID, kind="heal", source=BORROWED),
    _p("mage", "MAGE", N_("Schaden"), {"int": 0.23, "spi": 0.02, "sd": 1, "arcane": 0.6, "fire": 0.6, "frost": 0.6, "hit": 1.15, "crit": 0.72,
       "haste": 1, "mp5": 0.08}, caps=_SPELL17, source=BORROWED),
    _p("warlock", "WARLOCK", N_("Schaden"), dict(_SHADOW, fire=0.5), caps=_SPELL17, source=BORROWED),
    _p("druid-balance", "DRUID", N_("Gleichgewicht"), _BALANCE, caps=_SPELL17),
    _p("druid-cat", "DRUID", N_("Katze"), {"str": 0.598, "agi": 0.677, "int": 0.051, "spi": 0.021, "ap": 0.245, "fap": 0.245, "hit": 0.575,
       "crit": 0.530, "haste": 0.207, "arp": 0.083, "exp": 0.550, "mp5": 0.072, "mh_dps": 2.168}, caps=_MELEE8, exp=6.5),
    _p("druid-bear", "DRUID", N_("Bär (Tank)"), {"str": 0.459, "agi": 0.440, "sta": 1.111, "ap": 0.209, "fap": 0.209, "hit": 0.733,
       "crit": 0.345, "haste": 0.149, "arp": 0.073, "exp": 2.149, "def": 1.871, "dodge": 0.223, "armor": 0.202, "hp5": 0.052,
       "int": 0.001, "mh_dps": 2.923}, caps=_MELEE8, exp=6.5, kind="tank"),
    _p("druid-resto", "DRUID", N_("Wiederherstellung (Heiler)"), _HEAL_RAID, kind="heal", source=BORROWED),
)}
# Reihenfolge der Talentbaeume wie im Spiel; die erste Spielweise der Klasse ist die Voreinstellung ohne Angaben.
_TREES = {
    "WARRIOR": ("warrior-arms", "warrior-fury", "warrior-prot"), "PALADIN": ("paladin-holy", "paladin-prot", "paladin-ret"),
    "HUNTER": ("hunter-range", "hunter-range", "hunter-range"), "ROGUE": ("rogue-assassin", "rogue-combat", "rogue-subtlety"),
    "PRIEST": ("priest-disc", "priest-holy", "priest-shadow"), "SHAMAN": ("shaman-ele", "shaman-enh", "shaman-resto"),
    "MAGE": ("mage", "mage", "mage"), "WARLOCK": ("warlock", "warlock", "warlock"),
    "DRUID": ("druid-balance", "druid-cat", "druid-resto")}
_DEFAULT = {"WARRIOR": "warrior-arms", "PALADIN": "paladin-ret", "HUNTER": "hunter-range", "ROGUE": "rogue-combat",
            "PRIEST": "priest-shadow", "SHAMAN": "shaman-enh", "MAGE": "mage", "WARLOCK": "warlock", "DRUID": "druid-cat"}
_TANK = {"WARRIOR": "warrior-prot", "PALADIN": "paladin-prot", "DRUID": "druid-bear"}
_HEAL = {"PALADIN": "paladin-holy", "PRIEST": "priest-holy", "SHAMAN": "shaman-resto", "DRUID": "druid-resto"}


def profiles_for(class_file) -> list:
    return [p for p in PROFILES.values() if p.cls == class_file]


def profile_known(char, chosen=None) -> bool:
    """Steht die Spielweise fest? Sonst waere jede Empfehlung auf einer geratenen Vorgabe gebaut."""
    cls = char.class_file
    if (chosen in PROFILES and PROFILES[chosen].cls == cls) or len(profiles_for(cls)) < 2:
        return True
    pts = list(getattr(char, "talents", ()) or ())[:3]
    if len(pts) == 3 and max(pts) > 0:
        return True
    return (char.role == "TANK" and cls in _TANK) or (char.role == "HEALER" and cls in _HEAL)


def default_profile(char, chosen=None) -> Profile | None:
    """Eigene Wahl, sonst Talente (der Baum mit den meisten Punkten), sonst die Rolle, sonst die uebliche der Klasse."""
    cls = char.class_file
    if cls not in _DEFAULT:
        return None
    if chosen in PROFILES and PROFILES[chosen].cls == cls:
        return PROFILES[chosen]
    pts = list(getattr(char, "talents", ()) or ())[:3]
    if len(pts) == 3 and max(pts) > 0:
        pick = _TREES[cls][pts.index(max(pts))]
        if pick == "druid-cat" and char.role == "TANK":
            pick = "druid-bear"
        return PROFILES[pick]
    if char.role == "TANK" and cls in _TANK:
        return PROFILES[_TANK[cls]]
    if char.role == "HEALER" and cls in _HEAL:
        return PROFILES[_HEAL[cls]]
    return PROFILES[_DEFAULT[cls]]


# ---------------------------------------------------------------- Was wer tragen kann

_ARMOR = {
    "WARRIOR": ("cloth", "leather", "mail", "plate"), "PALADIN": ("cloth", "leather", "mail", "plate"),
    "HUNTER": ("cloth", "leather", "mail"), "SHAMAN": ("cloth", "leather", "mail"), "ROGUE": ("cloth", "leather"),
    "DRUID": ("cloth", "leather"), "PRIEST": ("cloth",), "MAGE": ("cloth",), "WARLOCK": ("cloth",)}
_HEAVY_FROM = {("WARRIOR", "plate"): 40, ("PALADIN", "plate"): 40, ("HUNTER", "mail"): 40, ("SHAMAN", "mail"): 40}
# Waffenarten je Klasse; „2“ hinter dem Namen: auch zweihaendig (wowsims: capabilities_auto_gen.ts)
_WEAPONS = {
    "WARRIOR": "axe2 dagger fist mace2 polearm2 staff2 sword2 bow crossbow gun thrown shield held",
    "PALADIN": "axe2 mace2 polearm2 sword2 shield held libram",
    "HUNTER": "axe2 dagger fist polearm2 staff2 sword2 bow crossbow gun",
    "ROGUE": "axe dagger fist mace sword bow crossbow gun thrown held",
    "PRIEST": "dagger mace staff2 wand held",
    "SHAMAN": "axe2 dagger fist mace2 staff2 shield held totem",
    "MAGE": "dagger staff2 sword wand held",
    "WARLOCK": "dagger staff2 sword wand held",
    "DRUID": "dagger fist mace2 polearm2 staff2 held idol",
}
_ARMOR_SLOTS = {"head": 1, "shoulder": 3, "chest": 5, "waist": 6, "legs": 7, "feet": 8, "wrist": 9, "hands": 10}
_PLAIN_SLOTS = dict(_ARMOR_SLOTS, neck=2, back=15)


def can_use(info, char, off=None) -> bool:
    """Darf dieser Charakter das Teil anlegen? Waffenfertigkeiten gelten als erlernt, wenn die Klasse sie lernen kann."""
    cls = char.class_file
    if not info or not info.slot or cls not in _ARMOR or info.locked or info.random or info.level > char.level:
        return False
    if info.classes and cls not in info.classes:
        return False
    if info.faction and char.faction and info.faction != char.faction:
        return False
    if info.skill:
        line = N._LINE_BY_NAME[info.skill[0]]
        if not any(N.line_of(p) == line and p.rank >= info.skill[1] for p in char.professions):
            return False
    weapons = _WEAPONS[cls].split()
    if info.slot in _ARMOR_SLOTS:
        return not info.type or (info.type in _ARMOR[cls] and char.level >= _HEAVY_FROM.get((cls, info.type), 0))
    if info.slot in ("neck", "back", "finger", "trinket"):
        return True
    if info.slot == "held":
        return "held" in weapons
    if info.slot == "relic":
        return info.type in weapons
    if info.slot == "ranged":
        return info.type in weapons
    if info.slot == "oh" and info.type == "shield":
        return "shield" in weapons
    if info.slot == "2h":
        return info.type + "2" in weapons
    if info.slot == "oh" and not dual_wields(char, off):
        return False
    return info.type in weapons or info.type + "2" in weapons


def dual_wields(char, off=None) -> bool:
    """Beidhaendig nur, wenn belegt: vom Spiel gemeldet oder gerade eine Nebenhandwaffe (`off`) getragen."""
    if getattr(char, "dual_wield", False):
        return True
    return off is not None and off.slot in ("1h", "oh") and off.type != "shield"


# ---------------------------------------------------------------- Bestand

WORN, BAGS, BANK, ACCOUNT, OTHER, CRAFT = "worn", "bags", "bank", "account", "send", "craft"
_ORDER = {WORN: 0, BAGS: 1, BANK: 2, ACCOUNT: 3, OTHER: 4, CRAFT: 5}
MIN_GAIN = 1.0                  # weniger bringt keinen Wechsel (und schon gar keine Post)
CLEAR = 2.0                     # unter Stufe 60: Gewinn muss den Verlust so oft uebertreffen. Selbst wenn jedes
                                # Gewicht dort um den Faktor 1,4 daneben liegt, bleibt es dann ein Gewinn.
BONUS_SHARE, BONUS_MIN = 0.05, 10.0  # Setbonus ohne bewertbaren Effekt: erst ab 5 % der bisherigen Punkte aufgeben
# Beim Leveln zaehlen Ausdauer und Ruestung, die Stufe-60-Gewichte fuehren sie aber fast mit null. Als Verlust gilt
# darum unter Stufe 60: 1 Ausdauer so viel wie 1 Hauptwert, 10 Ruestung (knapp eine Stoffstufe) ebenso.
ARMOR_PER_POINT = 10.0
SEND_UNITS = 5.0                # Post von einem anderen Charakter lohnt erst ab so vielen Hauptwert-Punkten
DPS_DROP = 0.9                  # weniger Waffenschaden als dieser Anteil wird ausdruecklich genannt
_TIE = {BAGS: 0.0, BANK: 0.001, ACCOUNT: 0.002, OTHER: 0.003, CRAFT: 0.004}


@dataclass
class Copy:
    """Ein vorhandenes (oder herstellbares) Exemplar."""
    key: tuple                  # (Nummer, Verzauberung, Bonus)
    name: str
    place: str                  # BAGS | BANK | ACCOUNT | CRAFT | WORN
    owner: str = ""             # Schluessel des Charakters; leer = Kontobank
    bound: bool | None = None   # None = die Spieldaten sagen es nicht
    count: int = 1
    profession: str = ""        # nur CRAFT
    account: str = ""           # nur ACCOUNT: Spielkonto sowie Realm und Fraktion, wo die Kontobank gelesen wurde
    realm: str = ""
    faction: str = ""


def pool(chars, banks=()) -> list:
    """Alles, was verteilt werden kann: Taschen, Bank, Kontobank und herstellbare Teile. Angelegtes gehoert dem Traeger."""
    out = []
    for c in chars:
        for place, box in ((BAGS, c.bags), (BANK, c.bank)):
            for it in (box.items if box else ()):
                out.append(Copy((it.item_id, it.ench, it.bonus), it.name, place, c.key, getattr(it, "bound", None), it.count))
        for r in getattr(c, "recipes", ()) or ():
            out.append(Copy((r.item_id, 0, ""), r.name, CRAFT, c.key, False, 99, r.profession))
    for box in banks:
        for it in box.items:
            out.append(Copy((it.item_id, it.ench, it.bonus), it.name, ACCOUNT, "", False, it.count, account=box.account,
                            realm=box.realm, faction=box.faction))
    return out


def keys_needed(chars, banks=()) -> list:
    """Alle Tooltip-Schluessel, die die Rechnung braucht."""
    keys = {(g.item_id, g.ench, g.bonus) for c in chars for g in c.gear}
    keys |= {x.key for x in pool(chars, banks)}
    return sorted(k for k in keys if k[0] > 0)


def load_tips(cache, keys, lang, enabled, progress=None) -> dict:
    """Tooltips aus dem Zwischenspeicher, fehlende nur mit Zustimmung (`enabled`) von Wowhead -> {Schluessel: Tooltip}."""
    out, missing = {}, []
    for k in keys:
        hit = I.cached_tooltip(cache, k[0], k[1], k[2], lang)
        if hit:
            out[k] = hit
        else:
            missing.append(k)
    if enabled and missing:
        from concurrent.futures import ThreadPoolExecutor
        with ThreadPoolExecutor(I.MAX_PARALLEL) as ex:
            for i, (k, tip) in enumerate(zip(missing, ex.map(lambda k: I.tooltip(cache, k[0], k[1], k[2], lang, True), missing))):
                if tip:
                    out[k] = tip
                if progress:
                    progress(i + 1, len(missing))
    return out


def _same_home(a, b) -> bool:
    """Gleicher Realm und gleiche Fraktion; ohne bekannte Fraktion nie. Forever hat keine Realms, der Name ist dort
    ueberall leer. Verbundene Realms sind nicht erkennbar."""
    return bool(a.faction) and (a.realm or "", a.faction) == (b.realm or "", b.faction)


def binding(copy, info, char, owner) -> tuple:
    """(kann `char` das Exemplar bekommen?, „womoeglich schon gebunden“). `owner`: Charakter, bei dem es liegt."""
    if copy.place == ACCOUNT:       # nur dasselbe Spielkonto; ob sie ueber Realms und Fraktionen reicht, ist offen
        return bool(copy.account) and copy.account == getattr(char, "account", "") and _same_home(copy, char), False
    if copy.owner == char.key:
        return True, False
    if info.bind == "quest":
        return False, False
    maybe = False
    if info.bind != "boa":
        if copy.place == CRAFT:
            if info.bind == "bop":
                return False, False
        elif copy.bound:
            return False, False
        elif copy.bound is None:
            if info.bind == "bop":
                return False, False
            maybe = info.bind == "boe"
    return owner is not None and _same_home(owner, char), maybe


# ---------------------------------------------------------------- Bewertung und Suche

@dataclass
class Cand:
    """Ein Teil, das an einen Platz koennte."""
    info: ItemInfo
    key: tuple
    name: str
    source: str
    owner: str = ""
    copies: int = 1
    maybe_bound: bool = False
    profession: str = ""
    copy: object = None
    slot: int = 0               # nur angelegte Teile
    cost: float = 0.0           # Mindestgewinn fuer diesen Wechsel; 0 = MIN_GAIN
    stats: dict = field(default_factory=dict)


def item_stats(info, slot) -> dict:
    """Werte des Teils an diesem Platz, samt der Waffenwerte fuer Waffenhand, Nebenhand oder Distanz."""
    s = dict(info.stats)
    pre = {16: "mh", 17: "oh", 18: "r"}.get(slot)
    if pre and info.dps:
        s[pre + "_dps"] = info.dps
        s[pre + "_hit"] = info.avg_hit
    return s


def linear(stats, profile) -> float:
    w = profile.weights
    return sum(w.get(k, 0) * v for k, v in stats.items() if k not in ("hit", "exp"))


def hit_value(hit, profile) -> float:
    """Trefferwertung mit Caps: bis zur ersten Grenze das volle Gewicht, darueber das jeweils naechste."""
    total, low, slope = 0.0, 0.0, profile.weights.get("hit", 0)
    for limit, after in profile.hit_caps:
        total += slope * max(0.0, min(hit, limit) - low)
        low, slope = limit, after
    return total + slope * max(0.0, hit - low)


def exp_value(exp, profile) -> float:
    return profile.weights.get("exp", 0) * (min(exp, profile.exp_cap) if profile.exp_cap else exp)


def set_bonus_stats(counts, sets) -> dict:
    """Werte aller erreichten Setboni; `counts`: {Set: Teile}, `sets`: {Set: [(Anzahl, Werte, Text)]}."""
    out = {}
    for name, n in counts.items():
        for need, stats, _text in sets.get(name, ()):
            if n >= need:
                _add(out, stats)
    return out


def score(total_linear, hit, exp, counts, sets, profile, base_hit=0.0, base_exp=0.0) -> float:
    """Punkte einer vollstaendigen Ausruestung: Einzelwerte, Caps und Setboni zusammen."""
    bonus = set_bonus_stats(counts, sets)
    return (total_linear + linear(bonus, profile) + hit_value(base_hit + hit + bonus.get("hit", 0), profile)
            + exp_value(base_exp + exp + bonus.get("exp", 0), profile))


@dataclass
class Option:
    """Belegung einer Platzgruppe: [(Platz, Kandidat)] samt vorberechneter Summen."""
    items: tuple
    lin: float
    hit: float
    exp: float
    sets: tuple             # Set-Namen, je Teil einmal


def _option(items, profile) -> Option:
    lin = hit = exp = 0.0
    sets, seen = [], set()
    for slot, c in items:
        s = item_stats(c.info, slot)
        lin += linear(s, profile)
        hit += s.get("hit", 0)
        exp += s.get("exp", 0)
        if c.info.set_name and (c.info.set_name, c.key[0]) not in seen:
            seen.add((c.info.set_name, c.key[0]))
            sets.append(c.info.set_name)
        if c.source != WORN:
            lin -= (c.cost or MIN_GAIN) + _TIE[c.source]
    return Option(tuple(items), lin, hit, exp, tuple(sets))


def _pairable(a, b) -> bool:
    """Zwei Teile gleichzeitig tragbar (Ringe, Schmuck, zwei Waffen)?"""
    if a is b and a.copies < 2:
        return False
    if a.key[0] == b.key[0] and (a.info.unique or b.info.unique):
        return False
    return not (a.info.family and a.info.family == b.info.family and a.info.family_limit < 2)


def groups_for(cands, worn, char, profile, unknown_slots=()) -> list:
    """Platzgruppen mit allen erlaubten Belegungen. `cands`: freie Teile, `worn`: {Platz: Cand}. Plaetze, deren
    angelegtes Teil unbekannt ist, bleiben aus der Rechnung.

    Die erste Belegung jeder Gruppe ist immer das Angelegte: Spielweise und Regeln schliessen hoechstens Neues aus."""
    out = []

    def add(lst, slots):
        current = [(s, worn[s]) for s in slots if s in worn]
        mark = {(s, id(c)) for s, c in current}
        rest = [x for x in lst if {(s, id(c)) for s, c in x} != mark]
        out.append([_option(x, profile) for x in [current] + rest])

    def opts(slot, fits):
        base = [c for c in cands if fits(c.info)]
        if slot in worn:
            return [worn[slot]] + base
        return base

    for kind, slot in _PLAIN_SLOTS.items():
        if slot in unknown_slots:
            continue
        lst = [[(slot, c)] for c in opts(slot, lambda i: i.slot == kind)]
        add(lst, (slot,))
    relic = char.class_file in N.RELIC_CLASSES
    if 18 not in unknown_slots:
        lst = [[(18, c)] for c in opts(18, lambda i: i.slot == ("relic" if relic else "ranged"))]
        add(lst, (18,))
    for kind, slots in (("finger", (11, 12)), ("trinket", (13, 14))):
        if any(s in unknown_slots for s in slots):
            continue
        fixed = {s: worn[s] for s in slots if s in worn and kind == "trinket" and worn[s].info.effects}
        have = [worn[s] for s in slots if s in worn]
        free = [c for c in cands if c.info.slot == kind]
        every = have + free
        lst = []
        if not have:
            lst.append([])
        for i, a in enumerate(every):
            if len(have) < 2:                       # ein Platz darf leer bleiben
                lst.append([(slots[0], a)])
            for b in every[i:]:
                if _pairable(a, b):
                    lst.append([(slots[0], a), (slots[1], b)])
        # Schmuck mit Sonderwirkung bleibt angelegt: ihre Staerke kennt die Rechnung nicht.
        if fixed:
            lst = [x for x in lst if all(any(c is f for _s, c in x) for f in fixed.values())]
        add([_keep_places(x, worn, slots) for x in lst], slots)
    if 16 not in unknown_slots and 17 not in unknown_slots:
        add(_weapons(cands, worn, char, profile), (16, 17))
    return out


def _keep_places(items, worn, slots) -> list:
    """Angelegte Ringe und Schmuckstuecke behalten ihren Platz."""
    out, free, rest = {}, list(slots), []
    for _s, c in items:
        home = next((s for s in free if worn.get(s) is c), None)
        if home:
            out[home] = c
            free.remove(home)
        else:
            rest.append(c)
    for c in rest:
        out[free.pop(0)] = c
    return sorted(out.items())


def _weapons(cands, worn, char, profile) -> list:
    have_mh, have_oh = worn.get(16), worn.get(17)
    dual = dual_wields(char, have_oh.info if have_oh else None)
    free = [c for c in cands if c.info.slot in ("1h", "2h", "mh", "oh", "held")]
    mains = [c for c in free if c.info.slot in ("1h", "2h", "mh")]
    offs = [c for c in free if c.info.slot in ("oh", "held") or (c.info.slot == "1h" and dual)]
    if have_mh:
        mains.insert(0, have_mh)
    if have_oh:
        offs.insert(0, have_oh)
    if profile.daggers and have_mh and have_mh.info.type == "dagger":        # Dolch nicht gegen anderes tauschen
        mains = [c for c in mains if c is have_mh or c.info.type == "dagger"]
    shield = profile.kind == "tank" and char.class_file != "DRUID" and bool(have_oh) and have_oh.info.type == "shield"
    out = []
    for m in mains + ([] if have_mh else [None]):
        if m is not None and m.info.slot == "2h":
            if not shield:
                out.append([(16, m)])
            continue
        for o in offs + ([] if have_oh else [None]):
            if m is not None and o is not None and not _pairable(m, o):
                continue
            if shield and (o is None or o.info.type != "shield"):
                continue
            out.append([x for x in ((16, m), (17, o)) if x[1] is not None])
    return out


def optimize(groups, profile, sets, base_hit=0.0, base_exp=0.0) -> tuple:
    """(Punkte, [Option je Gruppe]) der besten Ausruestung - exakt.

    Von Gruppe zu Gruppe bleiben je Setstand nur die Teilloesungen, die in Einzelwerten, Treffer und Waffenkunde
    von keiner anderen uebertroffen werden; alles Weitere (Caps, Setboni) haengt nur davon ab und waechst damit.
    Damit viele verschiedene Sets im Bestand nicht alles sprengen, faellt ausserdem weg, was selbst mit dem
    Bestmoeglichen aus den restlichen Gruppen eine schon bekannte Loesung nicht mehr erreicht."""
    need = {}
    for name, bonuses in sets.items():
        useful = [n for n, stats, _t in bonuses if stats]
        if useful:
            need[name] = max(useful)
    groups = [_undominated(g, need) for g in groups]
    for name in list(need):                 # ein Set, dessen erste Stufe nie erreichbar ist, muss nicht mitzaehlen
        reach = sum(max((o.sets.count(name) for o in g), default=0) for g in groups)
        if reach < min(n for n, stats, _t in sets[name] if stats):
            del need[name]
    names = sorted(need)
    index = {n: i for i, n in enumerate(names)}
    slope = max([profile.weights.get("hit", 0)] + [a for _l, a in profile.hit_caps])
    exp_slope = profile.weights.get("exp", 0)

    def upper(option):
        return option.lin + slope * option.hit + exp_slope * option.exp

    def total(choice):
        counts = {}
        for o in choice:
            for s in o.sets:
                counts[s] = counts.get(s, 0) + 1
        return score(sum(o.lin for o in choice), sum(o.hit for o in choice), sum(o.exp for o in choice), counts, sets,
                     profile, base_hit, base_exp)

    # Gruppen mit Setteilen zuerst, dann ist frueh klar, welche Boni noch gehen.
    order = sorted(range(len(groups)), key=lambda g: not any(o.sets for o in groups[g]))
    known = _climb([max(g, key=upper) for g in groups], groups, total)
    best_choice, best_value = known, total(known) if known else 0.0
    for name in names:                      # je Set ein Startpunkt, der moeglichst viele Teile davon nimmt
        start = [max(g, key=lambda o: (o.sets.count(name), upper(o))) for g in groups]
        choice = _climb(start, groups, total)
        if total(choice) > best_value:
            best_choice, best_value = choice, total(choice)

    rest, room = [0.0], [0]
    for g in reversed(order):
        rest.append(rest[-1] + max(upper(o) for o in groups[g]))
        room.append(room[-1] + max(len(o.sets) for o in groups[g]))
    rest.reverse()
    room.reverse()
    worth = {}                              # Set -> [Wert bei 0, 1, ... Teilen], nach oben geschaetzt
    for name in names:
        row = []
        for count in range(need[name] + 1):
            v = 0.0
            for n, stats, _t in sets[name]:
                if count >= n:
                    v += max(0.0, linear(stats, profile) + slope * stats.get("hit", 0) + exp_slope * stats.get("exp", 0))
            row.append(v)
        worth[name] = row
    memo = {}

    def promise(counts, free):
        """Hoechster Wert aus Setboni, wenn noch `free` Plaetze zu vergeben sind (Rucksack ueber die Sets)."""
        got = memo.get((counts, free))
        if got is None:
            table = [0.0] * (free + 1)
            for name, have in zip(names, counts):
                row = worth[name]
                table = [max(table[f - more] + row[have + more] for more in range(min(f, need[name] - have) + 1))
                         for f in range(free + 1)]
            got = memo[(counts, free)] = table[free]
        return got

    states = {(0,) * len(names): [(0.0, 0.0, 0.0, ())]}
    for step, g in enumerate(order):
        nxt = {}
        for counts, front in states.items():
            for opt in groups[g]:
                key = counts
                if opt.sets and names:
                    lst = list(counts)
                    for s in opt.sets:
                        i = index.get(s)
                        if i is not None and lst[i] < need[s]:
                            lst[i] += 1
                    key = tuple(lst)
                ahead = rest[step + 1] + promise(key, room[step + 1]) if names else rest[step + 1]
                for lin, hit, exp, path in front:
                    lin, hit, exp = lin + opt.lin, hit + opt.hit, exp + opt.exp
                    bound = (lin + ahead + hit_value(base_hit + hit, profile) + exp_value(base_exp + exp, profile))
                    if bound >= best_value - 1e-9:
                        nxt.setdefault(key, []).append((lin, hit, exp, (opt, path)))
        states = {k: _pareto(v) for k, v in nxt.items()}
    found = None
    for counts, front in states.items():
        cnt = dict(zip(names, counts))
        for lin, hit, exp, path in front:
            value = score(lin, hit, exp, cnt, sets, profile, base_hit, base_exp)
            if value > best_value + 1e-9:
                best_value, found = value, path
    if found is not None:
        chosen = [None] * len(groups)
        for g in reversed(order):
            chosen[g], found = found[0], found[1]
        return best_value, chosen
    return best_value, best_choice


def _undominated(group, need) -> list:
    """Belegungen, die keine andere mit denselben Setteilen in allen Werten schlaegt."""
    buckets = {}
    for o in group:
        buckets.setdefault(tuple(sorted(s for s in o.sets if s in need)), []).append(o)
    out = []
    for lst in buckets.values():
        lst.sort(key=lambda o: (-o.lin, -o.hit, -o.exp))
        kept = []
        for o in lst:
            if not any(k.hit >= o.hit and k.exp >= o.exp for k in kept):
                kept.append(o)
        out += kept
    return out


def _climb(choice, groups, total) -> list:
    """Gruppe fuer Gruppe verbessern, solange es etwas bringt: eine gute erste Loesung fuer die Abschaetzung."""
    value = total(choice)
    for _round in range(3):
        changed = False
        for i, group in enumerate(groups):
            for o in group:
                trial = choice[:i] + [o] + choice[i + 1:]
                v = total(trial)
                if v > value + 1e-9:
                    choice, value, changed = trial, v, True
        if not changed:
            break
    return choice


def _pareto(entries) -> list:
    entries.sort(key=lambda e: (-e[0], -e[1], -e[2]))
    out = []
    for e in entries:
        if not any(o[1] >= e[1] and o[2] >= e[2] for o in out):
            out.append(e)
    return out


# ---------------------------------------------------------------- Plan je Charakter und fuer das Konto

@dataclass
class Change:
    slot: int
    name: str                   # neues Teil; leer = ablegen
    key: tuple
    quality: int
    old: str
    source: str                 # BAGS | BANK | ACCOUNT | OTHER | CRAFT | "" (ablegen)
    owner: str = ""             # Anzeigename dessen, der schicken oder herstellen muss
    profession: str = ""
    maybe_bound: bool = False
    gain: float = 0.0           # Punkte dieses Teils gegenueber dem alten, ohne Caps und Setboni
    diff: dict = field(default_factory=dict)
    set_name: str = ""
    warn: str = ""              # deutlich weniger Waffenschaden
    lost_ench: bool = False     # das abgelegte Teil war verzaubert


@dataclass
class CharPlan:
    char: str
    name: str
    profile: Profile = None
    changes: list = field(default_factory=list)
    gain: float = 0.0           # Punkte insgesamt, mit Caps und Setboni
    diff: dict = field(default_factory=dict)
    before: dict = field(default_factory=dict)    # Charakterwerte laut Spiel, falls erfasst
    after: dict = field(default_factory=dict)
    sets: list = field(default_factory=list)      # Texte erreichter Setboni
    effects: list = field(default_factory=list)   # (Teilename, Sonderwirkung, "alt"|"neu")
    unknown: int = 0            # Teile ohne Werte
    notes: list = field(default_factory=list)
    lost: list = field(default_factory=list)      # Texte verlorener Setboni
    guess: bool = False         # Spielweise unbekannt: nichts gerechnet
    unsure: bool = False        # Besseres nicht auszuschliessen, aber nicht eindeutig genug


def _balance(new, old, profile, base_hit=0.0, base_exp=0.0) -> tuple:
    """(Gewinn, Verlust) in Punkten, Wert fuer Wert: was steigt und was sinkt."""
    win = loss = 0.0
    for k in set(new) | set(old):
        a, b = old.get(k, 0), new.get(k, 0)
        if k == "hit":
            v = hit_value(base_hit + b, profile) - hit_value(base_hit + a, profile)
        elif k == "exp":
            v = exp_value(base_exp + b, profile) - exp_value(base_exp + a, profile)
        else:
            v = profile.weights.get(k, 0) * (b - a)
        win, loss = win + max(v, 0.0), loss - min(v, 0.0)
    return win, loss


def main_point(profile) -> float:
    """Punkte, die ein Punkt des wichtigsten Grundwerts bzw. Zauberwerts bringt."""
    return max(profile.weights.get(k, 0) for k in ("str", "agi", "int", "sd", "heal"))


def clearly_better(new, old, profile, base_hit=0.0, base_exp=0.0) -> bool:
    """Regel unter Stufe 60: der Gewinn ist ein Vielfaches des Verlusts; verlorene Ausdauer und Ruestung zaehlen
    dabei unabhaengig von den Stufe-60-Gewichten mit."""
    win, loss = _balance(new, old, profile, base_hit, base_exp)
    survival = (new.get("sta", 0) - old.get("sta", 0)) + (new.get("armor", 0) - old.get("armor", 0)) / ARMOR_PER_POINT
    loss += max(0.0, -survival) * main_point(profile)
    return win > 0 and win >= CLEAR * loss


def _stats_of(items) -> dict:
    out = {}
    for slot, c in items:
        _add(out, item_stats(c.info, slot))
    return out


def _keeps(option, slot, worn) -> bool:
    return dict(option.items).get(slot) is worn.get(slot)


def plan_char(char, items, infos, profile, by_key=None) -> CharPlan:
    """Beste Ausruestung eines Charakters aus den angelegten Teilen und `items` (Bestand mit Restmengen)."""
    by_key = by_key or {char.key: char}
    plan = CharPlan(char.key, char.display_name, profile)
    worn, unknown_slots = {}, set()
    for g in char.gear:
        if g.slot in N.COSMETIC:
            continue
        info = infos.get((g.item_id, g.ench, g.bonus))
        if info is None or not info.slot:
            unknown_slots.add(g.slot)
            continue
        worn[g.slot] = Cand(info, (g.item_id, g.ench, g.bonus), g.name or info.name, WORN, char.key, slot=g.slot)
    if 16 in worn and worn[16].info.slot == "2h":
        unknown_slots.discard(17)
    if 16 in unknown_slots or 17 in unknown_slots:
        unknown_slots |= {16, 17}
    best = {}
    for cp in items:
        if cp.count <= 0:
            continue
        info = infos.get(cp.key)
        if info is None:
            plan.unknown += 1
            continue
        if not info.slot or not can_use(info, char, worn[17].info if 17 in worn else None):
            continue
        ok, maybe = binding(cp, info, char, by_key.get(cp.owner))
        if not ok:
            continue
        source = cp.place if cp.owner == char.key or cp.place in (ACCOUNT, CRAFT) else OTHER
        cand = Cand(info, cp.key, cp.name or info.name, source, cp.owner, cp.count, maybe, cp.profession, cp)
        if source == OTHER or (source == CRAFT and cp.owner != char.key):    # sonst wird Schrott verschickt
            cand.cost = max(MIN_GAIN, SEND_UNITS * main_point(profile))
        best.setdefault(cp.key, []).append(cand)
    cands = []
    for lst in best.values():
        # je Teil die zwei bequemsten Quellen (mehr als zwei Stueck traegt niemand)
        lst.sort(key=lambda c: (_ORDER[c.source], c.maybe_bound))
        left = 2
        for c in lst:
            c.copies = min(c.copies, left)
            cands.append(c)
            left -= c.copies
            if left <= 0:
                break
    groups = groups_for(cands, worn, char, profile, unknown_slots)
    sets = {}
    for info in [c.info for c in cands] + [c.info for c in worn.values()]:
        if info.set_name and info.set_bonuses:
            sets[info.set_name] = info.set_bonuses
    base = dict(getattr(char, "base", None) or {})
    spell = profile.kind == "heal" or profile.hit_caps == _SPELL17
    sphit = base.pop("sphit", None)
    if spell and sphit is not None:
        base["hit"] = sphit
    worn_total = {}
    for slot, c in worn.items():
        _add(worn_total, item_stats(c.info, slot))
    worn_counts = _set_counts([(s, c) for s, c in worn.items()])
    worn_bonus = set_bonus_stats(worn_counts, sets)
    base_hit = max(0.0, base.get("hit", 0) - worn_total.get("hit", 0) - worn_bonus.get("hit", 0)) if "hit" in base else 0.0
    base_exp = max(0.0, base.get("exp", 0) - worn_total.get("exp", 0) - worn_bonus.get("exp", 0)) if "exp" in base else 0.0
    before = score(linear(worn_total, profile), worn_total.get("hit", 0), worn_total.get("exp", 0), worn_counts, sets, profile,
                   base_hit, base_exp)
    if char.level < N.LEVEL_CAP:        # Gewichte gelten fuer Stufe 60: darunter nur eindeutige Wechsel
        for i, group in enumerate(groups):
            old = _stats_of(group[0].items)
            keep = [group[0]]
            for o in group[1:]:
                new_stats = _stats_of(o.items)
                if clearly_better(new_stats, old, profile, base_hit, base_exp):
                    keep.append(o)
                else:
                    win, loss = _balance(new_stats, old, profile, base_hit, base_exp)
                    plan.unsure = plan.unsure or win - loss >= MIN_GAIN
            groups[i] = keep

    protected = set()           # Plaetze, die so bleiben, wie sie sind
    while True:
        usable = [[o for o in g if all(_keeps(o, s, worn) for s in protected if s in _slots_of(g))] for g in groups]
        _value, chosen = _within_families(usable, profile, sets, base_hit, base_exp)
        new = {s: c for o in chosen for s, c in o.items}
        for slot, c in worn.items():
            if slot not in new and not any(slot in _slots_of(g) for g in groups):
                new[slot] = c               # Platz war nicht Teil der Rechnung
        total = _stats_of(new.items())
        counts = _set_counts(new.items())
        bonus = set_bonus_stats(counts, sets)
        after = score(linear(total, profile), total.get("hit", 0), total.get("exp", 0), counts, sets, profile, base_hit, base_exp)
        more = _unrated_bonus_slots(worn, new, worn_counts, counts, sets, after - before, before) - protected
        if not more:
            break
        protected |= more
    full_before, full_after = dict(worn_total), dict(total)
    _add(full_before, worn_bonus)
    _add(full_after, bonus)
    changed = any(worn.get(s) is not new.get(s) for s in set(worn) | set(new))
    if changed and (after - before < MIN_GAIN or (
            char.level < N.LEVEL_CAP and not clearly_better(full_after, full_before, profile, base_hit, base_exp))):
        plan.unsure, changed = True, False
    if not changed:
        return plan
    for slot in sorted(set(new) | set(worn)):
        a, b = worn.get(slot), new.get(slot)
        if a is b:
            continue
        sa = item_stats(a.info, slot) if a else {}
        sb = item_stats(b.info, slot) if b else {}
        diff = {k: sb.get(k, 0) - sa.get(k, 0) for k in set(sa) | set(sb) if abs(sb.get(k, 0) - sa.get(k, 0)) > 1e-9}
        gain = (linear(sb, profile) + hit_value(sb.get("hit", 0), profile) + exp_value(sb.get("exp", 0), profile)
                - linear(sa, profile) - hit_value(sa.get("hit", 0), profile) - exp_value(sa.get("exp", 0), profile))
        owner = by_key.get(b.owner) if b and b.source in (OTHER, CRAFT) else None
        warn = ""
        if slot in (16, 17, 18) and a and b and a.info.dps and b.info.dps < a.info.dps * DPS_DROP:
            warn = _("Waffenschaden je Sek. {a} → {b}").format(a=_num(a.info.dps), b=_num(b.info.dps))
        plan.changes.append(Change(
            slot, b.name if b else "", b.key if b else (0, 0, ""), b.info.quality if b else 1, a.name if a else "",
            b.source if b else "", owner.display_name if owner else "", b.profession if b else "",
            b.maybe_bound if b else False, gain, diff, b.info.set_name if b and b.info.set_name in sets else "",
            warn, bool(a and a.key[1])))
        for c, what in ((a, "old"), (b, "new")):
            if c and c.info.effects:
                plan.effects += [(c.name, e, what) for e in c.info.effects]
    plan.gain = after - before
    plan.diff = {k: full_after.get(k, 0) - full_before.get(k, 0) for k in set(full_before) | set(full_after)
                 if k in STAT_NAMES and abs(full_after.get(k, 0) - full_before.get(k, 0)) > 1e-9}
    for k, v in plan.diff.items():
        if k in base:
            plan.before[k] = base[k]
            plan.after[k] = base[k] + v
    for name, n in counts.items():
        plan.sets += [f"{name}: {text}" for need, _st, text in sets.get(name, ()) if n >= need]
    for name, n in worn_counts.items():
        plan.lost += [f"{name}: {text}" for need, _st, text in sets.get(name, ()) if n >= need > counts.get(name, 0)]
    for c in new.values():              # vergeben: aus dem Bestand nehmen
        if c.source != WORN and c.copy is not None and c.source != CRAFT:
            c.copy.count -= 1
    return plan


def _slots_of(group) -> set:
    return {s for o in group for s, _c in o.items}


def _within_families(groups, profile, sets, base_hit, base_exp) -> tuple:
    """optimize ueber alle Gruppen hinweg mit den Familiengrenzen: sind zu viele Teile einer Familie gewaehlt, wird
    je eines davon (auch ein angelegtes, das dann ersetzt werden muss) ausgeschlossen und neu gesucht; die beste
    erlaubte Loesung zaehlt."""
    seen, best = set(), [None]

    def search(banned):
        if banned in seen:
            return
        seen.add(banned)
        usable = [[o for o in g if not any(id(c) in banned for _s, c in o.items)] for g in groups]
        if not all(usable):
            return
        value, chosen = optimize(usable, profile, sets, base_hit, base_exp)
        if best[0] is not None and value <= best[0][0]:
            return                  # Ausschliessen macht es nur schlechter
        families = {}
        for o in chosen:
            for _s, c in o.items:
                if c.info.family:
                    families.setdefault(c.info.family, []).append(c)
        for members in families.values():
            if len(members) > min(c.info.family_limit for c in members):
                for c in members:
                    search(banned | {id(c)})
                return
        best[0] = (value, chosen)

    search(frozenset())
    if best[0] is None:             # schon das Angelegte verstoesst gegen eine Grenze: nichts anfassen
        return 0.0, [g[0] for g in groups]
    return best[0]


def _unrated_bonus_slots(worn, new, worn_counts, counts, sets, gain, before) -> set:
    """Plaetze, die nicht angetastet werden duerfen: ein Setbonus, dessen Effekt niemand bewerten kann, ginge fuer
    zu wenig Punkte verloren."""
    out = set()
    if gain < max(BONUS_MIN, BONUS_SHARE * before):
        for name, n in worn_counts.items():
            if any(not stats and n >= need > counts.get(name, 0) for need, stats, _t in sets.get(name, ())):
                out |= {s for s, c in worn.items() if c.info.set_name == name and new.get(s) is not c}
    return out


def _set_counts(items) -> dict:
    seen = {(c.info.set_name, c.key[0]) for _s, c in items if c.info.set_name}
    out = {}
    for name, _id in seen:
        out[name] = out.get(name, 0) + 1
    return out


def priority(chars, first=None) -> list:
    """Wer zuerst bedient wird: der gewaehlte Charakter, dann hoechste Stufe, Gegenstandsstufe, zuletzt gespielt."""
    return sorted(chars, key=lambda c: (c.key != first, -c.level, -c.ilvl, -c.last, c.key))


def plan_account(chars, banks, tips, chosen=None, first=None) -> list:
    """Plan fuer alle Charaktere; ein Teil wird nur einmal vergeben. `tips`: {Schluessel: Tooltip}, `chosen`:
    {Charakterschluessel: Spielweise}."""
    infos = {}
    for k, t in tips.items():
        try:
            info = parse_item(t)
        except Exception:  # noqa: BLE001 - ein kaputter Tooltip macht nur dieses Teil unbekannt
            continue
        if info:
            infos[k] = info
    items = pool(chars, banks)
    by_key = {c.key: c for c in chars}
    out = []
    for c in priority(chars, first):
        want = (chosen or {}).get(c.key)
        try:
            profile = default_profile(c, want)
            if profile is None:
                continue
            if not profile_known(c, want):
                out.append(CharPlan(c.key, c.display_name, profile, guess=True, notes=["choose"]))
                continue
            out.append(_plan_noted(c, items, infos, profile, by_key, banks))
        except Exception:  # noqa: BLE001 - ein Fehler bei einem Charakter darf die anderen nicht mitreissen
            if c.class_file not in _DEFAULT:
                continue
            profile = PROFILES[_DEFAULT[c.class_file]]
            out.append(CharPlan(c.key, c.display_name, profile, unsure=True, notes=["error"]))
    return out


def _plan_noted(c, items, infos, profile, by_key, banks) -> CharPlan:
    """Plan samt den Hinweisen, wie verlaesslich er ist."""
    plan = plan_char(c, items, infos, profile, by_key)
    if c.level < N.LEVEL_CAP:
        plan.notes.append("level")
    if profile.kind == "heal":
        plan.notes.append("heal")
    if profile.source == BORROWED:
        plan.notes.append("borrowed")
    if "hit" not in (getattr(c, "base", None) or {}):
        plan.notes.append("nostats")
    if c.bags is None:
        plan.notes.append("nobags")
    elif c.bank is None:
        plan.notes.append("nobank")
    if any(b.items and not (b.account and getattr(c, "account", "")) for b in banks):
        plan.notes.append("accountbank")
    plan.unknown += sum(1 for g in c.gear if g.slot not in N.COSMETIC and (g.item_id, g.ench, g.bonus) not in infos)
    return plan


# ---------------------------------------------------------------- Texte

NOTES = {
    "level": N_("Die Gewichte gelten für Stufe 60. Darunter wird nur empfohlen, was klar besser ist."),
    "choose": N_("Die Spielweise ist unbekannt. Wähle sie im Fenster „Beste Ausrüstung“ aus, dann rechnet der Manager."),
    "error": N_("Die Rechnung ist fehlgeschlagen; für diesen Charakter gibt es keine Empfehlung."),
    "accountbank": N_("Die Kontobank wird erst angeboten, wenn feststeht, dass dieser Charakter sie erreicht: mit dem neuen "
                      "Begleit-Addon einloggen und die Bank öffnen."),
    "heal": N_("Für Heiler gibt es noch keine Simulation: Sieh die Werte als Richtwert."),
    "borrowed": N_("Für diese Spielweise gibt es keine eigenen Gewichte; genommen sind die einer verwandten."),
    "nostats": N_("Treffer aus Talenten ist unbekannt. Spiele den Charakter einmal mit dem neuen Begleit-Addon und melde dich ab."),
    "nobags": N_("Die Taschen dieses Charakters sind noch unbekannt."),
    "nobank": N_("Die Bank dieses Charakters ist noch unbekannt: im Spiel einmal öffnen."),
}


def _num(v) -> str:
    return f"{round(v, 1):g}"


def stats_text(diff, profile=None, limit=4) -> str:
    """„+12 Ausdauer, +5 Stärke, -3 Intelligenz“ - die wichtigsten zuerst."""
    w = profile.weights if profile else {}
    keys = sorted((k for k in diff if k in STAT_NAMES), key=lambda k: (-abs(diff[k] * w.get(k, 0)), -abs(diff[k]), k))
    return ", ".join(f"{'+' if diff[k] > 0 else '-'}{_num(abs(diff[k]))} {_(STAT_NAMES[k])}" for k in keys[:limit])


def reason_text(change, profile=None, limit=4) -> str:
    """Was der Wechsel bringt und kostet; weniger Waffenschaden zuerst."""
    return ", ".join(x for x in (change.warn, stats_text(change.diff, profile, limit)) if x)


def loss_lines(plan) -> list:
    """Was beim Wechsel verloren geht: Setboni und Verzauberungen."""
    out = [_("Setbonus geht verloren: {text}").format(text=t) for t in plan.lost]
    out += [_("Verzauberung geht verloren: {name}").format(name=c.old) for c in plan.changes if c.lost_ench]
    return out


def source_text(change) -> str:
    """Woher das Teil kommt und wer etwas tun muss."""
    if change.source == BAGS:
        text = _("aus deinen Taschen")
    elif change.source == BANK:
        text = _("aus deiner Bank")
    elif change.source == ACCOUNT:
        text = _("aus der Kontobank abholen")
    elif change.source == OTHER:
        text = _("{name} schickt es").format(name=change.owner)
    elif change.source == CRAFT:
        text = (_("{name} stellt es her ({profession})").format(name=change.owner, profession=change.profession) if change.owner
                else _("selbst herstellen ({profession})").format(profession=change.profession))
    else:
        return _("ablegen")
    if change.maybe_bound:
        text += " " + _("(nur, wenn es noch nicht gebunden ist)")
    return text


def change_text(change, slot_name) -> str:
    if not change.name:
        return _("{slot}: {old} ablegen").format(slot=slot_name, old=change.old)
    return f"{slot_name}: {change.name} – {source_text(change)}"


# ---------------------------------------------------------------- Einstellungen und Aufruf

def _settings_path(mgr):
    return A.Path(mgr.paths.config_dir) / "gear.json"


def load_settings(mgr) -> dict:
    """{"profile": {Charakter: Spielweise}, "first": Charakter}"""
    try:
        d = json.loads(_settings_path(mgr).read_text("utf-8"))
    except (OSError, ValueError):
        d = {}
    d = d if isinstance(d, dict) else {}
    chosen = d.get("profile") if isinstance(d.get("profile"), dict) else {}
    first = d.get("first") if isinstance(d.get("first"), str) else ""
    return {"profile": {str(k): v for k, v in chosen.items() if isinstance(v, str) and v in PROFILES}, "first": first}


def save_settings(mgr, data) -> None:
    path = _settings_path(mgr)
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=".gear-", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=2)
        os.replace(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


@dataclass
class Result:
    plans: list = field(default_factory=list)
    missing: int = 0            # Teile, deren Werte nicht geladen sind

    def plan(self, key) -> CharPlan | None:
        return next((p for p in self.plans if p.char == key), None)


def compute(mgr, chars, banks, lang=None, enabled=None, progress=None) -> Result:
    """Alles zusammen: Werte holen (Netz nur mit der Zustimmung fuer Symbole und Tooltips) und rechnen."""
    if enabled is None:
        enabled = A.icons_choice(mgr) is True
    lang = lang or wfa_i18n.current()
    keys = keys_needed(chars, banks)
    tips = load_tips(mgr.paths.cache, keys, "de" if lang == "de" else "en", enabled, progress)
    s = load_settings(mgr)
    return Result(plan_account(chars, banks, tips, s["profile"], s["first"]), len(keys) - len(tips))


def plan_lines(plan) -> list:
    """Ein Plan als Klartext (Konsole und Zwischenablage)."""
    head = f"{plan.name} – {_(plan.profile.label)}"
    if plan.guess or "error" in plan.notes:
        return [plan.name]          # der Hinweis darunter sagt, was fehlt
    if not plan.changes:
        return [head, "  " + _("Nichts Besseres gefunden.")]
    out = [head + ": " + _("+{n} Punkte").format(n=f"{plan.gain:.0f}")]
    for ch in plan.changes:
        line = "  " + change_text(ch, _(A.SLOT_NAMES[ch.slot]))
        reason = reason_text(ch, plan.profile)
        if reason:
            line += f" [{reason}]"
        out.append(line)
    total = stats_text(plan.diff, plan.profile, 8)
    if total:
        out.append("  " + _("Zusammen: {stats}").format(stats=total))
    for k in plan.after:
        if k in STAT_NAMES:
            out.append("  " + _("{stat}: {a} → {b} (errechnet)").format(stat=_(STAT_NAMES[k]), a=_num(plan.before[k]), b=_num(plan.after[k])))
    out += ["  " + _("Setbonus: {text}").format(text=t) for t in plan.sets]
    out += ["  " + t for t in loss_lines(plan)]
    for name, effect, what in plan.effects:
        text = _("Geht verloren ({name}): {effect}") if what == "old" else _("Nicht mitgerechnet ({name}): {effect}")
        out.append("  " + text.format(name=name, effect=effect))
    return out


def hint_lines(plan) -> list:
    out = [_(NOTES[n]) for n in plan.notes]
    if plan.unknown:
        out.append(ngettext("Ein Teil ist ohne Werte und bleibt außen vor.", "{n} Teile sind ohne Werte und bleiben außen vor.",
                            plan.unknown).format(n=plan.unknown))
    return out


def cli_gear(mgr, name, out=print) -> int:
    """--gear NAME: staerkste Ausruestung eines Charakters. 0 in Ordnung, 1 Fehler."""
    if not getattr(mgr, "addons_dir", None):
        out(_("Kein AddOns-Ordner eingerichtet."))
        return 1
    try:
        wtf = mgr.wtf_dir()
        chars = A.characters(wtf)
        c = A.find(chars, name)
        if c is None:
            out(_("Charakter nicht gefunden: {name}").format(name=name))
            return 1
        res = compute(mgr, chars, A.account_banks(wtf))
        plan = res.plan(c.key)
        if plan is None:
            out(_("Für diesen Charakter ist die Klasse unbekannt."))
            return 1
        for line in plan_lines(plan):
            out(line)
        for line in hint_lines(plan):
            out(line)
        if res.missing and A.icons_choice(mgr) is not True:
            out(_("Für die Werte müssen die Gegenstandsdaten einmal geladen werden: im Programm unter „Beste Ausrüstung“."))
        return 0
    except Exception as e:  # noqa: BLE001
        out(_("Unerwarteter Fehler: {error}").format(error=e))
        return 1
