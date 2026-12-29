"""Addon-Pakete: Gilden-Abos und Starterpakete (GUI-frei).

Ein Paket ist eine Liste von Addons (CurseForge, WoWInterface, GitHub) und WeakAuras (wago.io) mit Hinweis, ob ein
Eintrag Pflicht oder Wunsch ist. Quellen: eingebaute Starterpakete (assets/packs), ein https-Link oder eine lokale
Datei (Abo). Der Manager gleicht ab, was fehlt, und installiert auf Wunsch; er loescht nie etwas.
"""
from __future__ import annotations

import contextlib
import hashlib
import json
import os
import re
import shutil
import threading
import time
import urllib.parse
import urllib.request
import zlib
from dataclasses import dataclass, field
from http.client import HTTPException
from pathlib import Path

import wfa_altsources as A
import wfa_http
import wfa_wago as W
from wfa_assign import parse_import
from wfa_base import ApiError
from wfa_files import asset_path
from wfa_i18n import _, ngettext

try:
    import fcntl
except ImportError:      # Windows
    fcntl = None

FORMAT = "wfa-pack-1"
MAX_BYTES = 256 * 1024          # groessere Dateien sind kein Paket
REFRESH_S = 6 * 3600            # Abos hoechstens alle 6 Stunden von selbst abrufen
SETTINGS_FILE = "packs.json"
ROLES = ("tank", "heal", "dps", "raid", "new", "prof", "quest", "ui")
MAX_ADDONS, MAX_AURAS = 400, 200
_CHANNELS = ("release", "beta", "alpha")
_SLUG_RE = re.compile(r"[^a-z0-9._-]+")
_SOURCE_RE = re.compile(r"^(cf|wi|wowi|gh):(\d+|[\w.-]+/[\w.-]+)$", re.I)
_WAGO_ID_RE = re.compile(r"^[A-Za-z0-9_.-]{2,80}$")
_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}")
_CTRL_RE = re.compile(r"[\x00-\x08\x0b-\x1f\x7f]")


# ---------------------------------------------------------------- Datenmodell

@dataclass
class PackAddon:
    source: str                 # cf:123 | wi:456 | gh:Besitzer/Repo
    name: str = ""
    why: str = ""
    optional: bool = False
    channel: str = ""           # "" | release | beta | alpha

    @property
    def ident(self):
        return self.source


@dataclass
class PackAura:
    wago: str                   # wago-Kennung (ohne Adresse)
    name: str = ""
    why: str = ""
    optional: bool = False

    @property
    def ident(self):
        return "wa:" + self.wago

    @property
    def url(self):
        return "https://wago.io/" + self.wago


@dataclass
class Pack:
    id: str
    name: str
    description: str = ""
    author: str = ""
    updated: str = ""
    roles: list = field(default_factory=list)
    addons: list = field(default_factory=list)
    auras: list = field(default_factory=list)
    origin: str = ""            # Link/Pfad des Abos bzw. "builtin:<id>"

    @property
    def builtin(self):
        return self.origin.startswith("builtin:")

    @property
    def entries(self):
        return list(self.addons) + list(self.auras)


@dataclass
class Row:
    kind: str                   # addon | aura
    ident: str                  # cf:123 / wa:<wago>
    name: str
    optional: bool
    state: str                  # installed | missing | declined | queued | fork_missing | unlisted | browser | replaced
    why: str = ""
    channel: str = ""
    other: str = ""             # gleichwertiges Addon (Kennung), wenn es dieses nur bei CurseForge gibt
    other_name: str = ""


@dataclass
class PackStatus:
    rows: list = field(default_factory=list)

    def of(self, *states):
        return [r for r in self.rows if r.state in states]

    @property
    def missing_required(self):
        """Pflicht-Eintraege, die sich jetzt installieren lassen (ohne WeakAuras-Fork gelten Auras nicht als fehlend)."""
        return [r for r in self.rows if r.state == "missing" and not r.optional]

    @property
    def missing_optional(self):
        return [r for r in self.rows if r.state == "missing" and r.optional]

    @property
    def unlisted(self):
        return self.of("unlisted")


@dataclass
class ResultItem:
    kind: str
    ident: str
    name: str
    status: str                 # ok | error | skipped
    message: str = ""


@dataclass
class Result:
    items: list = field(default_factory=list)
    refused: str = ""

    def count(self, status):
        return sum(1 for i in self.items if i.status == status)

    @property
    def ok(self):
        return not self.refused and not self.count("error")

    def summary(self):
        if self.refused:
            return self.refused
        if not self.items:
            return _("Nichts zu tun: alles Nötige ist schon da.")
        return _("{ok} erledigt, {skipped} übersprungen, {error} mit Fehler.").format(
            ok=self.count("ok"), skipped=self.count("skipped"), error=self.count("error"))


@dataclass
class Change:
    kind: str                   # changed | missing | builtin | error
    title: str                  # Name des Abos bzw. Pakets
    text: str                   # laienverstaendlicher Satz
    names: list = field(default_factory=list)
    key: str = ""               # Abo-Schluessel (Link/Pfad)


# ---------------------------------------------------------------- Lesen

def _clean(v, limit, what, required=False):
    if v is None or v == "":
        if required:
            raise ApiError(_("Im Paket fehlt „{field}“.").format(field=what))
        return ""
    if not isinstance(v, str):
        raise ApiError(_("Im Paket ist „{field}“ kein Text.").format(field=what))
    return _CTRL_RE.sub("", v).strip()[:limit]


def _bool(v, what):
    if v is None:
        return False
    if not isinstance(v, bool):
        raise ApiError(_("Im Paket ist „{field}“ weder wahr noch falsch.").format(field=what))
    return v


def norm_source(text):
    """Addon-Kennung vereinheitlichen: cf:ID, wi:ID, gh:Besitzer/Repo (wowi: ist ein anderer Name fuer wi:)."""
    m = _SOURCE_RE.match(str(text or "").strip())
    if not m:
        return None
    kind, rest = m.group(1).lower(), m.group(2)
    if kind == "wowi":
        kind = "wi"
    if (kind == "gh") != ("/" in rest):
        return None
    return f"{kind}:{rest}"


