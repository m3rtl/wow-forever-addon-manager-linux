"""Forever Peril: Manager-Seite (GUI-frei).

Richtet das eigenstaendige Addon ForeverPeril ein und zeigt Gefahrenlisten je Charakter oder Klasse und Stufe.
Die Gegnertabellen gehoeren zum Addon (GPL) und werden hier nur als Dateien gelesen; das Kampfmodell entspricht
addons/ForeverPeril/Model.lua (tests/test_peril.py vergleicht beide).
"""
from __future__ import annotations

import hashlib
import json
import math
import os
import re
import shutil
import sys
from datetime import datetime
from pathlib import Path

import wfa_companion
import wfa_i18n
from wfa_bugs import _ci_child, parse_lua_assignments
from wfa_i18n import _

FOLDER = "ForeverPeril"
SV_FILE = "ForeverPeril.lua"
SETTINGS_FILE = "peril.json"
MAX_SV_BYTES = 8 << 20

STUN, FEAR, SLEEP, SNARE, SILENCE, HEAL, SUMMON, FLEE, ENRAGE, CASTER, DOT, CHARM = (1 << i for i in range(12))
UNKNOWN = 1 << 12
LEVEL_DOUBT = 1 << 13      # beschworen: die Stufe aus den Daten passt nicht zu den Opfern
MANIFEST = ".wfa-files.json"
MANY_DEATHS = 150
MARKER = "X-WFA-ID"
# dps = Anteil am Schaden eines Durchschnitts, taken = ankommender Anteil, heal = zusaetzliche Lebenspunkte,
# armor = Ruestung je Stufe, weapon = Faktor auf den Waffenschaden (None: Zauberklasse)
CLASSES = {
    1: (0.95, 1.00, 0.00, 55, 1.7), 2: (0.80, 0.90, 0.50, 55, 1.7), 3: (1.15, 0.60, 0.10, 30, 1.8),
    4: (1.15, 0.90, 0.15, 28, 1.7), 5: (0.80, 0.90, 0.60, 14, None), 7: (0.95, 0.95, 0.35, 35, 1.7),
    8: (1.20, 0.80, 0.10, 13, None), 9: (1.10, 0.70, 0.20, 13, None), 11: (0.85, 0.90, 0.45, 28, None),
}
CLASS_KEYS = {1: "warrior", 2: "paladin", 3: "hunter", 4: "rogue", 5: "priest", 7: "shaman", 8: "mage",
              9: "warlock", 11: "druid"}
KILL_SECONDS = 13
LIMITS = (0.35, 0.65, 0.95)

ZONES = {   # uiMapID -> (deutsch, englisch)
    1411: ("Durotar", "Durotar"), 1412: ("Mulgore", "Mulgore"), 1413: ("Brachland", "The Barrens"),
    1416: ("Alteracgebirge", "Alterac Mountains"), 1417: ("Arathihochland", "Arathi Highlands"),
    1418: ("Ödland", "Badlands"), 1419: ("Verwüstete Lande", "Blasted Lands"),
    1420: ("Tirisfal", "Tirisfal Glades"), 1421: ("Silberwald", "Silverpine Forest"),
    1422: ("Westliche Pestländer", "Western Plaguelands"), 1423: ("Östliche Pestländer", "Eastern Plaguelands"),
    1424: ("Vorgebirge des Hügellands", "Hillsbrad Foothills"), 1425: ("Hinterland", "The Hinterlands"),
    1426: ("Dun Morogh", "Dun Morogh"), 1427: ("Sengende Schlucht", "Searing Gorge"),
    1428: ("Brennende Steppe", "Burning Steppes"), 1429: ("Wald von Elwynn", "Elwynn Forest"),
    1430: ("Gebirgspass der Totenwinde", "Deadwind Pass"), 1431: ("Dämmerwald", "Duskwood"),
    1432: ("Loch Modan", "Loch Modan"), 1433: ("Rotkammgebirge", "Redridge Mountains"),
    1434: ("Schlingendorntal", "Stranglethorn Vale"), 1435: ("Sümpfe des Elends", "Swamp of Sorrows"),
    1436: ("Westfall", "Westfall"), 1437: ("Sumpfland", "Wetlands"), 1438: ("Teldrassil", "Teldrassil"),
    1439: ("Dunkelküste", "Darkshore"), 1440: ("Eschental", "Ashenvale"), 1441: ("Tausend Nadeln", "Thousand Needles"),
    1442: ("Steinkrallengebirge", "Stonetalon Mountains"), 1443: ("Desolace", "Desolace"),
    1444: ("Feralas", "Feralas"), 1445: ("Düstermarschen", "Dustwallow Marsh"), 1446: ("Tanaris", "Tanaris"),
    1447: ("Azshara", "Azshara"), 1448: ("Teufelswald", "Felwood"), 1449: ("Krater von Un'Goro", "Un'Goro Crater"),
    1450: ("Mondlichtung", "Moonglade"), 1451: ("Silithus", "Silithus"), 1452: ("Winterquell", "Winterspring"),
    1453: ("Sturmwind", "Stormwind City"), 1454: ("Orgrimmar", "Orgrimmar"), 1455: ("Eisenschmiede", "Ironforge"),
    1456: ("Donnerfels", "Thunder Bluff"), 1457: ("Darnassus", "Darnassus"), 1458: ("Unterstadt", "Undercity"),
}


