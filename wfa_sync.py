"""Abgleich zwischen Rechnern ueber einen gemeinsamen Ordner (Syncthing, Nextcloud, Dropbox ...). GUI-frei, ohne globalen Zustand.

Jeder Rechner legt seinen Stand als eine Datei <rechner>.wfasync (Zip) in <Ordner>/<Installation>/ ab: Addon-Liste und
SavedVariables. Eine Datei je Rechner heisst: kein Schreibkonflikt im Sync-Programm. Uebernommen wird nur auf Wunsch,
nie bei laufendem WoW, immer nach einer Sicherung, und nie wird ein Addon geloescht."""
from __future__ import annotations

import contextlib
import fcntl
import hashlib
import json
import math
import os
import re
import socket
import stat
import sys
import threading
import time
import uuid
import zipfile
import zlib
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path

import wfa_chars
from wfa_assign import export_text, parse_import
from wfa_base import ApiError, __version__
from wfa_files import installation_name
from wfa_i18n import N_, _, ngettext

FORMAT = 1
EXT = ".wfasync"
MANIFEST, ADDONS_TXT, SV_PREFIX = "manifest.json", "addons.txt", "SavedVariables"
MAX_MANIFEST = 8 * 1024 * 1024        # ein Manifest ist klein; alles darueber ist kein Stand dieses Programms
MAX_FILE = 512 * 1024 * 1024
MAX_TOTAL = 2 * 1024 * 1024 * 1024    # gegen Zip-Bomben
MTIME_TOLERANCE_S = 2                 # Dateisysteme runden Zeitstempel unterschiedlich
MTIME_FUTURE_S = 60                   # Zeiten aus fremdem Manifest werden auf jetzt + dies gekappt (falsche Uhr)
SEEN_MAX = 200
_SHA_RE = re.compile(r"^[0-9a-f]{64}$")

# Dateien, die nie abgeglichen werden: Der Server ueberschreibt sie bzw. sie gehoeren zu genau diesem Rechner.
_NEVER = {"config.wtf", "macros-cache.txt", "layout-local.txt", "cufprofiles.txt", "chat-cache.txt", "wfacompanion.lua"}

EXIT_OK, EXIT_ERROR, EXIT_SKIPPED = 0, 1, 2


class SyncError(Exception):
    """Fehler mit laienverstaendlichem Text."""


class ExportBusy(SyncError):
    """Es laeuft schon ein Export (anderer Thread oder anderes Programm auf diesem Rechner)."""


class SettingsError(SyncError):
    """sync.json ist vorhanden, aber unlesbar."""

    def __init__(self, text, why=None):
        super().__init__(text)
        self.why = why


class NameTaken(SyncError):
    """Der Dateiname dieses Rechners gehoert im Sync-Ordner einem anderen Rechner (andere ID)."""

    def __init__(self, text, state=None):
        super().__init__(text)
        self.state = state


# ---------------------------------------------------------------- Einstellungen (<config_dir>/sync.json)

def settings_path(mgr) -> Path:
    return mgr.paths.config_dir / "sync.json"


def machine_host() -> str:
    try:
        return socket.gethostname()
    except OSError:
        return ""


def machine_default() -> str:
    try:
        name = socket.gethostname()
    except OSError:
        name = ""
    return name.strip() or "pc"


def file_stem(machine) -> str:
    """Dateiname-tauglicher Rechnername."""
    s = re.sub(r"[^\w.-]+", "_", str(machine or ""), flags=re.UNICODE).strip("._")
    return s[:60] or "pc"


_SETTING_TYPES = (("folder", str), ("machine", str), ("machine_id", str), ("auto_export", bool), ("applied", dict),
                  ("keys", dict), ("seen", dict), ("baseline", dict), ("exported", dict), ("mapping", dict))


@contextlib.contextmanager
def _settings_lock(mgr):
    """Sperre ueber alle Prozesse (GUI, Hintergrund-Thread, Unattended-Lauf), wie beim Verlauf. Ohne schreibbaren
    Konfigurationsordner laeuft es ohne Sperre weiter (dann scheitert auch das Speichern sichtbar)."""
    p = settings_path(mgr)
    try:
        p.parent.mkdir(parents=True, exist_ok=True)
        lock = open(p.with_name(p.name + ".lock"), "a")
    except OSError:
        yield
        return
    with lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        yield


def _write_locked(mgr, s) -> None:
    p = settings_path(mgr)
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_name(f"{p.name}.{os.getpid()}.{uuid.uuid4().hex[:8]}.tmp")    # eindeutig: nie zwei Schreiber in einer Datei
    try:
        with open(tmp, "w", encoding="utf-8") as f:
            f.write(json.dumps(s, indent=2, ensure_ascii=False))
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, p)
    finally:
        with contextlib.suppress(OSError):
            tmp.unlink()


def _broken_settings(mgr, why) -> SettingsError:
    """Unlesbare Datei: Kopie sichern (einmal), NICHT durch eine neue ID ersetzen - sonst ginge die Zuordnung zum
    eigenen Stand im Sync-Ordner verloren."""
    p = settings_path(mgr)
    backup = ""
    with contextlib.suppress(OSError):
        old = sorted(p.parent.glob(p.name + ".broken-*"))
        if old:
            backup = old[-1].name
        else:
            dst = p.with_name(p.name + ".broken-" + time.strftime("%Y%m%d-%H%M%S"))
            dst.write_bytes(p.read_bytes())
            backup = dst.name
    return SettingsError(_("Die Einstellungen des Abgleichs sind beschädigt (Sicherung: {backup}). "
                           "Zum Zurücksetzen die Datei {path} löschen.").format(backup=backup or "–", path=p), why)


def _load_locked(mgr) -> dict:
    out = dict(folder="", machine="", machine_id="", auto_export=False, applied={}, keys={}, seen={}, baseline={},
               exported={}, mapping={})
    try:
        raw = json.loads(settings_path(mgr).read_text("utf-8"))
        fresh = False
    except FileNotFoundError:
        raw, fresh = {}, True
    except (OSError, ValueError) as e:
        raise _broken_settings(mgr, e) from e
    if not isinstance(raw, dict):
        raise _broken_settings(mgr, "kein Objekt")
    for k, typ in _SETTING_TYPES:
        if isinstance(raw.get(k), typ):
            out[k] = raw[k]
    out["machine"] = out["machine"].strip() or machine_default()
    if not out["machine_id"].strip():
        # Die ID unterscheidet zwei Rechner mit gleichem Namen; sie muss ab jetzt stabil bleiben.
        out["machine_id"] = uuid.uuid4().hex
        with contextlib.suppress(OSError):
            _write_locked(mgr, out)
    return out


def load_settings(mgr) -> dict:
    """folder, machine, machine_id (dauerhaft, zufaellig), auto_export, keys {AddOns-Pfad: Installationsschluessel},
    applied {Installation: Kennung des uebernommenen Stands}, seen {Installation: [gesehene Kennungen]},
    baseline {Installation: [beim letzten manuellen Ablegen vorhandene fremde Kennungen]}, exported {Installation:
    Signatur}, mapping {Kennung des anderen Rechners: {Konto dort: Konto hier}}. Wirft SettingsError bei kaputter Datei."""
    with _settings_lock(mgr):
        return _load_locked(mgr)


