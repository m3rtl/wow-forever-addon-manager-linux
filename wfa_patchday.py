"""Patch-Uebersicht: welche Addons passen zur neuen Spielversion, welche nicht, und vorlaeufiges Abschalten. GUI-frei."""
from __future__ import annotations

import contextlib
import fcntl
import json
import os
import re
import shutil
import tempfile
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

import wfa_chars
from wfa_base import Package, Result, UPDATE
from wfa_i18n import _, ngettext
from wfa_toc import forever_toc

# Ob Forever die Einstellung checkAddonVersion noch beachtet, ist nicht belegt; die GUI zeigt den Schalter nur bei True.
LOAD_OUTDATED_SUPPORTED = True

OK, OUTDATED, NONE = "ok", "veraltet", "nein"   # Werte aus wfa_toc.forever_toc
STORE_NAME = "patchday.json"
CVAR = "checkAddonVersion"
_CVAR_LINE = re.compile(r'^\s*SET\s+' + CVAR + r'\s+"?([^"\s]*)"?\s*$', re.I)


@dataclass
class PatchItem:
    pkg: Package
    folders: list = field(default_factory=list)   # betroffene (veraltete) Ordner des Pakets


@dataclass
class PatchReport:
    old: str | None = None        # vorherige Spielversion (None: kein Wechsel bekannt)
    new: str | None = None        # aktuelle Spielversion
    ok: list = field(default_factory=list)          # TOC passt
    fixable: list = field(default_factory=list)     # veraltet, Update vorhanden
    outdated: list = field(default_factory=list)    # veraltet, kein Update in Sicht
    no_forever: list = field(default_factory=list)  # gar keine Forever-TOC
    unmanaged: list = field(default_factory=list)   # veraltet, ohne Quelle (nicht zugeordnet)

    @property
    def changed(self):
        return bool(self.old and self.new and self.old != self.new)

    @property
    def stale(self):
        """Alle veralteten Eintraege (mit und ohne Update)."""
        return self.fixable + self.outdated + self.unmanaged


def _folder_states(mgr, p):
    """-> {Ordner: Status} der vorhandenen Ordner des Pakets; ohne Ordner auf der Platte gilt p.forever fuer den ersten."""
    out = {}
    addons = getattr(mgr, "addons_dir", None)
    iface = getattr(mgr, "client_interface", None)
    for f in p.folders:
        d = Path(addons) / f if addons else None
        if d is not None and d.is_dir():
            out[f] = forever_toc(d, iface)[0] if iface else forever_toc(d)[0]
    if not out and p.folders:
        out[p.folders[0]] = p.forever
    return out


def _package_state(states, fallback):
    """Ein Paket ist so gut wie sein schlechtester Ordner mit Forever-Datei; Ordner ohne TOC zaehlen nicht mit."""
    vals = list(states.values())
    if OUTDATED in vals:
        return OUTDATED
    if vals and all(v == NONE for v in vals):
        return NONE
    if OK in vals:
        return OK
    return fallback


def report(mgr, pkgs) -> PatchReport:
    """Teilt die Pakete nach Spielversion ein. Jedes Paket steht genau einmal da (Bibliotheken gehoeren zum Paket)."""
    ch = getattr(mgr, "last_client_change", None)
    new = getattr(mgr, "client_version", None)
    rep = PatchReport(ch[0] if ch else None, ch[1] if ch else new)
    for p in pkgs:
        if p.ignored:
            continue
        states = _folder_states(mgr, p)
        st = _package_state(states, p.forever)
        bad = [f for f, s in states.items() if s == OUTDATED]
        if st == OK:
            rep.ok.append(PatchItem(p, []))
        elif st == OUTDATED:
            item = PatchItem(p, bad or list(p.folders))
            if p.meta.get("unassigned"):
                rep.unmanaged.append(item)
            elif p.status == UPDATE and p.remote is not None:
                rep.fixable.append(item)
            else:
                rep.outdated.append(item)
        else:
            rep.no_forever.append(PatchItem(p, []))
    return rep