class PerilError(Exception):
    """Fehler mit lesbarem Text (fuer GUI und CLI)."""


def zone_name(area: int) -> str:
    de, en = ZONES.get(area, ("#%d" % area,) * 2)
    return de if wfa_i18n.current() == "de" else en


def class_name(cls: int) -> str:
    return {1: _("Krieger"), 2: _("Paladin"), 3: _("Jäger"), 4: _("Schurke"), 5: _("Priester"), 7: _("Schamane"),
            8: _("Magier"), 9: _("Hexenmeister"), 11: _("Druide")}.get(cls, "?")


def level_word(level: int) -> str:
    return (_("gering"), _("mittel"), _("hoch"), _("tödlich"))[level - 1]


# ---------------------------------------------------------------- Addon einrichten

def bundled_dir() -> Path:
    return Path(getattr(sys, "_MEIPASS", None) or Path(__file__).resolve().parent) / "addons" / FOLDER


def _toc_version(folder) -> str | None:
    toc = _ci_child(folder, FOLDER + ".toc", False) if folder and folder.is_dir() else None
    if not toc:
        return None
    try:
        m = re.search(r"(?mi)^\s*##\s*Version\s*:\s*(\S+)", toc.read_text("utf-8", "replace"))
    except OSError:
        return None
    return m.group(1) if m else None


def bundled_version() -> str | None:
    return _toc_version(bundled_dir())


def addon_folder(addons_dir) -> Path | None:
    return _ci_child(Path(addons_dir), FOLDER, True) if addons_dir else None


def installed_version(addons_dir) -> str | None:
    return _toc_version(addon_folder(addons_dir))


def _settings_path(mgr) -> Path:
    return Path(mgr.paths.config_dir) / SETTINGS_FILE


def enabled(mgr) -> bool:
    try:
        return json.loads(_settings_path(mgr).read_text("utf-8")).get("enabled") is True
    except (OSError, ValueError, AttributeError):
        return False


def _set_enabled(mgr, value: bool):
    wfa_companion._atomic_write(_settings_path(mgr), json.dumps({"enabled": value}) + "\n")


class ForeignFolder(PerilError):
    """Unter dem Namen liegt ein Ordner, der nicht von diesem Programm stammt."""


def state(addons_dir) -> str:
    """"none", "foreign" oder fuer die eigene Kopie "older", "same", "newer"."""
    folder = addon_folder(addons_dir)
    if folder is None:
        return "none"
    toc = _ci_child(folder, FOLDER + ".toc", False)
    try:
        text = toc.read_text("utf-8", "replace") if toc else ""
    except OSError:
        text = ""
    if not re.search(r"(?mi)^\s*##\s*%s\s*:\s*%s\s*$" % (MARKER, FOLDER), text):
        return "foreign"
    cur, new = wfa_companion._vkey(_toc_version(folder)), wfa_companion._vkey(bundled_version())
    return "same" if cur == new else "older" if cur < new else "newer"


def _hashes(folder: Path) -> dict:
    return {f.relative_to(folder).as_posix(): hashlib.sha256(f.read_bytes()).hexdigest()
            for f in sorted(folder.rglob("*")) if f.is_file() and f.name != MANIFEST}


