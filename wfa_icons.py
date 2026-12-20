"""Symbole fuer das Charakterfenster (GUI-frei): Namen, Download und Cache.
Nichts davon wird mitgeliefert. Geladen wird nur nach ausdruecklicher Zustimmung (Parameter `enabled`); ohne
Zustimmung gibt es keinen einzigen Netzaufruf. Bilder kommen vom Wowhead-Bilderserver, die Symbolnamen der
Gegenstaende von Wowhead (gesendet wird nur die Gegenstandsnummer).
UNVERIFIZIERT: Format der Wowhead-Antwort (`icon`) und alle Symbolnamen in den Tabellen unten sind aus Sekundaerquellen
angenommen und nie gegen den echten Dienst geprueft; Fehler fuehren still zu den gezeichneten Platzhaltern."""
from __future__ import annotations

import json
import os
import re
import tempfile
import threading
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import wfa_http
from wfa_base import ApiError

ITEM_URL = "https://nether.wowhead.com/tooltip/item/{id}"
IMAGE_URL = "https://wow.zamimg.com/images/wow/icons/medium/{name}.jpg"
MAX_BYTES = 64 * 1024
MAX_PARALLEL = 4
_SAFE = re.compile(r"^[a-z0-9_]{1,80}$")
_MAP_LOCK = threading.Lock()

# Klassensymbole (Name beim Bilderserver)
CLASS_ICONS = {c: "classicon_" + c.lower() for c in
               ("WARRIOR", "PALADIN", "HUNTER", "ROGUE", "PRIEST", "SHAMAN", "MAGE", "WARLOCK", "DRUID")}
# Berufe: nach Berufsnummer (skillLine) und nach Namen (deutsch/englisch, klein geschrieben)
PROFESSION_ICONS = {
    "alchemy": "trade_alchemy", "blacksmithing": "trade_blacksmithing", "enchanting": "trade_engraving",
    "engineering": "trade_engineering", "herbalism": "trade_herbalism", "inscription": "inv_inscription_tradeskill01",
    "jewelcrafting": "inv_misc_gem_01", "leatherworking": "trade_leatherworking", "mining": "trade_mining",
    "skinning": "inv_misc_pelt_wolf_01", "tailoring": "trade_tailoring", "cooking": "inv_misc_food_15",
    "fishing": "trade_fishing", "firstaid": "spell_holy_sealofsacrifice", "archaeology": "trade_archaeology"}
_PROF_NAMES = {
    "alchemie": "alchemy", "alchemy": "alchemy", "schmiedekunst": "blacksmithing", "blacksmithing": "blacksmithing",
    "verzauberkunst": "enchanting", "enchanting": "enchanting", "ingenieurskunst": "engineering",
    "engineering": "engineering", "kräuterkunde": "herbalism", "herbalism": "herbalism", "inschriftenkunde": "inscription",
    "inscription": "inscription", "juwelenschleifen": "jewelcrafting", "jewelcrafting": "jewelcrafting",
    "lederverarbeitung": "leatherworking", "leatherworking": "leatherworking", "bergbau": "mining", "mining": "mining",
    "kürschnerei": "skinning", "skinning": "skinning", "schneiderei": "tailoring", "tailoring": "tailoring",
    "kochkunst": "cooking", "cooking": "cooking", "angeln": "fishing", "fishing": "fishing", "erste hilfe": "firstaid",
    "first aid": "firstaid", "archäologie": "archaeology", "archaeology": "archaeology"}
_PROF_LINES = {171: "alchemy", 164: "blacksmithing", 333: "enchanting", 202: "engineering", 182: "herbalism",
               773: "inscription", 755: "jewelcrafting", 165: "leatherworking", 186: "mining", 393: "skinning",
               197: "tailoring", 185: "cooking", 356: "fishing", 129: "firstaid", 794: "archaeology"}


def safe_name(name) -> str | None:
    """Symbolname nur aus [a-z0-9_]; alles andere (Pfade, Punkte, Grossbuchstaben) wird abgelehnt."""
    return name if isinstance(name, str) and _SAFE.match(name) else None


def class_icon(class_file) -> str | None:
    return CLASS_ICONS.get(str(class_file or "").upper())