def norm_wago(text):
    """wago-Kennung oder -Adresse -> Kennung (z. B. „AbCdEf123“); None, wenn nicht erkennbar."""
    t = str(text or "").strip()
    if not t:
        return None
    if "wago.io" in t.lower():
        u = urllib.parse.urlsplit(t if "//" in t else "https://" + t)
        if (u.hostname or "").lower() not in ("wago.io", "www.wago.io", "data.wago.io"):
            return None
        parts = [p for p in u.path.split("/") if p]
        if parts and parts[0].lower() in ("weakauras", "wa", "plater", "view", "api"):
            parts = parts[1:]
        t = parts[0] if parts else ""
    return t if _WAGO_ID_RE.match(t) else None


def _slug(text, fallback):
    s = _SLUG_RE.sub("-", str(text).lower()).strip("-.")[:64]
    return s or fallback


def _pack_from_import(text, origin):
    entries = parse_import(text)
    h = hashlib.sha1(",".join(sorted(e["source"].lower() for e in entries)).encode()).hexdigest()[:8]
    addons = [PackAddon(e["source"], e.get("name") or "", "", False, e.get("channel") or "") for e in entries]
    return Pack(f"liste-{h}", _("Addon-Liste"), _("Eine einfache Addon-Liste ohne Beschreibung."), "", "", [],
                addons, [], origin)


def parse_pack(text, origin="") -> Pack:
    """Paket-JSON (wfa-pack-1) oder WFA1-Liste -> Pack. Wirft ApiError mit einer verstaendlichen Meldung."""
    try:
        return _parse_pack(text, origin)
    except ApiError:
        raise
    except (RecursionError, ValueError, TypeError, KeyError, AttributeError, MemoryError):
        raise ApiError(_("Die Datei ist kein gültiges Paket."))


def _too_deep(node, limit=12):
    """Tiefe Verschachtelung gibt es in Paketen nicht; sie bringt json/Rekursion an die Grenze."""
    stack = [(node, 1)]
    while stack:
        n, d = stack.pop()
        if d > limit:
            return True
        if isinstance(n, dict):
            stack += [(v, d + 1) for v in n.values() if isinstance(v, (dict, list))]
        elif isinstance(n, list):
            stack += [(v, d + 1) for v in n if isinstance(v, (dict, list))]
    return False


def _parse_pack(text, origin):
    if not isinstance(text, str):
        raise ApiError(_("Das ist kein Addon-Paket."))
    if len(text.encode("utf-8", "replace")) > MAX_BYTES:
        raise ApiError(_("Die Datei ist zu groß für ein Addon-Paket (mehr als 256 KB)."))
    t = text.lstrip("\ufeff").strip()
    if not t:
        raise ApiError(_("Die Datei ist leer."))
    if not t.startswith("{"):
        if re.match(r"(?i)WFA\d+\b", t):
            return _pack_from_import(t, origin)
        raise ApiError(_("Das ist weder ein Addon-Paket noch eine Addon-Liste."))
    try:
        doc = json.loads(t)
    except RecursionError:
        raise ApiError(_("Die Datei ist kein gültiges Paket."))
    except ValueError as e:
        raise ApiError(_("Die Datei ist kein gültiges Paket (nicht lesbar: {error}).").format(error=e))
    if not isinstance(doc, dict) or _too_deep(doc):
        raise ApiError(_("Das ist kein Addon-Paket."))
    fmt = doc.get("format")
    if fmt != FORMAT:
        m = re.match(r"^wfa-pack-(\d+)$", fmt) if isinstance(fmt, str) else None
        if m and int(m.group(1)) > 1:
            raise ApiError(_("Dieses Paket stammt aus einer neueren Version des Programms. Bitte aktualisiere den Manager."))
        if not (isinstance(fmt, str) and fmt.startswith("wfa-pack")) and isinstance(doc.get("packages"), list):
            return _pack_from_import(t, origin)
        raise ApiError(_("Das ist kein Addon-Paket dieses Programms."))
    name = _clean(doc.get("name"), 80, "name", required=True)
    pid = _clean(doc.get("id"), 64, "id")
    pid = _slug(pid, "") or _slug(name, "paket-" + hashlib.sha1(t.encode("utf-8", "replace")).hexdigest()[:8])
    roles_raw = doc.get("roles")
    if roles_raw is not None and not isinstance(roles_raw, list):
        raise ApiError(_("Im Paket ist „{field}“ keine Liste.").format(field="roles"))
    roles = list(dict.fromkeys(r for r in (roles_raw or []) if isinstance(r, str) and r in ROLES))
    addons, auras = [], []
    for field_, limit in (("addons", MAX_ADDONS), ("weakauras", MAX_AURAS)):
        raw = doc.get(field_)
        if raw is not None and not isinstance(raw, list):
            raise ApiError(_("Im Paket ist „{field}“ keine Liste.").format(field=field_))
        if len(raw or []) > limit:
            raise ApiError(_("Das Paket enthält zu viele Einträge."))
    seen = {}
    for i, e in enumerate(doc.get("addons") or [], 1):
        if not isinstance(e, dict):
            raise ApiError(_("Addon Nr. {n} im Paket ist fehlerhaft.").format(n=i))
        src = norm_source(e.get("id"))
        if not src:
            raise ApiError(_("Addon Nr. {n} im Paket hat keine gültige Kennung (erwartet: cf:…, wi:… oder gh:Besitzer/Repo).").format(n=i))
        ch = e.get("channel")
        if ch is not None and ch not in _CHANNELS:
            raise ApiError(_("Addon Nr. {n} im Paket hat einen unbekannten Kanal.").format(n=i))
        a = PackAddon(src, _clean(e.get("name"), 80, "name"), _clean(e.get("why"), 300, "why"),
                      _bool(e.get("optional"), "optional"), ch or "")
        old = seen.get(src.lower())
        if old is None:
            seen[src.lower()] = a
            addons.append(a)
        elif old.optional and not a.optional:       # doppelt genannt: Pflicht gewinnt
            old.optional = False
    seen = {}
    for i, e in enumerate(doc.get("weakauras") or [], 1):
        if not isinstance(e, dict):
            raise ApiError(_("WeakAura Nr. {n} im Paket ist fehlerhaft.").format(n=i))
        wid = norm_wago(e.get("wago"))
        if not wid:
            raise ApiError(_("WeakAura Nr. {n} im Paket hat keine gültige wago.io-Kennung.").format(n=i))
        a = PackAura(wid, _clean(e.get("name"), 80, "name"), _clean(e.get("why"), 300, "why"),
                     _bool(e.get("optional"), "optional"))
        old = seen.get(wid.lower())
        if old is None:
            seen[wid.lower()] = a
            auras.append(a)
        elif old.optional and not a.optional:
            old.optional = False
    if not addons and not auras:
        raise ApiError(_("Das Paket enthält weder Addons noch WeakAuras."))
    upd = _clean(doc.get("updated"), 40, "updated")
    return Pack(pid, name, _clean(doc.get("description"), 600, "description"), _clean(doc.get("author"), 80, "author"),
                upd if _DATE_RE.match(upd) else "", roles, addons, auras, origin)