def modified(addons_dir) -> bool:
    """Liegt in dem Ordner etwas, das beim Loeschen verloren ginge? Unveraendert ist er, wenn er noch dem beim
    Einrichten vermerkten Stand oder der mitgelieferten Fassung entspricht."""
    folder = addon_folder(addons_dir)
    if folder is None:
        return False
    if folder.is_symlink() or state(addons_dir) == "foreign":
        return True
    try:
        have = _hashes(folder)
        if have == _hashes(bundled_dir()):
            return False
        return have != json.loads((folder / MANIFEST).read_text("utf-8"))
    except (OSError, ValueError):
        return True


def restore_hint() -> str:
    return _("Deine geänderten Dateien liegen im Papierkorb des Managers. Zurückholen: erst hier „Addon entfernen“, "
             "dann ☰ → Werkzeuge → Aufräumen … → Papierkorb …")


def restart_hint() -> str:
    return _("Läuft das Spiel gerade, beende es einmal ganz und starte es neu: Bei einem neuen Addon-Ordner reicht "
             "/reload nicht.")


def _foreign_error() -> ForeignFolder:
    return ForeignFolder(_("Im AddOns-Ordner liegt schon ein Ordner „ForeverPeril“, der nicht von diesem Programm "
                           "stammt. Er wurde nicht angefasst."))


def _trash(mgr, base: Path, folder: Path):
    """Verschiebt den Ordner in den Papierkorb des Managers (wiederherstellbar)."""
    import wfa_cleanup
    res = wfa_cleanup.apply([wfa_cleanup.Finding("no_toc", folder, 0, folder.name)], base,
                            Path(mgr.paths.data_dir) / "trash", legacy=str(base))
    if not (res and res[0][1]):
        raise PerilError(res[0][2] if res else _("Forever Peril konnte nicht entfernt werden."))


def install(mgr, replace_foreign=False) -> Path:
    """Richtet das Addon ein oder ersetzt es. Fremdes und vom Nutzer Veraendertes kommt in den Papierkorb des
    Managers; fremde Ordner nur mit replace_foreign, neuere eigene nie. SavedVariables bleiben."""
    if not getattr(mgr, "addons_dir", None):
        raise PerilError(_("Kein AddOns-Ordner eingerichtet."))
    src, base = bundled_dir(), Path(mgr.addons_dir)
    if not bundled_version():
        raise PerilError(_("Forever Peril ist in diesem Programm nicht enthalten."))
    have = state(base)
    if have == "foreign" and not replace_foreign:
        raise _foreign_error()
    if have == "newer":
        raise PerilError(_("Die eingerichtete Version von Forever Peril ist neuer als die in diesem Programm. "
                           "Sie bleibt."))
    tmp = base / ("." + FOLDER + ".new")
    try:
        base.mkdir(parents=True, exist_ok=True)
        shutil.rmtree(tmp, ignore_errors=True)
        shutil.copytree(src, tmp)
        wfa_companion._atomic_write(tmp / MANIFEST, json.dumps(_hashes(tmp)) + "\n")
        old, dest = addon_folder(base), base / FOLDER
        if old is not None and not modified(base):
            dest = wfa_companion._replace_folder(base, FOLDER, tmp, keep_files=())
        else:
            if old is not None:
                _trash(mgr, base, old)
            try:
                os.rename(tmp, dest)
            except OSError:
                if old is not None:
                    import wfa_cleanup
                    trash = Path(mgr.paths.data_dir) / "trash"
                    wfa_cleanup.restore_set(wfa_cleanup.list_sets(trash, str(base), str(base))[0][0])
                raise
    except PerilError:
        shutil.rmtree(tmp, ignore_errors=True)
        raise
    except OSError as e:
        shutil.rmtree(tmp, ignore_errors=True)
        raise PerilError(_("Forever Peril konnte nicht eingerichtet werden: {error}").format(error=e)) from e
    _set_enabled(mgr, True)
    return dest


def update_if_needed(mgr) -> bool:
    try:
        if not enabled(mgr) or not getattr(mgr, "addons_dir", None):
            return False
        if bundled_version() is None or state(mgr.addons_dir) != "older":
            return False
        install(mgr)
        return True
    except (PerilError, OSError):
        return False