def save_settings(mgr, s) -> None:
    with _settings_lock(mgr):
        _write_locked(mgr, s)


def update_settings(mgr, fn) -> dict:
    """Lesen, fn(s) aendern, Schreiben unter einer Sperre: gleichzeitige Aenderungen gehen nicht verloren."""
    with _settings_lock(mgr):
        s = _load_locked(mgr)
        fn(s)
        _write_locked(mgr, s)
        return s


def configured(mgr, s=None) -> bool:
    s = s or load_settings(mgr)
    return bool(s["folder"]) and Path(s["folder"]).expanduser().is_dir()


# ---------------------------------------------------------------- Installationsschluessel

def install_key(mgr, s=None) -> str:
    """Stabiler Name der Installation fuer den Unterordner: aus Anzeigename und Client-Ordner (_forever_), nicht
    aus dem Pfad (der ist je Rechner anders). Eine feste Zuordnung in den Einstellungen hat Vorrang."""
    s = s or load_settings(mgr)
    own = s["keys"].get(str(mgr.addons_dir))
    if isinstance(own, str) and own.strip():
        return file_stem(own)
    return default_key(mgr)


def default_key(mgr) -> str:
    """Vorgabeschluessel ohne Uebersteuerung."""
    name = None
    with contextlib.suppress(Exception):
        name = next((i["name"] for i in mgr.installations() if i["active"]), None)
    name = name or installation_name(mgr.addons_dir)
    flavor = Path(mgr.addons_dir).parent.parent.name.strip("_").lower()
    slug = re.sub(r"[^a-z0-9]+", "-", str(name).lower()).strip("-") or "wow"
    return f"{slug}-{flavor}" if flavor else slug


def sync_dir(mgr, s=None) -> Path:
    s = s or load_settings(mgr)
    return Path(s["folder"]).expanduser() / install_key(mgr, s)


def list_install_keys(folder) -> list[str]:
    """Unterordner im Sync-Ordner (fuer die manuelle Zuordnung, falls die Namen je Rechner abweichen)."""
    try:
        return sorted(c.name for c in Path(folder).expanduser().iterdir() if c.is_dir() and not c.name.startswith("."))
    except OSError:
        return []


# ---------------------------------------------------------------- Lokale SavedVariables

def _ci_child(parent, name):
    with contextlib.suppress(OSError):
        for c in parent.iterdir():
            if c.name.lower() == name.lower() and c.is_dir():
                return c
    return None


def _subdirs(d):
    try:
        return sorted((c for c in d.iterdir() if c.is_dir()), key=lambda c: c.name.lower())
    except OSError:
        return []


def allowed_name(name) -> bool:
    """Nur *.lua; Config.wtf, *-cache.wtf, macros-cache.txt, layout-local.txt, edit-mode-*, CUFProfiles.txt,
    chat-cache.txt, WFACompanion.lua, *.bak, *.old nie (auch dann nicht, wenn jemand sie in einen SavedVariables-Ordner legt)."""
    low = str(name).lower()
    if low in _NEVER or low.endswith(("-cache.wtf", ".bak", ".old")) or low.startswith("edit-mode-"):
        return False
    return low.endswith(".lua") and len(low) > 4


@dataclass
class LocalFile:
    account: str
    realm: str       # "" = Kontoebene
    char: str
    name: str
    path: Path

    @property
    def zip_name(self) -> str:
        mid = [self.account] + ([self.realm, self.char] if self.realm else [])
        return "/".join([SV_PREFIX] + mid + [self.name])


def local_accounts(wtf) -> list[str]:
    acc = _ci_child(Path(wtf), "Account") if wtf else None
    return [c.name for c in _subdirs(acc) if c.name.lower() != "savedvariables"] if acc else []


def local_files(wtf) -> list[LocalFile]:
    """Alle abgleichbaren SavedVariables-Dateien (Konto- und Charakterebene). Verknuepfungen werden uebersprungen."""
    out = []
    acc_root = _ci_child(Path(wtf), "Account") if wtf else None
    if not acc_root:
        return out

    def grab(d, account, realm, char):
        sv = _ci_child(d, "SavedVariables")
        with contextlib.suppress(OSError):
            for f in sorted(sv.iterdir()) if sv else ():
                if f.is_file() and not f.is_symlink() and allowed_name(f.name):
                    out.append(LocalFile(account, realm, char, f.name, f))
    for acc in _subdirs(acc_root):
        if acc.name.lower() == "savedvariables":
            continue
        grab(acc, acc.name, "", "")
        for realm in _subdirs(acc):
            if realm.name.lower() == "savedvariables":
                continue
            for char in _subdirs(realm):
                grab(char, acc.name, realm.name, char.name)
    return out


MAX_TIME = 2.0 ** 40                  # weit jenseits aller echten Dateizeiten, aber noch sicher fuer os.utime


def _num(x, default=None, lo=None, hi=None):
    """Zahl aus einem fremden Manifest oder default. Strings, bool, NaN, unendlich und Werte ausserhalb von
    [lo, hi] gelten nicht (sonst werfen Zeitfunktionen spaeter OverflowError)."""
    if isinstance(x, bool) or not isinstance(x, (int, float)) or not math.isfinite(x):
        return default
    if (lo is not None and x < lo) or (hi is not None and x > hi):
        return default
    return float(x)


def _ts(x, default=None):
    """Ablegezeit: 0 <= x <= jetzt + 1 Jahr."""
    return _num(x, default, 0, time.time() + 365 * 86400)


def _mtime(x, default=None):
    return _num(x, default, 0, MAX_TIME)


def _valid_sha(x) -> bool:
    return isinstance(x, str) and bool(_SHA_RE.match(x))


def _remote_mtime(f, fallback) -> float:
    """Zeit einer Datei aus dem Manifest, hoechstens jetzt + 60 s: eine falsche Uhr (oder 2099) darf eine Datei
    nicht fuer immer als „neuer“ erscheinen lassen."""
    n = _mtime(f.get("mtime")) if isinstance(f, dict) else None
    return min(fallback if n is None else n, time.time() + MTIME_FUTURE_S)


def _hash_file(path) -> str | None:
    h = hashlib.sha256()
    try:
        with open(path, "rb") as f:
            for chunk in iter(lambda: f.read(1 << 20), b""):
                h.update(chunk)
    except OSError:
        return None
    return h.hexdigest()


# ---------------------------------------------------------------- Ablegen

def _utc_now():
    return datetime.now(timezone.utc)