# ---------------------------------------------------------------- Starterpakete

_STARTER_ORDER = ("einsteiger", "gruppe-raid", "heiler", "tank", "schaden", "beruf-handel", "quest-karte", "oberflaeche")


def _builtin_dir():
    return asset_path("packs")


def starter_packs() -> list:
    """Alle eingebauten Pakete (assets/packs/*.json), in Dateinamen-Reihenfolge. Kaputte Dateien werden uebersprungen."""
    out = []
    try:
        files = sorted(_builtin_dir().glob("*.json"), key=lambda f: (_STARTER_ORDER.index(f.stem[8:]) if f.stem[8:] in _STARTER_ORDER
                                                                     else len(_STARTER_ORDER), f.name))
    except OSError:
        return out
    for f in files:
        try:
            p = parse_pack(f.read_text("utf-8"), "builtin:" + f.stem)
        except (OSError, ValueError, ApiError):
            continue
        p.origin = "builtin:" + p.id
        out.append(p)
    return out


def suggest(packs, roles=None) -> list:
    """Pakete nach Rollen sortieren: Treffer zuerst (je mehr Rollen passen, desto weiter vorn; bei Gleichstand das
    speziellere Paket), sonst bleibt die Reihenfolge. Rollen kommen optional vom Begleit-Addon; ohne Rollen aendert sich nichts."""
    want = [r for r in (roles or []) if r in ROLES]
    if not want:
        return list(packs)
    return sorted(packs, key=lambda p: (-sum(1 for r in want if r in p.roles), len(p.roles)))


# ---------------------------------------------------------------- Einstellungen (packs.json)

_state_lock = threading.Lock()


def _state_path(cfg):
    return Path(cfg) / SETTINGS_FILE


def _read_state(cfg, notes=None) -> dict:
    path = _state_path(cfg)
    try:
        data = json.loads(path.read_text("utf-8"))
        if not isinstance(data, dict):
            raise ValueError(_("kein JSON-Objekt"))
    except FileNotFoundError:
        data = {}
    except (OSError, ValueError, RecursionError) as e:
        # Nie still ueberschreiben: kaputte Datei sichern und leer weitermachen
        data = {}
        bad = path.with_name(path.name + ".bad")
        with contextlib.suppress(OSError):
            shutil.copy2(path, bad)
            os.chmod(bad, 0o600)
        if notes is not None:
            notes.append(_("Pakete: packs.json nicht lesbar ({error}); Kopie in {name}, starte mit leerer Liste.").format(
                error=e, name=bad.name))
    subs = data.get("subs")
    data["subs"] = [s for s in subs if isinstance(s, dict) and (s.get("url") or s.get("path"))] if isinstance(subs, list) else []
    seen = data.get("seen_builtin")
    data["seen_builtin"] = [s for s in seen if isinstance(s, str)] if isinstance(seen, list) else None
    return data


def load_state(cfg) -> dict:
    """{"subs": [...], "seen_builtin": [...] | None, ...Unbekanntes bleibt}. None bei seen_builtin = noch nie gesetzt."""
    return _read_state(cfg)


def _save_state(cfg, data):
    out = dict(data)
    if out.get("seen_builtin") is None:
        out.pop("seen_builtin", None)
    path = _state_path(cfg)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    try:
        with open(tmp, "w", encoding="utf-8", newline="\n") as f:
            f.write(json.dumps(out, indent=2, ensure_ascii=False) + "\n")
        os.replace(tmp, path)
    finally:
        with contextlib.suppress(OSError):
            tmp.unlink()


@contextlib.contextmanager
def _locked(cfg):
    """Prozessweit (Thread-Sperre) und zwischen Prozessen (flock auf packs.json.lock) gegen paralleles Lesen-Aendern-Schreiben."""
    with _state_lock:
        fh = None
        try:
            Path(cfg).mkdir(parents=True, exist_ok=True)
            fh = open(_state_path(cfg).with_name(SETTINGS_FILE + ".lock"), "a")
            if fcntl is not None:
                fcntl.flock(fh.fileno(), fcntl.LOCK_EX)
        except OSError:
            if fh is not None:
                fh.close()
            fh = None
        try:
            yield
        finally:
            if fh is not None:
                with contextlib.suppress(OSError):
                    if fcntl is not None:
                        fcntl.flock(fh.fileno(), fcntl.LOCK_UN)
                fh.close()


def update_state(cfg, fn, log=None):
    """Lesen, aendern, atomar zurueckschreiben (unbekannte Felder bleiben erhalten), unter Dateisperre."""
    with _locked(cfg):
        notes = []
        data = _read_state(cfg, notes)
        fn(data)
        _save_state(cfg, data)
    for n in notes:
        if log:
            log(n)
    return data


def _cfg(mgr):
    return Path(mgr.paths.config_dir)


def _cache(mgr):
    return Path(mgr.paths.cache)


def sub_key(sub):
    return sub.get("url") or sub.get("path") or ""


def _find(data, key):
    return next((s for s in data["subs"] if sub_key(s) == key), None)


def list_subs(mgr) -> list:
    return load_state(_cfg(mgr))["subs"]


def get_sub(mgr, key):
    return _find(load_state(_cfg(mgr)), key)


def _sub_default(sub):
    sub.setdefault("name", "")
    sub.setdefault("added", int(time.time()))
    sub.setdefault("last_fetch", 0)
    sub.setdefault("etag", "")
    sub.setdefault("hash", "")
    sub["mode"] = sub.get("mode") if sub.get("mode") in ("notify", "auto") else "notify"
    if not isinstance(sub.get("declined"), list):
        sub["declined"] = []
    if not isinstance(sub.get("installed"), list):
        sub["installed"] = []
    if not isinstance(sub.get("approved"), list):
        sub["approved"] = []
    return sub