def remove(mgr, replace_foreign=False) -> bool:
    """Entfernt den Ordner; Fremdes und Veraendertes kommt in den Papierkorb, fremde nur mit replace_foreign.
    -> True, wenn ein Ordner entfernt wurde."""
    if not getattr(mgr, "addons_dir", None):
        raise PerilError(_("Kein AddOns-Ordner eingerichtet."))
    base = Path(mgr.addons_dir)
    folder = addon_folder(base)
    if folder is not None:
        if state(base) == "foreign" and not replace_foreign:
            raise _foreign_error()
        if modified(base):
            _trash(mgr, base, folder)
        else:
            try:
                shutil.rmtree(folder)
            except OSError as e:
                raise PerilError(_("Forever Peril konnte nicht entfernt werden.")) from e
    _set_enabled(mgr, False)
    return folder is not None


# ---------------------------------------------------------------- Tabellen lesen

_ROW = re.compile(r"^\[(\d+)\]=(?:\{([^}]*)\}|\"(.*)\"),$")
_OPEN = re.compile(r"^ns\.(\w+) = \{(.*)$")


def _parse_tables(path: Path) -> dict:
    """Liest das feste Zeilenformat, das tools/peril/gen.py schreibt."""
    out, cur = {}, None
    for line in path.read_text("utf-8").splitlines():
        m = _ROW.match(line)
        if m and cur is not None:
            key = int(m.group(1))
            if m.group(2) is None:
                out[cur][key] = m.group(3).replace('\\"', '"').replace("\\\\", "\\")
            else:
                out[cur][key] = [float(x) if "." in x else int(x) for x in m.group(2).split(",") if x]
            continue
        m = _OPEN.match(line)
        if m:
            cur, rest = m.group(1), m.group(2).strip()
            if rest.endswith("}"):              # einzeilige Liste (refHp)
                out[cur] = [int(x) for x in rest[:-1].split(",") if x]
                cur = None
            else:
                out[cur] = {}
    return out


def load_data(folder=None) -> dict:
    folder = Path(folder or bundled_dir())
    data = {}
    try:
        for name in ("Data.lua", "Quests.lua", "Names.lua", "Deaths.lua"):
            data.update(_parse_tables(folder / name))
    except (OSError, ValueError) as e:
        raise PerilError(_("Die Gegnertabelle konnte nicht gelesen werden: {error}").format(error=e)) from e
    if not data.get("mobs"):
        raise PerilError(_("Die Gegnertabelle konnte nicht gelesen werden: {error}").format(error="Data.lua"))
    data["byLevel"] = {k: dict(zip(v[::2], v[1::2])) for k, v in data.get("byLevel", {}).items()}
    return data


def deaths_at(data, cid, level) -> int:
    return data.get("byLevel", {}).get(cid, {}).get(level, 0)


# ---------------------------------------------------------------- Kampfmodell (wie Model.lua)

def _clamp(v, lo, hi):
    return max(lo, min(hi, v))


def _at(seq, level):
    return seq[_clamp(int(math.floor(level)), 1, len(seq)) - 1] if seq else None


def ref_hp(data, level):
    return _at(data.get("refHp"), level) or 100


def player(data, stats) -> dict:
    """Charakterwerte; was fehlt, wird durch den Durchschnitt fuer Klasse und Stufe ersetzt."""
    g = stats.get
    cls = CLASSES.get(g("class"), CLASSES[1])
    dps_share, taken, heal, armor, weapon = cls
    level = _clamp(g("level") or 1, 1, 60)
    base = _at(data.get("classHp", {}).get(g("class") or 1), level) or (60 + level * 30)
    hp = g("hp") or base * (1 + 0.25 * level / 60)
    dps = ref_hp(data, level) / KILL_SECONDS * dps_share
    lo, hi, speed = g("dmgMin"), g("dmgMax"), g("speed")
    if weapon and lo is not None and hi is not None and speed and speed > 0:
        white = (lo + hi) / 2 / speed
        dps = 0.5 * dps + 0.5 * _clamp(white * weapon, 0.4 * dps, 2.5 * dps)
    elif not weapon and g("spell") is not None:
        dps += g("spell") * 0.2
    avoid = _clamp(((g("dodge") if g("dodge") is not None else 5) + (g("parry") or 0) + (g("block") or 0) * 0.3) / 100,
                   0, 0.5)
    return {"level": level, "class": g("class"), "hp": hp, "dps": dps,
            "armor": g("armor") if g("armor") is not None else armor * level, "avoid": avoid,
            "potion": g("potion") or 0, "stone": g("stone") or 0, "taken": taken, "heal": heal,
            "caster": not weapon}


