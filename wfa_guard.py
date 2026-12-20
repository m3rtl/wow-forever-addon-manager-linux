"""Fehlerwaechter und Wartezeit fuer neue Versionen. GUI-frei.

Fehlerwaechter: Wirft ein Addon kurz nach seinem Update viele Fehler, die es davor nicht gab, schlaegt der Manager
das Zuruecksetzen auf die vorige Version vor (nie automatisch). Wartezeit: automatische Updates nehmen nur
Versionen, die schon eine Weile veroeffentlicht sind.
Zustand in <config_dir>/guard.json (atomar geschrieben, unbekannte Felder bleiben erhalten).
"""
from __future__ import annotations

import contextlib
import fcntl
import json
import os
import re
import time
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace

import wfa_bugs
from wfa_base import Result, SKIPPED, UPDATE
from wfa_i18n import _, ngettext
from wfa_toc import display_version

MAX_UPDATE_AGE_DAYS = 14    # aelter: Fehler gehen nicht mehr sicher auf das Update zurueck
MIN_ERRORS = 3              # darunter ist es eher Zufall
MAX_WAIT_HOURS = 168
PENDING_MAX_DAYS = 30       # offene Vormerkung ohne Treffer verfaellt
NOTIFIED_MAX = 50
_TS = "%Y-%m-%dT%H:%M:%S"


# ---------------------------------------------------------------- Zustand (guard.json)

def settings_path(mgr) -> Path:
    return mgr.paths.config_dir / "guard.json"


@contextlib.contextmanager
def _lock(mgr):
    """Sperre ueber alle Prozesse (GUI, Hintergrund, Unattended-Lauf); ohne schreibbaren Ordner ohne Sperre."""
    p = settings_path(mgr)
    try:
        p.parent.mkdir(parents=True, exist_ok=True)
        fh = open(p.with_name(p.name + ".lock"), "a")
    except OSError:
        yield
        return
    with fh:
        fcntl.flock(fh, fcntl.LOCK_EX)
        yield


def _read(mgr) -> dict:
    try:
        d = json.loads(settings_path(mgr).read_text("utf-8"))
    except (OSError, ValueError):
        return {}
    return d if isinstance(d, dict) else {}


def _write(mgr, s: dict) -> None:
    p = settings_path(mgr)
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_name(f"{p.name}.{os.getpid()}.{uuid.uuid4().hex[:8]}.tmp")
    try:
        with open(tmp, "w", encoding="utf-8") as f:
            f.write(json.dumps(s, indent=2, ensure_ascii=False))
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, p)
    finally:
        with contextlib.suppress(OSError):
            tmp.unlink()


def _norm(s: dict) -> dict:
    """Bekannte Felder auf ihren Typ zwingen; Unbekanntes bleibt unveraendert."""
    out = dict(s)
    out["dismissed"] = {str(k): str(v) for k, v in (s.get("dismissed") or {}).items()} \
        if isinstance(s.get("dismissed"), dict) else {}
    out["pending_skip"] = {str(k): v for k, v in s["pending_skip"].items() if isinstance(v, dict)} \
        if isinstance(s.get("pending_skip"), dict) else {}
    out["notified"] = [str(x) for x in s["notified"]] if isinstance(s.get("notified"), list) else []
    out["min_age_hours"] = _hours(s.get("min_age_hours"))
    return out


def _hours(v) -> int:
    if isinstance(v, bool):
        return 0
    try:
        return max(0, min(MAX_WAIT_HOURS, int(v)))
    except (TypeError, ValueError, OverflowError):
        return 0


def load_settings(mgr) -> dict:
    return _norm(_read(mgr))


def update_settings(mgr, fn) -> dict:
    """Lesen, fn(dict) aendern lassen, atomar zurueckschreiben. Gibt den neuen Stand zurueck."""
    with _lock(mgr):
        s = _norm(_read(mgr))
        fn(s)
        s = _norm(s)
        try:
            _write(mgr, s)
        except OSError as e:
            mgr.log(_("Einstellung konnte nicht gespeichert werden: {error}").format(error=e))
        return s


def min_age_hours(mgr) -> int:
    """Wartezeit in Stunden fuer automatische Updates (0 = aus)."""
    return load_settings(mgr)["min_age_hours"]


