"""Arsenal (GUI-frei): eigene Charaktere aus den Spieldaten des Begleit-Addons, Link ins Online-Arsenal und
Addon-Empfehlungen je Charakter (Berufe, Rolle, Klasse, Starterpakete). Alles lokal; nichts wird ins Netz gesendet."""
from __future__ import annotations

import json
import os
import re
import tempfile
import time
from dataclasses import dataclass, field
from pathlib import Path
from urllib.parse import quote

import wfa_companion as C
import wfa_i18n
import wfa_packs as P
from wfa_files import asset_path
from wfa_i18n import N_, _, ngettext

RULES_FORMAT = "wfa-recommend-1"
REGIONS = ("eu", "us", "kr", "tw")
MAX_GEAR = 19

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

    @property
    def slot_name(self):
        return SLOT_NAMES.get(self.slot, str(self.slot))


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
        out.append(GearItem(slot, _s(g.get("name")), _i(g.get("id")), _i(g.get("ilvl")), q if 0 <= q <= 7 else 1))
    return sorted(out, key=lambda g: g.slot)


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
            professions=_professions(c), gear=_gear(c)))
    out.sort(key=lambda c: -c.last)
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
    return _("{gold} Gold {silver} Silber").format(gold=f"{g:,}".replace(",", "."), silver=rest // 100)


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
    UNVERIFIZIERT: Schema nur aus Sekundaerquellen, nicht mit einem echten Namen getestet."""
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


def _details(c, reg, recs, out):
    out(f"{c.display_name} – {c.realm}")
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
    if c.achievement_points:
        out(_("Erfolgspunkte: {n}").format(n=c.achievement_points))
    out(_("Berufe: {text}").format(text=_prof_text(c)))
    if c.gear:
        out(_("Ausrüstung:"))
        for g in c.gear:
            out(f"  {_(g.slot_name):<14} {g.name or '?'}" + (f" ({g.ilvl})" if g.ilvl else ""))
    url = armory_url(c, reg)
    if url:
        out(_("Online-Arsenal: {url}").format(url=url))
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
                out(f"{c.display_name} – {c.realm}  " + _("Stufe {level}").format(level=c.level)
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
        _details(c, region(mgr), recommend(c, installed_keys(mgr)), out)
        return 0
    except Exception as e:  # noqa: BLE001
        out(_("Unerwarteter Fehler: {error}").format(error=e))
        return 1