def profession_icon(name="", skill_line=0, icon="") -> str | None:
    """Symbolname eines Berufs: erst der vom Spiel gelieferte (falls sicher), dann Nummer, dann Name."""
    got = safe_name(str(icon or "").lower())
    if got:
        return got
    key = _PROF_LINES.get(int(skill_line or 0)) or _PROF_NAMES.get(str(name or "").strip().lower())
    return PROFESSION_ICONS.get(key) if key else None


def icon_dir(cache) -> Path:
    return Path(cache) / "icons"


def cached(cache, name) -> Path | None:
    """Bereits geladene Datei, ohne Netz."""
    n = safe_name(name)
    if not n:
        return None
    for ext in (".jpg", ".png"):
        p = icon_dir(cache) / (n + ext)
        if p.is_file():
            return p
    return None


def _kind(head: bytes) -> str | None:
    if head.startswith(b"\xff\xd8\xff"):
        return ".jpg"
    if head.startswith(b"\x89PNG\r\n\x1a\n"):
        return ".png"
    return None


def fetch(cache, name, enabled=False) -> Path | None:
    """Datei zum Symbolnamen; Treffer im Cache ohne Netz, sonst Download (nur mit Zustimmung). Fehler -> None."""
    n = safe_name(name)
    if not n or not enabled:
        return None
    hit = cached(cache, n)
    if hit:
        return hit
    d = icon_dir(cache)
    tmp = None
    try:
        d.mkdir(parents=True, exist_ok=True)
        fd, tmp = tempfile.mkstemp(dir=d, prefix=".dl-", suffix=".tmp")
        os.close(fd)
        wfa_http.download_file(IMAGE_URL.format(name=n), tmp, limit=MAX_BYTES, timeout=15)
        with open(tmp, "rb") as f:
            ext = _kind(f.read(8))
        if not ext:
            return None
        dest = d / (n + ext)
        os.replace(tmp, dest)
        tmp = None
        return dest
    except (ApiError, OSError, ValueError):
        return None
    finally:
        if tmp:
            try:
                os.unlink(tmp)
            except OSError:
                pass


def _map_path(cache) -> Path:
    return icon_dir(cache) / "items.json"


def _read_map(cache) -> dict:
    try:
        d = json.loads(_map_path(cache).read_text("utf-8"))
    except (OSError, ValueError):
        return {}
    return d if isinstance(d, dict) else {}


def item_icon_name(cache, item_id, enabled=False) -> str | None:
    """Symbolname eines Gegenstands (gemerkt in icons/items.json; Netz nur mit Zustimmung und nur beim ersten Mal)."""
    try:
        iid = int(item_id)
    except (TypeError, ValueError):
        return None
    if iid <= 0 or not enabled:
        return None
    got = safe_name(_read_map(cache).get(str(iid)))
    if got:
        return got
    try:
        data = wfa_http.http_json(ITEM_URL.format(id=iid))
    except (ApiError, OSError, ValueError):
        return None
    name = safe_name(str(data.get("icon") or "").lower()) if isinstance(data, dict) else None
    if not name:
        return None
    try:
        with _MAP_LOCK:
            m = _read_map(cache)
            m[str(iid)] = name
            _map_path(cache).parent.mkdir(parents=True, exist_ok=True)
            fd, tmp = tempfile.mkstemp(dir=_map_path(cache).parent, prefix=".items-", suffix=".tmp")
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                json.dump(m, f)
            os.replace(tmp, _map_path(cache))
    except OSError:
        pass
    return name


def item_icon(cache, item_id, enabled=False) -> Path | None:
    name = item_icon_name(cache, item_id, enabled)
    return fetch(cache, name, enabled) if name else None


def load_many(cache, jobs, on_each, enabled=False, workers=MAX_PARALLEL, cancel=None) -> int:
    """jobs: Liste (schluessel, art, wert) mit art „item“ (Gegenstandsnummer) oder „icon“ (Symbolname). Ruft
    on_each(schluessel, Pfad) fuer jeden Erfolg aus den Arbeitsthreads auf. Ohne Zustimmung passiert nichts.
    -> Anzahl der Erfolge."""
    if not enabled or not jobs:
        return 0
    ok = [0]

    def one(job):
        key, kind, val = job
        if cancel is not None and cancel.is_set():
            return
        path = item_icon(cache, val, True) if kind == "item" else fetch(cache, val, True)
        if path:
            ok[0] += 1
            on_each(key, path)

    with ThreadPoolExecutor(max_workers=max(1, min(int(workers), MAX_PARALLEL))) as ex:
        list(ex.map(one, jobs))
    return ok[0]