def set_min_age_hours(mgr, hours) -> int:
    h = _hours(hours)
    update_settings(mgr, lambda s: s.__setitem__("min_age_hours", h))
    return h


# ---------------------------------------------------------------- Verdachtsfaelle

@dataclass
class Suspect:
    key: str
    name: str
    folders: list
    count: int                  # Fehler seit dem Update
    update: dict                # Verlaufseintrag des Updates
    backup: str                 # Name des Backup-Satzes vor dem Update
    old: str
    new: str
    first: datetime | None
    last: datetime | None
    samples: list = field(default_factory=list)

    @property
    def update_ts(self) -> str:
        return str(self.update.get("ts") or "")

    @property
    def sig(self) -> str:
        return f"{self.key}@{self.update_ts}"


def _parse_ts(s):
    try:
        return datetime.strptime(str(s), _TS)
    except ValueError:
        return None


def _folder_map(mgr, pkgs):
    out = {}
    for p in pkgs or ():
        for f in p.folders:
            out[f] = (p.key, p.name)
    return out


def _suspect_of(mgr, g, backups, pkgs=None) -> Suspect | None:
    """Suspect fuer eine Fehlergruppe mit Update samt Backup; sonst None (ohne Schwellen zu pruefen)."""
    lu = g.last_update
    if not lu or not lu.get("backup") or lu["backup"] not in backups:
        return None
    have = set(backups[lu["backup"]].folders)
    ufolders = [f for f in (lu.get("folders") or []) if isinstance(f, str)]
    if not ufolders:
        # Alter Eintrag ohne Ordnerliste: alle Ordner des Pakets, nicht nur die mit Fehlern
        pk = next((p for p in pkgs or () if p.key == lu.get("key")), None)
        ufolders = [f for f in (pk.folders if pk else g.folders) if f in have]
    if ufolders and not (set(ufolders) & have):
        return None
    if not any((mgr.addons_dir / f).exists() for f in ufolders or g.folders):
        return None
    return Suspect(str(lu.get("key") or g.key), g.name, ufolders or list(g.folders), g.since_update, lu, lu["backup"],
                   str(lu.get("old") or ""), str(lu.get("new") or ""), g.first, g.last, list(g.samples[:1]))


def target_for(mgr, group, pkgs=None) -> Suspect | None:
    """Zuruecksetzziel fuer die Fehleranalyse: jede Gruppe, deren letztes Update noch ein Backup hat
    (ohne die Schwellen von suspects())."""
    return _suspect_of(mgr, group, {b.name: b for b in mgr.list_backups()}, pkgs)


def suspects(mgr, pkgs=None, now=None) -> list[Suspect]:
    """Addons, die seit ihrem juengsten Update auffaellig viele neue Fehler werfen und sich zuruecksetzen lassen."""
    if not mgr.addons_dir:
        return []
    now = now or datetime.now()
    if pkgs is None:
        pkgs = mgr.scan()
    errors = wfa_bugs.load_errors(mgr.wtf_dir())
    if not errors:
        return []
    groups = wfa_bugs.group_errors(errors, _folder_map(mgr, pkgs), mgr.read_history())
    backups = {b.name: b for b in mgr.list_backups()}
    done = load_settings(mgr)["dismissed"]
    out = []
    for g in groups:
        lu = g.last_update
        t = wfa_bugs._ts(lu) if lu else None
        if t is None or g.since_update < MIN_ERRORS or g.before_update != 0:
            continue
        if now - t > timedelta(days=MAX_UPDATE_AGE_DAYS):
            continue
        s = _suspect_of(mgr, g, backups, pkgs)
        if s is None or done.get(s.key) == s.update_ts:
            continue
        out.append(s)
    out.sort(key=lambda s: -s.count)
    return out


def dismiss(mgr, suspect) -> None:
    """Diesen Fall (Addon + Update) nicht mehr melden."""
    update_settings(mgr, lambda s: s["dismissed"].__setitem__(suspect.key, suspect.update_ts))


def mark_notified(mgr, found) -> list[Suspect]:
    """Merkt die Faelle als gemeldet und gibt die bisher noch nicht gemeldeten zurueck."""
    new = []

    def fn(s):
        seen = s["notified"]
        for x in found:
            if x.sig not in seen:
                seen.append(x.sig)
                new.append(x)
        del seen[:-NOTIFIED_MAX]
    update_settings(mgr, fn)
    return new


