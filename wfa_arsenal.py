"""Arsenal (GUI-frei): eigene Charaktere aus den Spieldaten des Begleit-Addons, Link ins Online-Arsenal und
Addon-Empfehlungen je Charakter (Berufe, Rolle, Klasse, Starterpakete). Alles lokal; nichts wird ins Netz gesendet."""
from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import tempfile
import time
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from pathlib import Path
from urllib.parse import quote

import wfa_companion as C
import wfa_i18n
import wfa_packs as P
from wfa_bugs import _ci_child
from wfa_files import asset_path
from wfa_i18n import N_, _, ngettext

RULES_FORMAT = "wfa-recommend-1"
REGIONS = ("eu", "us", "kr", "tw")
MAX_GEAR = 19
MAX_SESSIONS = 20
MAX_LIST = 10
MAX_ITEMS = 500                  # verschiedene Gegenstaende je Tasche/Bank
MAX_SESSION_SECONDS = 7 * 86400   # laengere Dauern sind Datenfehler
PORTRAIT_MAX_BYTES = 25 * 1024 * 1024
PORTRAIT_TOLERANCE = 30          # Sekunden zwischen Aufnahme-Zeitpunkt und Dateizeit
PORTRAIT_EXTS = ("jpg", "png", "tga")

# Klassen: englische Dateinamen wie im Spiel; deutsche Namen fuer Daten ohne classFile
CLASS_FILES = ("WARRIOR", "PALADIN", "HUNTER", "ROGUE", "PRIEST", "SHAMAN", "MAGE", "WARLOCK", "DRUID")
_CLASS_NAMES = {
    "krieger": "WARRIOR", "kriegerin": "WARRIOR", "paladin": "PALADIN", "jäger": "HUNTER", "jägerin": "HUNTER",
    "schurke": "ROGUE", "schurkin": "ROGUE", "priester": "PRIEST", "priesterin": "PRIEST", "schamane": "SHAMAN",
    "schamanin": "SHAMAN", "magier": "MAGE", "magierin": "MAGE", "hexenmeister": "WARLOCK", "hexenmeisterin": "WARLOCK",
    "druide": "DRUID", "druidin": "DRUID",
}
CLASS_LABELS = {"WARRIOR": N_("Krieger"), "PALADIN": N_("Paladin"), "HUNTER": N_("Jäger"), "ROGUE": N_("Schurke"),
                "PRIEST": N_("Priester"), "SHAMAN": N_("Schamane"), "MAGE": N_("Magier"), "WARLOCK": N_("Hexenmeister"),
                "DRUID": N_("Druide")}
# Klassenfarben wie im Spiel (RAID_CLASS_COLORS)
CLASS_COLORS = {"WARRIOR": "#C69B6D", "PALADIN": "#F48CBA", "HUNTER": "#AAD372", "ROGUE": "#FFF468", "PRIEST": "#B8B8B8",
                "SHAMAN": "#0070DD", "MAGE": "#3FC7EB", "WARLOCK": "#8788EE", "DRUID": "#FF7C0A"}
QUALITY_COLORS = {0: "#9d9d9d", 1: "#ffffff", 2: "#1eff00", 3: "#0070dd", 4: "#a335ee", 5: "#ff8000", 6: "#e6cc80", 7: "#00ccff"}
QUALITY_NAMES = {0: N_("Schlecht"), 1: N_("Gewöhnlich"), 2: N_("Ungewöhnlich"), 3: N_("Selten"), 4: N_("Episch"),
                 5: N_("Legendär"), 6: N_("Artefakt"), 7: N_("Erbstück")}
# Ausruestungsplaetze (INVSLOT), Namen wie im Charakterfenster
SLOT_NAMES = {1: N_("Kopf"), 2: N_("Hals"), 3: N_("Schultern"), 4: N_("Hemd"), 5: N_("Brust"), 6: N_("Taille"), 7: N_("Beine"), 8: N_("Füße"),
              9: N_("Handgelenke"), 10: N_("Hände"), 11: N_("Finger 1"), 12: N_("Finger 2"), 13: N_("Schmuck 1"), 14: N_("Schmuck 2"),
              15: N_("Rücken"), 16: N_("Waffenhand"), 17: N_("Nebenhand"), 18: N_("Distanzwaffe"), 19: N_("Wappenrock")}
ROLE_KEYS = {"TANK": "tank", "HEALER": "heal", "DAMAGER": "dps"}
ROLE_TEXT = {"TANK": N_("Tank"), "HEALER": N_("Heiler"), "DAMAGER": N_("Schaden")}
FACTION_TEXT = {"Alliance": N_("Allianz"), "Horde": N_("Horde")}
GROUPS = ("profession", "role", "class", "pack")


# ---------------------------------------------------------------- Datenmodell

@dataclass
class Profession:
    name: str
    skill_line: int = 0
    rank: int = 0
    max_rank: int = 0
    kind: str = ""              # primary | secondary | ""
    icon: str = ""


@dataclass
class GearItem:
    slot: int
    name: str = ""
    item_id: int = 0
    ilvl: int = 0
    quality: int = 1
    ench: int = 0               # Verzauberungsnummer
    bonus: str = ""             # Bonusnummern „1:2“ (Zufallswerte wie „des Tigers“)
    icon: int = 0               # Bildnummer aus dem Spiel
    bound: bool | None = None   # None = nicht erfasst

    @property
    def slot_name(self):
        return SLOT_NAMES.get(self.slot, str(self.slot))


@dataclass
class BagItem:
    """Ein Gegenstand in Tasche oder Bank, gleiche zusammengezaehlt."""
    item_id: int
    name: str = ""
    count: int = 1
    quality: int = 1
    ench: int = 0
    bonus: str = ""
    icon: int = 0
    ilvl: int = 0
    bound: bool | None = None


