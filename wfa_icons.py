"""Symbole und Gegenstands-Tooltips fuer das Charakterfenster (GUI-frei): Namen, Download und Cache.
Nichts davon wird mitgeliefert. Geladen wird nur nach ausdruecklicher Zustimmung (Parameter `enabled`); ohne
Zustimmung gibt es keinen einzigen Netzaufruf. Symbolnamen und Tooltips kommen von Wowhead (Datenbestand „forever“;
gesendet werden Gegenstands-, Verzauberungs- und Bonusnummer), Bilder vom Wowhead-Bilderserver oder, wenn das Spiel die
Bildnummer geliefert hat, von Blizzards Bilderserver. Fehler fuehren still zu den gezeichneten Platzhaltern."""
from __future__ import annotations

import json
import os
import re
import tempfile
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from html.parser import HTMLParser
from pathlib import Path

import wfa_http
from wfa_base import ApiError

ITEM_URL = "https://nether.wowhead.com/forever/{lang}tooltip/item/{id}"
FILE_URL = "https://render.worldofwarcraft.com/forever-{region}/icons/56/{id}.jpg"
TIP_FORMAT = 1
TIP_MAX_AGE = 30 * 86400      # danach wird ein Tooltip beim naechsten Bedarf neu geholt
MAX_LINES = 80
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


def fetch(cache, name, enabled=False, url=None) -> Path | None:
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
        wfa_http.download_file(url or IMAGE_URL.format(name=n), tmp, limit=MAX_BYTES, timeout=15)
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


def fetch_file(cache, file_id, region="eu", enabled=False) -> Path | None:
    """Symbol zur Bildnummer aus dem Spiel (Blizzards Bilderserver, 56 Pixel)."""
    if not isinstance(file_id, int) or file_id <= 0:
        return None
    return fetch(cache, "file_%d" % file_id, enabled, FILE_URL.format(region=region if region in ("eu", "us", "kr", "tw") else "eu", id=file_id))


# ---------------------------------------------------------------- Tooltips

_TIP_CLASS = re.compile(r"^(q\d{0,2}|money(gold|silver|copper))$")
_BREAKS = {"br", "div", "table", "tr"}


class _TipParser(HTMLParser):
    """Wowheads Tooltip-HTML -> Zeilen {"l": [[Text, Klasse, Gegenstand]], "r": [...]}. Es bleiben nur Text und
    Farbklassen uebrig; das HTML selbst wird nirgends angezeigt."""

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.lines, self.line = [], {"l": [], "r": []}
        self.stack = []             # (Tag, Klasse, Gegenstand, Einrueckung)
        self.side = "l"

    def flush(self):
        row = {}
        for k in ("l", "r"):
            segs = [s for s in self.line[k] if s[0]]
            if segs:
                segs[0][0] = segs[0][0].lstrip()
                segs[-1][0] = segs[-1][0].rstrip()
            row[k] = [s for s in segs if s[0]]
        if (row["l"] or row["r"]) and len(self.lines) < MAX_LINES:
            if any(s[3] for s in self.stack):
                row["indent"] = 1
            self.lines.append(row)
        self.line, self.side = {"l": [], "r": []}, "l"

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if tag in _BREAKS:
            self.flush()
        if tag in ("br", "img", "input", "hr"):
            return
        names = (a.get("class") or "").split()
        cls = next((n for n in names if _TIP_CLASS.match(n)), "")
        m = re.search(r"/item=(\d+)", a.get("href") or "") if tag == "a" else None
        self.stack.append((tag, cls, int(m.group(1)) if m else 0, "indent" in names))
        if tag == "th":
            self.side = "r"

    def handle_startendtag(self, tag, attrs):
        if tag == "br":
            self.flush()

    def handle_endtag(self, tag):
        if tag in _BREAKS:
            self.flush()
        for i in range(len(self.stack) - 1, -1, -1):
            if self.stack[i][0] == tag:
                del self.stack[i:]
                break
        if tag == "th":
            self.side = "l"

    def handle_data(self, data):
        text = re.sub(r"\s+", " ", data)
        if not text.strip() and not self.line[self.side]:
            return
        cls = next((c for _t, c, _i, _n in reversed(self.stack) if c), "")
        item = next((i for _t, _c, i, _n in reversed(self.stack) if i), 0)
        self.line[self.side].append([text[:600], cls, item])


def parse_tooltip(html) -> list:
    p = _TipParser()
    try:
        p.feed(str(html or "")[:200000])
        p.close()
    except (ValueError, AssertionError):
        return []
    p.flush()
    return p.lines


def _tip_path(cache, item_id, ench, bonus, lang) -> Path:
    tail = "-" + bonus.replace(":", "_") if bonus else ""
    return icon_dir(cache) / "tips" / f"{lang}-{item_id}-{ench or 0}{tail}.json"