def mob(data, row, level=None) -> dict:
    lo, hi = row[0], row[1]
    level = hi if level is None else level
    t = _clamp((level - lo) / (hi - lo), 0, 1) if hi > lo else 1
    hp = row[2] + (row[3] - row[2]) * t
    hit = row[4] + (row[5] - row[4]) * t
    scale = 1
    if level < lo or level > hi:
        scale = ref_hp(data, level) / ref_hp(data, lo if level < lo else hi)
    return {"level": level, "hp": hp * scale, "hit": hit * scale, "speed": max(0.5, row[6] / 10), "armor": row[7],
            "rank": row[8], "type": row[9], "spell_dps": row[10] * scale, "burst": row[11] * scale,
            "flags": row[12], "deaths": row[13], "victims": row[14] if len(row) > 14 else 0, "adjusted": scale != 1}


def _duel(p, e):
    d = e["level"] - p["level"]
    if p["caster"]:
        land = 0.96 - 0.01 * max(0, d) if d <= 2 else 0.94 - 0.11 * (d - 2)
    else:
        land = 0.95 - 0.01 * max(0, d) if d <= 2 else 0.93 - 0.06 * (d - 2)
    land = _clamp(land, 0.1, 0.99)
    dr = 0 if p["caster"] else min(0.75, e["armor"] / (e["armor"] + 400 + 85 * p["level"])) * 0.6
    ttk = e["hp"] / (p["dps"] * land * (1 - dr))
    own = min(0.75, p["armor"] / (p["armor"] + 400 + 85 * e["level"]))
    power = 1 + 0.04 * _clamp(d, 0, 10)
    melee = e["hit"] / e["speed"] * (1 - own) * (1 - p["avoid"]) * power
    f = e["flags"]
    if f & (STUN | FEAR | SLEEP | CHARM):
        ttk *= 1.15
    if f & SILENCE and p["caster"]:
        ttk *= 1.15
    if f & HEAL:
        ttk *= 1.25
    dps = melee + e["spell_dps"] * power
    if f & ENRAGE:
        dps *= 1.15
    if f & SUMMON:
        dps *= 1.2
    if f & FLEE:
        dps *= 1.1
    return dps, ttk


def level_of(score) -> int:
    return 1 + sum(score >= limit for limit in LIMITS)


LEVEL_WEIGHT, RANK_WEIGHT = 0.09, 0.4


def history(deaths, victims, level) -> float:
    """Zuschlag aus echten Todeszahlen; verblasst oberhalb der Stufen, auf denen daran gestorben wurde."""
    if not deaths or deaths <= 0:
        return 0
    return _clamp(1 - (level - (victims or 0) - 1) / 4, 0, 1) * math.log(1 + deaths / 25)


def floors(p, e) -> tuple:
    """Untergrenzen der Stufe fuer einen Gegner: (allein, auch in der Gruppe)."""
    d = e["level"] - p["level"]
    solo = hard = 1
    if e["flags"] & UNKNOWN:
        hard = 3
    if e["deaths"] >= MANY_DEATHS and history(e["deaths"], e["victims"], p["level"]) > 0:
        hard = max(hard, 2)
    if d >= 5:
        solo = 3
    elif d >= 3:
        solo = 2
    if e["rank"] in (1, 2, 3) and d >= 0:
        solo = 3
    return max(solo, hard), hard


def _fight(p, enemies, group) -> dict:
    fights, burst, hist, deaths = [], 0, 0, 0
    for e in enemies:
        dps, ttk = _duel(p, e)
        fights.append((dps, ttk / (1 + 0.8 * (group - 1))))
        burst = max(burst, e["burst"])
        h = history(e["deaths"], e["victims"], p["level"])
        hist = max(hist, h)
        if h > 0:
            deaths = max(deaths, e["deaths"])
    fights.sort(key=lambda x: x[0] / x[1], reverse=True)
    elapsed = total = 0
    for dps, ttk in fights:
        elapsed += ttk
        total += dps * elapsed
    total *= p["taken"] / (1 + 0.7 * (group - 1))
    potions = p["potion"] + p["stone"]
    if elapsed > 120:
        potions += p["potion"]
    ehp = p["hp"] * (1 + p["heal"]) + potions
    ratio = max(total / ehp, burst / ehp * 0.8)
    score = ratio + LEVEL_WEIGHT * hist
    return {"ratio": ratio, "score": score, "rank": ratio + RANK_WEIGHT * hist, "level": level_of(score), "seconds": elapsed, "damage": total,
            "health": ehp, "deaths": deaths, "potions": potions}


