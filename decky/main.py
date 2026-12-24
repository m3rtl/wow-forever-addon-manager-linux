"""Decky-Backend: ruft den WoW Forever Addon-Manager ueber seine Kommandozeile auf. Keine eigene Addon-Logik."""
import asyncio
import json
import os
import shlex
import shutil
from pathlib import Path

import decky

APP_ID = "io.github.m3rtl.WowForeverAddonManager"
BINARY = "wow-forever-addon-manager"
STATUS_TIMEOUT = 180
# Decky laeuft selbst als PyInstaller-Datei; deren Bibliothekspfade duerfen nicht in den Manager gelangen.
DROP = ("LD_LIBRARY_PATH", "LD_LIBRARY_PATH_ORIG", "LD_PRELOAD", "PYTHONPATH", "PYTHONHOME", "XDG_CONFIG_HOME",
        "XDG_CACHE_HOME", "XDG_DATA_HOME", "DISPLAY", "WAYLAND_DISPLAY")


def home() -> Path:
    return Path(decky.DECKY_USER_HOME)


def settings_file() -> Path:
    return Path(decky.DECKY_PLUGIN_SETTINGS_DIR) / "settings.json"


def saved_path() -> str:
    try:
        value = json.loads(settings_file().read_text(encoding="utf-8")).get("path", "")
        return value if isinstance(value, str) else ""
    except (OSError, ValueError, AttributeError):
        return ""


def runnable(path) -> bool:
    return bool(path) and os.path.isfile(path) and os.access(path, os.X_OK)


def from_desktop_entry():
    """Der Manager legt beim ersten Start einen Menueeintrag mit seinem Pfad an."""
    folder = home() / ".local/share/applications"
    for entry in sorted(folder.glob("*.desktop")) if folder.is_dir() else []:
        if BINARY not in entry.name and APP_ID not in entry.name:
            continue
        try:
            for line in entry.read_text(encoding="utf-8", errors="replace").splitlines():
                if line.startswith("Exec="):
                    words = [w for w in shlex.split(line[5:]) if not w.startswith("%")]
                    if words and (runnable(words[0]) or shutil.which(words[0])) and BINARY in " ".join(words):
                        return words
        except (OSError, ValueError):
            continue
    return None


def find_manager():
    """Befehl als Liste oder None. Reihenfolge: eigene Wahl, Menueeintrag, uebliche Ordner, PATH, Flatpak."""
    own = saved_path()
    if own:
        return [own] if runnable(own) else None
    words = from_desktop_entry()
    if words:
        return words
    for folder in ("Applications", ".local/bin", "Downloads", "Desktop", ""):
        base = home() / folder
        for name in (BINARY, BINARY + "-x86_64-linux"):
            if runnable(base / name):
                return [str(base / name)]
    found = shutil.which(BINARY)
    if found:
        return [found]
    for root in (home() / ".local/share/flatpak", Path("/var/lib/flatpak")):
        if (root / "app" / APP_ID).is_dir():
            return ["flatpak", "run", APP_ID]
    return None


def child_env() -> dict:
    env = {k: v for k, v in os.environ.items() if k not in DROP and not k.startswith(("_PYI", "_MEI", "DECKY_"))}
    env["HOME"] = str(home())
    env["PYTHONUTF8"] = "1"
    env.setdefault("XDG_RUNTIME_DIR", f"/run/user/{os.getuid()}")
    return env


async def run(cmd, timeout=None):
    proc = await asyncio.create_subprocess_exec(
        *cmd, stdin=asyncio.subprocess.DEVNULL, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE,
        env=child_env(), cwd=str(home()))
    try:
        out, err = await asyncio.wait_for(proc.communicate(), timeout)
    except asyncio.TimeoutError:
        proc.kill()
        await proc.wait()
        raise
    return proc.returncode, out.decode("utf-8", "replace"), err.decode("utf-8", "replace")


class Plugin:
    def __init__(self):
        self.lock = asyncio.Lock()

    async def _main(self):
        decky.logger.info("Manager: %s", find_manager())

    async def _unload(self):
        # Ein laufendes Update wird nicht abgebrochen: der Manager bringt es selbst zu Ende.
        pass

    async def status(self) -> dict:
        """{"ok": True, "data": …} oder {"ok": False, "error": Kennung, "detail": Text}."""
        cmd = find_manager()
        if not cmd:
            return {"ok": False, "error": "not_found", "detail": saved_path()}
        async with self.lock:
            try:
                _code, out, err = await run(cmd + ["--status", "--json"], STATUS_TIMEOUT)
                data = json.loads(out)
            except asyncio.TimeoutError:
                return {"ok": False, "error": "timeout", "detail": ""}
            except OSError as e:
                return {"ok": False, "error": "failed", "detail": str(e)}
            except ValueError:
                decky.logger.error("Status unlesbar: %s", err[-2000:])
                return {"ok": False, "error": "failed", "detail": err.strip()[-300:]}
        if not isinstance(data, dict):
            return {"ok": False, "error": "failed", "detail": ""}
        if not data.get("install"):
            return {"ok": False, "error": "no_setup", "detail": str(data.get("error") or "")}
        return {"ok": True, "data": data}

    async def update(self) -> dict:
        """Exit-Code des Managers: 0 fertig, 1 Fehler, 2 uebersprungen, weil WoW laeuft."""
        cmd = find_manager()
        if not cmd:
            return {"code": 1, "text": ""}
        if self.lock.locked():
            return {"code": 3, "text": ""}
        async with self.lock:
            try:
                code, out, err = await run(cmd + ["--update", "--quiet"])
            except OSError as e:
                return {"code": 1, "text": str(e)}
        decky.logger.info("Update beendet mit %s", code)
        lines = [x for x in (out + "\n" + (err if code else "")).splitlines() if x.strip()]
        return {"code": code, "text": "\n".join(lines[-6:])}

    async def set_path(self, path: str) -> bool:
        """Eigener Pfad zum Manager; leer = automatisch suchen."""
        if path and not runnable(path):
            return False
        target = settings_file()
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(json.dumps({"path": path}), encoding="utf-8")
        return True
