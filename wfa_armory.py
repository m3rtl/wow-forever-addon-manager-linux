"""Charakterbild aus Blizzards Online-Arsenal (GUI-frei): Seite lesen, Bild und Hintergrund laden, Cache.
Die Charakterseite ist ohne Anmeldung abrufbar und enthaelt ein JSON-Objekt (`characterProfileInitialState`) mit den
Bildadressen und den angelegten Gegenstaenden. Gesendet wird nur, was in der Adresse steht: Region und Charaktername.
Charaktere unter Stufe 10 und unbekannte Namen beantwortet Blizzard mit einem Fehler; dann gibt es kein Bild."""
from __future__ import annotations

import hashlib
import json
import os
import re
import tempfile
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path
from urllib.parse import urlparse

import wfa_http
from wfa_base import ApiError

IMAGE_HOST = "render.worldofwarcraft.com"
MAX_PAGE = 4 << 20
MAX_IMAGE = 12 << 20
FRESH = 12 * 3600          # so lange gilt ein Stand ohne neue Spielsitzung
RETRY = 1800               # frueheste Wiederholung nach Fehler oder wenn das Arsenal noch hinterherhinkt
_MARK = re.compile(r"\bcharacterProfileInitialState\s*=\s*")
_locks: dict = {}
_locks_guard = threading.Lock()


@dataclass
class Look:
    """Was das Arsenal zu einem Charakter liefert; Pfade sind lokale Dateien oder None."""
    figure: Path | None = None          # freigestellter Charakter (PNG mit Transparenz)
    backdrop: Path | None = None        # Landschaft des Volkes
    avatar: Path | None = None          # kleines Gesicht (84 Pixel)
    updated: float = 0.0                # Stand laut Arsenal
    checked: float = 0.0                # letzter Abruf
    gear: dict = field(default_factory=dict)      # Gegenstandsnummer -> {"ench": int, "bonus": "1:2"}


def _dir(cache) -> Path:
    return Path(cache) / "armory"


def _stem(url) -> str:
    return hashlib.sha256(url.encode()).hexdigest()[:24]