@dataclass
class Recipe:
    """Ein erlerntes Rezept, dessen Ergebnis man anlegen kann."""
    item_id: int
    name: str = ""
    profession: str = ""


@dataclass
class Storage:
    """Inhalt der Taschen, der Bank oder der Kontobank zum Zeitpunkt `at`."""
    at: float = 0.0
    slots: int = 0
    used: int = 0
    items: list = field(default_factory=list)
    money: int = 0              # nur Kontobank
    account: str = ""           # Kennung des Spielkontos (nur Kontobank), samt Realm und Fraktion beim Lesen
    realm: str = ""
    faction: str = ""


@dataclass
class CharStats:
    """Summen seit Einrichtung des Begleit-Addons."""
    sessions: int = 0
    seconds: int = 0
    levels: int = 0
    quests: int = 0
    deaths: int = 0
    achievements: int = 0
    money_gained: int = 0       # Kupfer, Summe positiver Aenderungen
    epic_loot: int = 0
    best_ilvl: float = 0.0
    first_seen: float = 0.0


@dataclass
class CharSession:
    start: float = 0.0
    seconds: int = 0
    open: bool = False          # ohne Abmelden gespeichert (/reload) bzw. laeuft noch
    level_from: int = 0
    level_to: int = 0
    money_delta: int = 0        # Kupfer, kann negativ sein
    quests: int = 0
    deaths: int = 0
    achievements: list = field(default_factory=list)
    loot: list = field(default_factory=list)      # [{"name", "quality", "id"}]
    zones: list = field(default_factory=list)
    ilvl_from: float = 0.0
    ilvl_to: float = 0.0


@dataclass
class Character:
    key: str                    # "Realm-Name" wie in den Spieldaten
    name: str
    realm: str = ""
    full_name: str = ""         # mit Nachname, falls das Spiel einen liefert
    surname: str = ""
    class_name: str = ""
    class_file: str = ""
    level: int = 0
    spec: str = ""
    role: str = ""              # TANK | HEALER | DAMAGER | ""
    race: str = ""
    faction: str = ""
    guild: str = ""
    guild_rank: str = ""
    money: int = 0              # Kupfer
    zone: str = ""
    achievement_points: int = 0
    ilvl: float = 0.0
    ilvl_max: float = 0.0
    last: float = 0.0
    professions: list = field(default_factory=list)
    gear: list = field(default_factory=list)
    played_total: int = 0       # Sekunden aus /played; 0 = unbekannt
    played_level: int = 0
    stats: CharStats = field(default_factory=CharStats)
    sessions: list = field(default_factory=list)  # neueste zuerst, hoechstens 20
    portrait_shot: float = 0.0  # Zeitpunkt des letzten Heldenbilds; 0 = nie
    bags: Storage | None = None
    bank: Storage | None = None
    recipes: list = field(default_factory=list)   # erfasst beim Oeffnen des Berufefensters
    talents: list = field(default_factory=list)   # Punkte je Talentbaum
    base: dict = field(default_factory=dict)      # Charakterwerte laut Spiel (str, agi, …, hit, exp)
    account: str = ""           # Kennung des Spielkontos aus dem Begleit-Addon
    dual_wield: bool = False    # das Spiel meldet, dass er beidhaendig kaempfen kann

    @property
    def class_label(self):
        """Klassenname fuer die Anzeige; steht in den Daten nur der englische Dateiname, kommt der uebersetzte Name."""
        if self.class_file and (not self.class_name or self.class_name.upper() in CLASS_FILES):
            return _(CLASS_LABELS[self.class_file])
        return self.class_name

    @property
    def spec_label(self):
        """Spezialisierung für die Anzeige; leer, wenn das Spiel nur den Klassennamen meldet (z. B. „Priester“)."""
        spec = (self.spec or "").strip()
        if not spec or spec.casefold() in {(self.class_label or "").casefold(), (self.class_name or "").casefold()}:
            return ""
        return spec

    @property
    def display_name(self):
        return self.full_name or self.name


@dataclass
class Recommendation:
    id: str                     # cf:123
    name: str
    why: str                    # Gruende, mit „; “ verbunden
    group: str                  # profession | role | class | pack (erster Grund)
    installed: bool = False
    reasons: list = field(default_factory=list)
    groups: list = field(default_factory=list)


# ---------------------------------------------------------------- Lesen

def _s(v, limit=120) -> str:
    return re.sub(r"[\x00-\x1f\x7f|]", "", v)[:limit].strip() if isinstance(v, str) else ""


def _i(v) -> int:
    return int(C._num(v))


def class_file_of(c: dict) -> str:
    f = _s(c.get("classFile")).upper()
    if f in CLASS_FILES:
        return f
    name = _s(c.get("class"))
    if name.upper() in CLASS_FILES:
        return name.upper()
    return _CLASS_NAMES.get(name.lower(), "")


def _professions(c) -> list:
    out = []
    for p in C._dicts(c.get("professions")):
        name = _s(p.get("name"))
        if not name:
            continue
        kind = _s(p.get("kind")).lower()
        out.append(Profession(name, _i(p.get("skillLine")), _i(p.get("rank")), _i(p.get("max")),
                              kind if kind in ("primary", "secondary") else "", _s(p.get("icon"), 200)))
    return out[:12]


def _gear(c) -> list:
    out = []
    for g in C._dicts(c.get("gear"))[:MAX_GEAR]:
        slot = _i(g.get("slot"))
        if slot <= 0:
            continue
        q = _i(g.get("quality"))
        out.append(GearItem(slot, _s(g.get("name")), _i(g.get("id")), _i(g.get("ilvl")), q if 0 <= q <= 7 else 1,
                            _count(g.get("ench")), _bonus(g.get("bonus")), _count(g.get("icon")),
                            _bound(g.get("bound"))))
    return sorted(out, key=lambda g: g.slot)