def set_mode(mgr, key, mode):
    def f(d):
        s = _find(d, key)
        if s is not None:
            s["mode"] = "auto" if mode == "auto" else "notify"
    update_state(_cfg(mgr), f)


def set_declined(mgr, key, idents):
    """Optionale Eintraege, die der Nutzer nicht moechte (werden nicht mehr als fehlend gemeldet)."""
    ids = sorted({i for i in idents if isinstance(i, str)})

    def f(d):
        s = _find(d, key)
        if s is not None:
            s["declined"] = ids
    update_state(_cfg(mgr), f)


def mark_builtin_seen(mgr, ids=None):
    ids = list(ids) if ids is not None else [p.id for p in starter_packs()]

    def f(d):
        d["seen_builtin"] = sorted(set(d["seen_builtin"] or []) | set(ids))
    update_state(_cfg(mgr), f)


# ---------------------------------------------------------------- Quellen: Adresse, Datei, Abruf

def convert_url(url):
    """Seiten-Adressen von GitHub (Gist, Datei im Repo) und Pastebin in die Roh-Adresse umwandeln, wo eindeutig."""
    u = urllib.parse.urlsplit(url)
    host = (u.hostname or "").lower()
    parts = [p for p in u.path.split("/") if p]
    if host == "gist.github.com":
        if len(parts) == 2 and re.fullmatch(r"[0-9a-fA-F]{8,}", parts[1]):
            return f"https://gist.githubusercontent.com/{parts[0]}/{parts[1]}/raw"
        if len(parts) >= 3 and parts[2] == "raw":
            return f"https://gist.githubusercontent.com/{'/'.join(parts)}"
        return url
    if host in ("github.com", "www.github.com"):
        if len(parts) >= 5 and parts[2] in ("blob", "raw"):
            return "https://raw.githubusercontent.com/" + "/".join(parts[:2] + parts[3:])
        if len(parts) == 2 or (len(parts) >= 3 and parts[2] in ("tree", "releases", "issues", "pulls")):
            raise ApiError(_("Das ist die Seite eines Repositorys. Bitte den Link zur Paket-Datei nehmen (in GitHub auf die Datei klicken, dann „Raw“)."))
        return url
    if host in ("pastebin.com", "www.pastebin.com") and len(parts) == 1:
        return f"https://pastebin.com/raw/{parts[0]}"
    return url


def normalize_source(text):
    """Eingabe des Nutzers -> ("url", https-Adresse) oder ("path", absoluter Dateipfad). Wirft ApiError."""
    t = str(text or "").strip().strip("\"'<>")
    if not t:
        raise ApiError(_("Bitte einen Link oder eine Datei angeben."))
    low = t.lower()
    if low.startswith("http://"):
        raise ApiError(_("Bitte einen Link mit https:// verwenden. Unverschlüsselte Links (http) sind nicht erlaubt."))
    if low.startswith("file://"):
        t = urllib.parse.unquote(urllib.parse.urlsplit(t).path)
    elif low.startswith("https://"):
        if not urllib.parse.urlsplit(t).hostname:
            raise ApiError(_("Dieser Link ist nicht gültig."))
        return "url", convert_url(t)
    elif re.match(r"^[a-z][a-z0-9+.-]*://", low):
        raise ApiError(_("Nur Links mit https:// und lokale Dateien werden unterstützt."))
    p = Path(t).expanduser()
    if p.is_file():
        return "path", str(p.resolve())
    if re.match(r"^[\w-]+(\.[\w-]+)+/", t) and not p.exists():       # „gist.github.com/…“ ohne https://
        return "url", convert_url("https://" + t)
    raise ApiError(_("Diese Datei oder dieser Link wurde nicht gefunden."))