def _iso(dt) -> str:
    return dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _parse_iso(s) -> float:
    try:
        return datetime.strptime(str(s), "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc).timestamp()
    except ValueError:
        return 0.0


def fmt_ts(ts) -> str:
    """Zeitpunkt in der Ortszeit fuer Anzeigen."""
    try:
        return time.strftime(_("%d.%m.%Y %H:%M"), time.localtime(ts)) if ts else "–"
    except (OverflowError, OSError, ValueError):
        return "–"


@dataclass
class ExportResult:
    path: Path
    files: int
    addons: int
    unchanged: bool = False      # Inhalt war schon abgelegt, nichts neu geschrieben
    untransferable: list = field(default_factory=list)


def _zip_info(name, ts):
    t = time.localtime(max(ts, 315532800))      # Zip kennt nichts vor 1980
    zi = zipfile.ZipInfo(name, date_time=t[:6])
    zi.compress_type = zipfile.ZIP_DEFLATED
    zi.external_attr = (stat.S_IFREG | 0o644) << 16
    return zi


def _content_key(m):
    """Was einen Stand inhaltlich ausmacht (ohne Zeit), um unnoetiges Neuschreiben zu vermeiden."""
    return (m.get("format"), m.get("client_interface"), m.get("machine"),
            sorted((f.get("path"), f.get("sha256")) for f in m.get("files", []) if isinstance(f, dict)),
            sorted((p.get("source"), p.get("version"), p.get("channel")) for p in m.get("packages", []) if isinstance(p, dict)))


def _stream_into_zip(z, zi, src_path):
    """Datei in Bloecken ins Zip kopieren und dabei hashen (kein Komplett-Lesen in den Speicher).
    -> (Groesse, sha256) oder None, wenn die Datei nicht lesbar ist."""
    try:
        src = open(src_path, "rb")
    except OSError:
        return None
    h, n = hashlib.sha256(), 0
    with src, z.open(zi, "w") as dst:
        for chunk in iter(lambda: src.read(1 << 20), b""):
            h.update(chunk)
            dst.write(chunk)
            n += len(chunk)
    return n, h.hexdigest()


def _signature(key, machine, interface, files, packages) -> str:
    """Billige Kennung des abzulegenden Inhalts (Pfad, Groesse, mtime, Addon-Liste), ohne Dateien zu lesen."""
    raw = json.dumps([key, machine, interface, [(lf.zip_name, st.st_size, st.st_mtime_ns) for lf, st in files],
                      sorted((str(p.get("source")), str(p.get("version")), str(p.get("channel"))) for p in packages)],
                     ensure_ascii=False)
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def _remember_export(mgr, key, sig, manual):
    """Signatur merken. Nur beim manuellen Ablegen gelten die jetzt vorhandenen fremden Staende als „vor unserem
    Ablegen“: die automatische Ablage laeuft ungefragt und darf einen noch nie angezeigten Stand nicht wegwischen."""
    with contextlib.suppress(Exception):
        stamps = [stamp(x) for x in _foreign(list_states(mgr))][-SEEN_MAX:] if manual else None

        def upd(s):
            s["exported"][key] = sig
            if stamps is not None:
                s["baseline"][key] = stamps
        update_settings(mgr, upd)


_EXPORT_LOCK = threading.Lock()
PART_MAX_AGE = 3600   # eigene Reste eines abgebrochenen Exports werden nach 1 h aufgeraeumt


def export_state(mgr, folder=None, pkgs=None, auto=False) -> ExportResult:
    """Wie _export_state, aber nie zwei Exporte gleichzeitig (Thread-Lock plus Sperrdatei im config_dir, bewusst nicht
    im Sync-Ordner, damit das Sync-Programm keine Sperrdateien verteilt). Laeuft schon einer: nicht warten, ExportBusy."""
    if not _EXPORT_LOCK.acquire(blocking=False):
        raise ExportBusy(_("Es läuft bereits ein Abgleich-Export."))
    fd = None
    try:
        lock = mgr.paths.config_dir / "sync.lock"
        with contextlib.suppress(OSError):
            lock.parent.mkdir(parents=True, exist_ok=True)
            fd = os.open(lock, os.O_RDWR | os.O_CREAT, 0o600)
            try:
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except OSError as e:
                os.close(fd)
                fd = None
                raise ExportBusy(_("Es läuft bereits ein Abgleich-Export.")) from e
        return _export_state(mgr, folder, pkgs, auto)
    finally:
        if fd is not None:
            os.close(fd)   # gibt die Sperre frei
        _EXPORT_LOCK.release()


def _clean_parts(target_dir, target):
    """Eigene, alte .part-Reste (abgebrochener Export) entfernen; fremde Rechner und frische Dateien bleiben."""
    prefix = "." + target.name + "."
    with contextlib.suppress(OSError):
        for f in target_dir.iterdir():
            if f.name.startswith(prefix) and f.name.endswith(".part"):
                with contextlib.suppress(OSError):
                    if time.time() - f.stat().st_mtime > PART_MAX_AGE:
                        f.unlink()


def _export_state(mgr, folder=None, pkgs=None, auto=False) -> ExportResult:
    """Legt den Stand dieses Rechners im Sync-Ordner ab (atomar, Dateien werden gestreamt). pkgs: bereits gescannte
    Pakete (sonst wird lokal gescannt). auto: nichts schreiben, wenn der Inhalt unveraendert ist. Wirft SyncError."""
    s = load_settings(mgr)
    if folder:
        s["folder"] = str(folder)
    if not s["folder"] or not Path(s["folder"]).expanduser().is_dir():
        raise SyncError(_("Der Abgleich-Ordner ist nicht gewählt oder nicht erreichbar."))
    if not mgr.addons_dir:
        raise SyncError(_("Kein AddOns-Ordner eingerichtet."))
    wtf = mgr.wtf_dir()
    tmp = None
    try:
        if pkgs is None:
            pkgs = mgr.scan()
        data = mgr.export_data(pkgs)
        files = []
        for lf in local_files(wtf):
            with contextlib.suppress(OSError):
                st = lf.path.stat()
                if st.st_size <= MAX_FILE:
                    files.append((lf, st))
        key = install_key(mgr, s)
        target_dir = sync_dir(mgr, s)
        target = target_dir / (file_stem(s["machine"]) + EXT)
        sig = _signature(key, s["machine"], mgr.client_interface, files, data["packages"])
        n_pk = len(data["packages"])
        states = list_states(mgr, s["folder"])
        if auto and any(x.dup_id for x in states):
            raise SyncError(copied_text())
        if target.is_file() and s["exported"].get(key) == sig and any(x.own for x in states):
            _remember_export(mgr, key, sig, not auto)
            return ExportResult(target, len(files), n_pk, True, data["untransferable"])
        old = _read_manifest(target) if target.is_file() else None
        if old and old.get("machine_id") != s["machine_id"] and old.get("machine_id"):
            raise NameTaken(_("Rechnername bereits von einem anderen Rechner benutzt – bitte anderen Namen wählen "
                              "oder den Stand im Dialog „Abgleich zwischen Rechnern“ als eigenen übernehmen."),
                            next((x for x in states if x.path == target), None))
        target_dir.mkdir(parents=True, exist_ok=True)
        _clean_parts(target_dir, target)
        tmp = target_dir / "{}.{}.{}.part".format("." + target.name, os.getpid(), uuid.uuid4().hex[:8])
        now = _utc_now()
        entries = []
        with zipfile.ZipFile(tmp, "w") as z:
            for lf, st in files:
                zi = _zip_info(lf.zip_name, st.st_mtime)
                zi.file_size = st.st_size        # damit grosse Dateien als Zip64 angelegt werden
                got = _stream_into_zip(z, zi, lf.path)
                if got:
                    entries.append(dict(path=lf.zip_name, size=got[0], sha256=got[1], mtime=int(st.st_mtime)))
            chars = wfa_chars.list_characters(wtf) if wtf else []
            accounts = [dict(name=a, characters=[dict(realm=c.realm, name=c.name) for c in chars if c.account == a])
                        for a in local_accounts(wtf)]
            manifest = dict(format=FORMAT, machine=s["machine"], machine_id=s["machine_id"], host=machine_host(), export_id=uuid.uuid4().hex,
                            created=_iso(now), created_ts=int(now.timestamp()), manager=__version__,
                            client_interface=mgr.client_interface, client_version=mgr.client_version or "",
                            install=key, accounts=accounts, files=entries, packages=data["packages"],
                            untransferable=data["untransferable"])
            if old and _content_key(old) == _content_key(manifest):
                unchanged = True
            else:
                unchanged = False
                z.writestr(_zip_info(MANIFEST, now.timestamp()), json.dumps(manifest, ensure_ascii=False, indent=1))
                z.writestr(_zip_info(ADDONS_TXT, now.timestamp()), export_text(data) + "\n")
        if unchanged:        # nur mtime/Reihenfolge anders: das Sync-Programm soll nichts Neues sehen
            _remember_export(mgr, key, sig, not auto)
            return ExportResult(target, len(entries), n_pk, True, data["untransferable"])
        with open(tmp, "rb") as f:
            os.fsync(f.fileno())
        os.replace(tmp, target)       # das Sync-Programm sieht nie eine halbe Datei
        for x in states:              # nach Umbenennen: die alte Datei dieses Rechners nicht liegen lassen
            if x.old_own and x.path != target:
                with contextlib.suppress(OSError):
                    x.path.unlink()
    except OSError as e:
        raise SyncError(_("Der Stand konnte nicht abgelegt werden: {error}").format(error=e)) from e
    except ApiError as e:
        raise SyncError(str(e)) from e
    finally:
        if tmp is not None:
            with contextlib.suppress(OSError):
                tmp.unlink()
    _remember_export(mgr, key, sig, not auto)
    return ExportResult(target, len(entries), n_pk, False, data["untransferable"])


def maybe_auto_export(manager, pkgs=None):
    """Legt den Stand ab, wenn „Automatisch ablegen“ an ist. Wirft nie. -> ExportResult oder None."""
    try:
        s = load_settings(manager)
        if not (s["auto_export"] and configured(manager, s) and manager.addons_dir):
            return None
        return export_state(manager, pkgs=pkgs, auto=True)
    except ExportBusy:   # der laufende Export legt den Stand ab
        with contextlib.suppress(Exception):
            manager.log(_("Abgleich: Es läuft bereits ein Export, übersprungen."))
        return None
    except Exception as e:  # noqa: BLE001
        with contextlib.suppress(Exception):
            manager.log(_("Abgleich: Stand nicht abgelegt ({error})").format(error=e))
        return None


# ---------------------------------------------------------------- Staende lesen

@dataclass
class State:
    machine: str
    path: Path
    created_ts: float = 0.0
    manifest: dict = field(default_factory=dict)
    own: bool = False          # gleiche Rechner-ID UND gleicher Dateiname
    old_own: bool = False      # gleiche ID und Rechner, aber alter Name (nach Umbenennen): wird beim Ablegen entfernt
    dup_id: bool = False       # gleiche ID, anderer Dateiname, anderer Rechner: Einstellungen wurden wohl kopiert
    error: str = ""

    @property
    def addons(self) -> int:
        return len(self.manifest.get("packages", []))


def _manifest_of(z) -> dict | None:
    try:
        info = z.getinfo(MANIFEST)
        if info.file_size > MAX_MANIFEST:
            return None
        m = json.loads(z.read(info))
    except (KeyError, ValueError, zipfile.BadZipFile, RuntimeError, EOFError, zlib.error):
        return None
    return m if isinstance(m, dict) else None


def _read_manifest(path) -> dict | None:
    try:
        with zipfile.ZipFile(path) as z:
            return _manifest_of(z)
    except (OSError, zipfile.BadZipFile):
        return None


def copied_text() -> str:
    return _("Die Einstellungen wurden wohl von einem anderen Rechner kopiert (gleiche Rechner-ID). "
             "Bitte im Dialog „Abgleich zwischen Rechnern“ eine neue Rechner-ID erzeugen.")


def adopt_machine_id(mgr, state) -> None:
    """Fremde Datei mit dem eigenen Namen als eigene uebernehmen (Einstellungen verloren, Neuinstallation)."""
    mid = state.manifest.get("machine_id")
    if not mid or not isinstance(mid, str):
        raise SyncError(_("Dieser Stand hat keine Rechner-ID."))
    update_settings(mgr, lambda s: s.update(machine_id=mid))


def regenerate_machine_id(mgr) -> None:
    update_settings(mgr, lambda s: s.update(machine_id=uuid.uuid4().hex))


class StateList(list):
    """Liste der Staende; ignored: Dateien, deren Name nicht <rechner>.wfasync ist (Konfliktkopien der Sync-Programme)."""
    ignored: list

    def __init__(self, items=()):
        super().__init__(items)
        self.ignored = []


def _manifest_error(m) -> str:
    """Alle Zahlen und Pruefsummen eines fremden Manifests an einer Stelle pruefen. "" = in Ordnung."""
    fmt = m.get("format")
    if not isinstance(fmt, int) or isinstance(fmt, bool) or not isinstance(m.get("files", []), list) \
            or not isinstance(m.get("packages", []), list) or not isinstance(m.get("accounts", []), list):
        return _("Das ist kein Stand dieses Programms.")
    if fmt > FORMAT:
        return _("Dieser Stand hat Format {found}; dieses Programm kennt nur Format {known} – bitte aktualisieren.").format(
            found=fmt, known=FORMAT)
    if ("created_ts" in m and _ts(m["created_ts"]) is None) or \
            ("created_ts" not in m and not _parse_iso(m.get("created"))):
        return _("Der Stand ist beschädigt: ungültige Angaben.")
    for f in m.get("files", []):
        size = _num(f.get("size")) if isinstance(f, dict) else None
        if not (isinstance(f, dict) and isinstance(f.get("path"), str) and _valid_sha(f.get("sha256"))
                and size is not None and size >= 0 and _mtime(f.get("mtime")) is not None):
            return _("Der Stand ist beschädigt: ungültige Angaben.")
    return ""


def stamp(state) -> str:
    """Kennung eines Stands (Rechner-ID + Ablege-ID), unabhaengig von jeder Uhr."""
    m = state.manifest
    return "{}:{}".format(m.get("machine_id") or state.machine, m.get("export_id") or int(state.created_ts))


def list_states(mgr, folder=None) -> list[State]:
    """Alle Staende dieser Installation im Sync-Ordner, neueste zuerst. Kaputte Dateien fehlen, Konfliktkopien
    (Name nicht exakt <rechner>.wfasync) werden ignoriert und in .ignored gesammelt."""
    s = load_settings(mgr)
    if folder:
        s["folder"] = str(folder)
    out = StateList()
    if not s["folder"] or not mgr.addons_dir:
        return out
    d = sync_dir(mgr, s)
    try:
        files = sorted(p for p in d.iterdir() if p.suffix == EXT and not p.name.startswith(".") and p.is_file())
    except OSError:
        return out
    for p in files:
        m = _read_manifest(p)
        if m is None:
            continue
        name = m.get("machine") if isinstance(m.get("machine"), str) and m.get("machine").strip() else p.stem
        if p.name != file_stem(name) + EXT:
            out.ignored.append(p)
            continue
        ts = _ts(m.get("created_ts"))
        if ts is None:
            ts = _parse_iso(m.get("created"))
        same_id = bool(m.get("machine_id")) and m.get("machine_id") == s["machine_id"]
        st = State(name, p, ts, m, same_id and p.name == file_stem(s["machine"]) + EXT)
        if same_id and not st.own:
            if m.get("host") and m.get("host") == machine_host():
                st.old_own = True
            else:
                st.dup_id = True
        st.error = _manifest_error(m)
        if st.error:
            st.created_ts = 0.0
        out.append(st)
    out.sort(key=lambda x: x.created_ts, reverse=True)
    return out


def conflict_note(n) -> str:
    return ngettext("1 Konfliktkopie ignoriert", "{n} Konfliktkopien ignoriert", n).format(n=n)


def newest_foreign(states) -> State | None:
    return next((s for s in states if not s.own and not s.old_own and not s.error), None)


def _foreign(states):
    return [s for s in states if not s.own and not s.old_own and not s.error]


def mark_seen(mgr, states) -> None:
    """Fremde Staende als gesehen merken (nur Dialog und manuelles Ablegen, nie die automatische Ablage). Wirft nie."""
    def upd(s):
        key = install_key(mgr, s)
        seen = [x for x in s["seen"].get(key, []) if isinstance(x, str)]
        for st in _foreign(states):
            if stamp(st) not in seen:
                seen.append(stamp(st))
        s["seen"][key] = seen[-SEEN_MAX:]
    with contextlib.suppress(Exception):
        update_settings(mgr, upd)


def check_newer(manager) -> str | None:
    """Kurzer Hinweis fuer die Info-Zeile oder None. Wirft nie. Massgeblich ist die Kennung eines Stands (nicht die
    Uhr): neu ist, was weder gesehen noch uebernommen wurde und erst nach unserem letzten Ablegen kam."""
    try:
        s = load_settings(manager)
        if not (configured(manager, s) and manager.addons_dir):
            return None
        key = install_key(manager, s)
        known = {x for x in s["seen"].get(key, []) if isinstance(x, str)} | \
            {x for x in s["baseline"].get(key, []) if isinstance(x, str)} | {s["applied"].get(key)}
        states = list_states(manager)
        for st in states:
            if st in _foreign(states) and stamp(st) not in known:
                return _("Auf {machine} gibt es einen neueren Stand von {time}.").format(machine=st.machine, time=fmt_ts(st.created_ts))
    except Exception:  # noqa: BLE001
        return None
    return None


# ---------------------------------------------------------------- Konten abbilden

@dataclass
class AccountMap:
    mapping: dict          # Konto des anderen Rechners -> lokales Konto
    unresolved: list       # Konten ohne Zuordnung (Auswahl noetig)
    local: list            # vorhandene lokale Konten


def remote_accounts(state) -> list[str]:
    seen = []
    for a in state.manifest.get("accounts", []):
        if isinstance(a, dict) and isinstance(a.get("name"), str) and a["name"] not in seen:
            seen.append(a["name"])
    for f in state.manifest.get("files", []):
        parts = str(f.get("path", "")).split("/") if isinstance(f, dict) else []
        if len(parts) >= 3 and parts[1] not in seen:
            seen.append(parts[1])
    return seen


def _remote_key(state) -> str:
    return str(state.manifest.get("machine_id") or state.machine)


def _chosen(mgr, state, account_map) -> dict:
    """Frueher gewaehlte Zuordnung dieses Rechners, ueberlagert von der aktuellen Auswahl."""
    saved = {}
    with contextlib.suppress(SyncError):
        got = load_settings(mgr)["mapping"].get(_remote_key(state))
        if isinstance(got, dict):
            saved = {k: v for k, v in got.items() if isinstance(k, str) and isinstance(v, str)}
    return {**saved, **(account_map or {})}


def map_accounts(remote, local, chosen=None) -> AccountMap:
    """Kontoordner heissen je Rechner evtl. anders. Reihenfolge: Auswahl des Nutzers, gleicher Name, frische
    Installation ohne Konto (dann gilt der Name des anderen Rechners; das Spiel legt ihn beim ersten Anmelden ohnehin
    so an). Sonst bleibt das Konto offen: ein anderes Konto wird nie stillschweigend ueberschrieben."""
    mapping, left = {}, []
    low = {a.lower(): a for a in local}
    for r in remote:
        c = (chosen or {}).get(r)
        if c and (c in local or not local):
            mapping[r] = c
        elif r.lower() in low:
            mapping[r] = low[r.lower()]
        else:
            left.append(r)
    if left and not local:
        for r in left:
            mapping[r] = r
        left = []
    return AccountMap(mapping, left, list(local))


# ---------------------------------------------------------------- Pruefung des Zips

def _safe_part(p) -> bool:
    return bool(p) and p not in (".", "..") and len(p) <= 255 and not any(c in p for c in "/\\\x00") \
        and not any(ord(c) < 32 for c in p)


def _target_parts(name):
    """Zip-Name -> (Konto, Realm|"", Charakter|"", Datei) oder None, wenn der Name nicht erlaubt ist."""
    if "\\" in name or name.startswith("/") or re.match(r"^[A-Za-z]:", name):
        return None
    parts = name.split("/")
    if parts[0] != SV_PREFIX or len(parts) not in (3, 5) or not all(_safe_part(p) for p in parts):
        return None
    if not allowed_name(parts[-1]):
        return None
    return (parts[1], "", "", parts[2]) if len(parts) == 3 else (parts[1], parts[2], parts[3], parts[4])


def checked_entries(z: zipfile.ZipFile):
    """Prueft jeden Eintrag, bevor irgendetwas geschrieben wird. -> [(ZipInfo, (Konto, Realm, Char, Datei))].
    Ein einziger unzulaessiger Eintrag (../, absoluter Pfad, Verknuepfung, falscher Dateityp) lehnt den ganzen Stand ab."""
    out, total = [], 0
    for info in z.infolist():
        name = info.filename
        if name in (MANIFEST, ADDONS_TXT):
            continue
        if name.endswith("/") and (name.rstrip("/") == SV_PREFIX or name.startswith(SV_PREFIX + "/")) \
                and all(_safe_part(p) for p in name.rstrip("/").split("/")):
            continue
        tp = _target_parts(name)
        mode = (info.external_attr >> 16) & 0o170000
        if tp is None or info.is_dir() or mode not in (0, stat.S_IFREG) or info.flag_bits & 0x1:
            raise SyncError(_("Unzulässiger Eintrag im Stand: {name}").format(name=name[:80]))
        total += info.file_size
        if info.file_size > MAX_FILE or total > MAX_TOTAL:
            raise SyncError(_("Der Stand ist unplausibel groß."))
        out.append((info, tp))
    return out


def _check_complete(entries, state) -> None:
    """Zip-Eintraege und Manifest-Zeilen muessen genau zusammenpassen: Eintrag ohne Zeile/sha256 wuerde ungeprueft
    geschrieben, Zeile ohne Eintrag zeigte in der Vorschau etwas, das nie ankommt. Beides lehnt den ganzen Stand ab."""
    rows = {f.get("path"): f for f in state.manifest.get("files", []) if isinstance(f, dict)}
    for info, _tp in entries:
        if not _valid_sha((rows.get(info.filename) or {}).get("sha256")):
            raise SyncError(_("Der Stand ist unvollständig: Datei ohne Prüfsumme: {name}").format(name=info.filename[:80]))
    have = {info.filename for info, _tp in entries}
    for path in rows:
        if path not in have:
            raise SyncError(_("Der Stand ist unvollständig: Datei fehlt im Stand: {name}").format(name=str(path)[:80]))


def _open_checked(state):
    """Zip genau einmal oeffnen, pruefen und zurueckgeben: (ZipFile, Eintraege). Das Manifest wird aus der geoeffneten
    Datei neu gelesen: hat das Sync-Programm den Stand seit dem Auflisten ersetzt, wird nichts geschrieben."""
    try:
        z = zipfile.ZipFile(state.path)
    except (OSError, zipfile.BadZipFile) as e:
        raise SyncError(_("Der Stand ist nicht lesbar: {error}").format(error=e)) from e
    try:
        m = _manifest_of(z)
        if m is None or m.get("export_id") != state.manifest.get("export_id") \
                or m.get("created_ts") != state.manifest.get("created_ts"):
            raise SyncError(_("Der Stand hat sich inzwischen geändert – bitte neu laden."))
        entries = checked_entries(z)
        _check_complete(entries, state)
    except BaseException:
        z.close()
        raise
    return z, entries


def _local_rel(tp, local_account) -> Path:
    account, realm, char, fname = tp
    if realm:
        return Path("Account") / local_account / realm / char / "SavedVariables" / fname
    return Path("Account") / local_account / "SavedVariables" / fname


# ---------------------------------------------------------------- Vergleich

@dataclass
class Diff:
    machine: str = ""
    created_ts: float = 0.0
    missing: list = field(default_factory=list)     # Addons nur dort (werden installiert)
    extra: list = field(default_factory=list)       # Addons nur hier (nur Anzeige, nie geloescht)
    changed: list = field(default_factory=list)     # (Name, hier, dort)
    sv_new: list = field(default_factory=list)      # Dateien nur dort
    sv_remote_newer: list = field(default_factory=list)
    sv_local_newer: list = field(default_factory=list)
    sv_same: int = 0
    skipped_accounts: list = field(default_factory=list)
    client_differs: bool = False
    accounts: AccountMap | None = None

    @property
    def sv_to_write(self) -> int:
        return len(self.sv_new) + len(self.sv_remote_newer)

    @property
    def nothing(self) -> bool:
        return not (self.missing or self.sv_to_write or self.sv_local_newer)


def compare(mgr, state, account_map=None, pkgs=None) -> Diff:
    """Vergleicht den Stand eines anderen Rechners mit dem lokalen Zustand. account_map: Auswahl {fremdes: lokales Konto}."""
    if state.error:
        raise SyncError(state.error)
    _open_checked(state)[0].close()
    if pkgs is None:
        pkgs = mgr.scan()
    d = Diff(state.machine, state.created_ts)
    d.client_differs = bool(state.manifest.get("client_interface")) and state.manifest.get("client_interface") != mgr.client_interface
    remote = {str(p["source"]).lower(): p for p in state.manifest.get("packages", []) if isinstance(p, dict) and p.get("source")}
    local = {str(p["source"]).lower(): p for p in mgr.export_data(pkgs)["packages"]}
    for k, p in remote.items():
        if k not in local:
            d.missing.append(p)
        else:
            a, b = str(local[k].get("version") or ""), str(p.get("version") or "")
            if a and b and a != b:
                d.changed.append((str(p.get("name") or k), a, b))
    d.extra = [p for k, p in local.items() if k not in remote]
    wtf = mgr.wtf_dir()
    d.accounts = amap = map_accounts(remote_accounts(state), local_accounts(wtf), _chosen(mgr, state, account_map))
    d.skipped_accounts = list(amap.unresolved)
    for f in state.manifest.get("files", []):
        tp = _target_parts(str(f.get("path", ""))) if isinstance(f, dict) else None
        if tp is None:
            continue
        acc = amap.mapping.get(tp[0])
        if acc is None:
            continue
        dest = _ci_dest(wtf, _local_rel(tp, acc))
        label = "/".join(x for x in (tp[1], tp[2], tp[3]) if x) if tp[1] else tp[3]
        if not dest.is_file():
            d.sv_new.append(label)
            continue
        if _hash_file(dest) == f.get("sha256"):
            d.sv_same += 1
        elif _remote_mtime(f, state.created_ts) > dest.stat().st_mtime + MTIME_TOLERANCE_S:
            d.sv_remote_newer.append(label)
        else:
            d.sv_local_newer.append(label)
    return d


def _ci_dest(base, rel: Path) -> Path:
    """Zielpfad; Ordner UND Dateiname werden ohne Beachtung der Gross-/Kleinschreibung aufgeloest (Wine/Linux),
    damit nicht Foo.lua neben foo.lua entsteht."""
    cur = Path(base)
    for part in rel.parts[:-1]:
        cur = _ci_child(cur, part) or cur / part
    with contextlib.suppress(OSError):
        low = rel.name.lower()
        for c in cur.iterdir():
            if c.name.lower() == low and c.is_file():
                return c
    return cur / rel.name


def describe(d: Diff, limit=8) -> str:
    """Vorschau der Unterschiede als Text (GUI und Kommandozeile)."""
    def names(items):
        shown = ", ".join(items[:limit])
        return shown + (_(" … (+{n})").format(n=len(items) - limit) if len(items) > limit else "")
    lines = [_("Stand von {machine}, {time}").format(machine=d.machine, time=fmt_ts(d.created_ts))]
    if d.client_differs:
        lines.append(_("Hinweis: Der andere Rechner nutzt eine andere Spielversion."))
    if d.missing:
        lines.append(ngettext("1 Addon fehlt hier und wird installiert: {names}",
                              "{n} Addons fehlen hier und werden installiert: {names}", len(d.missing))
                     .format(n=len(d.missing), names=names([str(p.get("name") or p.get("source")) for p in d.missing])))
    if d.extra:
        lines.append(ngettext("1 Addon gibt es nur hier (bleibt unberührt): {names}",
                              "{n} Addons gibt es nur hier (bleiben unberührt): {names}", len(d.extra))
                     .format(n=len(d.extra), names=names([str(p.get("name") or p.get("source")) for p in d.extra])))
    if d.changed:
        lines.append(_("Andere Versionen: {names}").format(
            names=names([_("{name} (hier {a}, dort {b})").format(name=n, a=a, b=b) for n, a, b in d.changed])))
    if d.sv_new:
        lines.append(ngettext("1 Einstellungsdatei gibt es nur dort: {names}",
                              "{n} Einstellungsdateien gibt es nur dort: {names}", len(d.sv_new)).format(n=len(d.sv_new), names=names(d.sv_new)))
    if d.sv_remote_newer:
        lines.append(ngettext("1 Einstellungsdatei ist dort neuer: {names}",
                              "{n} Einstellungsdateien sind dort neuer: {names}", len(d.sv_remote_newer))
                     .format(n=len(d.sv_remote_newer), names=names(d.sv_remote_newer)))
    if d.sv_local_newer:
        lines.append(ngettext("1 Einstellungsdatei ist hier neuer und bleibt: {names}",
                              "{n} Einstellungsdateien sind hier neuer und bleiben: {names}", len(d.sv_local_newer))
                     .format(n=len(d.sv_local_newer), names=names(d.sv_local_newer)))
    if d.accounts:
        for r, loc in d.accounts.mapping.items():
            if r != loc:
                lines.append(_("Konto {remote} (Rechner {machine}) → Konto {local} (hier)").format(
                    remote=r, machine=d.machine, local=loc))
    if d.skipped_accounts:
        lines.append(_("Konto ohne Gegenstück hier (bitte zuordnen): {names}").format(names=", ".join(d.skipped_accounts)))
    if not d.missing and not d.sv_to_write and not d.skipped_accounts:
        lines.append(_("Es gibt nichts zu übernehmen."))
    return "\n".join(lines)


# ---------------------------------------------------------------- Uebernehmen

@dataclass
class Item:
    kind: str       # "sv" | "addon"
    name: str
    status: str     # "ok" | "skipped" | "error"
    message: str = ""


@dataclass
class SyncResult:
    items: list = field(default_factory=list)
    backup: str | None = None
    refused: str = ""        # Grund, warum gar nichts passiert ist

    def count(self, status, kind=None) -> int:
        return sum(1 for i in self.items if i.status == status and (kind is None or i.kind == kind))

    @property
    def ok(self) -> bool:
        return not self.refused and not self.count("error")

    def summary(self) -> str:
        if self.refused:
            return self.refused
        return _("Übernommen: {ok}, übersprungen: {skipped}, Fehler: {error}").format(
            ok=self.count("ok"), skipped=self.count("skipped"), error=self.count("error"))


def apply_state(mgr, state, account_map=None, install_missing=True, overwrite_newer=False, wow_closed=False,
                log=None) -> SyncResult:
    """Uebernimmt einen fremden Stand: Sicherung, SavedVariables zurueckspielen, fehlende Addons installieren.
    Nie bei laufendem WoW (wow_closed=True nur, wenn der Nutzer bei „nicht feststellbar“ bestaetigt hat), nie
    ein Addon loeschen. Lokal neuere Dateien bleiben, ausser overwrite_newer."""
    log = log or (lambda s: None)
    res = SyncResult()
    if state.error:
        res.refused = state.error
        return res
    running = mgr.wow_running()
    if running or (running is None and not wow_closed):
        res.refused = _("WoW läuft – bitte beenden, sonst überschreibt es die übernommenen Einstellungen beim Beenden wieder.") \
            if running else _("Ob WoW läuft, ist nicht feststellbar. Bitte WoW beenden und bestätigen.")
        return res
    if not mgr.addons_dir:
        res.refused = _("Kein AddOns-Ordner eingerichtet.")
        return res
    wtf = mgr.wtf_dir()
    try:
        z, entries = _open_checked(state)       # vor dem ersten Schreiben; ein schlechter Eintrag lehnt alles ab
    except SyncError as e:
        res.refused = str(e)
        return res
    with z:
        meta = {str(f.get("path")): f for f in state.manifest.get("files", []) if isinstance(f, dict)}
        amap = map_accounts(remote_accounts(state), local_accounts(wtf), _chosen(mgr, state, account_map))
        for r in amap.unresolved:
            res.items.append(Item("sv", r, "skipped", _("Konto ohne Gegenstück hier, nicht zugeordnet")))
        todo = []
        for info, tp in entries:
            acc = amap.mapping.get(tp[0])
            if acc is None:
                continue
            dest = _ci_dest(wtf, _local_rel(tp, acc))
            label = "/".join(x for x in (tp[1], tp[2], tp[3]) if x) if tp[1] else tp[3]
            f = meta[info.filename]
            if dest.is_file() and _hash_file(dest) == f.get("sha256"):
                continue
            if dest.is_file() and not overwrite_newer and \
                    _remote_mtime(f, state.created_ts) <= dest.stat().st_mtime + MTIME_TOLERANCE_S:
                res.items.append(Item("sv", label, "skipped", _("hier neuer, bleibt unverändert")))
                continue
            todo.append((info, dest, label, f))
        if todo:
            _write_sv(mgr, z, wtf, todo, res, log)
    if res.refused:
        return res
    if install_missing:
        _install_missing(mgr, state, res, log)
    if not res.count("error"):
        picked = {r: amap.mapping[r] for r in (account_map or {}) if amap.mapping.get(r) == account_map[r]}

        def upd(s):
            key = install_key(mgr, s)
            s["applied"][key] = stamp(state)
            seen = [x for x in s["seen"].get(key, []) if isinstance(x, str)]
            s["seen"][key] = (seen + [stamp(state)])[-SEEN_MAX:]
            if picked:        # die Wahl gilt beim naechsten Stand dieses Rechners wieder
                cur = s["mapping"].get(_remote_key(state))
                s["mapping"][_remote_key(state)] = {**(cur if isinstance(cur, dict) else {}), **picked}
        with contextlib.suppress(OSError, SyncError):
            update_settings(mgr, upd)
    return res


def _write_sv(mgr, z, wtf, todo, res, log):
    root = Path(os.path.realpath(wtf))
    with mgr._apply_lock:
        pre = mgr.snapshot_sv(prune=False)
        if pre is None and local_files(wtf):
            res.refused = _("Aktueller Stand konnte nicht gesichert werden – abgebrochen.")
            return
        res.backup = pre
        # Verlauf VOR dem ersten Schreiben: bricht der Vorgang ab, ist die Sicherung trotzdem auffindbar und zurueckspielbar.
        names = sorted({Path(d.name).stem for _i, d, _l, _f in todo}, key=str.lower)
        mgr.add_history(N_("Einstellungen"), "", ", ".join(names), None, None, None, None, pre)
        for info, dest, label, f in todo:
            tmp = dest.with_name("." + dest.name + ".wfa-new")
            try:
                real = Path(os.path.realpath(dest))
                if os.path.commonpath([root, real]) != str(root):
                    raise OSError(_("Ziel liegt außerhalb von WTF"))
                dest.parent.mkdir(parents=True, exist_ok=True)
                h, n = hashlib.sha256(), 0
                with z.open(info) as src, open(tmp, "wb") as out:       # in Bloecken, nie komplett im Speicher
                    for chunk in iter(lambda: src.read(1 << 20), b""):
                        n += len(chunk)
                        if n > MAX_FILE:
                            raise OSError(_("Datei ist unplausibel groß"))
                        h.update(chunk)
                        out.write(chunk)
                    out.flush()
                    os.fsync(out.fileno())      # sonst koennte nach Stromausfall eine leere Datei uebrig bleiben
                if h.hexdigest() != f["sha256"]:
                    raise OSError(_("Prüfsumme stimmt nicht"))
                mt = _remote_mtime(f, time.time())
                os.utime(tmp, (mt, mt))
                os.replace(tmp, dest)
                res.items.append(Item("sv", label, "ok"))
            except (OSError, zipfile.BadZipFile, RuntimeError, ValueError, OverflowError, EOFError, zlib.error) as e:
                res.items.append(Item("sv", label, "error", str(e)))
            finally:
                with contextlib.suppress(OSError):
                    tmp.unlink()
        mgr._prune_sv()


def _install_missing(mgr, state, res, log):
    packages = [p for p in state.manifest.get("packages", []) if isinstance(p, dict)]
    if not packages:
        return
    try:
        entries = parse_import(json.dumps(dict(format=1, packages=packages)))
    except ApiError:
        return
    mgr.scan()
    todo = [it for it in mgr.import_preview(entries) if not it["installed"]]
    if not todo:
        return
    plans = []
    try:
        plans, errs = mgr.plan_many([(it["name"], (lambda it=it: mgr.plan_candidate(mgr.import_candidate(it), it.get("channel"))), it)
                                     for it in todo])
        for name, e, _it in errs:
            res.items.append(Item("addon", name, "error", str(e) or type(e).__name__))
        try:
            for d in mgr.resolve_deps(plans, cf_only=True):
                if d.cand and d.via == "cf":
                    with contextlib.suppress(Exception):
                        plans.append(mgr.plan_candidate(d.cand))
        except Exception as e:  # noqa: BLE001
            log(_("Abhängigkeiten nicht prüfbar: {error}").format(error=e))
        keep = []
        for p in plans:
            if p.needs_strong_confirm:        # ohne Rueckfrage nicht
                res.items.append(Item("addon", p.name, "skipped", _("erfordert eine Bestätigung, bitte von Hand installieren")))
            else:
                keep.append(p)
        if keep and mgr.wow_running():
            res.items.append(Item("addon", _("Addons"), "skipped", _("WoW wurde währenddessen gestartet, nichts installiert.")))
            keep = []
        if keep:
            for r in mgr.apply(keep):
                res.items.append(Item("addon", r.name, "ok" if r.ok else "error", r.message))
    finally:
        for p in plans:
            mgr.discard(p)


# ---------------------------------------------------------------- Kommandozeile

def cli_sync(mgr, action, yes=False, out=print) -> int:
    """action: "status" | "export" | "import". Exit-Code: 0 ok, 1 Fehler, 2 uebersprungen (WoW laeuft).
    Ohne yes fragt „import“ nach, sofern ein Terminal da ist; ohne Terminal und ohne yes wird nichts uebernommen."""
    try:
        s = load_settings(mgr)
    except SyncError as e:
        out(str(e))
        return EXIT_ERROR
    if not configured(mgr, s):
        out(_("Kein Abgleich-Ordner eingerichtet (Einstellung im Menü „Abgleich zwischen Rechnern“)."))
        return EXIT_ERROR
    if not mgr.addons_dir:
        out(_("Kein AddOns-Ordner eingerichtet."))
        return EXIT_ERROR
    try:
        if action == "export":
            r = export_state(mgr)
            if r.unchanged:
                out(_("Stand ist schon aktuell: {path}").format(path=r.path))
                return EXIT_OK
            out(_("Stand abgelegt: {path} ({files} Dateien, {addons} Addons)").format(path=r.path, files=r.files, addons=r.addons))
            if r.untransferable:
                out(_("Nicht übertragbar: {names}").format(names=", ".join(r.untransferable)))
            return EXIT_OK
        states = list_states(mgr)
        other = newest_foreign(states)
        if action == "status":
            for st in states:
                out("{mark} {machine}  {time}  {n}".format(
                    mark="*" if st.own else " ", machine=st.machine, time=fmt_ts(st.created_ts),
                    n=ngettext("1 Addon", "{n} Addons", st.addons).format(n=st.addons)))
            if states.ignored:
                out(conflict_note(len(states.ignored)))
            if not other:
                out(_("Kein Stand eines anderen Rechners gefunden."))
                return EXIT_OK
            out(describe(compare(mgr, other)))
            return EXIT_OK
        if action == "import":
            if not other:
                out(_("Kein Stand eines anderen Rechners gefunden."))
                return EXIT_ERROR
            if mgr.wow_running():
                out(_("WoW läuft: nichts übernommen."))
                return EXIT_SKIPPED
            diff = compare(mgr, other)
            out(describe(diff))
            if diff.skipped_accounts:
                out(_("Konto übersprungen (kein Konto mit gleichem Namen hier): {names}").format(
                    names=", ".join(diff.skipped_accounts)))
            if not yes:
                if not sys.stdin.isatty():
                    out(_("Ohne Terminal nur mit --yes."))
                    return EXIT_ERROR
                if input(_("Diesen Stand übernehmen? [j/N] ")).strip().lower() not in ("j", "ja", "y", "yes"):
                    return EXIT_OK
            res = apply_state(mgr, other, log=out)
            for i in res.items:
                if i.status != "ok":
                    out("  {name}: {msg}".format(name=i.name, msg=i.message or i.status))
            out(res.summary())
            if res.refused:
                return EXIT_SKIPPED if mgr.wow_running() else EXIT_ERROR
            return EXIT_OK if res.ok else EXIT_ERROR
    except SyncError as e:
        out(str(e))
        return EXIT_ERROR
    out(_("Unbekannte Aktion: {action}").format(action=action))
    return EXIT_ERROR