def _bonus(v) -> str:
    s = _s(v)
    return s if re.fullmatch(r"\d{1,9}(:\d{1,9}){0,15}", s) else ""


def _bound(v):
    return v if isinstance(v, bool) else None


STAT_KEYS = ("str", "agi", "sta", "int", "spi", "armor", "hit", "sphit")


def _base_stats(v) -> dict:
    d = v if isinstance(v, dict) else {}
    return {k: round(C._num(d[k]), 2) for k in STAT_KEYS if isinstance(d.get(k), (int, float)) and 0 <= C._num(d[k]) < 1e6}


def _recipes(v) -> list:
    """Rezepte je Beruf: {Berufsnummer: {name, items: [{id, name}]}}."""
    out = []
    for block in (v.values() if isinstance(v, dict) else C._listify(v)):
        if not isinstance(block, dict):
            continue
        prof = _s(block.get("name"), 60)
        for d in C._dicts(block.get("items"))[:MAX_ITEMS]:
            if _count(d.get("id")):
                out.append(Recipe(_count(d.get("id")), _s(d.get("name"), 80), prof))
    return out


def _storage(raw) -> Storage | None:
    """Tascheninhalt; None, solange das Begleit-Addon ihn nicht kennt (alte Version oder Bank nie geoeffnet)."""
    if not isinstance(raw, dict) or C._num(raw.get("at")) <= 0:
        return None
    items = []
    for d in C._dicts(raw.get("items"))[:MAX_ITEMS]:
        iid, q = _count(d.get("id")), _i(d.get("quality"))
        if iid:
            items.append(BagItem(iid, _s(d.get("name"), 80), max(1, _i(d.get("count"))), q if 0 <= q <= 7 else 1,
                                 _count(d.get("ench")), _bonus(d.get("bonus")), _count(d.get("icon")), 0,
                                 _bound(d.get("bound"))))
    items.sort(key=lambda x: (-x.quality, x.name.lower(), x.item_id))
    return Storage(C._num(raw.get("at")), _count(raw.get("slots")), _count(raw.get("used")), items, _count(raw.get("money")),
                   _s(raw.get("account"), 40), _s(raw.get("realm")), _s(raw.get("faction")))


def account_banks(src) -> list:
    """Kontobanken aller Spielkonten (meist eine)."""
    db = src if isinstance(src, C.CompanionDB) else (C.read_db(src) if src else None)
    return [s for s in (_storage(b) for b in db.account_banks) if s] if db else []


def _count(v) -> int:
    return max(0, _i(v))


def _stats(raw) -> CharStats:
    d = raw if isinstance(raw, dict) else {}
    return CharStats(
        sessions=_count(d.get("sessions")), seconds=_count(d.get("seconds")), levels=_count(d.get("levels")),
        quests=_count(d.get("quests")), deaths=_count(d.get("deaths")), achievements=_count(d.get("achievements")),
        money_gained=_count(d.get("moneyGained")), epic_loot=_count(d.get("epicLoot")),
        best_ilvl=max(0.0, C._num(d.get("bestIlvl"))), first_seen=max(0.0, C._num(d.get("firstSeen"))))


def _names(v) -> list:
    out = []
    for x in C._listify(v):
        t = _s(x, 80)
        if t and t not in out:
            out.append(t)
    return out[:MAX_LIST]


def _loot(v) -> list:
    out = []
    for d in C._dicts(v):
        name = _s(d.get("name"), 80)
        q = _i(d.get("quality"))
        if name and 3 <= q <= 7:
            out.append({"name": name, "quality": q, "id": max(0, _i(d.get("id")))})
    return out[:MAX_LIST]


def _sessions(v) -> list:
    out = []
    for d in C._dicts(v):
        start = C._num(d.get("start"))
        if start <= 0:
            continue
        out.append(CharSession(
            start=start, seconds=min(_count(d.get("seconds")), MAX_SESSION_SECONDS), open=d.get("open") is True,
            level_from=_count(d.get("levelFrom")), level_to=_count(d.get("levelTo")), money_delta=_i(d.get("moneyDelta")),
            quests=_count(d.get("quests")), deaths=_count(d.get("deaths")), achievements=_names(d.get("achievements")),
            loot=_loot(d.get("loot")), zones=_names(d.get("zones")), ilvl_from=max(0.0, C._num(d.get("ilvlFrom"))),
            ilvl_to=max(0.0, C._num(d.get("ilvlTo")))))
    out.sort(key=lambda x: -x.start)
    return out[:MAX_SESSIONS]


def characters(src) -> list:
    """Alle Charaktere aus den Spieldaten (`src`: WTF-Ordner oder gelesene CompanionDB), zuletzt gespielte zuerst.
    Fehlende Felder aelterer Begleit-Addons bleiben leer; Unbrauchbares wird uebersprungen."""
    db = src if isinstance(src, C.CompanionDB) else (C.read_db(src) if src else None)
    if db is None:
        return []
    out = []
    for key, c in db.characters.items():
        name = _s(c.get("name"))
        if not name:
            continue
        out.append(Character(
            key=key, name=name, realm=_s(c.get("realm")), full_name=_s(c.get("fullName")), surname=_s(c.get("surname")),
            class_name=_s(c.get("class")), class_file=class_file_of(c), level=_i(c.get("level")),
            spec=_s(c.get("spec")), role=_s(c.get("role")).upper(), race=_s(c.get("race")),
            faction=_s(c.get("faction")), guild=_s(c.get("guild")), guild_rank=_s(c.get("guildRank")),
            money=max(0, _i(c.get("money"))), zone=_s(c.get("zone")), achievement_points=max(0, _i(c.get("achievementPoints"))),
            ilvl=C._num(c.get("ilvl")), ilvl_max=C._num(c.get("ilvlMax")), last=C._num(c.get("last")),
            professions=_professions(c), gear=_gear(c), played_total=_count(c.get("playedTotal")),
            played_level=_count(c.get("playedLevel")), stats=_stats(c.get("stats")), sessions=_sessions(c.get("sessions")),
            portrait_shot=max(0.0, C._num(c.get("portraitShot"))), bags=_storage(c.get("bags")), bank=_storage(c.get("bank")), recipes=_recipes(c.get("recipes")),
            talents=[_count(x) for x in C._listify(c.get("talents"))[:3]], base=_base_stats(c.get("base")),
            account=_s(c.get("account"), 40), dual_wield=c.get("dualWield") is True))
    out.sort(key=lambda c: -c.last)
    import wfa_insights
    for c in out:
        wfa_insights.repair_levels(c)
    return out


