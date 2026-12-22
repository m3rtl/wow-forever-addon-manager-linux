"""Begleit-Addon „WFACompanion“: Manager-Seite (GUI-frei).

Der Manager richtet das kleine Addon im AddOns-Ordner ein, schreibt ihm vor dem Spielen Data.lua (Updates,
festgehaltene und verdaechtige Versionen, Hinweise) und liest nach dem Spielen dessen SavedVariables
(WFACompanionDB: Leistung, Sitzungen, Charaktere, Wuensche aus dem Spiel). Alles bleibt lokal in Dateien.
"""
from __future__ import annotations

import json
import os
import re
import shutil
import tempfile
import time
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

import wfa_i18n
from wfa_base import COMPANION_FOLDER, HELD, UPDATE, __version__
from wfa_bugs import _ci_child, parse_lua_assignments
from wfa_files import asset_path
from wfa_i18n import _, ngettext
from wfa_wago import lua_long

FOLDER = COMPANION_FOLDER
SV_FILE = "WFACompanion.lua"
SETTINGS_FILE = "companion.json"
DATA_FORMAT = 1
MAX_UPDATES, MAX_HELD, MAX_SUSPECTS, MAX_HINTS = 60, 60, 20, 10
MAX_HINT_LEN = 200
MAX_DATA_BYTES = 64 * 1024
MAX_HANDLED = 100
MAX_SV_BYTES = 32 << 20            # groesser ist keine plausible SavedVariables-Datei
REQUEST_TYPES = ("update_all", "rollback", "skip", "install", "load_outdated")
DEFAULTS = {"loginHint": True, "recordErrors": True, "recordPerf": True, "memoryMinutes": 15}
HEAVY_CPU_MS = 1.0
HEAVY_MEM_KB = 50 * 1024
MIN_SIDE = 2                       # Sitzungen je Seite fuer einen Trend
UNUSED_MIN_SESSIONS = 5
_SKIP_UNUSED = re.compile(r"^(blizzard_|lib|ace[0-9a-z]|ls:|!)", re.I)


class CompanionError(Exception):
    """Fehler mit lesbarem Text (fuer GUI und CLI)."""


# ---------------------------------------------------------------- Einstellungen

def _settings_path(mgr) -> Path:
    return Path(mgr.paths.config_dir) / SETTINGS_FILE


def _atomic_write(path: Path, text: str):
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix="." + path.name + ".", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8", errors="replace", newline="\n") as f:
            f.write(text)
        os.replace(tmp, path)
    finally:
        try:
            os.unlink(tmp)
        except OSError:
            pass


def load_settings(mgr) -> dict:
    """enabled (Standard False), handled {Anfrage-Kennung: Zeit}, offered (ISO-Zeit der Rueckfrage oder None).
    Unbekannte Felder bleiben erhalten; eine kaputte Datei zaehlt als leer."""
    try:
        raw = json.loads(_settings_path(mgr).read_text("utf-8"))
    except (OSError, ValueError):
        raw = {}
    if not isinstance(raw, dict):
        raw = {}
    out = dict(raw)
    out["enabled"] = raw.get("enabled") is True
    h = raw.get("handled")
    out["handled"] = {str(k): v for k, v in h.items() if isinstance(v, (int, float))} if isinstance(h, dict) else {}
    o = raw.get("offered")
    out["offered"] = o if isinstance(o, str) else None
    return out


def save_settings(mgr, s: dict):
    _atomic_write(_settings_path(mgr), json.dumps(s, indent=2, ensure_ascii=False, sort_keys=True) + "\n")


def update_settings(mgr, fn) -> dict:
    s = load_settings(mgr)
    fn(s)
    save_settings(mgr, s)
    return s


def enabled(mgr) -> bool:
    return load_settings(mgr)["enabled"]


def mark_offered(mgr):
    update_settings(mgr, lambda s: s.__setitem__("offered", datetime.now().strftime("%Y-%m-%dT%H:%M:%S")))


# ---------------------------------------------------------------- Versionen und Ordner

def bundled_dir() -> Path:
    return asset_path("companion") / FOLDER


def _toc_version(folder: Path) -> str | None:
    toc = _ci_child(folder, FOLDER + ".toc", False) if folder.is_dir() else None
    if not toc:
        return None
    try:
        for line in toc.read_text("utf-8", "replace").splitlines():
            m = re.match(r"\s*##\s*Version\s*:\s*(.*?)\s*$", line, re.I)
            if m:
                return m.group(1)
    except OSError:
        return None
    return None