def _write(path: Path, data: bytes):
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=".arm-", suffix=".tmp")
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(data)
        os.replace(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def _d(v) -> dict:
    return v if isinstance(v, dict) else {}


def _n(v) -> int:
    return int(v) if isinstance(v, (int, float)) and not isinstance(v, bool) and 0 <= v < 1e14 else 0


def image_url(v) -> str | None:
    """Nur https-Bilder von Blizzards Bilderserver; alles andere wird nicht geladen."""
    u = _d(v).get("url")
    if not isinstance(u, str):
        return None
    p = urlparse(u)
    ok = p.scheme == "https" and p.netloc == IMAGE_HOST and p.path.lower().endswith((".jpg", ".png"))
    return u if ok else None


def parse_page(text) -> dict | None:
    """Charakterseite -> {"figure", "backdrop", "avatar", "updated", "gear"}; None, wenn kein Charakter darin steckt."""
    m = _MARK.search(text or "")
    if not m:
        return None
    try:
        state, _end = json.JSONDecoder().raw_decode(text, m.end())
    except ValueError:
        return None
    c = _d(_d(state).get("character"))
    if not c:
        return None
    r = _d(c.get("render"))
    gear = {}
    for g in _d(c.get("gear")).values():
        g = _d(g)
        iid = _n(g.get("id"))
        if not iid:
            continue
        bonus = g.get("bonus_list")
        ench = 0
        for e in g.get("enchantments") if isinstance(g.get("enchantments"), list) else ():
            if _d(_d(e).get("enchantment_slot")).get("type") == "PERMANENT":
                ench = _n(_d(e).get("enchantment_id"))
        gear[str(iid)] = {"ench": ench, "bonus": ":".join(str(_n(b)) for b in bonus if _n(b)) if isinstance(bonus, list) else ""}
    return {"figure": image_url(r.get("foreground")), "backdrop": image_url(r.get("background")),
            "avatar": image_url(c.get("avatar")),
            "updated": _n(_d(c.get("lastUpdatedTimestamp")).get("epoch")) / 1000, "gear": gear}


def _read_meta(cache, url) -> dict:
    try:
        return _d(json.loads((_dir(cache) / (_stem(url) + ".json")).read_text("utf-8")))
    except (OSError, ValueError):
        return {}


def _file(cache, name) -> Path | None:
    if not isinstance(name, str) or not re.fullmatch(r"[0-9a-z-]{8,60}\.(png|jpg)", name):
        return None
    p = _dir(cache) / name
    return p if p.is_file() else None


def cached(cache, url) -> Look | None:
    """Letzter bekannter Stand, ohne Netz."""
    m = _read_meta(cache, url) if url else {}
    if not m:
        return None
    return Look(_file(cache, m.get("figure")), _file(cache, m.get("backdrop")), _file(cache, m.get("avatar")), float(_n(m.get("updated"))), float(_n(m.get("checked"))),
                {k: v for k, v in _d(m.get("gear")).items() if isinstance(v, dict)})


def due(look, last_played=0.0, now=None) -> bool:
    """Lohnt ein neuer Abruf? Nach einer Spielsitzung gleich, sonst alle zwoelf Stunden; nie oefter als alle 30 Minuten."""
    now = time.time() if now is None else now
    if look is None or look.checked > now + 60:
        return True
    age = now - look.checked
    if age < RETRY:
        return False
    return age >= FRESH or last_played > look.updated + 300


def _image(cache, url, name) -> str | None:
    """Laedt ein Bild unter festem Namen; -> Dateiname oder None."""
    d = _dir(cache)
    d.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=d, prefix=".arm-", suffix=".tmp")
    os.close(fd)
    try:
        wfa_http.download_file(url, tmp, limit=MAX_IMAGE, timeout=30)
        with open(tmp, "rb") as f:
            head = f.read(8)
        ext = ".png" if head.startswith(b"\x89PNG\r\n\x1a\n") else ".jpg" if head.startswith(b"\xff\xd8\xff") else None
        if ext is None:
            return None
        os.replace(tmp, d / (name + ext))
        return name + ext
    except (ApiError, OSError):
        return None
    finally:
        try:
            os.unlink(tmp)
        except OSError:
            pass


def fetch(cache, url, last_played=0.0, force=False) -> Look | None:
    """Aktueller Stand zum Charakter; laedt nur, wenn noetig (siehe due). Netzfehler lassen den alten Stand stehen."""
    if not url:
        return None
    with _locks_guard:
        lock = _locks.setdefault(url, threading.Lock())
    with lock:
        old = cached(cache, url)
        if not force and not due(old, last_played):
            return old
        meta = _read_meta(cache, url)
        try:
            got = parse_page(wfa_http.http_text(url, limit=MAX_PAGE))
        except ApiError as e:
            if e.kind == "net":
                return old          # offline: beim naechsten Mal gleich wieder versuchen
            got = None
        meta["checked"] = int(time.time())
        if got:
            meta["gear"] = got["gear"]
            stem = _stem(url)
            changed = got["updated"] != meta.get("updated") or got["figure"] != meta.get("figure_url")
            if got["figure"] and (changed or _file(cache, meta.get("figure")) is None):
                name = _image(cache, got["figure"], stem)
                if got["avatar"]:
                    meta["avatar"] = _image(cache, got["avatar"], stem + "-face") or meta.get("avatar")
                if name:
                    meta["figure"], meta["figure_url"], meta["updated"] = name, got["figure"], got["updated"]
            if got["backdrop"] and (got["backdrop"] != meta.get("backdrop_url") or _file(cache, meta.get("backdrop")) is None):
                name = _image(cache, got["backdrop"], "bg-" + _stem(got["backdrop"]))
                if name:
                    meta["backdrop"], meta["backdrop_url"] = name, got["backdrop"]
        try:
            _write(_dir(cache) / (_stem(url) + ".json"), json.dumps(meta).encode())
        except OSError:
            pass
        return cached(cache, url)