def _day(t) -> str:
    return f"{t.day}. {t.month}." if t else "?"


def summary(found) -> str | None:
    """Kurzer Text fuer die Infozeile; None, wenn nichts auffaellt."""
    found = list(found or ())
    if not found:
        return None
    if len(found) == 1:
        s = found[0]
        return _("Seit dem Update von {name} ({date}) {n} Fehler. Zurücksetzen?").format(
            name=s.name, date=_day(_parse_ts(s.update_ts)), n=s.count)
    names = ", ".join(s.name for s in found[:3]) + (_(" und {n} weitere").format(n=len(found) - 3) if len(found) > 3 else "")
    return _("Seit ihren Updates gibt es Fehler bei {names}. Ansehen?").format(names=names)


# ---------------------------------------------------------------- Zuruecksetzen

def _bad_ref(update) -> dict:
    return {"ident": update.get("ident"), "file_date": update.get("file_date") or "",
            "version": update.get("new") or ""}


def _mark_skip(mgr, suspect):
    """Merkt „fehlerhafte Version auslassen“ vor. -> Funktion zum Zuruecknehmen; None, wenn nichts gesetzt wurde
    (ein vorhandenes „Festhalten“ bleibt, es ist die strengere Wahl des Nutzers)."""
    key, upd = suspect.key, suspect.update
    old = mgr.pin(key)
    if old and old.get("mode") == "hold":
        return None
    if upd.get("ident") is not None:
        prev = mgr.cfg["pins"].get(key)
        ref = SimpleNamespace(ident=upd.get("ident"), file_date=upd.get("file_date") or "",
                              display=suspect.new, version=suspect.new)
        mgr.skip_newer(key, ref)

        def undo():
            with mgr.cfg.lock:
                if prev is None:
                    mgr.cfg["pins"].pop(key, None)
                else:
                    mgr.cfg["pins"][key] = prev
                mgr.cfg.save()
        return undo
    # Altes Verlaufsereignis ohne Kennung: die Version wird nach der naechsten Pruefung ausgelassen
    bad = _bad_ref(upd)
    update_settings(mgr, lambda s: s["pending_skip"].__setitem__(key, {"bad": bad, "ts": time.strftime(_TS)}))
    return lambda: update_settings(mgr, lambda s: s["pending_skip"].pop(key, None))


def rollback_and_skip(mgr, suspect, skip=True, log=None, wow_ok=False) -> Result:
    """Spielt das Backup des Updates fuer genau dessen Ordner zurueck und laesst die fehlerhafte Version aus.
    Nie bei laufendem WoW; wow_ok=True nur, wenn der Nutzer bei unbekanntem Zustand (Flatpak) bestaetigt hat."""
    log = log or mgr.log
    fail = lambda msg: Result(suspect.key, suspect.name, False, msg)   # noqa: E731
    running = mgr.wow_running()
    if running or (running is None and not wow_ok):
        return fail(_("WoW läuft oder ist nicht erkennbar – bitte erst beenden. Sonst überschreibt es die "
                      "Änderungen beim Beenden wieder."))
    bset = next((b for b in mgr.list_backups() if b.name == suspect.backup), None)
    if bset is None:
        return fail(_("Für dieses Update gibt es kein Backup mehr."))
    only = [f for f in suspect.folders if f in set(bset.folders)]
    if not only:
        return fail(_("Das Backup enthält die Ordner dieses Addons nicht mehr."))
    # „Auslassen“ vor dem Zurueckspielen vormerken: bricht danach etwas ab, ginge die Vormerkung sonst verloren
    undo = _mark_skip(mgr, suspect) if skip else None
    r = mgr.restore(bset, only)
    if not r.ok:
        if undo:
            undo()
        return Result(suspect.key, suspect.name, False, r.message)
    note = " " + _("Die fehlerhafte Version wird nicht mehr angeboten.") if undo else ""
    update_settings(mgr, lambda s: s["dismissed"].__setitem__(suspect.key, suspect.update_ts))
    msg = _("{name} ist wieder auf Version {old}.").format(name=suspect.name, old=suspect.old or "?") + note
    log(msg)
    return Result(suspect.key, suspect.name, True, msg, r.backup_set)