def bundled_version() -> str | None:
    return _toc_version(bundled_dir())


def addon_folder(addons_dir) -> Path | None:
    return _ci_child(Path(addons_dir), FOLDER, True) if addons_dir else None


def installed_version(addons_dir) -> str | None:
    f = addon_folder(addons_dir)
    return _toc_version(f) if f else None


def is_installed(addons_dir) -> bool:
    return addon_folder(addons_dir) is not None


def _vkey(v: str | None) -> tuple:
    return tuple(int(x) for x in re.findall(r"\d+", v or "")) or (0,)


def _need_dir(mgr) -> Path:
    if not getattr(mgr, "addons_dir", None):
        raise CompanionError(_("Kein AddOns-Ordner eingerichtet."))
    return Path(mgr.addons_dir)


def _default_data_text() -> str:
    return "WFACompanionData = nil\n"


def _replace_folder(base: Path, name: str, src_dir: Path, keep_files=("Data.lua",)) -> Path:
    """Tauscht <base>/<name> atomar gegen src_dir (bereits fertig im selben Ordner). Das alte bleibt bis zum
    Erfolg als Sicherung liegen; schlaegt das Umbenennen fehl, wird es zurueckgelegt."""
    dest = _ci_child(base, name, True) or base / name
    old = base / ("." + name + ".old")
    shutil.rmtree(old, ignore_errors=True)
    had = dest.exists()
    try:
        if had:
            for k in keep_files:
                f = _ci_child(dest, k, False)
                if f:
                    shutil.copy2(f, src_dir / k)
            os.rename(dest, old)
        try:
            os.rename(src_dir, dest)
        except OSError:
            if had:
                os.rename(old, dest)
            raise
    finally:
        if src_dir.exists():
            shutil.rmtree(src_dir, ignore_errors=True)
    shutil.rmtree(old, ignore_errors=True)
    return dest


def install(mgr) -> Path:
    """Richtet das Begleit-Addon ein bzw. ersetzt es durch die mitgelieferte Version (atomar: erst daneben
    kopieren, dann tauschen). Data.lua und SavedVariables bleiben. Schaltet es in den Einstellungen ein."""
    base = _need_dir(mgr)
    src = bundled_dir()
    if not src.is_dir() or not bundled_version():
        raise CompanionError(_("Das Begleit-Addon ist in diesem Programm nicht enthalten."))
    base.mkdir(parents=True, exist_ok=True)
    tmp = base / ("." + FOLDER + ".new")
    shutil.rmtree(tmp, ignore_errors=True)
    try:
        shutil.copytree(src, tmp)
        if not (tmp / "Data.lua").exists():
            (tmp / "Data.lua").write_text(_default_data_text(), "utf-8")
        dest = _replace_folder(base, FOLDER, tmp)
    except OSError as e:
        shutil.rmtree(tmp, ignore_errors=True)
        raise CompanionError(_("Das Begleit-Addon konnte nicht eingerichtet werden: {error}").format(error=e)) from e
    update_settings(mgr, lambda s: s.__setitem__("enabled", True))
    return dest


def update_if_needed(mgr) -> bool:
    """Ersetzt das eingerichtete Begleit-Addon durch eine neuere mitgelieferte Version. Nur wenn der Nutzer es
    eingeschaltet hat und es installiert ist. -> True, wenn aktualisiert."""
    try:
        if not enabled(mgr) or not getattr(mgr, "addons_dir", None):
            return False
        cur, new = installed_version(mgr.addons_dir), bundled_version()
        if cur is None or new is None or _vkey(new) <= _vkey(cur):
            return False
        install(mgr)
        return True
    except (CompanionError, OSError):
        return False


def remove(mgr) -> bool:
    """Legt den Ordner in den Papierkorb des Managers (wiederherstellbar) und schaltet das Begleit-Addon aus.
    SavedVariables (WTF) bleiben. -> True, wenn ein Ordner entfernt wurde."""
    import wfa_cleanup
    base = _need_dir(mgr)
    folder = addon_folder(base)
    if folder is None:
        update_settings(mgr, lambda s: s.__setitem__("enabled", False))
        return False
    fnd = wfa_cleanup.Finding("no_toc", folder, 0, folder.name)
    res = wfa_cleanup.apply([fnd], base, Path(mgr.paths.data_dir) / "trash", legacy=str(base))
    ok = bool(res) and res[0][1]
    if not ok:
        raise CompanionError(res[0][2] if res else _("Das Begleit-Addon konnte nicht entfernt werden."))
    update_settings(mgr, lambda s: s.__setitem__("enabled", False))
    return True