def cached_tooltip(cache, item_id, ench=0, bonus="", lang="de") -> dict | None:
    """Gemerkter Tooltip {"name", "quality", "icon", "lines", "at"}, ohne Netz."""
    try:
        d = json.loads(_tip_path(cache, item_id, ench, bonus, lang).read_text("utf-8"))
    except (OSError, ValueError):
        return None
    ok = isinstance(d, dict) and d.get("format") == TIP_FORMAT and isinstance(d.get("lines"), list) and d["lines"]
    return d if ok else None


def tooltip(cache, item_id, ench=0, bonus="", lang="de", enabled=False) -> dict | None:
    """Tooltip eines Gegenstands von Wowhead mit Verzauberung und Zufallswerten. Fehler -> gemerkter Stand oder None."""
    if not isinstance(item_id, int) or item_id <= 0 or not enabled:
        return None
    if not re.fullmatch(r"(\d+(:\d+)*)?", bonus or ""):
        bonus = ""
    lang = lang if lang in ("de", "en") else "en"
    old = cached_tooltip(cache, item_id, ench, bonus, lang)
    if old and time.time() - float(old.get("at") or 0) < TIP_MAX_AGE:
        return old
    url = ITEM_URL.format(lang="" if lang == "en" else lang + "/", id=item_id)
    query = [f"bonus={bonus}"] if bonus else []
    if ench:
        query.append(f"ench={int(ench)}")
    try:
        data = wfa_http.http_json(url + ("?" + "&".join(query) if query else ""))
    except (ApiError, OSError, ValueError):
        return old
    lines = parse_tooltip(data.get("tooltip")) if isinstance(data, dict) else []
    if not lines:
        return old
    icon = safe_name(str(data.get("icon") or "").lower())
    q = data.get("quality")
    out = {"format": TIP_FORMAT, "at": int(time.time()), "name": str(data.get("name") or "")[:120], "icon": icon or "",
           "quality": q if isinstance(q, int) and 0 <= q <= 8 else 1, "lines": lines}
    path = _tip_path(cache, item_id, ench, bonus, lang)
    tmp = None
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=".tip-", suffix=".tmp")
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(out, f, ensure_ascii=False)
        os.replace(tmp, path)
    except OSError:
        if tmp and os.path.exists(tmp):
            os.unlink(tmp)
    if icon:
        _remember_icon(cache, item_id, icon)
    return out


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
        data = wfa_http.http_json(ITEM_URL.format(lang="", id=iid))
    except (ApiError, OSError, ValueError):
        return None
    name = safe_name(str(data.get("icon") or "").lower()) if isinstance(data, dict) else None
    if not name:
        return None
    _remember_icon(cache, iid, name)
    return name


def _remember_icon(cache, iid, name):
    try:
        with _MAP_LOCK:
            m = _read_map(cache)
            if m.get(str(iid)) == name:
                return
            m[str(iid)] = name
            _map_path(cache).parent.mkdir(parents=True, exist_ok=True)
            fd, tmp = tempfile.mkstemp(dir=_map_path(cache).parent, prefix=".items-", suffix=".tmp")
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                json.dump(m, f)
            os.replace(tmp, _map_path(cache))
    except OSError:
        pass


def item_icon(cache, item_id, enabled=False) -> Path | None:
    name = item_icon_name(cache, item_id, enabled)
    return fetch(cache, name, enabled) if name else None


def load_many(cache, jobs, on_each, enabled=False, workers=MAX_PARALLEL, cancel=None) -> int:
    """jobs: Liste (schluessel, art, wert) mit art „item“ (Gegenstandsnummer), „icon“ (Symbolname), „file“
    (Bildnummer, Region) oder „gear“ (Nummer, Verzauberung, Bonus, Sprache: holt auch den Tooltip). Ruft
    on_each(schluessel, Pfad) fuer jeden Erfolg aus den Arbeitsthreads auf. Ohne Zustimmung passiert nichts.
    -> Anzahl der Erfolge."""
    if not enabled or not jobs:
        return 0
    ok = [0]

    def one(job):
        key, kind, val = job
        if cancel is not None and cancel.is_set():
            return
        if kind == "gear":
            iid, ench, bonus, lang = val
            tip = tooltip(cache, iid, ench, bonus, lang, True)
            path = (fetch(cache, tip["icon"], True) if tip and tip.get("icon") else None) or item_icon(cache, iid, True)
        elif kind == "file":
            path = fetch_file(cache, val[0], val[1], True)
        else:
            path = item_icon(cache, val, True) if kind == "item" else fetch(cache, val, True)
        if path:
            ok[0] += 1
            on_each(key, path)

    with ThreadPoolExecutor(max_workers=max(1, min(int(workers), MAX_PARALLEL))) as ex:
        list(ex.map(one, jobs))
    return ok[0]