def _matches(rem, bad) -> bool:
    if bad.get("ident") is not None:
        return rem.ident == bad["ident"]
    ver = str(bad.get("version") or "")
    if not ver:
        return False
    norm = lambda x: display_version(str(x)) or str(x)   # noqa: E731
    return norm(ver) in {norm(rem.version), norm(rem.display)}


def apply_pending(mgr, pkgs, now=None) -> list[str]:
    """Wendet vorgemerktes „Auslassen“ nach einer Pruefung an. Ist die angebotene Version die fehlerhafte, wird sie
    ausgelassen; ist sie schon eine andere (neuere), verfaellt die Vormerkung. -> Schluessel der gesetzten Pins."""
    pend = load_settings(mgr)["pending_skip"]
    if not pend:
        return []
    now = now or datetime.now()
    by_key = {p.key: p for p in pkgs or ()}
    applied, drop = [], []
    for key, e in pend.items():
        t = _parse_ts(e.get("ts"))
        bad = e.get("bad") if isinstance(e.get("bad"), dict) else {}
        if t is None or now - t > timedelta(days=PENDING_MAX_DAYS) or not bad:
            drop.append(key)
            continue
        p = by_key.get(key)
        if p is None or p.remote is None or p.status not in (UPDATE, SKIPPED):
            continue
        if p.status == SKIPPED:   # schon ausgelassen (z. B. von Hand)
            drop.append(key)
        elif _matches(p.remote, bad):
            mgr.skip_newer(key, p.remote)
            p.pin = mgr.pin(key)
            p.status = SKIPPED
            applied.append(key)
            drop.append(key)
        else:
            drop.append(key)

    if drop:
        update_settings(mgr, lambda s: [s["pending_skip"].pop(k, None) for k in drop])
    return applied


# ---------------------------------------------------------------- Wartezeit (A2)

def _utc(s) -> datetime | None:
    """ISO-Datum (mit Z, Offset oder ohne; ohne gilt UTC) -> aware UTC; None bei fehlendem/unlesbarem Datum."""
    if not s or not isinstance(s, str):
        return None
    # Python 3.10 kennt nur 3 oder 6 Nachkommastellen: auf 6 normalisieren
    txt = re.sub(r"(\.\d+)", lambda m: (m.group(1) + "000000")[:7], s.strip().replace("Z", "+00:00"), count=1)
    try:
        t = datetime.fromisoformat(txt)
    except ValueError:
        return None
    return (t if t.tzinfo else t.replace(tzinfo=timezone.utc)).astimezone(timezone.utc)


def _aware(now) -> datetime:
    if now is None:
        return datetime.now(timezone.utc)
    return now if now.tzinfo else now.replace(tzinfo=timezone.utc)


def ready_at(pkg, hours) -> datetime | None:
    """Zeitpunkt (UTC), ab dem die angebotene Version fuer automatische Updates reif ist; None ohne Wartezeit
    oder ohne Datum."""
    rem = getattr(pkg, "remote", None)
    t = _utc(getattr(rem, "file_date", "")) if rem else None
    if t is None or not hours or hours <= 0:
        return None
    return t + timedelta(hours=hours)


def mature(pkg, hours, now=None) -> bool:
    """True, wenn die angebotene Version alt genug ist. Fehlt das Datum, gilt sie als reif, damit nichts
    ewig haengen bleibt."""
    at = ready_at(pkg, hours)
    return at is None or _aware(now) >= at


def split_mature(pkgs, hours, now=None):
    """-> (reif, wartend)"""
    ready, waiting = [], []
    for p in pkgs:
        (ready if mature(p, hours, now) else waiting).append(p)
    return ready, waiting


def wait_note(pkg, hours, now=None) -> str | None:
    """Anzeigetext fuer wartende Pakete („automatisch ab 21. 12., 14:00“, Ortszeit); sonst None."""
    at = ready_at(pkg, hours)
    if at is None or _aware(now) >= at:
        return None
    loc = at.astimezone()
    return _("automatisch ab {date}, {time}").format(date=f"{loc.day}. {loc.month}.", time=loc.strftime("%H:%M"))


def waiting_text(n) -> str:
    return ngettext("1 Update wartet noch (Wartezeit)", "{n} Updates warten noch (Wartezeit)", n).format(n=n)