# ---------------------------------------------------------------- Data.lua (Manager -> Spiel)

_CTRL = re.compile(r"[\x00-\x08\x0b-\x1f\x7f]")


def _clean(text, limit=0) -> str:
    """Einzeiliger, sicherer Text: Steuerzeichen und Zeilenumbrueche werden zu Leerzeichen."""
    t = "" if text is None else str(text)
    t = t.encode("utf-8", "replace").decode("utf-8")      # einzelne Surrogate (kaputte Namen) werden zu "?"
    t = _CTRL.sub(" ", t).replace("\n", " ").replace("\t", " ").strip()
    return t[:limit] if limit else t


def _qstr(text, limit=0) -> str:
    """Anfuehrungszeichen-String fuer Tabellenschluessel (`[[` am Anfang waere in Lua ein Langstring)."""
    return '"' + _clean(text, limit).replace("\\", "\\\\").replace('"', '\\"') + '"'


def _lstr(text, limit=0) -> str:
    return lua_long(_clean(text, limit))


def _get(o, name, default=""):
    return o.get(name, default) if isinstance(o, dict) else getattr(o, name, default)


def _entries(pkgs):
    """(updates, held) als Listen von Dicts aus den Paketen des Managers."""
    ups, held = [], []
    for p in pkgs or ():
        folders = list(p.folders or [])
        folder = folders[0] if folders else ""
        pin = p.pin if isinstance(p.pin, dict) else None
        if p.status == HELD or (pin and pin.get("mode") == "hold"):
            held.append({"name": p.name, "version": p.local_version or ""})
        elif p.status == UPDATE and not p.ignored and p.remote is not None:
            ups.append({"name": p.name, "folder": folder, "installed": p.local_version or "",
                        "available": p.remote.display or p.remote.version or ""})
    return ups, held


def _suspect_entries(suspects) -> list:
    out = []
    for s in suspects or ():
        key = _clean(_get(s, "key"), 80)
        if not key:
            continue
        try:
            count = int(_get(s, "count", 0) or 0)
        except (TypeError, ValueError):
            count = 0
        out.append({"key": key, "name": _clean(_get(s, "name"), 80), "folder": _clean(_get(s, "folder"), 80),
                    "count": count, "old": _clean(_get(s, "old"), 40), "new": _clean(_get(s, "new"), 40)})
    return out


def _render(now, lang, ups, held, susp, hints, handled, seen=None) -> str:
    def kv(d, order, nums=()):
        parts = []
        for k in order:
            v = d.get(k, "")
            parts.append(f"{k} = {int(v)}" if k in nums else f"{k} = {_lstr(v, 80)}")
        return "{ " + ", ".join(parts) + " }"

    lines = ["-- vom WoW Forever Addon-Manager erzeugt; wird beim naechsten Speichern ueberschrieben",
             "WFACompanionData = {",
             f"  format = {DATA_FORMAT},", f"  generated = {int(now)},",
             f"  manager = {_lstr(__version__, 20)},", f"  lang = {_lstr(lang, 8)},"]
    if seen is not None:
        lines.append(f"  seen = {int(seen)},")          # zuletzt gelesener canary: das Addon erkennt damit Datenverlust
    lines.append("  updates = {")
    lines += [f"    {kv(u, ('name', 'folder', 'installed', 'available'))}," for u in ups]
    lines += ["  },", "  held = {"]
    lines += [f"    {kv(h, ('name', 'version'))}," for h in held]
    lines += ["  },", "  suspects = {"]
    lines += [f"    {kv(s, ('key', 'name', 'folder', 'count', 'old', 'new'), nums=('count',))}," for s in susp]
    lines += ["  },", "  hints = {"]
    lines += [f"    {lua_long(h)}," for h in hints]
    lines += ["  },", "  handled = {"]
    lines += [f"    [{_qstr(i, 80)}] = true," for i in handled]
    d = DEFAULTS
    lines += ["  },",
              "  defaults = { loginHint = %s, recordErrors = %s, recordPerf = %s, memoryMinutes = %d }," % (
                  str(d["loginHint"]).lower(), str(d["recordErrors"]).lower(), str(d["recordPerf"]).lower(),
                  d["memoryMinutes"]),
              "}", ""]
    return "\n".join(lines)


