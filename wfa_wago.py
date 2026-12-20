"""WeakAuras-Updates von wago.io fuer Forks mit Companion-Mechanismus (z. B. Musca Auras).

Der Fork liest beim Anmelden das Addon WeakAurasCompanion (Global WeakAurasCompanionData) und bietet daraus
"Update verfuegbar" an. Das Modul liest die installierten Auras (nur als Datenliteral, es wird nichts ausgefuehrt),
fragt wago.io nach neueren Versionen und schreibt den Companion-Ordner im selben Dateiformat wie die Companion-App.
GUI-frei; HTTP nur ueber wfa_http (ueber das kleine Objekt WagoHttp, damit Tests es ersetzen koennen).
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import time
import zlib
from urllib.parse import quote
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from http.client import HTTPException
from pathlib import Path

import wfa_http
from wfa_base import ApiError, UA, __version__
from wfa_bugs import _ci_child, parse_lua_assignments
from wfa_i18n import N_, _, ngettext

CHECK_URL = "https://data.wago.io/api/check/"
RAW_URL = "https://data.wago.io/api/raw/encoded?id="
CHUNK = 200            # so viele Kennungen erlaubt die Pruefung je Anfrage
WORKERS = 3            # parallele Textabrufe
MAX_STRING = 8 << 20   # Import-Texte sind klein; alles darueber ist keine Aura
BACKUPS_KEEP = 3
SETTINGS_FILE = "wago.json"
FALLBACK_INTERFACE = 16001
# Die beiden Muster des Spiels (WeakAuras.lua): zuerst "wago.io/<Slug>/<Zahl>", sonst "wago.io/<Slug>" bis zum
# Ende (Version 1). Alles andere erkennt das Spiel nicht und der Manager meldet dann auch nichts dazu.
_SLUG_VER_RE = re.compile(r"wago\.io/([^/]+)/([0-9]+)")
_SLUG_ONLY_RE = re.compile(r"wago\.io/([^/]+)\Z")


def slug_version(url):
    """(Slug, Version) wie im Spiel, sonst None."""
    m = _SLUG_VER_RE.search(url)
    if m:
        return m.group(1), int(m.group(2))
    m = _SLUG_ONLY_RE.search(url)
    return (m.group(1), 1) if m else None


# ---------------------------------------------------------------- Fork-Profile

@dataclass(frozen=True)
class ForkProfile:
    key: str            # Schluessel in WeakAurasCompanionData (Companion-Format)
    title: str          # Anzeigename
    addon: str          # Addon-Ordner
    sv_file: str        # Datei in WTF/Account/*/SavedVariables
    sv_global: str      # Variable darin
    companion: str      # Ordner des Companion-Addons
    data_global: str    # Global, das init.lua liest


# Nur Namen, die im Quelltext des Forks belegt sind (Musca Auras: Ordner/Global bleiben "WeakAuras"). EverAuras und
# M33kAuras fehlen mit Absicht: dort sind Datenvariable und Ordner nicht belegt.
PROFILES = (
    ForkProfile("WeakAuras", "Musca Auras (WeakAuras)", "WeakAuras", "WeakAuras.lua", "WeakAurasSaved",
                "WeakAurasCompanion", "WeakAurasCompanionData"),
)


@dataclass
class Profile:
    fork: ForkProfile
    addon_dir: Path
    sv_files: list          # Path je Konto
    addons_dir: Path

    @property
    def title(self):
        return self.fork.title


@dataclass
class Aura:
    name: str
    slug: str
    version: int = 1
    semver: str = ""
    ignored: bool = False       # im Spiel ("ignoreWagoUpdate") oder im Manager ausgeblendet
    skipped: str = ""           # im Spiel uebersprungene Version ("skipWagoUpdate")
    group_count: int = 1        # so viele Eintraege teilen sich diesen Slug (Konten, Kopien)
    ids: list = field(default_factory=list)


@dataclass
class Update:
    aura: Aura
    status: str = "unchecked"   # unchecked | current | newer | ignored | skipped | missing | error
    wago_id: str = ""
    name: str = ""
    author: str = ""
    version: int = 0
    semver: str = ""
    changelog: str = ""
    encoded: str = ""
    error: str = ""

    @property
    def newer(self):
        return self.status == "newer"


@dataclass
class RunResult:
    profiles: list = field(default_factory=list)
    updates: list = field(default_factory=list)
    newer: int = 0
    written: int = 0
    wrote: bool = False
    errors: list = field(default_factory=list)

    @property
    def no_fork(self):
        return not self.profiles


# ---------------------------------------------------------------- Netz

class WagoHttp:
    """Die beiden Aufrufe, die das Modul braucht. Tests ersetzen das Objekt."""

    def post_json(self, url, body):
        try:
            return wfa_http.http_json(url, body=body)
        except (OSError, HTTPException, zlib.error) as e:
            raise ApiError(str(e) or e.__class__.__name__, "net") from e

    def get_text(self, url):
        # Auch das Lesen kann scheitern (Timeout, abgebrochene Antwort); das darf nur diese eine Aura treffen
        try:
            with wfa_http._open(url, {"Accept": "text/plain"}, timeout=30) as r:
                raw = r.read(MAX_STRING + 1)
        except (OSError, HTTPException, zlib.error) as e:
            raise ApiError(str(e) or e.__class__.__name__, "net") from e
        if len(raw) > MAX_STRING:
            raise ApiError(_("Ungültige Antwort (kein JSON)"), "other")
        return raw.decode("utf-8", "replace")


def default_http():
    return WagoHttp()


# ---------------------------------------------------------------- Einstellungen

def _settings_path(config_dir):
    return Path(config_dir) / SETTINGS_FILE


def load_settings(config_dir) -> dict:
    out = {"auto_apply": False, "ignored": []}
    try:
        data = json.loads(_settings_path(config_dir).read_text("utf-8"))
    except (OSError, ValueError):
        return out
    if isinstance(data, dict):
        out["auto_apply"] = bool(data.get("auto_apply"))
        ign = data.get("ignored")
        out["ignored"] = sorted({s for s in ign if isinstance(s, str)}) if isinstance(ign, list) else []
    return out


def _atomic_write(path: Path, text: str):
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    try:
        with open(tmp, "w", encoding="utf-8", newline="\n") as f:
            f.write(text)
        os.replace(tmp, path)
    finally:
        try:
            tmp.unlink()
        except OSError:
            pass


def _raw_settings(config_dir) -> dict:
    try:
        data = json.loads(_settings_path(config_dir).read_text("utf-8"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def save_settings(config_dir, settings: dict):
    # Felder, die andere Teile in dieselbe Datei legen (Stash, kuenftige), bleiben erhalten
    data = {k: v for k, v in _raw_settings(config_dir).items() if k not in ("auto_apply", "ignored")}
    data["auto_apply"] = bool(settings.get("auto_apply"))
    data["ignored"] = sorted(set(settings.get("ignored") or []))
    _atomic_write(_settings_path(config_dir), json.dumps(data, indent=2, ensure_ascii=False) + "\n")


# -- Stash: Auras, die der Fork im Spiel unter "Neu installierbar" anbieten soll (z. B. aus Addon-Paketen)

def load_stash(config_dir) -> dict:
    """{Kennung: {name, author, encoded, version, semver, aliases}}; unbrauchbare Eintraege werden verworfen."""
    raw = _raw_settings(config_dir).get("stash")
    out = {}
    for key, e in (raw.items() if isinstance(raw, dict) else ()):
        if not (isinstance(key, str) and isinstance(e, dict)):
            continue
        enc = e.get("encoded")
        if not (isinstance(enc, str) and enc.startswith("!")):
            continue
        al = e.get("aliases")
        out[key] = dict(name=str(e.get("name") or key), author=str(e.get("author") or ""), encoded=enc,
                        version=_int(e.get("version")), semver=str(e.get("semver") or ""),
                        aliases=[a for a in al if isinstance(a, str)] if isinstance(al, list) else [])
    return out


def save_stash(config_dir, stash: dict):
    data = _raw_settings(config_dir)
    if stash:
        data["stash"] = {k: stash[k] for k in sorted(stash)}
    else:
        data.pop("stash", None)
    data.setdefault("auto_apply", False)
    data.setdefault("ignored", [])
    _atomic_write(_settings_path(config_dir), json.dumps(data, indent=2, ensure_ascii=False) + "\n")


def stash_names(entry_key, entry) -> set:
    """Alle Schreibweisen, unter denen eine installierte Aura zu diesem Eintrag gehoeren kann (klein geschrieben)."""
    return {entry_key.lower()} | {a.lower() for a in entry.get("aliases") or []}


def prune_stash(stash: dict, installed_slugs) -> dict:
    """Stash ohne die schon installierten Auras (nichts anderes wird entfernt)."""
    have = {s.lower() for s in installed_slugs}
    return {k: e for k, e in stash.items() if not (stash_names(k, e) & have)}


def fetch_stash(wago_ids, http, cache_dir=None, errors=None) -> dict:
    """Holt Name und Import-Text zu wago-Kennungen -> Stash-Eintraege (nur die gelungenen); Fehler je Kennung in errors."""
    ids = list(dict.fromkeys(i for i in wago_ids if i))
    ups = check([Aura(i, i, 0) for i in ids], http, errors)
    for u in ups:
        if u.status == "missing":
            u.status, u.error = "error", _("bei wago.io nicht gefunden")
            if errors is not None:
                errors.append(f"{u.aura.slug}: {u.error}")
        elif u.status == "current":      # Version 0 gemeldet: kein Text abrufbar
            u.status, u.error = "error", _("Ungültige Antwort (kein JSON)")
    fetch_strings([u for u in ups if u.newer], http, cache_dir=cache_dir, errors=errors)
    out = {}
    for u in ups:
        if u.newer and u.encoded:
            out[u.aura.slug] = dict(name=u.name or u.aura.slug, author=u.author, encoded=u.encoded, version=u.version,
                                    semver=u.semver, aliases=[u.wago_id] if u.wago_id and u.wago_id != u.aura.slug else [])
    return out


# ---------------------------------------------------------------- Erkennung

def _accounts(wtf) -> list:
    root = _ci_child(Path(wtf), "Account", True) if wtf else None
    if not root:
        return []
    try:
        return sorted(p for p in root.iterdir() if p.is_dir())
    except OSError:
        return []


def detect(addons_dir, wtf) -> list:
    """Aktive Profile: Addon-Ordner vorhanden UND SavedVariables-Datei in mindestens einem Konto."""
    if not addons_dir:
        return []
    base = Path(addons_dir)
    out = []
    for fork in PROFILES:
        folder = _ci_child(base, fork.addon, True)
        if not folder:
            continue
        files = []
        for acc in _accounts(wtf):
            sv = _ci_child(acc, "SavedVariables", True)
            f = _ci_child(sv, fork.sv_file, False) if sv else None
            if f:
                files.append(f)
        if files:
            out.append(Profile(fork, folder, files, base))
    return out


# ---------------------------------------------------------------- Auras lesen

def _int(v, default=0):
    try:
        return int(float(v))
    except (TypeError, ValueError):
        return default


def parse_displays(text: str, sv_global: str) -> list:
    """Eintraege mit Wago-Adresse aus dem Text einer SavedVariables-Datei -> [(id, slug, version, semver, ignored,
    skipped)]. Untergeordnete Auras einer Gruppe zaehlen nicht, wenn die Gruppe denselben Slug hat (nur der
    Elterneintrag)."""
    values, _complete = parse_lua_assignments(text)
    saved = values.get(sv_global)
    displays = saved.get("displays") if isinstance(saved, dict) else None
    if not isinstance(displays, dict):
        return []
    slug_of = {}
    for did, d in displays.items():
        url = d.get("url") if isinstance(d, dict) else None
        m = slug_version(url) if isinstance(url, str) else None
        if m:
            slug_of[did] = m
    out = []
    for did, m in slug_of.items():
        d = displays[did]
        parent = d.get("parent")
        if isinstance(parent, str) and parent in slug_of and slug_of[parent][0] == m[0]:
            continue
        # Massstab wie im Spiel: nur die Zahl aus der URL (ohne Zahl: 1); das Feld "version" zaehlt dort nicht
        version = m[1]
        semver = d.get("semver")
        skipped = d.get("skipWagoUpdate")
        out.append((str(did), m[0], version, semver if isinstance(semver, str) else "",
                    bool(d.get("ignoreWagoUpdate")), "" if skipped in (None, False, "") else str(skipped)))
    return out


def load_auras(profile: Profile, ignored_slugs=()) -> list:
    """Alle Auras eines Profils, je Slug eine Zeile. Mehrere Eintraege (Konten, Kopien) gelten mit der niedrigsten
    Version; ignoriert ist sie nur, wenn alle Eintraege ignoriert sind. Nicht lesbare Dateien werden uebersprungen."""
    by_slug: dict = {}
    for f in profile.sv_files:
        try:
            text = Path(f).read_text("utf-8", "replace")
        except OSError:
            continue
        for did, slug, version, semver, ign, skipped in parse_displays(text, profile.fork.sv_global):
            a = by_slug.get(slug)
            if a is None:
                by_slug[slug] = Aura(did, slug, version, semver, ign, skipped, 1, [did])
                continue
            a.group_count += 1
            a.ids.append(did)
            a.ignored = a.ignored and ign
            if version < a.version:
                a.version, a.semver = version, semver
            a.skipped = a.skipped or skipped
    ignored = set(ignored_slugs)
    out = sorted(by_slug.values(), key=lambda a: (a.name.lower(), a.slug))
    for a in out:
        if a.slug in ignored:
            a.ignored = True
    return out


# ---------------------------------------------------------------- Pruefen

def _chunks(seq, n):
    for i in range(0, len(seq), n):
        yield seq[i:i + n]


def _changelog(raw) -> str:
    text = raw.get("text") if isinstance(raw, dict) else raw
    if not isinstance(text, str):
        return ""
    # Zeichen, die im Spiel als Auszeichnung stoeren: Tags in eckigen Klammern, Markdown-Zeichen am Zeilenanfang
    text = re.sub(r"\[/?[A-Za-z][^\]\n]{0,40}\]", "", text)
    text = re.sub(r"(?m)^\s{0,3}(?:#{1,6}\s+|[-*+]\s+)", "", text)
    return text.strip()[:2000]


def check(auras, http, errors=None) -> list:
    """Fragt wago.io (Bloecke zu je 200) und liefert je Aura ein Update mit Status. Eine neuere Version ohne
    Ignorieren/Ueberspringen ergibt status "newer". Blockfehler landen in errors (Liste), die Auras des Blocks
    bleiben "error"."""
    updates = {a.slug: Update(a) for a in auras}
    todo = [a.slug for a in auras if not a.ignored]
    for a in auras:
        if a.ignored:
            updates[a.slug].status = "ignored"
    for block in _chunks(todo, CHUNK):
        try:
            data = http.post_json(CHECK_URL, {"ids": block})
        except ApiError as e:
            if e.kind == "http" and e.code == 404:
                data = []   # wago kennt keine der Kennungen
            else:
                for s in block:
                    updates[s].status, updates[s].error = "error", str(e)
                if errors is not None:
                    errors.append(str(e))
                continue
        if not isinstance(data, list):
            msg = _("Ungültige Antwort (kein JSON)")
            for s in block:
                updates[s].status, updates[s].error = "error", msg
            if errors is not None:
                errors.append(msg)
            continue
        seen = set()
        for w in data:
            if not isinstance(w, dict):
                continue
            for key in (w.get("slug"), w.get("_id")):
                u = updates.get(key) if isinstance(key, str) else None
                if u is None or u.aura.slug in seen:
                    continue
                seen.add(u.aura.slug)
                u.wago_id = str(w.get("_id") or key)
                u.name = str(w.get("name") or u.aura.name)
                u.author = str(w.get("username") or "")
                u.version = _int(w.get("version"))
                u.semver = str(w.get("versionString") or "")
                if "undefined" in u.semver:
                    u.semver = ""
                u.changelog = _changelog(w.get("changelog"))
                if u.version > u.aura.version:
                    u.status = "skipped" if u.aura.skipped and u.aura.skipped == str(u.version) else "newer"
                else:
                    u.status = "current"
        for s in block:
            if s not in seen and updates[s].status == "unchecked":
                updates[s].status = "missing"
    return [updates[a.slug] for a in auras]


# ---------------------------------------------------------------- Import-Texte

def _cache_file(cache_dir, u: Update):
    safe = re.sub(r"[^A-Za-z0-9_-]", "_", u.aura.slug)[:60]
    # Der Hash trennt Slugs, die nach dem Kuerzen gleich aussaehen ("a.b" und "a_b")
    h = hashlib.sha1(u.aura.slug.encode("utf-8")).hexdigest()[:10]
    return Path(cache_dir) / "wago" / f"{safe}_{h}_{u.version}.txt"


def _cached_older(cache_dir, u: Update):
    """Hoechste zwischengespeicherte Version dieser Aura, die neuer als die installierte ist -> (Version, Text)."""
    pre = _cache_file(cache_dir, u).name.rsplit("_", 1)[0] + "_"
    best = None
    try:
        for f in (Path(cache_dir) / "wago").iterdir():
            n = f.name
            if not (n.startswith(pre) and n.endswith(".txt")) or not n[len(pre):-4].isdigit():
                continue
            v = int(n[len(pre):-4])
            if v > u.aura.version and (best is None or v > best[0]):
                text = f.read_text("utf-8").strip()
                if text.startswith("!"):
                    best = (v, text)
    except OSError:
        pass
    return best


def fetch_strings(updates, http, workers=WORKERS, cache_dir=None, errors=None):
    """Holt die Import-Texte aller neueren Auras (hoechstens `workers` gleichzeitig). Schon geholte Versionen kommen
    aus dem Cache. Fehlschlag: status "error", die Aura wird nicht bereitgestellt."""
    todo = [u for u in updates if u.newer and not u.encoded]

    def fallback(u, err):
        # Schon bereitgestelltes, noch gueltiges Update nicht verlieren: juengsten Cache-Text derselben Aura nehmen
        if cache_dir:
            best = _cached_older(cache_dir, u)
            if best:
                u.version, text = best
                return u, text, None
        return u, "", err

    def one(u):
        cf = _cache_file(cache_dir, u) if cache_dir else None
        if cf:
            try:
                text = cf.read_text("utf-8")
                if text.strip():
                    return u, text, None
            except OSError:
                pass
        try:
            text = http.get_text(RAW_URL + quote(u.wago_id, safe=""))
        except Exception as e:  # noqa: BLE001 - ein Fehler trifft nur diese Aura, nie den ganzen Lauf
            return fallback(u, str(e) or e.__class__.__name__)
        text = text.strip()
        # Import-Texte beginnen mit "!" (WeakAuras-Kennung); alles andere ist eine Fehlerseite o. ae.
        if not text or text[0] != "!" or len(text) > MAX_STRING:
            return fallback(u, _("Ungültige Antwort (kein JSON)"))
        if cf:
            try:
                _atomic_write(cf, text)
            except OSError:
                pass
        return u, text, None

    if not todo:
        return
    with ThreadPoolExecutor(max_workers=max(1, min(workers, len(todo)))) as ex:
        for u, text, err in ex.map(one, todo):
            if err:
                u.status, u.error = "error", err
                if errors is not None:
                    errors.append(f"{u.name or u.aura.name}: {err}")
            else:
                u.encoded = text


def prune_cache(cache_dir, updates):
    """Entfernt zwischengespeicherte Texte, die nicht mehr gebraucht werden (Aura aktualisiert oder weg)."""
    d = Path(cache_dir) / "wago"
    keep = {_cache_file(cache_dir, u).name for u in updates if u.newer and u.encoded}
    try:
        for f in d.iterdir():
            if f.suffix == ".txt" and f.name not in keep:
                f.unlink()
    except OSError:
        pass


# ---------------------------------------------------------------- Companion-Ordner schreiben

def lua_long(text: str) -> str:
    """Lua-Langstring [=[...]=] (wie die Companion-App); mehr Gleichheitszeichen, falls der Text `]=]` enthaelt."""
    n = 1
    while f"]{'=' * n}]" in text or text.endswith("]" + "=" * n):
        n += 1
    eq = "=" * n
    # Lua verwirft ein Zeilenende direkt nach der Klammer (\n oder \r); dafuer eines voranstellen
    # Das gleiche Zeichen voranstellen: Lua verschluckt nach der Klammer genau ein Zeilenende, und "\n\r" gilt dort
    # als ein einziges; mit einem anderen Zeichen davor ginge ein fuehrendes "\r" verloren
    lead = text[:1] if text[:1] in ("\n", "\r") else ""
    return f"[{eq}[{lead}{text}]{eq}]"


def _lua_key(slug: str) -> str:
    esc = slug.replace("\\", "\\\\").replace('"', '\\"').replace("\n", "\\n").replace("\r", "\\r")
    esc = re.sub(r"[\x00-\x1f\x7f]", lambda m: "\\%03d" % ord(m.group()), esc)
    return '["' + esc + '"]'


def data_lua(profile_key: str, data_global: str, updates, stopmotion=(), stash=None) -> str:
    """Inhalt von data.lua. Ausgegeben werden nur neuere Versionen mit vorliegendem Import-Text (sonst bote das
    Spiel ein Update an, das sich nicht einspielen laesst). stash: {Kennung: Eintrag} (siehe load_stash); der Fork
    bietet sie im Spiel unter "Neu installierbar" an (Felder wie bei den Updates, Quelle "Wago")."""
    out = ["-- file generated automatically\n", f"{data_global} = {{\n", f"  {profile_key} = {{\n", "    slugs = {\n"]
    for u in updates:
        # Nur bereitgestellte Updates: ein Eintrag mit wagoVersion, aber ohne Text zeigt das Spiel als leeres Update
        if not u.newer or not u.encoded or not u.version:
            continue
        out.append(f"      {_lua_key(u.aura.slug)} = {{\n")
        fields = [("name", u.name), ("author", u.author), ("encoded", u.encoded),
                  ("wagoVersion", str(u.version)), ("wagoSemver", u.semver), ("source", "Wago")]
        for k, v in fields:
            if v:
                out.append(f"        {k} = {lua_long(v)},\n")
        if u.changelog:
            out.append(f"        versionNote = {lua_long(u.changelog)},\n")
        out.append("      },\n")
    out.append("    },\n    stash = {\n")
    for key in sorted(stash or {}):
        e = stash[key]
        if not e.get("encoded"):
            continue
        out.append(f"      {_lua_key(key)} = {{\n")
        for k, v in (("name", e.get("name")), ("author", e.get("author")), ("encoded", e["encoded"]),
                     ("wagoVersion", str(e["version"]) if e.get("version") else ""), ("wagoSemver", e.get("semver")),
                     ("source", "Wago")):
            if v:
                out.append(f"        {k} = {lua_long(v)},\n")
        out.append("      },\n")
    out.append("    },\n    stopmotionFiles = {\n")
    for fn, title in stopmotion:
        out.append(f"      [ {lua_long(fn)} ] = {lua_long(title)},\n")
    out.append("    },\n  },\n}")
    return "".join(out)


def toc_text(interface, fork: ForkProfile) -> str:
    return (f"## Interface: {interface}\n## Title: WeakAuras Companion\n## Author: The WeakAuras Team\n"
            f"## Version: {__version__}\n"
            f"## IconTexture: Interface\\AddOns\\{fork.addon}\\Media\\Textures\\icon.blp\n"
            "## Notes: Keep your WeakAuras and Plater scripts updated!\n"
            "## X-Category: Interface Enhancements\n## DefaultState: Enabled\n## LoadOnDemand: 0\n"
            f"## OptionalDeps: {fork.addon}\n\ndata.lua\ninit.lua")


def init_lua(fork: ForkProfile) -> str:
    return f"""-- file generated automatically