class _HttpsOnly(wfa_http._Redirect):
    """Weiterleitungen dieser Abrufe duerfen nie auf unverschluesseltes http oder andere Schemata fuehren."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        if urllib.parse.urlsplit(newurl).scheme != "https":
            raise ApiError(_("Der Link leitet auf eine unverschlüsselte Adresse weiter und wird nicht abgerufen."))
        return super().redirect_request(req, fp, code, msg, headers, newurl)


_opener = urllib.request.build_opener(_HttpsOnly)


class PackHttp:
    """Der eine Abruf, den das Modul braucht. Tests ersetzen das Objekt. -> (Status 200|304, Text, ETag)"""

    def get(self, url, etag=None):
        h = {"Accept": "application/json, text/plain, */*"}
        if etag:
            h["If-None-Match"] = etag
        try:
            with wfa_http._open(url, h, timeout=20, opener=_opener) as r:
                if urllib.parse.urlsplit(r.geturl()).scheme != "https":
                    raise ApiError(_("Der Link leitet auf eine unverschlüsselte Adresse weiter und wird nicht abgerufen."))
                raw = r.read(MAX_BYTES + 1)
                new_etag = r.headers.get("ETag") or ""
        except ApiError as e:
            if e.kind == "http" and e.code == 304:
                return 304, "", etag or ""
            raise
        except (OSError, HTTPException, zlib.error) as e:
            raise ApiError(_("Netzwerkfehler ({reason})").format(reason=str(e) or e.__class__.__name__), "net") from e
        if len(raw) > MAX_BYTES:
            raise ApiError(_("Die Datei ist zu groß für ein Addon-Paket (mehr als 256 KB)."))
        try:
            return 200, raw.decode("utf-8-sig"), new_etag
        except UnicodeDecodeError:
            raise ApiError(_("Die Datei ist kein Text im Format UTF-8."))


def default_http():
    return PackHttp()


def _cache_file(mgr, key):
    return _cache(mgr) / "packs" / (hashlib.sha1(key.encode("utf-8")).hexdigest()[:16] + ".json")


def _atomic_write(path, text):
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    try:
        tmp.write_text(text, "utf-8")
        os.replace(tmp, path)
    finally:
        with contextlib.suppress(OSError):
            tmp.unlink()


def _read_local(path):
    try:
        with open(path, "rb") as f:
            raw = f.read(MAX_BYTES + 1)
    except OSError as e:
        raise ApiError(_("Die Datei konnte nicht gelesen werden: {error}").format(error=e.strerror or e))
    if len(raw) > MAX_BYTES:
        raise ApiError(_("Die Datei ist zu groß für ein Addon-Paket (mehr als 256 KB)."))
    try:
        return raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        raise ApiError(_("Die Datei ist kein Text im Format UTF-8."))


@dataclass
class Fetched:
    pack: Pack | None
    changed: bool = False       # Inhalt anders als beim letzten Abruf
    fetched: bool = False       # wirklich vom Netz/der Datei gelesen (nicht aus dem Zwischenspeicher)
    error: str = ""             # Abruf gescheitert, pack stammt dann aus dem Zwischenspeicher (oder fehlt)


def _digest(text):
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:16]


def fetch_sub(mgr, sub, force=False, http=None, now=None) -> Fetched:
    """Paket eines Abos holen. Link: hoechstens alle 6 Stunden (force: sofort), mit ETag; Datei: immer lesen.
    Wirft nur, wenn nichts Brauchbares vorliegt; sonst Fehler in Fetched.error und das gespeicherte Paket."""
    key = sub_key(sub)
    now = time.time() if now is None else now
    cache = _cache_file(mgr, key)
    cached = None
    with contextlib.suppress(OSError):
        cached = cache.read_text("utf-8")
    text, etag, did_fetch, err = None, sub.get("etag") or "", False, ""
    if sub.get("path"):
        text, did_fetch = _read_local(sub["path"]), True
    else:
        if not force and cached is not None and now - float(sub.get("last_fetch") or 0) < REFRESH_S:
            text = cached
        else:
            try:
                code, body, new_etag = (http or default_http()).get(key, etag if cached is not None else None)
            except ApiError as e:
                if cached is None:
                    raise
                text, err = cached, str(e)
            else:
                if code == 304 and cached is not None:
                    text, etag = cached, new_etag or etag
                elif code == 304:
                    raise ApiError(_("Der Server meldet „unverändert“, es liegt aber nichts Gespeichertes vor."))
                else:
                    text, etag, did_fetch = body, new_etag, True
    try:
        pack = parse_pack(text, key)
    except ApiError as e:
        if did_fetch and cached is not None:        # neuer Stand kaputt: der letzte gute bleibt
            with contextlib.suppress(ApiError):
                return Fetched(parse_pack(cached, key), False, False, str(e))
        raise
    if did_fetch and sub.get("url"):
        with contextlib.suppress(OSError):
            _atomic_write(cache, text)
    h = _digest(text)
    changed = bool(sub.get("hash")) and sub["hash"] != h
    if not err:
        def upd(d):
            s = _find(d, key)
            if s is not None:
                s["name"], s["hash"], s["etag"] = pack.name, h, etag
                if sub.get("url") or did_fetch:
                    s["last_fetch"] = int(now)
        with contextlib.suppress(OSError):
            update_state(_cfg(mgr), upd)
    return Fetched(pack, changed, did_fetch, err)


def add_sub(mgr, text, http=None) -> dict:
    """Abo anlegen (immer „nur melden“, nichts freigegeben): Quelle pruefen, Paket einmal lesen. Ein schon vorhandenes
    Abo wird zurueckgegeben."""
    kind, value = normalize_source(text)
    existing = _find(load_state(_cfg(mgr)), value)
    if existing is not None:
        return existing
    sub = _sub_default({kind: value})
    pack = None
    if kind == "path":
        pack = parse_pack(_read_local(value), value)
    else:
        _code, body, etag = (http or default_http()).get(value, None)
        pack = parse_pack(body, value)
        sub["etag"], sub["hash"] = etag, _digest(body)
        with contextlib.suppress(OSError):
            _atomic_write(_cache_file(mgr, value), body)
    if kind == "path":
        sub["hash"] = _digest(_read_local(value))
    sub["name"], sub["last_fetch"] = pack.name, int(time.time())
    update_state(_cfg(mgr), lambda d: d["subs"].append(sub) if _find(d, value) is None else None)
    return sub


def remove_sub(mgr, key):
    """Abo entfernen. Installierte Addons und WeakAuras bleiben unangetastet."""
    update_state(_cfg(mgr), lambda d: d.__setitem__("subs", [s for s in d["subs"] if sub_key(s) != key]))
    with contextlib.suppress(OSError):
        _cache_file(mgr, key).unlink()


def cached_pack(mgr, sub):
    """Gespeichertes Paket eines Abos ohne Netz (Datei-Abos: von der Platte); None, wenn nichts da/lesbar ist."""
    key = sub_key(sub)
    try:
        text = _read_local(sub["path"]) if sub.get("path") else _cache_file(mgr, key).read_text("utf-8")
        return parse_pack(text, key)
    except (OSError, ApiError):
        return None


# ---------------------------------------------------------------- Abgleich

def addon_installed(mgr, source):
    kind, ident = source.split(":", 1)
    if kind == "cf":
        return int(ident) in (getattr(mgr, "_installed_ids", None) or ())
    if kind == "wi":
        return ident in (getattr(mgr, "_installed_wi", None) or ())
    return ident.lower() in (getattr(mgr, "_installed_gh", None) or ())


def _aura_state(mgr):
    """-> (Fork vorhanden, Kennungen installierter Auras klein geschrieben, Kennungen im Stash klein geschrieben)"""
    try:
        profiles, auras = W.scan(mgr)
    except Exception:  # noqa: BLE001 - ohne lesbare Daten gilt: kein Fork
        profiles, auras = [], {}
    have = {a.slug.lower() for al in auras.values() for a in al}
    queued = set()
    try:
        for k, e in W.load_stash(_cfg(mgr)).items():
            queued |= W.stash_names(k, e)
    except OSError:
        pass
    return bool(profiles), have, queued


def _use_alt(mgr):
    return bool(getattr(mgr, "use_alt", lambda: False)())


def _alt_state(mgr, source):
    """Ohne Schluessel: -> (Zustand, Ersatz-Kennung, Ersatz-Name), wenn es das Addon nur bei CurseForge gibt, sonst None."""
    kind, ident = source.split(":", 1)
    if kind != "cf" or not _use_alt(mgr) or A.entry(int(ident)):
        return None
    rep = A.replacement(int(ident))
    if not rep:
        return "browser", "", ""
    other = f"cf:{rep['cf']}"
    return ("replaced" if addon_installed(mgr, other) else "browser"), other, rep["name"]


def status(mgr, pack) -> PackStatus:
    """Was vom Paket schon da ist und was fehlt. Liest nur lokal. Der Manager muss vorher gescannt haben (scan())."""
    sub = get_sub(mgr, pack.origin) if pack.origin and not pack.builtin else None
    declined = set((sub or {}).get("declined") or [])
    st = PackStatus()
    for a in pack.addons:
        other, other_name = "", ""
        if addon_installed(mgr, a.source):
            state = "installed"
        elif (alt := _alt_state(mgr, a.source)):
            state, other, other_name = alt
        elif a.optional and a.ident in declined:
            state = "declined"
        else:
            state = "missing"
        st.rows.append(Row("addon", a.ident, a.name or a.source, a.optional, state, a.why, a.channel, other, other_name))
    fork, have, queued = _aura_state(mgr) if pack.auras else (False, set(), set())
    for a in pack.auras:
        low = a.wago.lower()
        if low in have:
            state = "installed"
        elif a.optional and a.ident in declined:
            state = "declined"
        elif low in queued:
            state = "queued"
        elif not fork:
            state = "fork_missing"
        else:
            state = "missing"
        st.rows.append(Row("aura", a.ident, a.name or a.wago, a.optional, state, a.why))
    if sub:
        listed = {r.ident.lower() for r in st.rows}
        for rec in sub.get("installed") or []:
            if not isinstance(rec, dict) or not isinstance(rec.get("id"), str) or rec["id"].lower() in listed:
                continue
            ident = rec["id"]
            here = addon_installed(mgr, ident) if not ident.startswith("wa:") else ident[3:].lower() in _aura_state(mgr)[1]
            if here:       # nur anzeigen; der Manager entfernt nie etwas
                st.rows.append(Row("aura" if ident.startswith("wa:") else "addon", ident,
                                   str(rec.get("name") or ident), True, "unlisted"))
    return st


# ---------------------------------------------------------------- Anwenden

def _remember(mgr, pack, records):
    """Merkt je Abo, was darueber installiert wurde (fuer „nicht mehr in der Liste“)."""
    if not records or not pack.origin or pack.builtin:
        return

    def f(d):
        s = _find(d, pack.origin)
        if s is None:
            return
        have = {r["id"].lower(): r for r in s.get("installed") or [] if isinstance(r, dict) and isinstance(r.get("id"), str)}
        for ident, name in records:
            have[ident.lower()] = {"id": ident, "name": name}
        s["installed"] = list(have.values())
    with contextlib.suppress(OSError):
        update_state(_cfg(mgr), f)


def approval_key(entry):
    """Freigabe gilt je Kennung UND Kanal: wechselt der Kanal, ist der Eintrag neu."""
    return f"{entry.ident}@{entry.channel or ''}"


def approve(mgr, pack, keys):
    """Merkt Freigaben (Voraussetzung fuer auto_apply); nur Kennungen, die der Nutzer in diesem Lauf gewaehlt hat."""
    if not pack.origin or pack.builtin or not keys:
        return
    keys = set(keys)

    def f(d):
        s = _find(d, pack.origin)
        if s is not None:
            s["approved"] = sorted(set(s.get("approved") or []) | keys)
    with contextlib.suppress(OSError):
        update_state(_cfg(mgr), f)


def apply(mgr, pack, include_optional=(), log=None, wago_http=None, wow_ok=False, approve_chosen=True, only=None, shown=None) -> Result:
    """Fehlende Pflicht-Addons (und die angehakten optionalen) installieren und fehlende WeakAuras fuers Spiel
    bereitstellen. Nie bei laufendem WoW (nicht feststellbar: nur mit wow_ok=True nach Rueckfrage), nie ohne Rueckfrage
    bei „needs_strong_confirm“, nie etwas loeschen. approve_chosen: Freigabe fuer auto_apply nur fuer die in diesem Lauf
    gewaehlten bzw. schon installierten Addons, und nur soweit in `shown` (die Kennungen der gezeigten Vorschau;
    None = alle). only: nur diese Kennungen anfassen."""
    log = log or (lambda s: None)
    res = Result()
    include = set(include_optional or ())
    if not mgr.addons_dir:
        res.refused = _("Kein AddOns-Ordner eingerichtet.")
        return res
    mgr.scan()
    st = status(mgr, pack)
    want = {r.ident for r in st.rows if r.state in ("missing", "fork_missing", "declined") and (not r.optional or r.ident in include)
            and (only is None or r.ident in only)}
    if approve_chosen:
        ok_ids = {r.ident for r in st.rows if r.kind == "addon" and (r.state == "installed" or r.ident in want)}
        approve(mgr, pack, [approval_key(a) for a in pack.addons
                            if a.ident in ok_ids and (shown is None or a.ident in set(shown))])
    for r in st.rows:   # ehrlich benennen statt still auslassen
        if r.state == "browser" and not r.optional and (only is None or r.ident in only):
            msg = _("Nur bei CurseForge. Gleichwertig und ohne Schlüssel: {other}.").format(other=r.other_name) \
                if r.other_name else _("Nur bei CurseForge. Bitte dort im Browser laden.")
            res.items.append(ResultItem("addon", r.ident, r.name, "skipped", msg))
    by_addon = {a.ident: a for a in pack.addons}
    by_aura = {a.ident: a for a in pack.auras}
    todo = [by_addon[i] for i in by_addon if i in want]
    no_fork = {r.ident for r in st.rows if r.state == "fork_missing"}
    for i in by_aura:
        if i in want and i in no_fork:        # ohne Fork gar nicht erst bei wago.io anfragen
            res.items.append(ResultItem("aura", i, by_aura[i].name or by_aura[i].wago, "skipped",
                                        _("Kein unterstütztes WeakAuras-Addon gefunden.")))
    wanted_auras = [by_aura[i] for i in by_aura if i in want and i not in no_fork]
    done = []
    if todo:
        done += _install_addons(mgr, todo, res, log, wow_ok)
    if wanted_auras:
        done += _stage_auras(mgr, wanted_auras, res, log, wago_http)
    _remember(mgr, pack, done)
    return res


def _wow_blocks(mgr, wow_ok):
    """-> Hinweistext, wenn nicht installiert werden darf (laeuft, oder nicht feststellbar ohne Bestaetigung)."""
    r = mgr.wow_running()
    if r:
        return _("WoW läuft. Bitte erst beenden, dann installieren.")
    if r is None and not wow_ok:
        return _("Ob WoW läuft, lässt sich nicht feststellen. Bitte erst bestätigen, dass es beendet ist.")
    return ""


def _install_addons(mgr, todo, res, log, wow_ok=False):
    """Wie der Abgleich zwischen Rechnern (wfa_sync._install_missing): planen, Abhaengigkeiten, Rueckfrage-Faelle
    ueberspringen, nicht bei laufendem WoW. -> [(Kennung, Name)] der danach vorhandenen Eintraege."""
    why = _wow_blocks(mgr, wow_ok)
    if why:
        for a in todo:
            res.items.append(ResultItem("addon", a.ident, a.name or a.source, "skipped", why))
        return []
    wanted = {a.source for a in todo}
    items = [dict(source=a.source, name=a.name or a.source, channel=a.channel or None) for a in todo
             if not _comes_along(mgr, a.source, wanted)]
    plans = []
    try:
        plans, errs = mgr.plan_many([(it["name"], (lambda it=it: mgr.plan_candidate(mgr.import_candidate(it), it.get("channel"))), it)
                                     for it in items])
        for name, e, it in errs:
            res.items.append(ResultItem("addon", it["source"], name, "error", str(e) or type(e).__name__))
        try:
            for d in mgr.resolve_deps(plans, cf_only=True):
                if d.cand and d.via == "cf":
                    with contextlib.suppress(Exception):
                        plans.append(mgr.plan_candidate(d.cand))
        except Exception as e:  # noqa: BLE001
            log(_("Abhängigkeiten nicht prüfbar: {error}").format(error=e))
        keep = []
        for p in plans:
            if p.needs_strong_confirm:
                res.items.append(ResultItem("addon", p.key, p.name, "skipped",
                                            _("erfordert eine Bestätigung, bitte von Hand installieren")))
            else:
                keep.append(p)
        if keep and _wow_blocks(mgr, wow_ok):
            res.items.append(ResultItem("addon", "", _("Addons"), "skipped",
                                        _("WoW wurde währenddessen gestartet, nichts installiert.")))
            keep = []
        if keep:
            for r in mgr.apply(keep):
                res.items.append(ResultItem("addon", getattr(r, "key", ""), r.name, "ok" if r.ok else "error", r.message))
    finally:
        for p in plans:
            mgr.discard(p)
    with contextlib.suppress(Exception):
        mgr.scan()
    out = []
    for a in todo:
        if addon_installed(mgr, a.source):
            out.append((a.ident, a.name or a.source))
            if not any(i.ident == a.ident for i in res.items):
                res.items.append(ResultItem("addon", a.ident, a.name or a.source, "ok"))
    return out


def _comes_along(mgr, source, wanted):
    """Datenpaket, das ohne Schluessel im Download eines ohnehin gewaehlten Addons steckt?"""
    kind, ident = source.split(":", 1)
    e = A.entry(int(ident)) if kind == "cf" and _use_alt(mgr) else None
    return bool(e and e.get("included_in") and f"cf:{e['included_in']}" in wanted)


def _stage_auras(mgr, auras, res, log, http):
    """Import-Texte holen, dauerhaft im Stash der wago-Einstellungen vormerken und fuer den Fork bereitstellen
    (Spiel: „Neu installierbar“). -> [(Kennung, Name)] der bereitgestellten."""
    errors = []
    http = http or W.default_http()
    try:
        got = W.fetch_stash([a.wago for a in auras], http, cache_dir=_cache(mgr), errors=errors)
    except Exception as e:  # noqa: BLE001
        got = {}
        errors.append(str(e))
    names = {a.wago.lower(): a for a in auras}
    for a in auras:
        if a.wago not in got:
            msg = next((e for e in errors if e.startswith(a.wago)), "") or (errors[0] if errors else _("nicht abrufbar"))
            res.items.append(ResultItem("aura", a.ident, a.name or a.wago, "error", msg))
    if not got:
        return []
    cfg = _cfg(mgr)
    try:
        stash = W.load_stash(cfg)
        for k, e in got.items():
            if names.get(k.lower()) and names[k.lower()].name:
                e["name"] = e["name"] or names[k.lower()].name
            stash[k] = e
        W.save_stash(cfg, stash)
    except OSError as e:
        for k in got:
            res.items.append(ResultItem("aura", "wa:" + k, k, "error", str(e)))
        return []
    run = None
    try:
        run = W.run(mgr, apply=True, http=http)
    except Exception as e:  # noqa: BLE001 - die Vormerkung steht, das Bereitstellen kommt beim naechsten Lauf
        log(_("WeakAuras: {text}").format(text=e))
    out = []
    for k in got:
        a = names.get(k.lower())
        ident, nm = (a.ident, a.name or got[k]["name"]) if a else ("wa:" + k, got[k]["name"])
        if run is not None and run.no_fork:
            res.items.append(ResultItem("aura", ident, nm, "skipped", _("Kein unterstütztes WeakAuras-Addon gefunden.")))
        elif run is not None and run.wrote:
            res.items.append(ResultItem("aura", ident, nm, "ok", _("bereit: im Spiel unter „Neu installierbar“")))
            out.append((ident, nm))
        else:
            res.items.append(ResultItem("aura", ident, nm, "ok", _("vorgemerkt, wird beim nächsten Update-Lauf bereitgestellt")))
            out.append((ident, nm))
    return out


# ---------------------------------------------------------------- Hintergrund

def new_builtin(mgr) -> list:
    """Starterpakete, die der Nutzer noch nie gesehen hat. Beim allerersten Mal gilt alles als gesehen (kein Hinweis)."""
    packs = starter_packs()
    data = load_state(_cfg(mgr))
    if data["seen_builtin"] is None:
        with contextlib.suppress(OSError):
            mark_builtin_seen(mgr, [p.id for p in packs])
        return []
    return [p for p in packs if p.id not in data["seen_builtin"]]


def check_subscriptions(mgr, force=False, http=None, now=None) -> list:
    """Abos abrufen (hoechstens alle 6 Stunden, force: sofort) und melden: geaenderte Listen, fehlende Pflicht-Addons,
    neue Starterpakete. Installiert nichts. Netzfehler einzelner Abos werden als Change("error") gemeldet."""
    out = []
    for sub in list_subs(mgr):
        key = sub_key(sub)
        title = sub.get("name") or key
        try:
            f = fetch_sub(mgr, sub, force=force, http=http, now=now)
        except ApiError as e:
            out.append(Change("error", title, _("{name}: {error}").format(name=title, error=e), [], key))
            continue
        if f.error:
            out.append(Change("error", title, _("{name}: {error}").format(name=title, error=f.error), [], key))
        pack = f.pack
        if pack is None:
            continue
        if f.changed:
            out.append(Change("changed", pack.name, _("Die Liste „{name}“ wurde geändert.").format(name=pack.name), [], key))
        st = status(mgr, pack)
        miss = st.missing_required
        if sub.get("mode") == "auto":
            _ok, ask = auto_installable(sub, st)
            if ask:
                out.append(Change("confirm", pack.name, ngettext(
                    "Neu in der Liste „{pack}“: {n} Eintrag. Bitte bestätigen (Pakete öffnen, „Fehlende installieren“).",
                    "Neu in der Liste „{pack}“: {n} Einträge. Bitte bestätigen (Pakete öffnen, „Fehlende installieren“).",
                    len(ask)).format(pack=pack.name, n=len(ask)), [r.name for r in ask], key))
        if miss:
            names = [r.name for r in miss]
            out.append(Change("missing", pack.name, ngettext(
                "Aus „{pack}“ fehlt noch {n} Pflicht-Eintrag.", "Aus „{pack}“ fehlen noch {n} Pflicht-Einträge.", len(names)
            ).format(pack=pack.name, n=len(names)), names, key))
    fresh = new_builtin(mgr)
    if fresh:
        out.append(Change("builtin", _("Starterpakete"), ngettext(
            "Neues Starterpaket: {names}", "Neue Starterpakete: {names}", len(fresh)
        ).format(names=", ".join(_(p.name) for p in fresh)), [p.name for p in fresh]))
    return out


def auto_installable(sub, st):
    """Pflicht-Eintraege, die ohne Rueckfrage installiert werden duerfen: vom Nutzer fuer dieses Abo schon bestaetigt
    und aus CurseForge/WoWInterface. -> (erlaubte Kennungen, [Zeilen, die erst bestaetigt werden muessen])"""
    approved = set(sub.get("approved") or [])
    ok, ask = set(), []
    for r in st.missing_required:
        if r.kind != "addon":
            continue
        if f"{r.ident}@{r.channel}" in approved and r.ident.startswith(("cf:", "wi:")):
            ok.add(r.ident)
        else:
            ask.append(r)
    return ok, ask


def auto_apply(mgr, log=None, http=None, wago_http=None) -> list:
    """Bei Abos mit „automatisch“: fehlende, schon bestaetigte Pflicht-Addons (cf:/wi:) installieren, nur wenn WoW sicher
    nicht laeuft. Neues und gh: bleibt liegen (meldet check_subscriptions). Wirft nie. Erst check_subscriptions,
    dann auto_apply. -> [(Name des Pakets, Result)]"""
    say = log or (lambda s: None)
    done = []
    try:
        subs = [s for s in list_subs(mgr) if s.get("mode") == "auto"]
        if not subs or not mgr.addons_dir or mgr.wow_running() is not False:
            return done
        for sub in subs:
            try:
                pack = cached_pack(mgr, sub) or fetch_sub(mgr, sub, http=http).pack
                if pack is None:
                    continue
                mgr.scan()
                allowed, _ask = auto_installable(sub, status(mgr, pack))
                if not allowed:
                    continue
                if mgr.wow_running() is not False:
                    break
                r = apply(mgr, pack, log=say, wago_http=wago_http, approve_chosen=False, only=allowed)
                say(_("Paket „{name}“: {text}").format(name=pack.name, text=r.summary()))
                done.append((pack.name, r))
            except Exception as e:  # noqa: BLE001 - ein Abo darf die anderen nicht aufhalten
                say(_("Paket „{name}“: {error}").format(name=sub.get("name") or sub_key(sub), error=e))
    except Exception as e:  # noqa: BLE001
        with contextlib.suppress(Exception):
            say(_("Pakete: Fehler ({error})").format(error=e))
    return done


# ---------------------------------------------------------------- Veröffentlichen

def installed_choices(mgr, pkgs) -> list:
    """Installierte Addons, die sich teilen lassen -> [{id, name, channel}] (Quelle: CurseForge/WoWInterface/GitHub)."""
    data = mgr.export_data(pkgs)
    return [dict(id=p["source"], name=p.get("name") or p["source"], channel=p.get("channel") or "")
            for p in data["packages"]]


def installed_auras(mgr) -> list:
    """Installierte WeakAuras mit wago-Adresse -> [{wago, name}]."""
    try:
        _profiles, auras = W.scan(mgr)
    except Exception:  # noqa: BLE001
        return []
    seen, out = set(), []
    for al in auras.values():
        for a in al:
            if a.slug.lower() not in seen:
                seen.add(a.slug.lower())
                out.append(dict(wago=a.slug, name=a.name))
    return out


def build_pack(mgr, name, description, author, entries, auras=()) -> str:
    """Paket-JSON aus der Auswahl: entries [{id, name, why, optional, channel?}], auras [{wago, name, why, optional}].
    Wird vor der Rueckgabe wieder gelesen, damit nie eine Datei entsteht, die der Manager selbst nicht annimmt."""
    doc = {"format": FORMAT, "id": _slug(name, "paket"), "name": str(name or "").strip(),
           "description": str(description or "").strip(), "author": str(author or "").strip(),
           "updated": time.strftime("%Y-%m-%d"), "addons": [], "weakauras": []}
    for e in entries:
        item = {"id": e.get("id") or e.get("source"), "name": e.get("name") or "", "why": e.get("why") or "",
                "optional": bool(e.get("optional"))}
        if e.get("channel") in _CHANNELS:
            item["channel"] = e["channel"]
        doc["addons"].append(item)
    for a in auras:
        wid = norm_wago(a.get("wago"))
        doc["weakauras"].append({"wago": wid or a.get("wago"), "name": a.get("name") or "", "why": a.get("why") or "",
                                 "optional": bool(a.get("optional"))})
    text = json.dumps(doc, indent=2, ensure_ascii=False) + "\n"
    parse_pack(text)
    return text