def banner_text(mgr, pkgs) -> str | None:
    """Infozeile nach einem Wechsel der Spielversion; None ohne Wechsel oder wenn alles passt."""
    if not getattr(mgr, "last_client_change", None):
        return None
    rep = report(mgr, pkgs)
    n = len(rep.stale)
    if not n:
        return None
    fix = len(rep.fixable)
    if fix:
        return ngettext("Neue WoW-Version: 1 Addon ist veraltet, davon {fix} mit Update.",
                        "Neue WoW-Version: {n} Addons sind veraltet, davon {fix} mit Update.", n).format(n=n, fix=fix)
    return ngettext("Neue WoW-Version: 1 Addon ist veraltet.", "Neue WoW-Version: {n} Addons sind veraltet.", n).format(n=n)


# ---------------------------------------------------------------- Merkliste (patchday.json)

def _store_path(mgr):
    return Path(mgr.paths.config_dir) / STORE_NAME


def _load(mgr):
    try:
        data = json.loads(_store_path(mgr).read_text("utf-8"))
    except (OSError, ValueError):
        data = {}
    return data if isinstance(data, dict) else {}


def _save(mgr, data):
    path = _store_path(mgr)
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=".patchday.", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(data, f, indent=1, sort_keys=True)
        os.replace(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def _entry(data, install, create=False):
    inst = data.setdefault("installs", {}) if create else data.get("installs", {})
    if not isinstance(inst, dict):
        inst = {}
        data["installs"] = inst
    e = inst.get(install)
    if not isinstance(e, dict):
        e = {}
        if create:
            inst[install] = e
    d = e.get("disabled")
    if not isinstance(d, dict):
        d = {}
        if create:
            e["disabled"] = d
    return e, d


def remembered(mgr) -> dict:
    """Von uns abgeschaltete Ordner der aktiven Installation: Ordner -> [[Konto, Realm, Charakter], ...]."""
    if not mgr.install_id():
        return {}
    return {k: [list(c) for c in v] for k, v in _entry(_load(mgr), mgr.install_id())[1].items() if isinstance(v, list)}


# ---------------------------------------------------------------- Abschalten / Wieder einschalten

@contextlib.contextmanager
def _lock(mgr):
    """Sperre ueber alle Prozesse (GUI, Hintergrund, Unattended) fuer Lesen-Aendern-Schreiben der Merkliste."""
    p = _store_path(mgr)
    try:
        p.parent.mkdir(parents=True, exist_ok=True)
        fh = open(p.with_name(p.name + ".lock"), "a")
    except OSError:
        yield
        return
    with fh:
        fcntl.flock(fh, fcntl.LOCK_EX)
        yield


def _wow_blocked(mgr, wow_ok=False):
    """-> Grund, wenn nicht geschrieben werden darf, sonst None. wow_ok: Nutzer hat bei unbekanntem Zustand bestaetigt."""
    running = mgr.wow_running()
    if running is None and wow_ok:
        return None
    if running:
        return _("WoW läuft. Bitte zuerst beenden, sonst überschreibt es die Änderungen beim Beenden wieder.")
    if running is None:
        return _("Der Manager kann nicht sehen, ob WoW läuft. Bitte WoW beenden und es von Hand erneut versuchen.")
    return None


def _backup_dir(mgr):
    # Gleiche Ablage wie die Charakter-Ansicht: eine Sicherung je AddOns.txt pro Installation
    return Path(mgr.paths.data_dir) / "addons_txt_backups"


def _folders_of(items):
    out = []
    for it in items or []:
        fs = [it] if isinstance(it, str) else (it.folders or getattr(getattr(it, "pkg", None), "folders", []))
        for f in fs:
            if f not in out:
                out.append(f)
    return out


def _char_key(c):
    return [c.account, c.realm, c.name]


def disable_outdated(mgr, pkgs_or_folders, wow_ok=False) -> Result:
    """Schaltet die Ordner bei allen Charakteren der Installation ab und merkt sich genau, was wir geaendert haben."""
    why = _wow_blocked(mgr, wow_ok)
    if why:
        return Result("patchday", _("Veraltete Addons"), False, why)
    wtf = mgr.wtf_dir()
    chars = wfa_chars.list_characters(wtf) if wtf else []
    folders = _folders_of(pkgs_or_folders)
    if not chars:
        return Result("patchday", _("Veraltete Addons"), False,
                      _("Keine Charaktere gefunden. Melde dich einmal mit einem Charakter in WoW an."))
    if not folders:
        return Result("patchday", _("Veraltete Addons"), True, _("Nichts abzuschalten."))
    with _lock(mgr):
        return _disable_locked(mgr, chars, folders)


def _disable_locked(mgr, chars, folders):
    data = _load(mgr)
    _e, mem = _entry(data, mgr.install_id(), create=True)
    touched = set()
    try:
        for c in chars:
            states = wfa_chars.read_states(c)
            todo = [f for f in folders if wfa_chars.is_enabled(states, f)]
            if not todo:
                continue
            wfa_chars.write_states(c, {f: False for f in todo}, _backup_dir(mgr), install=mgr.install_id())
            for f in todo:   # erst nach erfolgreichem Schreiben merken
                lst = mem.setdefault(f, [])
                if _char_key(c) not in lst:
                    lst.append(_char_key(c))
            touched.update(todo)
            _save(mgr, data)
    except OSError as e:
        _save(mgr, data)
        return Result("patchday", _("Veraltete Addons"), False, str(e))
    cur = getattr(mgr, "client_version", None)
    _e["client"], _e["at"] = cur, datetime.now().isoformat(timespec="seconds")
    _save(mgr, data)
    return Result("patchday", _("Veraltete Addons"), True,
                  ngettext("1 Addon-Ordner vorübergehend abgeschaltet.", "{n} Addon-Ordner vorübergehend abgeschaltet.",
                           len(touched)).format(n=len(touched)))


def _restore(mgr, folders):
    with _lock(mgr):
        return _restore_locked(mgr, folders)


def _restore_locked(mgr, folders):
    """Schaltet die gemerkten Ordner bei den gemerkten Charakteren wieder an. -> wieder eingeschaltete Ordner."""
    data = _load(mgr)
    _e, mem = _entry(data, mgr.install_id())
    if not mem or not folders:
        return []
    wtf = mgr.wtf_dir()
    by_key = {tuple(_char_key(c)): c for c in (wfa_chars.list_characters(wtf) if wtf else [])}
    back = []
    for f in folders:
        key = next((k for k in mem if k.lower() == f.lower()), None)
        if key is None:
            continue
        for ck in mem[key]:
            c = by_key.get(tuple(ck))
            if c is not None:
                wfa_chars.write_states(c, {key: True}, _backup_dir(mgr), install=mgr.install_id())
        del mem[key]   # Charaktere, die es nicht mehr gibt, brauchen keine Merkung mehr
        back.append(key)
    if back:
        _save(mgr, data)
    return back


def reenable_ready(mgr, pkgs, wow_ok=False) -> list:
    """Schaltet gemerkte Ordner wieder an, deren Paket jetzt zur Spielversion passt. -> Liste der Ordner.
    Laeuft WoW, passiert nichts (der naechste Aufruf holt es nach)."""
    if not mgr.install_id() or _wow_blocked(mgr, wow_ok):
        return []
    mem = remembered(mgr)
    if not mem:
        return []
    ready = []
    for p in pkgs:
        states = _folder_states(mgr, p)
        for f in p.folders:
            if states.get(f) == OK and any(k.lower() == f.lower() for k in mem):
                ready.append(f)
    # Ordner, die nicht mehr existieren, loswerden statt ewig zu merken
    gone = [k for k in mem if not (mgr.addons_dir / k).is_dir()]
    try:
        back = _restore(mgr, ready + gone)
    except OSError:
        return []
    return [f for f in back if f not in gone or f in ready]


def reenable(mgr, folders=None, wow_ok=False) -> Result:
    """Alles zurueck: schaltet alle gemerkten Ordner (oder die genannten) wieder an."""
    why = _wow_blocked(mgr, wow_ok)
    if why:
        return Result("patchday", _("Veraltete Addons"), False, why)
    mem = remembered(mgr)
    want = list(mem) if folders is None else [f for f in folders if any(k.lower() == f.lower() for k in mem)]
    try:
        back = _restore(mgr, want)
    except OSError as e:
        return Result("patchday", _("Veraltete Addons"), False, str(e))
    return Result("patchday", _("Veraltete Addons"), True,
                  ngettext("1 Addon-Ordner wieder eingeschaltet.", "{n} Addon-Ordner wieder eingeschaltet.",
                           len(back)).format(n=len(back)))


# ---------------------------------------------------------------- „Veraltete Addons laden“ (WTF/Config.wtf)

def _config_path(mgr):
    wtf = mgr.wtf_dir()
    if not wtf:
        return None
    return wfa_chars._ci_child(Path(wtf), "Config.wtf", False) or Path(wtf) / "Config.wtf"


def _read_config(p):
    return p.read_bytes().decode("utf-8", errors="surrogateescape") if p.is_file() else ""


def load_outdated_state(mgr) -> bool | None:
    """True: veraltete Addons werden geladen. False: Standard (pruefen). None: keine Installation/WTF-Ordner."""
    p = _config_path(mgr)
    if p is None or not Path(mgr.wtf_dir()).is_dir():
        return None
    try:
        text = _read_config(p)
    except OSError:
        return None
    val = None
    for ln in text.splitlines():
        m = _CVAR_LINE.match(ln)
        if m:
            val = m.group(1)   # die letzte Zeile gewinnt, wie im Spiel
    return val == "0"


def set_load_outdated(mgr, on, wow_ok=False) -> Result:
    """on=True: SET checkAddonVersion "0". on=False: Zeile entfernen (Standard). Andere Zeilen/Zeilenenden bleiben."""
    name = _("Veraltete Addons laden")
    why = _wow_blocked(mgr, wow_ok)
    if why:
        return Result("patchday", name, False, why)
    p = _config_path(mgr)
    if p is None or not Path(mgr.wtf_dir()).is_dir():
        return Result("patchday", name, False, _("Kein WTF-Ordner gefunden. Starte WoW einmal."))
    try:
        text = _read_config(p)
        eol = "\r\n" if "\r\n" in text else ("\n" if "\n" in text else "\r\n")
        lines = text.splitlines(keepends=True)
        keep, first = [], None
        for ln in lines:
            if _CVAR_LINE.match(ln.rstrip("\r\n")):
                if first is None:
                    first = len(keep)
                continue
            keep.append(ln)
        if on:
            new = f'SET {CVAR} "0"'
            at = first if first is not None else len(keep)
            if at == len(keep) and keep and not keep[-1].endswith(("\n", "\r")):
                keep[-1] += eol
            keep.insert(at, new + eol)
        data = "".join(keep).encode("utf-8", errors="surrogateescape")
        if p.is_file():
            if p.read_bytes() == data:
                return Result("patchday", name, True, _("Schon so eingestellt."))
            shutil.copy2(p, p.with_name(p.name + ".wfa-bak"))
        p.parent.mkdir(parents=True, exist_ok=True)
        fd, tmp = tempfile.mkstemp(dir=p.parent, prefix=".Config.", suffix=".tmp")
        try:
            with os.fdopen(fd, "wb") as f:
                f.write(data)
            os.replace(tmp, p)
        except BaseException:
            try:
                os.unlink(tmp)
            except OSError:
                pass
            raise
    except OSError as e:
        return Result("patchday", name, False, str(e))
    return Result("patchday", name, True, _("Veraltete Addons werden geladen.") if on
                  else _("Veraltete Addons werden wieder geprüft."))