def render_data(pkgs, suspects=(), hints=(), lang=None, handled=(), now=None, seen=None) -> str:
    """Inhalt von Data.lua. Haelt die Grenzen ein (60/60/20/10, Hinweise <= 200 Zeichen, Datei <= 64 KB); ist sie
    trotzdem zu gross, werden die Listen schrittweise gekuerzt."""
    ups, held = _entries(pkgs)
    ups, held = ups[:MAX_UPDATES], held[:MAX_HELD]
    susp = _suspect_entries(suspects)[:MAX_SUSPECTS]
    hs = [_clean(h, MAX_HINT_LEN) for h in hints or ()]
    hs = [h for h in hs if h][:MAX_HINTS]
    ids = [i for i in sorted(handled, key=str)][:MAX_HANDLED * 2]
    lang = lang or wfa_i18n.current()
    now = time.time() if now is None else now
    while True:
        text = _render(now, lang, ups, held, susp, hs, ids, seen)
        if len(text.encode("utf-8")) <= MAX_DATA_BYTES:
            return text
        for lst in (ids, held, ups, susp, hs):
            if lst:
                del lst[len(lst) // 2:]
                break
        else:
            return text


def _handled_ids(mgr) -> list:
    h = load_settings(mgr)["handled"]
    return [k for k, _t in sorted(h.items(), key=lambda kv: kv[1], reverse=True)[:MAX_HANDLED]]


def write_data(mgr, pkgs, suspects=(), hints=(), lang=None) -> Path:
    """Schreibt <AddOns>/WFACompanion/Data.lua atomar. Das Spiel liest die Datei nur beim Anmelden, deshalb ist
    das auch bei laufendem WoW unschaedlich. Wirft CompanionError, wenn das Addon nicht eingerichtet ist."""
    base = _need_dir(mgr)
    folder = addon_folder(base)
    if folder is None:
        raise CompanionError(_("Das Begleit-Addon ist nicht eingerichtet."))
    seen = None
    try:
        db = read_db(mgr.wtf_dir()) if getattr(mgr, "wtf_dir", None) else None
        seen = db.canary if db else None
    except Exception:  # noqa: BLE001 - nur eine Zugabe
        seen = None
    text = render_data(pkgs, suspects, hints, lang, handled=_handled_ids(mgr), seen=seen)
    dest = _ci_child(folder, "Data.lua", False) or folder / "Data.lua"
    try:
        _atomic_write(dest, text)
    except OSError as e:
        raise CompanionError(_("Data.lua konnte nicht geschrieben werden: {error}").format(error=e)) from e
    return dest


# ---------------------------------------------------------------- SavedVariables lesen (Spiel -> Manager)

@dataclass
class CompanionDB:
    sessions: list = field(default_factory=list)       # aelteste zuerst, je ein dict wie in der Spezifikation
    usage: dict = field(default_factory=dict)          # Ordner -> {"last", "sessions"}
    characters: dict = field(default_factory=dict)
    errors: list = field(default_factory=list)
    requests: list = field(default_factory=list)
    canary: int = 0
    lost_sv: int = 0
    build: str = ""
    settings: dict = field(default_factory=dict)
    account_banks: list = field(default_factory=list)  # Kontobank je Spielkonto (accountBank)
    files: int = 0
    complete: bool = True                               # False: eine Datei war nur teilweise lesbar


@dataclass
class AddonPerf:
    folder: str
    cpu_avg: float = 0.0
    cpu_peak: float = 0.0
    cpu_enc: float = 0.0
    over100: int = 0
    over500: int = 0
    mem_kb: float = 0.0
    mem_peak: float = 0.0
    load_ms: float = 0.0
    sessions: int = 0
    trend: float | None = None      # cpu_avg nach / vor dem letzten Update (1.8 = +80 %)
    heavy: bool = False


@dataclass
class SessionRow:
    id: str
    start: float
    stop: float | None
    reload: bool
    char: str
    realm: str
    fps_avg: float | None
    fps_min: float | None
    home: float | None
    world: float | None
    login_ms: float | None
    loading_ms: float | None
    combat_sec: float
    encounters: int
    ended: bool


@dataclass
class Request:
    id: str
    type: str
    key: str = ""
    folder: str = ""
    name: str = ""
    query: str = ""
    value: object = None
    ts: float = 0.0


def _num(v, default=0.0) -> float:
    """Zahl aus der Datei; inf, NaN und absurde Werte zaehlen als fehlend."""
    if isinstance(v, bool) or not isinstance(v, (int, float)):
        return default
    try:
        f = float(v)
    except (OverflowError, ValueError):
        return default
    return f if abs(f) <= 1e12 else default       # NaN ist nie <= 1e12


def _listify(v) -> list:
    if isinstance(v, list):
        return v
    if isinstance(v, dict):
        return [v[k] for k in sorted(k for k in v if isinstance(k, int))]
    return []


def _dicts(v) -> list:
    return [x for x in _listify(v) if isinstance(x, dict)]


def sv_files(wtf) -> list:
    """Alle SavedVariables/WFACompanion.lua der Konten (auch .lua.bak wird nicht gelesen)."""
    out = []
    root = _ci_child(Path(wtf), "Account", True) if wtf else None
    if not root:
        return out
    try:
        accounts = sorted(p for p in root.iterdir() if p.is_dir())
    except OSError:
        return out
    for acc in accounts:
        sv = _ci_child(acc, "SavedVariables", True)
        f = _ci_child(sv, SV_FILE, False) if sv else None
        if f:
            out.append(f)
    return out


def read_db(wtf) -> CompanionDB | None:
    """Fuehrt die Dateien aller Konten zusammen. Kaputte oder ungelesene Dateien werden uebersprungen bzw. so weit
    wie moeglich gelesen; None, wenn nichts Brauchbares da ist."""
    db = CompanionDB()
    seen_sessions, seen_req = set(), set()
    newest = -1.0
    for f in sv_files(wtf):
        try:
            if f.stat().st_size > MAX_SV_BYTES:
                continue
            text = f.read_bytes().decode("utf-8", "replace")
            vals, complete = parse_lua_assignments(text)
        except (OSError, ValueError):
            continue
        raw = vals.get("WFACompanionDB")
        if not isinstance(raw, dict):
            continue
        db.files += 1
        db.complete = db.complete and complete
        mtime = f.stat().st_mtime
        for s in _dicts(raw.get("sessions")):
            sid = str(s.get("id") or f"{s.get('start')}-{s.get('char')}")
            if sid in seen_sessions:
                continue
            seen_sessions.add(sid)
            db.sessions.append(s)
        use = raw.get("usage")
        for k, u in (use.items() if isinstance(use, dict) else ()):
            if isinstance(k, str) and isinstance(u, dict):
                cur = db.usage.setdefault(k, {"last": 0, "sessions": 0})
                cur["last"] = max(cur["last"], _num(u.get("last")))
                cur["sessions"] += int(_num(u.get("sessions")))
        ch = raw.get("characters")
        for k, c in (ch.items() if isinstance(ch, dict) else ()):
            if isinstance(k, str) and isinstance(c, dict):
                old = db.characters.get(k)
                if old is None or _num(c.get("last")) >= _num(old.get("last")):
                    db.characters[k] = c
        db.errors += _dicts(raw.get("errors"))
        for r in _dicts(raw.get("requests")):
            rid = str(r.get("id") or "")
            if rid and rid not in seen_req:
                seen_req.add(rid)
                db.requests.append(r)
        if isinstance(raw.get("accountBank"), dict):
            db.account_banks.append(raw["accountBank"])
        db.lost_sv += int(_num(raw.get("lostSV")))
        if mtime >= newest:                      # Stand der zuletzt gespielten Datei
            newest = mtime
            db.canary = int(_num(raw.get("canary")))
            b = raw.get("build")
            db.build = b if isinstance(b, str) else ""
            st = raw.get("settings")
            db.settings = st if isinstance(st, dict) else {}
    if not db.files:
        return None
    db.sessions.sort(key=lambda s: _num(s.get("start")))
    return db


def sv_state(db) -> str:
    """"none": keine Daten; "lost": die Datei kam leer zurueck (Fehler des Spiels, Daten gingen verloren) und
    das ist erst wenige Anmeldungen her; sonst "ok"."""
    if db is None:
        return "none"
    if db.lost_sv > 0 and db.canary <= 5:
        return "lost"
    return "ok"


def _mean(xs):
    return sum(xs) / len(xs) if xs else 0.0


def _hist_ts(e) -> float | None:
    try:
        return time.mktime(time.strptime(str(e.get("ts")), "%Y-%m-%dT%H:%M:%S"))
    except (ValueError, OverflowError, TypeError):
        return None


def _last_update_ts(history, folder) -> float | None:
    low = folder.lower()
    best = None
    for e in history or ():
        if not isinstance(e, dict) or not e.get("new"):
            continue
        if low in {str(f).lower() for f in (e.get("folders") or ())}:
            t = _hist_ts(e)
            if t is not None and (best is None or t > best):
                best = t
    return best


def _trend(sessions, folder, ts):
    before, after = [], []
    for s in sessions:
        a = s.get("addons")
        a = a.get(folder) if isinstance(a, dict) else None
        v = _num(a.get("cpuAvg"), None) if isinstance(a, dict) else None
        if v is None:
            continue
        (before if _num(s.get("start")) < ts else after).append(v)
    if len(before) < MIN_SIDE or len(after) < MIN_SIDE:
        return None
    b = _mean(before)
    return _mean(after) / b if b > 0 else None


def perf_report(db, history=None, sessions=10) -> list | None:
    """Leistung je Addon aus den letzten `sessions` Sitzungen, schwerste zuerst. None, wenn weniger als zwei
    Sitzungen mit Messwerten vorliegen (dann sagt ein Mittel zu wenig)."""
    if db is None:
        return None
    rows = [s for s in db.sessions if isinstance(s.get("addons"), dict) and s["addons"]]
    if len(rows) < 2:
        return None
    recent = rows[-sessions:]
    acc: dict[str, list] = {}
    for s in recent:
        for name, a in s["addons"].items():
            if isinstance(name, str) and isinstance(a, dict):
                acc.setdefault(name, []).append(a)
    out = []
    for name, lst in acc.items():
        p = AddonPerf(name, sessions=len(lst))
        p.cpu_avg = round(_mean([v for v in (_num(a.get("cpuAvg"), None) for a in lst) if v is not None]), 3)
        p.cpu_peak = max(_num(a.get("cpuPeak")) for a in lst)
        p.cpu_enc = round(_mean([v for v in (_num(a.get("cpuEnc"), None) for a in lst) if v is not None]), 3)
        p.over100 = sum(int(_num(a.get("over100"))) for a in lst)
        p.over500 = sum(int(_num(a.get("over500"))) for a in lst)
        p.mem_kb = _num(lst[-1].get("memKB"))
        p.mem_peak = max(max(_num(a.get("memPeakKB")), _num(a.get("memKB"))) for a in lst)
        p.load_ms = round(_mean([v for v in (_num(a.get("loadMs"), None) for a in lst) if v is not None]), 1)
        ts = _last_update_ts(history, name)
        if ts is not None:
            p.trend = _trend(rows, name, ts)
        p.heavy = p.cpu_avg >= HEAVY_CPU_MS or p.over100 > 0 or p.mem_kb >= HEAVY_MEM_KB
        out.append(p)
    out.sort(key=lambda p: (-p.cpu_avg, -p.mem_kb, p.folder.lower()))
    return out


def sessions_report(db) -> list:
    """Sitzungen, neueste zuerst. `ended` ist False bei Sitzungen ohne sauberes Ende (nach /reload gespeichert oder noch offen)."""
    if db is None:
        return []
    out = []
    for s in reversed(db.sessions):
        fps = s.get("fps") if isinstance(s.get("fps"), dict) else {}
        lat = s.get("latency") if isinstance(s.get("latency"), dict) else {}
        load = s.get("loading") if isinstance(s.get("loading"), dict) else {}
        stop = s.get("stop")
        out.append(SessionRow(
            id=str(s.get("id") or ""), start=_num(s.get("start")),
            stop=_num(stop) if isinstance(stop, (int, float)) and not isinstance(stop, bool) else None,
            reload=s.get("reload") is True, char=str(s.get("char") or ""), realm=str(s.get("realm") or ""),
            fps_avg=_num(fps.get("avg"), None), fps_min=_num(fps.get("min"), None),
            home=_num(lat.get("home"), None), world=_num(lat.get("world"), None),
            login_ms=_num(s.get("loginMs"), None), loading_ms=_num(load.get("totalMs"), None),
            combat_sec=_num(s.get("combatSec")), encounters=int(_num(s.get("encounters"))),
            ended=isinstance(stop, (int, float)) and not isinstance(stop, bool)))
    return out


def characters(src) -> list:
    """Charaktere aus den Spieldaten (fuer Starterpakete): name, realm, class, level, spec, role, last.
    `src` ist der WTF-Ordner oder eine bereits gelesene CompanionDB; zuletzt gespielte zuerst."""
    db = src if isinstance(src, CompanionDB) else read_db(src)
    if db is None:
        return []
    out = []
    for c in db.characters.values():
        out.append({"name": str(c.get("name") or ""), "realm": str(c.get("realm") or ""),
                    "class": str(c.get("class") or ""), "level": int(_num(c.get("level"))),
                    "spec": str(c.get("spec") or ""), "role": str(c.get("role") or ""),
                    "last": _num(c.get("last"))})
    out.sort(key=lambda c: -c["last"])
    return out


def unused_addons(db, installed_folders, days=30, now=None, skip=()) -> list:
    """Installierte Ordner, die in den letzten `days` Tagen in keiner Sitzung geladen waren. Nur bei mindestens
    fuenf Sitzungen mit Messwerten in dem Zeitraum (sonst fehlt die Grundlage). Bibliotheken, Blizzard-Teile
    und das Begleit-Addon selbst werden nie gemeldet; weitere (z. B. Addons, die erst bei Bedarf laden)
    ueber `skip`."""
    if db is None:
        return []
    now = time.time() if now is None else now
    since = now - days * 86400
    win = [s for s in db.sessions if _num(s.get("start")) >= since and isinstance(s.get("addons"), dict) and s["addons"]]
    if len(win) < UNUSED_MIN_SESSIONS:
        return []
    loaded = {n.lower() for s in win for n in s["addons"] if isinstance(n, str)}
    skipped = {x.lower() for x in skip} | {FOLDER.lower()}
    return sorted((f for f in installed_folders
                   if f.lower() not in loaded and f.lower() not in skipped and not _SKIP_UNUSED.match(f)),
                  key=str.lower)


# ---------------------------------------------------------------- Wuensche aus dem Spiel

def pending_requests(mgr, db) -> list:
    """Offene Wuensche (noch nicht als erledigt vermerkt), aeltere zuerst."""
    if db is None:
        return []
    done = load_settings(mgr)["handled"]
    out = []
    for r in db.requests:
        rid = str(r.get("id") or "")
        t = r.get("type")
        if not rid or rid in done or t not in REQUEST_TYPES:
            continue
        val = r.get("value")
        out.append(Request(_clean(rid, 80), t, _clean(r.get("key"), 80), _clean(r.get("folder"), 80),
                           _clean(r.get("name"), 80), _clean(r.get("query"), 120),
                           val if isinstance(val, bool) else None, _num(r.get("ts"))))
    out.sort(key=lambda r: r.ts)
    return out


def mark_handled(mgr, ids):
    """Vermerkt Anfragen als erledigt; beim naechsten write_data geht das ans Spiel (handled)."""
    ids = [str(i) for i in ids if i]
    if not ids:
        return
    now = time.time()

    def fn(s):
        s["handled"].update({i: now for i in ids})
        keep = sorted(s["handled"].items(), key=lambda kv: kv[1], reverse=True)[:MAX_HANDLED * 2]
        s["handled"] = dict(keep)
    update_settings(mgr, fn)


def request_text(r: Request) -> str:
    name = r.name or r.folder or r.key
    if r.type == "update_all":
        return _("Alle Addons aktualisieren")
    if r.type == "rollback":
        return _("{name} zurücksetzen").format(name=name)
    if r.type == "skip":
        return _("Update von {name} auslassen").format(name=name)
    if r.type == "install":
        return _("Installieren: {name}").format(name=r.query or name)
    return _("Veraltete Addons laden: {state}").format(state=_("an") if r.value else _("aus"))


# ---------------------------------------------------------------- Infozeile und CLI

def fmt_num(x, digits=1) -> str:
    s = f"{x:.{digits}f}"
    return s.replace(".", ",") if wfa_i18n.current() == "de" else s


def summary(db) -> str | None:
    """Kurze Infozeile zur letzten Sitzung, z. B. „Spiel-Daten: letzte Sitzung 20.12., 74 FPS, langsamstes Addon:
    Details (1,2 ms)“. None ohne Daten."""
    if db is None or not db.sessions:
        return None
    last = db.sessions[-1]
    try:
        date = time.strftime(_("%d.%m."), time.localtime(_num(last.get("start"))))
    except (OverflowError, OSError, ValueError):
        date = "–"
    parts = [_("letzte Sitzung {date}").format(date=date)]
    fps = last.get("fps")
    if isinstance(fps, dict) and _num(fps.get("avg")) > 0:
        parts.append(_("{n} FPS").format(n=round(_num(fps.get("avg")))))
    rep = perf_report(db)
    if rep and rep[0].cpu_avg > 0:
        parts.append(_("langsamstes Addon: {name} ({ms} ms)").format(name=rep[0].folder, ms=fmt_num(rep[0].cpu_avg)))
    return _("Spiel-Daten: {text}").format(text=", ".join(parts))


def status_lines(mgr) -> list:
    lines = []
    if not getattr(mgr, "addons_dir", None):
        return [_("Kein AddOns-Ordner eingerichtet.")]
    s = load_settings(mgr)
    cur, new = installed_version(mgr.addons_dir), bundled_version()
    lines.append(_("Begleit-Addon: {state}").format(
        state=_("eingerichtet (Version {v})").format(v=cur) if cur else _("nicht eingerichtet")))
    lines.append(_("Eingeschaltet: {state}").format(state=_("ja") if s["enabled"] else _("nein")))
    if cur and new and _vkey(new) > _vkey(cur):
        lines.append(_("Eine neuere Version ({v}) liegt bereit.").format(v=new))
    wtf = mgr.wtf_dir() if getattr(mgr, "wtf_dir", None) else None
    db = read_db(wtf) if wtf else None
    st = sv_state(db)
    if st == "none":
        lines.append(_("Noch keine Spieldaten. Sie entstehen nach dem ersten Spielen und Abmelden."))
    else:
        if st == "lost":
            lines.append(_("Achtung: Das Spiel hat die gespeicherten Daten verloren (Fehler des Spiels)."))
        text = summary(db)
        if text:
            lines.append(text)
        n = len(pending_requests(mgr, db))
        if n:
            lines.append(ngettext("{n} Wunsch aus dem Spiel wartet.", "{n} Wünsche aus dem Spiel warten.", n).format(n=n))
    return lines


def _perf_lines(db, history) -> list:
    rep = perf_report(db, history)
    if rep is None:
        return [_("Noch zu wenige Sitzungen mit Messwerten (mindestens zwei nötig).")]
    out = [f"{_('Addon'):<28} {_('CPU (ms)'):>9} {_('Spitze (ms)'):>12} {_('Speicher (MB)'):>14}  {_('Hinweis')}"]
    for p in rep[:20]:
        note = []
        if p.heavy:
            note.append(_("schwer"))
        if p.trend is not None and abs(p.trend - 1) >= 0.2:
            note.append(_("{p} % seit dem Update").format(p=f"{(p.trend - 1) * 100:+.0f}"))
        out.append(f"{p.folder[:28]:<28} {fmt_num(p.cpu_avg, 2):>9} {fmt_num(p.cpu_peak, 1):>12} "
                   f"{fmt_num(p.mem_kb / 1024, 1):>14}  {', '.join(note)}")
    return out


def cli_companion(mgr, action, out=print) -> int:
    """--companion status|install|remove|perf. Rueckgabe: 0 in Ordnung, 1 Fehler."""
    if not getattr(mgr, "addons_dir", None):
        out(_("Kein AddOns-Ordner eingerichtet."))
        return 1
    try:
        if action == "status":
            for l in status_lines(mgr):
                out(l)
            return 0
        if action == "install":
            folder = install(mgr)
            out(_("Begleit-Addon eingerichtet: {path}").format(path=folder))
            out(_("Es wirkt nach dem nächsten Spielstart."))
            return 0
        if action == "remove":
            if remove(mgr):
                out(_("Begleit-Addon entfernt (im Papierkorb des Managers wiederherstellbar). Spieldaten bleiben."))
            else:
                out(_("Das Begleit-Addon war nicht eingerichtet."))
            return 0
        if action == "perf":
            wtf = mgr.wtf_dir()
            db = read_db(wtf) if wtf else None
            if db is None:
                out(_("Noch keine Spieldaten. Sie entstehen nach dem ersten Spielen und Abmelden."))
                return 1
            hist = mgr.read_history() if hasattr(mgr, "read_history") else []
            for l in _perf_lines(db, hist):
                out(l)
            return 0
    except CompanionError as e:
        out(str(e))
        return 1
    except Exception as e:  # noqa: BLE001
        out(_("Unerwarteter Fehler: {error}").format(error=e))
        return 1
    out(_("Unbekannte Aktion: {action}").format(action=action))
    return 1