def assess(p, enemies, group=1) -> dict:
    """Grundlage ist die Rechnung allein; eine Gruppe senkt die Stufe hoechstens um eine."""
    group = max(1, group or 1)
    limits = [floors(p, e) for e in enemies]
    floor_solo = max((s for s, _h in limits), default=1)
    floor_hard = max((h for _s, h in limits), default=1)
    res = _fight(p, enemies, 1)
    solo = max(res["level"], floor_solo)
    res["level"], res["lowered"] = solo, False
    if group > 1:
        res = _fight(p, enemies, group)
        res["level"] = max(floor_hard, solo - 1, min(solo, res["level"]))
        res["lowered"] = res["level"] < solo
    return res


def reasons(p, m) -> list:
    """Kurze Begruendungen fuer einen einzelnen Gegner."""
    out = []
    if m["flags"] & LEVEL_DOUBT:
        out.append(_("Stufe in den Daten unsicher"))
    if m["flags"] & UNKNOWN:
        out.append(_("Fähigkeiten unbekannt"))
    if m["rank"] in (1, 2, 3):
        out.append(_("Elite-Gegner"))
    diff = m["level"] - p["level"]
    if diff >= 3 and not m["flags"] & LEVEL_DOUBT:
        out.append(_("{n} Stufen über dir").format(n=diff))
    if m["deaths"] >= MANY_DEATHS and history(m["deaths"], m["victims"], p["level"]) > 0:
        out.append(_("insgesamt rund {n} aufgezeichnete Tode").format(n=m["deaths"]))
    if m["burst"] > p["hp"] * 0.25:
        out.append(_("harte Einzeltreffer"))
    for bit, text in ((STUN, _("betäubt")), (FEAR, _("Furcht")), (SLEEP | CHARM, _("setzt außer Gefecht")),
                      (SUMMON, _("ruft Verstärkung")), (FLEE, _("holt Hilfe")), (HEAL, _("heilt sich")),
                      (ENRAGE, _("Wut")), (CASTER, _("Schadenszauber"))):
        if m["flags"] & bit:
            out.append(text)
    return out


# ---------------------------------------------------------------- Listen

def parse_character(text: str) -> dict:
    """"magier:23" oder "mage:23" -> Charakterwerte aus Durchschnitten."""
    name, sep, level = text.strip().lower().partition(":")
    for cls, key in CLASS_KEYS.items():
        if name in (key, class_name(cls).lower()) and sep and level.isdigit() and 1 <= int(level) <= 60:
            return {"class": cls, "level": int(level)}
    raise PerilError(_("Bitte als Klasse:Stufe angeben, zum Beispiel magier:23."))


def characters(wtf) -> list:
    """Charaktere samt Werten aus den SavedVariables des Addons (alle Konten), zuletzt gespielte zuerst."""
    root = _ci_child(Path(wtf), "Account", True) if wtf else None
    found = {}
    try:
        accounts = sorted(p for p in root.iterdir() if p.is_dir()) if root else []
    except OSError:
        return []
    for acc in accounts:
        sv = _ci_child(acc, "SavedVariables", True)
        f = _ci_child(sv, SV_FILE, False) if sv else None
        if not f:
            continue
        try:
            if f.stat().st_size > MAX_SV_BYTES:
                continue
            vals, _complete = parse_lua_assignments(f.read_text("utf-8", "replace"))
        except (OSError, ValueError):
            continue
        db = vals.get("ForeverPerilDB")
        chars = db.get("chars") if isinstance(db, dict) else None
        for key, c in (chars.items() if isinstance(chars, dict) else ()):
            if not isinstance(c, dict):
                continue
            s = {k: v for k, v in c.items() if isinstance(v, (int, float)) and not isinstance(v, bool)
                 and math.isfinite(v)}
            if not s.get("level") or s.get("class") not in CLASSES:
                continue
            s["level"], s["class"] = int(s["level"]), int(s["class"])
            s["name"], s["realm"] = str(c.get("name") or key), str(c.get("realm") or "")
            if key not in found or s.get("time", 0) >= found[key].get("time", 0):
                found[key] = s
    return sorted(found.values(), key=lambda s: s.get("time", 0), reverse=True)