local loadedFrame = CreateFrame("FRAME")
loadedFrame:RegisterEvent("ADDON_LOADED")
loadedFrame:SetScript("OnEvent", function(_, _, addonName)
  if addonName:lower() ~= "{fork.companion.lower()}" then return end
  local data = {fork.data_global} and {fork.data_global}.{fork.key}
  if data and {fork.addon} and {fork.addon}.AddCompanionData then
    {fork.addon}.AddCompanionData(data)
    local st = {fork.addon}.StopMotion
    if st and st.texture_types and data.stopmotionFiles then
      st.texture_types["WeakAuras Companion"] = st.texture_types["WeakAuras Companion"] or {{}}
      for fileName, name in pairs(data.stopmotionFiles) do
        st.texture_types["WeakAuras Companion"]["Interface\\\\AddOns\\\\{fork.companion}\\\\animations\\\\" .. fileName] = name
      end
    end
  end
end)
"""


TOC_NAMES = ("{c}.toc", "{c}-Vanilla.toc", "{c}-Mainline.toc", "{c}-Cata.toc", "{c}-Mists.toc")
_STOP_RE = re.compile(r"^(.*?)(?: GIF)?\.x\d+y\d+f\d+w\d+h\d+W\d+H\d+\.tga$")


def _stopmotion(folder: Path) -> list:
    out = []
    try:
        for f in sorted((folder / "animations").iterdir()):
            m = _STOP_RE.match(f.name)
            if m:
                out.append((f.name, m.group(1)))
    except OSError:
        pass
    return out


def backup_companion(folder: Path, cache_dir, name):
    """Sichert den vorhandenen Ordnerinhalt in den Cache (die letzten BACKUPS_KEEP bleiben)."""
    try:
        files = [f for f in folder.iterdir() if f.is_file()]
    except OSError:
        return None
    if not files:
        return None
    root = Path(cache_dir) / "wago_backup" / name
    dest = root / time.strftime("%Y%m%d-%H%M%S")
    n = 1
    while dest.exists():
        n += 1
        dest = root / (time.strftime("%Y%m%d-%H%M%S") + f"-{n}")
    dest.mkdir(parents=True)
    for f in files:
        shutil.copy2(f, dest / f.name)
    try:
        for old in sorted(p for p in root.iterdir() if p.is_dir())[:-BACKUPS_KEEP]:
            shutil.rmtree(old, ignore_errors=True)
    except OSError:
        pass
    return dest


def _stash_in_file(path: Path, fork: ForkProfile) -> dict:
    """Stash einer frueher geschriebenen data.lua (damit Aufrufer, die keinen Stash kennen, ihn nicht loeschen)."""
    try:
        values, _complete = parse_lua_assignments(path.read_text("utf-8", "replace"))
        old = values[fork.data_global][fork.key]["stash"]
    except (OSError, KeyError, TypeError):
        return {}
    out = {}
    for key, e in (old.items() if isinstance(old, dict) else ()):
        if isinstance(key, str) and isinstance(e, dict) and isinstance(e.get("encoded"), str) and e["encoded"]:
            out[key] = dict(name=str(e.get("name") or key), author=str(e.get("author") or ""), encoded=e["encoded"],
                            version=_int(e.get("wagoVersion")), semver=str(e.get("wagoSemver") or ""))
    return out


def write_companion(profile: Profile, updates, addons_dir, client_interface=None, cache_dir=None, stash=None) -> Path:
    """Schreibt <AddOns>/<Companion>/ (toc, init.lua, data.lua) atomar je Datei; data.lua zuletzt. Ein vorhandener
    Inhalt wird vorher in den Cache gesichert. stash None: der Stash der vorhandenen data.lua bleibt stehen."""
    fork = profile.fork
    base = Path(addons_dir)
    folder = _ci_child(base, fork.companion, True) or base / fork.companion
    if stash is None:
        stash = _stash_in_file(folder / "data.lua", fork)
    folder.mkdir(parents=True, exist_ok=True)
    if cache_dir:
        backup_companion(folder, cache_dir, fork.companion)
    iface = client_interface or FALLBACK_INTERFACE
    toc = toc_text(iface, fork)
    for pat in TOC_NAMES:
        _atomic_write(folder / pat.format(c=folder.name), toc)
    _atomic_write(folder / "init.lua", init_lua(fork))
    _atomic_write(folder / "data.lua", data_lua(fork.key, fork.data_global, updates, _stopmotion(folder), stash))
    return folder


# ---------------------------------------------------------------- Gesamtablauf

def _client_interface(addons_dir):
    try:
        from wfa_toc import client_interface
        return client_interface(addons_dir) or FALLBACK_INTERFACE
    except Exception:  # noqa: BLE001 - die Nummer ist nur eine Zugabe
        return FALLBACK_INTERFACE


def _paths(mgr):
    return Path(mgr.paths.config_dir), Path(mgr.paths.cache)


def scan(mgr):
    """Profile und ihre Auras ohne Netz. -> (Profile, {Profil-Schluessel: [Aura]})"""
    addons = mgr.addons_dir
    wtf = mgr.wtf_dir() if addons else None
    profiles = detect(addons, wtf)
    cfg, _cache = _paths(mgr)
    ign = load_settings(cfg)["ignored"]
    return profiles, {p.fork.key: load_auras(p, ign) for p in profiles}


def safe_to_write(updates) -> bool:
    """Ist die Pruefung selbst gescheitert (Fehler ohne Wago-Kennung), bleibt der alte Stand stehen; sonst
    verschwaenden schon bereitgestellte Updates aus data.lua."""
    return not any(u.status == "error" and not u.wago_id for u in updates)


def run(mgr, apply=True, http=None, progress=None) -> RunResult:
    """Prueft alle Profile; mit apply werden die Updates bereitgestellt. Wirft nur bei Programmfehlern; Netzfehler
    stehen in result.errors."""
    http = http or default_http()
    res = RunResult()
    say = progress or (lambda s: None)
    if not mgr.addons_dir:
        return res
    cfg, cache = _paths(mgr)
    profiles, auras = scan(mgr)
    res.profiles = profiles
    iface = _client_interface(mgr.addons_dir)
    # Stash bleibt ueber Laeufe erhalten; je Fork faellt heraus, was in DIESEM Fork installiert ist, dauerhaft nur,
    # was in allen Forks schon da ist
    stash = load_stash(cfg)
    per_fork = {}
    if profiles and stash:
        per_fork = {p.fork.key: prune_stash(stash, (a.slug for a in auras[p.fork.key])) for p in profiles}
        keep = {k: e for k, e in stash.items() if any(k in v for v in per_fork.values())}
        if apply and len(keep) != len(stash):
            try:
                save_stash(cfg, keep)
            except OSError as e:
                res.errors.append(str(e))
    for p in profiles:
        say(_("Prüfe {title} …").format(title=p.title))
        ups = check(auras[p.fork.key], http, res.errors)
        fetch_strings(ups, http, cache_dir=cache, errors=res.errors)
        res.updates.extend(ups)
        res.newer += sum(1 for u in ups if u.newer and u.encoded)
        if apply and safe_to_write(ups):
            pstash = per_fork.get(p.fork.key, stash if not per_fork else {})
            if res.newer or pstash or _ci_child(Path(mgr.addons_dir), p.fork.companion, True):
                write_companion(p, ups, mgr.addons_dir, iface, cache, pstash)
                res.wrote = True
                res.written += sum(1 for u in ups if u.newer and u.encoded)
                prune_cache(cache, ups)
    return res


def summary(res: RunResult) -> str:
    if res.no_fork:
        return _("Kein unterstütztes WeakAuras-Addon gefunden.")
    if res.errors and not res.newer:
        return _("Die Prüfung ist nicht vollständig gelungen.")
    if res.newer:
        return ngettext("{n} Update für eine Aura gefunden.", "{n} Updates für Auras gefunden.", res.newer).format(n=res.newer)
    return _("Alle Auras sind aktuell.")


# ---------------------------------------------------------------- CLI und unbeaufsichtigter Lauf

STATUS_TEXT = {"unchecked": N_("nicht geprüft"), "current": N_("aktuell"), "newer": N_("Update verfügbar"),
               "ignored": N_("ignoriert"), "skipped": N_("übersprungen"), "missing": N_("nicht auf wago.io gefunden"),
               "error": N_("Fehler")}


def cli_weakauras(mgr, apply=False) -> int:
    """Ausgabe fuer --weakauras [--apply]. Rueckgabe: 0 in Ordnung, 1 Fehler."""
    if not mgr.addons_dir:
        print(_("Kein AddOns-Ordner eingerichtet."))
        return 1
    try:
        res = run(mgr, apply=apply)
    except Exception as e:  # noqa: BLE001
        print(_("Unerwarteter Fehler: {error}").format(error=e))
        return 1
    if res.no_fork:
        print(_("Kein unterstütztes WeakAuras-Addon gefunden. Unterstützt wird zum Beispiel Musca Auras."))
        return 0
    for u in res.updates:
        if u.newer or u.status in ("error", "missing"):
            line = f"  {u.name or u.aura.name}: {_(STATUS_TEXT[u.status])}"
            if u.newer:
                line += f" ({u.aura.version} -> {u.version})"
            print(line)
    print(summary(res))
    if res.wrote:
        print(ngettext("{n} Update bereitgestellt; sie erscheint im Spiel nach /reload oder beim nächsten Anmelden.",
                       "{n} Updates bereitgestellt; sie erscheinen im Spiel nach /reload oder beim nächsten Anmelden.",
                       res.written).format(n=res.written))
    elif res.newer and not apply:
        print(_("Mit --apply werden sie bereitgestellt."))
    for e in res.errors:
        print(_("Fehler: {error}").format(error=e))
    return 1 if res.errors else 0


def run_unattended(manager, log=None):
    """Fuer den unbeaufsichtigten Lauf nach dem Addon-Update: stellt bereit, wenn es eingestellt ist. Wirft nie."""
    say = log or (lambda s: None)
    try:
        if not manager.addons_dir or not load_settings(manager.paths.config_dir)["auto_apply"]:
            return None
        res = run(manager, apply=True)
        if res.no_fork:
            return res
        say(_("WeakAuras: {text}").format(text=summary(res)))
        for e in res.errors:
            say(_("WeakAuras: {text}").format(text=e))
        return res
    except Exception as e:  # noqa: BLE001 - darf den Lauf nie stoeren
        try:
            say(_("WeakAuras: Fehler ({error})").format(error=e))
        except Exception:  # noqa: BLE001
            pass
        return None