def find(chars, text) -> Character | None:
    """Charakter nach Name, vollem Namen oder Schluessel (ohne Gross-/Kleinschreibung); sonst nach Namensanfang."""
    t = (text or "").strip().lower()
    if not t:
        return None
    for c in chars:
        if t in (c.name.lower(), c.full_name.lower(), c.key.lower()):
            return c
    for c in chars:
        if c.name.lower().startswith(t) or c.full_name.lower().startswith(t):
            return c
    return None


def fmt_money(copper) -> str:
    copper = max(0, int(copper or 0))
    g, rest = divmod(copper, 10000)
    if not g:
        return _("{silver} Silber").format(silver=rest // 100) if rest >= 100 else _("{copper} Kupfer").format(copper=rest)
    return _("{gold} Gold {silver} Silber").format(gold=f"{g:,}".replace(",", "."), silver=rest // 100)


# ---------------------------------------------------------------- Statistik und Highlights

def fmt_duration(seconds) -> str:
    """Dauer kurz und gut lesbar: „2 Tage 3 Std.“, „1 Std. 5 Min.“, „12 Min.“."""
    sec = max(0, int(seconds or 0))
    d, rest = divmod(sec, 86400)
    h, rest = divmod(rest, 3600)
    m = rest // 60
    if d:
        return _("{d} T. {h} Std.").format(d=d, h=h)
    if h:
        return _("{h} Std. {m} Min.").format(h=h, m=m)
    return _("{m} Min.").format(m=max(m, 1 if sec else 0))


def _ilvl(v) -> str:
    return f"{round(v, 1):g}"


def highlights(session, char=None) -> list:
    """Das Wichtigste einer Sitzung als (Art, Text), nach Wichtigkeit sortiert. Art: level, achievement, loot, ilvl,
    quests, money, zones, deaths, time. Fehlerhafte Eintraege werden uebersprungen."""
    out = []
    try:
        if session.level_from and session.level_to > session.level_from:
            out.append(("level", _("Stufe {a} → {b}").format(a=session.level_from, b=session.level_to)))
        for name in session.achievements[:3]:
            out.append(("achievement", _("Erfolg: {name}").format(name=name)))
        loot = sorted((x for x in session.loot if isinstance(x, dict)), key=lambda x: -_i(x.get("quality")))
        for x in loot[:3]:
            q = _i(x.get("quality"))
            out.append(("loot", f"{_(QUALITY_NAMES.get(q, QUALITY_NAMES[3]))}: {x.get('name', '')}"))
        if session.ilvl_to > 0 and session.ilvl_to > session.ilvl_from + 0.05:
            text = _("Gegenstandsstufe {a} → {b}").format(a=_ilvl(session.ilvl_from), b=_ilvl(session.ilvl_to))
            if char is not None and session.ilvl_to >= char.stats.best_ilvl - 0.05:
                text += " " + _("(Bestwert)")
            out.append(("ilvl", text))
        if session.quests > 0:
            out.append(("quests", ngettext("1 Quest abgeschlossen", "{n} Quests abgeschlossen", session.quests).format(n=session.quests)))
        if abs(session.money_delta) >= 100:
            fmt = _("{money} verdient") if session.money_delta > 0 else _("{money} ausgegeben")
            out.append(("money", fmt.format(money=fmt_money(abs(session.money_delta)))))
        if session.zones:
            out.append(("zones", _("Unterwegs in: {zones}").format(zones=", ".join(session.zones[:4]))))
        if session.deaths > 0:
            out.append(("deaths", ngettext("Einmal gestorben", "{n} Mal gestorben", session.deaths).format(n=session.deaths)))
        if session.seconds >= 60:
            out.append(("time", _("Gespielt: {time}").format(time=fmt_duration(session.seconds))))
    except Exception:  # noqa: BLE001 - Anzeige darf nie am Datensatz scheitern
        pass
    return out


def account_summary(chars) -> dict:
    """Summen ueber alle Charaktere: Anzahl, Spielzeit, Stufenaufstiege, Sitzungen, letzter Zeitpunkt."""
    chars = list(chars or ())
    sessions = [x for c in chars for x in getattr(c, "sessions", [])]
    return {"chars": len(chars),
            "played_total": sum(getattr(c, "played_total", 0) for c in chars),
            "levels": sum(c.stats.levels for c in chars if getattr(c, "stats", None)),
            "sessions": sum(c.stats.sessions for c in chars if getattr(c, "stats", None)),
            "last": max([c.last for c in chars] + [x.start + x.seconds for x in sessions] + [0.0])}


def playtime_by_day(chars_or_char, days=14, now=None) -> list:
    """Sekunden je Kalendertag (lokale Zeit), aelteste zuerst, genau `days` Eintraege; Sitzungen ueber
    Mitternacht werden aufgeteilt."""
    days = max(1, int(days))
    chars = chars_or_char if isinstance(chars_or_char, (list, tuple)) else [chars_or_char]
    today = datetime.fromtimestamp(time.time() if now is None else now).date()
    first = today - timedelta(days=days - 1)
    totals = {first + timedelta(days=i): 0 for i in range(days)}
    window_start = datetime.combine(first, datetime.min.time()).timestamp()
    window_end = datetime.combine(today + timedelta(days=1), datetime.min.time()).timestamp()
    for c in chars:
        for x in getattr(c, "sessions", None) or ():
            try:
                t = max(float(x.start), window_start)
                end = float(x.start) + min(max(0, int(x.seconds)), MAX_SESSION_SECONDS)
                end = min(end, window_end)
                while t < end:
                    d = datetime.fromtimestamp(t)
                    midnight = datetime.combine(d.date() + timedelta(days=1), datetime.min.time()).timestamp()
                    part = min(end, midnight) - t
                    if d.date() in totals:
                        totals[d.date()] += int(round(part))
                    t = midnight if midnight > t else end
            except (OverflowError, OSError, ValueError):
                continue
    return sorted(totals.items())


# ---------------------------------------------------------------- Heldenbild

def _portrait_dir(cache) -> Path:
    return Path(cache) / "portraits"


def _portrait_stem(char_key) -> str:
    """Sicherer Dateiname: lesbarer Teil plus Kurzpruefsumme, damit verschiedene Schluessel nie zusammenfallen."""
    key = str(char_key or "")
    slug = re.sub(r"[^\w-]+", "_", key, flags=re.UNICODE).strip("_")[:50] or "char"
    return f"{slug}-{hashlib.sha1(key.encode('utf-8')).hexdigest()[:8]}"


def sniff_image(head: bytes, tga_ok=False) -> str | None:
    """Bildart an den ersten Bytes erkennen (jpg, png, tga); Dateiendungen zaehlen nicht. TGA hat keine Kennung,
    daher nur mit stimmigem Kopf (Typ, Farbtiefe, Groesse) und nur, wenn `tga_ok` (Endung .tga) gesetzt ist."""
    if head[:3] == b"\xff\xd8\xff":
        return "jpg"
    if head[:8] == b"\x89PNG\r\n\x1a\n":
        return "png"
    if tga_ok and len(head) >= 18 and head[1] in (0, 1) and head[2] in (1, 2, 3, 9, 10, 11) \
            and head[16] in (8, 15, 16, 24, 32) and int.from_bytes(head[12:14], "little") > 0 \
            and int.from_bytes(head[14:16], "little") > 0:
        return "tga"
    return None


def portrait_path(cache, char_key) -> Path | None:
    """Vorhandenes Heldenbild im Cache; bei mehreren das neueste."""
    base = _portrait_dir(cache)
    stem = _portrait_stem(char_key)
    found = []
    for ext in PORTRAIT_EXTS:
        p = base / f"{stem}.{ext}"
        try:
            if p.is_file():
                found.append((p.stat().st_mtime, p))
        except OSError:
            continue
    return max(found)[1] if found else None


def _index_path(cache) -> Path:
    return _portrait_dir(cache) / "index.json"


def _read_index(cache) -> dict:
    try:
        d = json.loads(_index_path(cache).read_text("utf-8"))
    except (OSError, ValueError):
        return {}
    return d if isinstance(d, dict) else {}


def _write_index(cache, index) -> None:
    base = _portrait_dir(cache)
    base.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=base, prefix=".index-", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(index, f)
        os.replace(tmp, _index_path(cache))
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def _entry(index, key) -> dict:
    e = index.get(key)
    return e if isinstance(e, dict) else {}


def _store_portrait(cache, char_key, src, keep_mtime) -> Path:
    """Prueft die Datei (Groesse, Bildart an den ersten Bytes) und kopiert sie atomar in den Cache."""
    src = Path(src)
    st = src.stat()
    if not src.is_file() or st.st_size <= 0:
        raise ValueError(_("Das ist keine Bilddatei."))
    if st.st_size > PORTRAIT_MAX_BYTES:
        raise ValueError(_("Das Bild ist zu groß (höchstens 25 MB)."))
    with open(src, "rb") as f:
        head = f.read(32)
    kind = sniff_image(head, tga_ok=src.suffix.lower() == ".tga")
    if not kind:
        raise ValueError(_("Das ist keine Bilddatei."))
    base = _portrait_dir(cache)
    base.mkdir(parents=True, exist_ok=True)
    dest = base / f"{_portrait_stem(char_key)}.{kind}"
    fd, tmp = tempfile.mkstemp(dir=base, prefix=".portrait-", suffix=".tmp")
    try:
        with os.fdopen(fd, "wb") as out, open(src, "rb") as f:
            shutil.copyfileobj(f, out, 1024 * 1024)
        if keep_mtime:
            os.utime(tmp, (st.st_atime, st.st_mtime))
        os.replace(tmp, dest)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise
    for ext in PORTRAIT_EXTS:                     # nur ein Bild je Charakter
        other = base / f"{_portrait_stem(char_key)}.{ext}"
        if other != dest:
            try:
                other.unlink()
            except OSError:
                pass
    return dest


def set_portrait(cache, char_key, src) -> Path:
    """Eigenes Bild als Heldenbild. OSError/ValueError bei ungeeigneter Datei. Aeltere Aufnahmen des Spiels
    ersetzen es danach nicht mehr; erst eine neue."""
    dest = _store_portrait(cache, char_key, src, keep_mtime=False)
    try:
        index = _read_index(cache)
        e = _entry(index, char_key)
        e["manual"] = time.time()
        index[char_key] = e
        _write_index(cache, index)
    except OSError:
        pass
    return dest


def clear_portrait(cache, char_key) -> None:
    base = _portrait_dir(cache)
    for ext in PORTRAIT_EXTS:
        try:
            (base / f"{_portrait_stem(char_key)}.{ext}").unlink()
        except OSError:
            pass
    try:
        index = _read_index(cache)
        index[char_key] = {"manual": time.time()}
        _write_index(cache, index)
    except OSError:
        pass


def import_portrait(wtf, char, cache) -> Path | None:
    """Heldenbild des Spiels (/wfa bild) aus dem Screenshots-Ordner uebernehmen: die Datei, deren Zeit am
    naechsten am Aufnahme-Zeitpunkt liegt (±30 s). Idempotent; ein von Hand gewaehltes Bild bleibt, solange keine
    neuere Aufnahme vorliegt. Gibt das Bild im Cache zurueck, sonst None."""
    try:
        shot = float(char.portrait_shot)
        if shot <= 0 or not wtf:
            return None
        have = portrait_path(cache, char.key)
        e = _entry(_read_index(cache), char.key)
        if C._num(e.get("manual")) >= shot or (have and C._num(e.get("shot")) == shot):
            return have
        folder = _ci_child(Path(wtf).parent, "Screenshots", True)
        if not folder:
            return have
        index = _read_index(cache)
        e = _entry(index, char.key)
        bad = [x for x in e.get("bad", []) if isinstance(x, str)]
        cands = []
        for p in folder.iterdir():
            if p.suffix.lower().lstrip(".") not in ("jpg", "jpeg", "png", "tga"):
                continue
            try:
                st = p.stat()
            except OSError:
                continue
            diff = abs(st.st_mtime - shot)
            if diff <= PORTRAIT_TOLERANCE and f"{p.name}:{st.st_mtime_ns}:{st.st_size}" not in bad:
                cands.append((diff, p.name, p, f"{p.name}:{st.st_mtime_ns}:{st.st_size}"))
        for _diff, _name, p, sig in sorted(cands):
            try:
                dest = _store_portrait(cache, char.key, p, keep_mtime=True)
            except (OSError, ValueError):
                bad.append(sig)                      # ungeeignet: nicht bei jedem Aufruf neu lesen
                continue
            e = _entry(index, char.key)
            e["shot"] = shot
            e.pop("bad", None)
            index[char.key] = e
            _write_index(cache, index)
            return dest
        if bad != [x for x in e.get("bad", []) if isinstance(x, str)]:
            e["bad"] = bad[-20:]
            index[char.key] = e
            _write_index(cache, index)
        return have
    except (OSError, ValueError):
        return portrait_path(cache, getattr(char, "key", ""))


# ---------------------------------------------------------------- Online-Arsenal

def _settings_path(mgr) -> Path:
    return Path(mgr.paths.config_dir) / "arsenal.json"


def load_settings(mgr) -> dict:
    try:
        d = json.loads(_settings_path(mgr).read_text("utf-8"))
    except (OSError, ValueError):
        d = {}
    return d if isinstance(d, dict) else {}


def save_settings(mgr, **changes) -> dict:
    """Atomar schreiben; unbekannte Felder bleiben erhalten."""
    d = load_settings(mgr)
    d.update(changes)
    path = _settings_path(mgr)
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=".arsenal-", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(d, f, ensure_ascii=False, indent=2)
        os.replace(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise
    return d


def icons_choice(mgr):
    """Wahl zum Laden von Symbolen: None (noch nicht gefragt), True oder False."""
    v = load_settings(mgr).get("icons")
    return v if isinstance(v, bool) else None


def armory_images(mgr) -> bool:
    """Charakterbilder aus dem Online-Arsenal laden? Standard ja; gesendet werden nur Region und Charaktername."""
    return load_settings(mgr).get("armory") is not False


def recs_for_profession(recs, prof) -> list:
    """Empfehlungen, die ausdruecklich wegen dieses Berufs genannt werden (nicht die fuer alle Berufe)."""
    why = _("für {profession}").format(profession=prof.name)
    return [r for r in recs if why in r.reasons]


def config_region(wtf) -> str | None:
    """Region aus WTF/Config.wtf (`SET portal "EU"`); None, wenn nicht lesbar oder unbekannt."""
    if not wtf:
        return None
    try:
        base = Path(wtf)
        f = next((p for p in base.iterdir() if p.name.lower() == "config.wtf"), None)
        text = f.read_text("utf-8", "replace") if f else ""
    except OSError:
        return None
    m = re.search(r'^\s*SET\s+portal\s+"?([A-Za-z]+)"?', text, re.I | re.M)
    r = m.group(1).lower() if m else ""
    return r if r in REGIONS else None


def region(mgr) -> str:
    """Config.wtf, sonst die Einstellung, sonst „eu“."""
    wtf = mgr.wtf_dir() if getattr(mgr, "addons_dir", None) else None
    r = config_region(wtf)
    if r:
        return r
    s = load_settings(mgr).get("region")
    return s if s in REGIONS else "eu"


def _locale(reg, lang) -> str:
    if reg == "eu":
        return "de-de" if lang == "de" else "en-gb"
    return {"us": "en-us", "kr": "ko-kr", "tw": "zh-tw"}.get(reg, "en-us")


def _name_parts(char) -> list:
    """Vor- und Nachname: bevorzugt aus den getrennt gespeicherten Feldern, sonst aus dem vollen Namen
    (Trenner Leerzeichen; „-“ nur, wenn der Vorname selbst keinen Bindestrich hat)."""
    if char.surname and char.name:
        return [char.name.lower(), char.surname.lower()]
    full = (char.full_name or "").lower()
    if "-" in (char.name or "") or not full:
        return full.split()
    return [p for p in re.split(r"[\s-]+", full) if p]


def armory_url(char, reg="eu", lang=None) -> str | None:
    """Adresse im Online-Arsenal. Das Schema braucht Vor- und Nachname; ohne Nachname gibt es keine Adresse.
    Mit echten Charakteren geprueft (12/2026); ohne Anmeldung erreichbar, ab Stufe 10."""
    parts = _name_parts(char)
    if len(parts) < 2 or reg not in REGIONS:
        return None
    lang = lang or wfa_i18n.current()
    slug = quote("-".join(parts), safe="-")
    return f"https://worldofwarcraft.blizzard.com/{_locale(reg, lang)}/forever/{reg}/armory/character/{slug}"


# ---------------------------------------------------------------- Empfehlungen

def load_rules(path=None) -> dict:
    """assets/recommend/rules.json; bei fehlender oder kaputter Datei leere Regeln."""
    path = Path(path) if path else asset_path("recommend") / "rules.json"
    try:
        d = json.loads(path.read_text("utf-8"))
    except (OSError, ValueError):
        return {}
    return d if isinstance(d, dict) and d.get("format") == RULES_FORMAT else {}


def _entries(block) -> list:
    out = []
    for a in (block.get("addons") if isinstance(block, dict) else None) or []:
        if isinstance(a, dict) and isinstance(a.get("id"), str) and a["id"]:
            out.append(a)
    return out


def _matching_professions(char, rules) -> list:
    """(Beruf, Regelblock) je Beruf des Charakters: ueber skillLine UND Namen (deutsch/englisch)."""
    table = rules.get("professions") if isinstance(rules.get("professions"), dict) else {}
    out = []
    for p in char.professions:
        for line, block in table.items():
            if not isinstance(block, dict) or line == "all":
                continue
            names = {str(n).lower() for n in block.get("names") or []}
            if (p.skill_line and line == str(p.skill_line)) or p.name.lower() in names:
                out.append((p, block))
                break
    return out


def recommend(char, installed_keys=(), packs=None, rules=None) -> list:
    """Empfohlene Addons fuer genau diesen Charakter. `installed_keys`: Kennungen wie „cf:123“ (nicht
    unterscheidend nach Gross-/Kleinschreibung). Doppelte werden zusammengefuehrt (alle Gruende bleiben),
    installierte stehen am Ende."""
    rules = load_rules() if rules is None else rules
    have = {str(k).lower() for k in installed_keys or ()}
    found: dict[str, Recommendation] = {}

    def add(entry, why, group):
        ident = entry["id"].lower()
        r = found.get(ident)
        if r is None:
            r = found[ident] = Recommendation(entry["id"], str(entry.get("name") or entry["id"]), "", group,
                                              installed=ident in have)
        if why and why not in r.reasons:
            r.reasons.append(why)
        if group not in r.groups:
            r.groups.append(group)

    # Berufe
    for p, block in _matching_professions(char, rules):
        for a in _entries(block):
            add(a, _("für {profession}").format(profession=p.name), "profession")
    if char.professions:
        for a in _entries((rules.get("professions") or {}).get("all")):
            add(a, _("für alle Berufe"), "profession")
    # Rolle, Klasse
    role = char.role if char.role in ROLE_TEXT else ""
    if role:
        for a in _entries((rules.get("roles") or {}).get(role)):
            add(a, _("für die Rolle {role}").format(role=_(ROLE_TEXT[role])), "role")
    if char.class_file:
        label = char.class_label
        for a in _entries((rules.get("classes") or {}).get(char.class_file)):
            add(a, _("für {cls}").format(cls=label), "class")
    # Starterpakete der Rolle (nur Pflichteintraege)
    if role:
        want = ROLE_KEYS[role]
        pool = P.starter_packs() if packs is None else list(packs)
        for pack in P.suggest(pool, [want]):
            if want not in pack.roles:
                continue
            for a in pack.addons:
                if not a.optional:
                    add({"id": a.source, "name": a.name or a.source}, _("aus dem Paket „{pack}“").format(pack=_(pack.name)), "pack")
    out = list(found.values())
    for r in out:
        r.why = "; ".join(r.reasons)
        r.group = min(r.groups, key=GROUPS.index)
    # stabil: nicht installierte zuerst, sonst Reihenfolge des Auftretens
    return sorted(out, key=lambda r: r.installed)


def installed_keys(mgr) -> set:
    """Kennungen der installierten Addons (cf:, wi:, gh:); der Manager muss vorher gescannt haben."""
    keys = {f"cf:{i}" for i in getattr(mgr, "_installed_ids", None) or ()}
    keys |= {f"wi:{i}" for i in getattr(mgr, "_installed_wi", None) or ()}
    keys |= {f"gh:{i}" for i in getattr(mgr, "_installed_gh", None) or ()}
    return keys


# ---------------------------------------------------------------- Installieren

def install(mgr, char, recs, ids, log=None, wow_ok=False) -> P.Result:
    """Die gewaehlten Empfehlungen ueber den Paket-Weg installieren (nie bei laufendem WoW, nichts loeschen).
    Es entsteht kein Abo und es werden keine Freigaben fuer automatisches Installieren erteilt."""
    chosen = {i.lower() for i in ids or ()}
    addons = [P.PackAddon(r.id, r.name, r.why) for r in recs if r.id.lower() in chosen and not r.installed]
    pack = P.Pack(id="arsenal-" + re.sub(r"[^a-z0-9]+", "-", char.key.lower()).strip("-"),
                  name=_("Empfehlungen für {name}").format(name=char.name), addons=addons)
    return P.apply(mgr, pack, log=log, wow_ok=wow_ok, approve_chosen=False, only={a.ident for a in addons})


# ---------------------------------------------------------------- CLI

def _fmt_ilvl(c):
    return f"{c.ilvl:.0f}" if c.ilvl else "–"


def _prof_text(c) -> str:
    return ", ".join(f"{p.name} {p.rank}/{p.max_rank}" if p.max_rank else p.name for p in c.professions) or "–"


def _date(ts) -> str:
    try:
        return datetime.fromtimestamp(ts).strftime("%d.%m.%Y")
    except (OverflowError, OSError, ValueError):
        return "–"


def _stats_lines(c, out):
    if c.played_total:
        out(_("Spielzeit: {time}").format(time=fmt_duration(c.played_total))
            + (" (" + _("auf dieser Stufe: {time}").format(time=fmt_duration(c.played_level)) + ")" if c.played_level else ""))
    st = c.stats
    if st.sessions:
        out(ngettext("Aufgezeichnet seit {date}: 1 Sitzung, {time}", "Aufgezeichnet seit {date}: {n} Sitzungen, {time}",
                     st.sessions).format(date=_date(st.first_seen), n=st.sessions, time=fmt_duration(st.seconds)))
        out(_("Summen: {levels} Stufenaufstiege, {quests} Quests, {deaths} Tode, {achievements} Erfolge").format(
            levels=st.levels, quests=st.quests, deaths=st.deaths, achievements=st.achievements))
        if st.money_gained:
            out(_("Gold verdient: {money}").format(money=fmt_money(st.money_gained)))
        if st.epic_loot:
            out(_("Epische Funde: {n}").format(n=st.epic_loot))
        if st.best_ilvl:
            out(_("Beste Gegenstandsstufe: {ilvl}").format(ilvl=_ilvl(st.best_ilvl)))
    if c.sessions:
        last = c.sessions[0]
        lines = highlights(last, c)
        if lines:
            out(_("Letzte Sitzung ({date}):").format(date=_date(last.start)))
            for _kind, text in lines:
                out("  " + text)


def _details(c, reg, recs, out, tips=()):
    out(f"{c.display_name} – {c.realm}".rstrip(" –"))
    bits = [b for b in (_(FACTION_TEXT.get(c.faction, c.faction)) if c.faction else "", c.race, c.class_label, c.spec_label,
                        _(ROLE_TEXT[c.role]) if c.role in ROLE_TEXT else "") if b]
    out(_("Stufe {level}").format(level=c.level) + (", " + " ".join(bits) if bits else ""))
    if c.guild:
        out(_("Gilde: {guild}").format(guild=c.guild + (f" ({c.guild_rank})" if c.guild_rank else "")))
    if c.zone:
        out(_("Ort: {zone}").format(zone=c.zone))
    if c.money:
        out(_("Gold: {money}").format(money=fmt_money(c.money)))
    if c.ilvl:
        out(_("Gegenstandsstufe: {ilvl}").format(ilvl=_fmt_ilvl(c)))
    for label, box in ((_("Taschen"), c.bags), (_("Bank"), c.bank)):
        if box:
            out(_("{name}: {used}/{slots} Plätze, {n} verschiedene Gegenstände (Stand {date})").format(
                name=label, used=box.used, slots=box.slots, n=len(box.items), date=_date(box.at)))
    if c.achievement_points:
        out(_("Erfolgspunkte: {n}").format(n=c.achievement_points))
    out(_("Berufe: {text}").format(text=_prof_text(c)))
    if c.gear:
        out(_("Ausrüstung:"))
        for g in c.gear:
            out(f"  {_(g.slot_name):<14} {g.name or '?'}" + (f" ({g.ilvl})" if g.ilvl else ""))
    _stats_lines(c, out)
    url = armory_url(c, reg)
    if url:
        out(_("Online-Arsenal: {url}").format(url=url))
    if tips:
        out(_("Was als Nächstes ansteht:"))
        for t in tips:
            out(f"  {t.title}: {t.text}")
    todo = [r for r in recs if not r.installed]
    out(ngettext("Empfohlenes Addon, das noch fehlt: {n}", "Empfohlene Addons, die noch fehlen: {n}", len(todo)).format(n=len(todo))
        + (f" ({len(recs) - len(todo)} " + _("schon installiert") + ")" if len(recs) > len(todo) else ""))
    for r in todo:
        out(f"  {r.name} ({r.id}): {r.why}")


def cli_arsenal(mgr, name=None, out=print) -> int:
    """--chars [NAME]: Charaktere auflisten bzw. einen mit Details und Empfehlungen zeigen. 0 in Ordnung, 1 Fehler."""
    if not getattr(mgr, "addons_dir", None):
        out(_("Kein AddOns-Ordner eingerichtet."))
        return 1
    try:
        chars = characters(mgr.wtf_dir())
        if not chars:
            out(_("Noch keine Charaktere bekannt. Das Begleit-Addon schreibt sie nach dem ersten Spielen und Abmelden."))
            return 1
        if not name:
            for c in chars:
                out(f"{c.display_name} – {c.realm}".rstrip(" –") + "  " + _("Stufe {level}").format(level=c.level)
                    + f"  {c.class_label}  " + _("Gegenstandsstufe") + f" {_fmt_ilvl(c)}  [{_prof_text(c)}]")
            return 0
        c = find(chars, name)
        if c is None:
            out(_("Charakter nicht gefunden: {name}").format(name=name))
            return 1
        if not getattr(mgr, "_installed_ids", None):
            try:
                mgr.scan()
            except Exception:  # noqa: BLE001 - ohne Scan gelten alle Empfehlungen als fehlend
                pass
        import wfa_gear
        import wfa_insights as N
        try:
            plan = wfa_gear.compute(mgr, chars, account_banks(mgr.wtf_dir()), enabled=False).plan(c.key)
        except Exception:  # noqa: BLE001 - die Ausruestung ist nur ein Zusatz zu den Tipps
            plan = None
        tips = N.visible_tips(N.advise(c, chars, gear=plan), load_settings(mgr))
        _details(c, region(mgr), recommend(c, installed_keys(mgr)), out, tips)
        return 0
    except Exception as e:  # noqa: BLE001
        out(_("Unerwarteter Fehler: {error}").format(error=e))
        return 1