def when(stats) -> str:
    try:
        return datetime.fromtimestamp(stats["time"]).strftime("%d.%m.%Y %H:%M")
    except (KeyError, OSError, OverflowError, ValueError):
        return ""


def _at_level(data, stats, level):
    if level is None or level == stats.get("level"):
        return player(data, stats)
    # andere Stufe: Ausruestung von heute passt nicht mehr, nur Klasse und Traenke bleiben
    return player(data, {"class": stats["class"], "level": level,
                         "potion": stats.get("potion"), "stone": stats.get("stone")})


def deaths_note() -> str:
    return _("Tode: rund so viele aufgezeichnete Tode von Charakteren dieser Stufe an dem Gegner "
             "(Classic-Hardcore-Aufzeichnungen, Deathlog). Häufig getroffene Gegner stehen deshalb weiter oben, "
             "auch wenn der einzelne Kampf leichter ist.")


def danger_list(data, stats, level=None, zone=None, limit=50, sort="deaths") -> list:
    """Gegner in Reichweite (3 Stufen darunter bis 5 darueber, dazu alle mit Toden auf dieser Stufe), ohne
    Schlachtzugbosse. sort: "deaths" = aufgezeichnete Tode auf der Stufe, "danger" = geschaetzte Gefahrenstufe."""
    p = _at_level(data, stats, level)
    ids = data["zones"].get(zone, []) if zone else data["mobs"]
    out = []
    for cid in ids:
        row = data["mobs"].get(cid)
        # Wachen und Stadtvolk mit Stufen 1-60 sind keine Gegner einer Stufe
        if not row or row[8] == 3 or row[1] - row[0] > 5:
            continue
        died = deaths_at(data, cid, p["level"])
        if not died and not p["level"] - 3 <= row[1] <= p["level"] + 5:
            continue
        m = mob(data, row)
        res = assess(p, [m])
        out.append({"id": cid, "name": data.get("names", {}).get(cid, "#%d" % cid), "lo": row[0], "hi": row[1],
                    "rank": row[8], "level": res["level"], "score": res["rank"], "reasons": reasons(p, m),
                    "deaths": row[13], "deaths_here": died, "doubt": bool(row[12] & LEVEL_DOUBT)})
    if sort == "danger":
        out.sort(key=lambda r: (-r["level"], -r["score"], r["name"]))
    else:
        out.sort(key=lambda r: (-r["deaths_here"], -r["level"], -r["score"], r["name"]))
    return out[:limit]


def _safe_from(data, stats, ids, start):
    """Niedrigste Stufe ab start, auf der alle Gegner hoechstens "mittel" sind (sonst None)."""
    mobs = [mob(data, data["mobs"][i]) for i in ids if i in data["mobs"]]
    for level in range(start, 61):
        p = _at_level(data, stats, level)
        if all(assess(p, [m])["level"] <= 2 for m in mobs):
            return level
    return None


def zone_list(data, stats, level=None) -> list:
    """Gebiete mit passenden Gegnern: Stufenbereich und Anteil der Gegner mit hoher oder toedlicher Gefahr."""
    p = _at_level(data, stats, level)
    out = []
    for area, ids in data["zones"].items():
        rows = [data["mobs"][i] for i in ids if i in data["mobs"] and data["mobs"][i][8] in (0, 4)
                and data["mobs"][i][1] - data["mobs"][i][0] <= 5]
        if len(rows) < 5 or area >= 1453:       # Hauptstaedte sind keine Levelgebiete
            continue
        levels = sorted(r[1] for r in rows)
        lo, hi = levels[len(levels) // 10], levels[len(levels) * 9 // 10]
        if lo > p["level"] + 3 or hi < p["level"] - 5:
            continue
        results = [assess(p, [mob(data, r)])["level"] for r in rows]
        share = sum(r >= 3 for r in results) / len(results)
        # Elite-Gegner getrennt: im Anteil oben fehlen sie, das Gebiet darf deshalb nicht harmlos wirken
        elites = [data["mobs"][i] for i in ids if i in data["mobs"] and data["mobs"][i][8] in (1, 2)
                  and data["mobs"][i][1] - data["mobs"][i][0] <= 5]
        out.append({"area": area, "name": zone_name(area), "lo": lo, "hi": hi, "risky": share,
                    "elites": len(elites),
                    "elites_risky": sum(assess(p, [mob(data, r)])["level"] >= 3 for r in elites)})
    out.sort(key=lambda z: (z["risky"], z["lo"], z["name"]))
    return out


def quest_list(data, stats, level=None) -> list:
    """Quests passender Stufe mit bekannten Zielen: Gefahr heute und ab welcher Stufe sie sicher sind."""
    p = _at_level(data, stats, level)
    lv = p["level"]
    out = []
    for qid, row in data.get("quests", {}).items():
        need, qlevel, ids = row[0], row[1], [i for i in row[2:] if i in data["mobs"]]
        if not ids or need > lv or not lv - 3 <= qlevel <= lv + 4:
            continue
        worst = max(assess(p, [mob(data, data["mobs"][i])])["level"] for i in ids)
        out.append({"id": qid, "title": data.get("titles", {}).get(qid, "#%d" % qid), "qlevel": qlevel,
                    "level": worst,
                    "safe_from": None if worst <= 2 else _safe_from(data, stats, ids, lv + 1)})
    out.sort(key=lambda q: (q["level"], q["qlevel"], q["title"]))
    return out


# ---------------------------------------------------------------- CLI

def summary(mgr) -> str:
    have, cur = state(mgr.addons_dir), installed_version(mgr.addons_dir)
    if have == "none":
        return _("Forever Peril ist nicht eingerichtet.")
    if have == "foreign":
        return _("Im AddOns-Ordner liegt ein fremder Ordner „ForeverPeril“.")
    if have == "newer":
        return _("Forever Peril {version} ist eingerichtet, neuer als in diesem Programm.").format(version=cur)
    return _("Forever Peril {version} ist eingerichtet.").format(version=cur)


def cli_peril(mgr, what, out=print) -> int:
    """--peril [list|status|install|remove|KLASSE:STUFE], Listen mit Zusatz :gefahr nach Gefahrenstufe.
    Exit-Code 0 ok, 1 Fehler."""
    order = "deaths"
    head_part, sep, tail = str(what).rpartition(":")
    if tail.lower() in ("gefahr", "danger"):
        what, order = head_part if sep else "list", "danger"
    try:
        if what == "status":
            out(summary(mgr))
        elif what == "install":
            new, changed = state(mgr.addons_dir) == "none", modified(mgr.addons_dir)
            install(mgr)
            out(summary(mgr))
            if changed:
                out(restore_hint())
            if new:
                out(restart_hint())
        elif what == "remove":
            changed = modified(mgr.addons_dir)
            if not remove(mgr):
                out(_("Forever Peril war nicht eingerichtet."))
            else:
                out(_("Forever Peril wurde entfernt (liegt im Papierkorb des Managers).") if changed
                    else _("Forever Peril wurde entfernt."))
        else:
            data = load_data()
            if what == "list":
                chars = characters(mgr.wtf_dir())
                if not chars:
                    out(_("Noch keine Charakterwerte. Spiele einmal mit Forever Peril oder gib Klasse:Stufe an."))
                    return 0
            else:
                chars = [parse_character(what)]
            for s in chars:
                head = "%s, %s %d" % (s.get("name", ""), class_name(s["class"]), s["level"])
                out(head.lstrip(", "))
                out(_("  Gefahr   Stufe   Tode  Gegner"))
                for r in danger_list(data, s, limit=15, sort=order):
                    lvl = str(r["lo"]) if r["lo"] == r["hi"] else "%d-%d" % (r["lo"], r["hi"])
                    lvl += "?" if r["doubt"] else ""
                    out("  %-8s %-7s %-5d %s  %s" % (level_word(r["level"]), lvl, r["deaths_here"], r["name"],
                                                     ", ".join(r["reasons"])))
            out(deaths_note())
            out(_("Alle Angaben sind Schätzungen mit Classic-Werten, bei vollem Leben."))
    except (PerilError, OSError) as e:
        print(e, file=sys.stderr)
        return 1
    return 0
