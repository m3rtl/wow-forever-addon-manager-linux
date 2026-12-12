"""WoW starten: Startweg zur Installation erkennen (Steam/Proton, Lutris, Bottles, Wine) und ausfuehren.

Drei Ziele: "wow" startet das Spiel ueber Battle.net direkt (Battle.net.exe --exec="launch WoWF"; laeuft
Battle.net schon, reicht es den Befehl an die laufende Instanz weiter), "launcher" oeffnet nur den Battle.net-Launcher,
"game" startet _forever_/Wow.exe ohne Battle.net (experimentell: ob der Client ohne Battle.net-Anmeldung startet,
entscheidet Blizzard).
"""
from __future__ import annotations

import os
import re
import shlex
import shutil
import sqlite3
import subprocess
import sys
import time
from dataclasses import dataclass, field
from pathlib import Path

from wfa_base import host_spawn_available, in_flatpak
from wfa_i18n import _

PRODUCT = "WoWF"                       # Battle.net-Produktcode von WoW: Forever (Spiel-UID "wowf")
EXEC_ARG = f'--exec=launch {PRODUCT}'  # als ein argv-Element; Battle.net liest --exec="launch WoWF"
TARGETS = ("wow", "launcher", "game")
SHORTCUT_FLAG = 0x02000000             # Steam: Spiel-ID eines Nicht-Steam-Spiels = (AppID << 32) | Flag


@dataclass
class LaunchPlan:
    target: str                  # wow | launcher | game
    kind: str                    # steam | proton | lutris | bottles | wine | custom
    label: str                   # Anzeige, z. B. "Steam (GE-Proton11-7)"
    argv: list[str] = field(default_factory=list)
    env: dict[str, str] = field(default_factory=dict)
    cwd: str | None = None
    uri: str | None = None       # statt argv: Adresse fuer den Standard-Handler (steam://…)
    note: str = ""               # Hinweis (z. B. warum ein Ersatzweg genommen wurde)

    def display(self):
        """Befehl als eine Zeile zum Anzeigen/Kopieren."""
        if self.uri:
            return self.uri
        pre = " ".join(f"{k}={shlex.quote(v)}" for k, v in self.env.items())
        cmd = " ".join(shlex.quote(a) for a in self.argv)
        return (pre + " " + cmd).strip()


class LaunchError(Exception):
    pass


# ---------------------------------------------------------------- Pfade aus dem AddOns-Ordner

def wow_root(addons_dir):
    """<…>/World of Warcraft (Ordner ueber _forever_) oder None."""
    p = Path(addons_dir)
    for i in range(len(p.parts) - 1, 0, -1):
        if p.parts[i].lower() == "_forever_":
            return Path(*p.parts[:i])
    return None


def drive_c(addons_dir):
    p = Path(addons_dir)
    for i in range(len(p.parts) - 1, 0, -1):
        if p.parts[i].lower() == "drive_c":
            return Path(*p.parts[:i + 1])
    return None


def _ci(base, *names):
    """Pfad mit Namen ohne Beachtung der Gross-/Kleinschreibung (Wine-Prefixe sind gemischt)."""
    cur = Path(base)
    for n in names:
        nxt = cur / n
        if not nxt.exists():
            try:
                nxt = next((c for c in cur.iterdir() if c.name.lower() == n.lower()), nxt)
            except OSError:
                pass
        cur = nxt
    return cur


def game_exe(addons_dir):
    """_forever_/Wow.exe der Installation oder None."""
    root = wow_root(addons_dir)
    if root is None:
        return None
    exe = _ci(root, "_forever_", "Wow.exe")
    return exe if exe.is_file() else None


def battlenet_dir(dc):
    for pf in ("Program Files (x86)", "Program Files"):
        d = _ci(dc, pf, "Battle.net")
        if (d / "Battle.net.exe").is_file() or (d / "Battle.net Launcher.exe").is_file():
            return d
    return None


# ---------------------------------------------------------------- Steam

def _steam_roots():
    out = []
    for r in ("~/.local/share/Steam", "~/.steam/steam", "~/.steam/root",
              "~/.var/app/com.valvesoftware.Steam/.local/share/Steam"):
        p = Path(os.path.expanduser(r))
        if p.is_dir():
            try:
                rp = p.resolve()
            except OSError:
                rp = p
            if rp not in out:
                out.append(rp)
    return out


def steam_compat(addons_dir):
    """-> (compatdata-Ordner, AppID) bei .../steamapps/compatdata/<id>/pfx/drive_c/..., sonst (None, None)."""
    parts = Path(addons_dir).parts
    for i in range(len(parts) - 3):
        if parts[i].lower() == "steamapps" and parts[i + 1].lower() == "compatdata" and parts[i + 2].isdigit():
            return Path(*parts[:i + 3]), int(parts[i + 2])
    return None, None


def _vdf_strings(text):
    """Minimaler Leser fuer Text-VDF: -> verschachteltes dict (Schluessel klein)."""
    tokens = re.findall(r'"((?:[^"\\]|\\.)*)"|([{}])', text)
    stack, cur, key = [], {}, None
    root = cur
    for s, br in tokens:
        if br == "{":
            new = {}
            if key is not None:
                cur[key.lower()] = new
            stack.append(cur)
            cur, key = new, None
        elif br == "}":
            cur = stack.pop() if stack else root
            key = None
        elif key is None:
            key = s
        else:
            cur[key.lower()] = s.replace("\\\\", "\\")
            key = None
    return root


def _binary_vdf(data):
    """Binaeres VDF (shortcuts.vdf) -> dict (Schluessel klein)."""
    def parse(i):
        d = {}
        while i < len(data):
            t = data[i]
            i += 1
            if t == 8:
                return d, i
            j = data.index(b"\0", i)
            k = data[i:j].decode("utf-8", "replace").lower()
            i = j + 1
            if t == 0:
                v, i = parse(i)
            elif t == 1:
                j = data.index(b"\0", i)
                v = data[i:j].decode("utf-8", "replace")
                i = j + 1
            elif t == 2:
                v = int.from_bytes(data[i:i + 4], "little")
                i += 4
            elif t == 7:
                v = int.from_bytes(data[i:i + 8], "little")
                i += 8
            else:
                raise ValueError(f"VDF-Typ {t}")
            d[k] = v
        return d, i
    return parse(0)[0]


def steam_shortcut(appid, roots=None):
    """Nicht-Steam-Spiel mit dieser AppID aus userdata/*/config/shortcuts.vdf -> dict oder None."""
    for root in roots if roots is not None else _steam_roots():
        for f in sorted(Path(root).glob("userdata/*/config/shortcuts.vdf")):
            try:
                d = _binary_vdf(f.read_bytes())
            except (OSError, ValueError, IndexError):
                continue
            for sc in (d.get("shortcuts") or {}).values():
                if isinstance(sc, dict) and sc.get("appid") is not None and int(sc["appid"]) & 0xFFFFFFFF == appid:
                    return sc
    return None


def steam_rungame_uri(appid, shortcut):
    gid = (appid << 32) | SHORTCUT_FLAG if shortcut else appid
    return f"steam://rungameid/{gid}"


def _tool_from_config_info(compat):
    """Proton, das den Prefix zuletzt benutzt hat (Zeile 2 von config_info: <tool>/files/share/fonts/)."""
    try:
        lines = (Path(compat) / "config_info").read_text("utf-8", "replace").splitlines()
    except OSError:
        return None
    for ln in lines[1:4]:
        p = Path(ln.strip())
        for anc in p.parents:
            if anc.name == "files" and (anc.parent / "proton").is_file():
                return anc.parent
    return None


def _tool_by_name(name, roots):
    """Interner Steam-Name (CompatToolMapping) -> Ordner mit proton."""
    if not name:
        return None
    for root in roots:
        for base in (Path(root) / "compatibilitytools.d", Path("/usr/share/steam/compatibilitytools.d")):
            try:
                cands = sorted(base.iterdir())
            except OSError:
                continue
            for d in cands:
                if (d / "proton").is_file():
                    try:
                        txt = (d / "compatibilitytool.vdf").read_text("utf-8", "replace")
                    except OSError:
                        txt = ""
                    if d.name == name or f'"{name}"' in txt:
                        return d
    want = {"proton_experimental": "Proton - Experimental", "proton_hotfix": "Proton Hotfix"}.get(name)
    m = re.fullmatch(r"proton_(\d+)", name)
    for lib in _libraries(roots):
        common = lib / "steamapps" / "common"
        try:
            cands = sorted(common.iterdir())
        except OSError:
            continue
        for d in cands:
            if not (d / "proton").is_file():
                continue
            if (want and d.name == want) or (m and re.match(rf"Proton {m.group(1)}(\.|\b)", d.name)):
                return d
    return None


def _libraries(roots):
    libs = []
    for root in roots:
        root = Path(root)
        if root not in libs:
            libs.append(root)
        try:
            txt = (root / "steamapps" / "libraryfolders.vdf").read_text("utf-8", "replace")
        except OSError:
            continue
        for m in re.finditer(r'"path"\s+"([^"]+)"', txt):
            p = Path(m.group(1).replace("\\\\", "\\"))
            if p not in libs:
                libs.append(p)
    return libs


def _mapped_tool(appid, roots):
    for root in roots:
        try:
            cfg = _vdf_strings((Path(root) / "config" / "config.vdf").read_text("utf-8", "replace"))
        except OSError:
            continue
        node = cfg
        for k in ("installconfigstore", "software", "valve", "steam", "compattoolmapping"):
            node = node.get(k) if isinstance(node, dict) else None
        if isinstance(node, dict):
            for key in (str(appid), "0"):
                ent = node.get(key)
                if isinstance(ent, dict) and ent.get("name"):
                    return ent["name"]
    return None


def proton_tool(compat, appid, roots=None):
    roots = roots if roots is not None else _steam_roots()
    return _tool_from_config_info(compat) or _tool_by_name(_mapped_tool(appid, roots), roots)


def runtime_entry(tool, roots=None):
    """_v2-entry-point der Steam Linux Runtime, die das Proton verlangt (require_tool_appid), sonst None."""
    try:
        man = _vdf_strings((Path(tool) / "toolmanifest.vdf").read_text("utf-8", "replace"))
    except OSError:
        return None
    rid = ((man.get("manifest") or {}) if isinstance(man.get("manifest"), dict) else {}).get("require_tool_appid")
    if not rid:
        return None
    for lib in _libraries(roots if roots is not None else _steam_roots()):
        try:
            acf = _vdf_strings((lib / "steamapps" / f"appmanifest_{rid}.acf").read_text("utf-8", "replace"))
        except OSError:
            continue
        inst = (acf.get("appstate") or {}).get("installdir") if isinstance(acf.get("appstate"), dict) else None
        if inst:
            ep = lib / "steamapps" / "common" / inst / "_v2-entry-point"
            if ep.is_file():
                return ep
    return None


def _steam_plan(target, compat, appid, bnet, roots, game=None):
    tool = proton_tool(compat, appid, roots)
    if target == "game":
        if tool is None:
            raise LaunchError(_("Proton dieses Prefixes nicht gefunden; ohne Battle.net lässt sich WoW so nicht starten."))
        return _proton_plan(target, compat, appid, roots, tool, game, [])
    sc = steam_shortcut(appid, roots)
    launcher_plan = LaunchPlan(target, "steam", _("Steam"), uri=steam_rungame_uri(appid, sc is not None))
    if target == "launcher":
        return launcher_plan   # genau der Weg ueber Steam, wie dort eingerichtet
    if bnet is None or not (bnet / "Battle.net.exe").is_file():
        launcher_plan.note = _("Battle.net.exe nicht gefunden; der Steam-Eintrag wird gestartet.")
        return launcher_plan
    if tool is None:
        launcher_plan.note = _("Proton dieses Prefixes nicht gefunden; der Steam-Eintrag wird gestartet "
                               "(dort „Spielen“ drücken).")
        return launcher_plan
    return _proton_plan(target, compat, appid, roots, tool, bnet / "Battle.net.exe", [EXEC_ARG])


def _proton_plan(target, compat, appid, roots, tool, exe, args):
    root = roots[0] if roots else None
    env = {"STEAM_COMPAT_DATA_PATH": str(compat),
           "STEAM_COMPAT_CLIENT_INSTALL_PATH": str(root or Path.home() / ".local/share/Steam"),
           "STEAM_COMPAT_INSTALL_PATH": str(exe.parent), "SteamAppId": str(appid), "SteamGameId": str(appid),
           "STEAM_COMPAT_APP_ID": str(appid)}
    # "run" statt "waitforexitandrun": laeuft Battle.net schon, wartet das sonst auf dessen Ende
    argv = [str(tool / "proton"), "run", str(exe)] + list(args)
    ep = runtime_entry(tool, roots)
    if ep is not None:
        argv = [str(ep), "--verb=run", "--"] + argv
    return LaunchPlan(target, "proton", _("Steam-Prefix mit {tool}").format(tool=tool.name), argv, env, str(exe.parent))


# ---------------------------------------------------------------- Lutris, Bottles, Wine

def _lutris_game(prefix):
    db = Path(os.path.expanduser("~/.local/share/lutris/pga.db"))
    if not db.is_file():
        return None
    try:
        con = sqlite3.connect(f"file:{db}?mode=ro", uri=True, timeout=2)
        try:
            rows = con.execute("SELECT id, slug, name, directory, configpath FROM games WHERE installed = 1").fetchall()
        finally:
            con.close()
    except sqlite3.Error:
        return None
    for gid, slug, name, directory, configpath in rows:
        if not directory:
            continue
        try:
            same = Path(os.path.expanduser(directory)).resolve() == Path(prefix).resolve()
        except OSError:
            same = False
        if same:
            return dict(id=gid, slug=slug, name=name, configpath=configpath)
    return None


def _lutris_wine(configpath):
    for base in ("~/.config/lutris/games", "~/.local/share/lutris/games"):
        f = Path(os.path.expanduser(base)) / f"{configpath}.yml"
        try:
            txt = f.read_text("utf-8", "replace")
        except OSError:
            continue
        m = re.search(r"^wine:\s*\n(?:[ \t]+.*\n)*?[ \t]+version:\s*['\"]?([^'\"\n]+)", txt + "\n", re.M)
        if m:
            w = Path(os.path.expanduser("~/.local/share/lutris/runners/wine")) / m.group(1).strip() / "bin" / "wine"
            if w.is_file():
                return w
    return None


def _wine_plan(target, prefix, bnet, wine=None, label=None, game=None):
    if target == "game":
        exe, args = game, []
    else:
        exe = bnet / ("Battle.net.exe" if (bnet / "Battle.net.exe").is_file() else "Battle.net Launcher.exe")
        args = [EXEC_ARG] if target == "wow" and exe.name == "Battle.net.exe" else []
    wine = str(wine) if wine else shutil.which("wine") or "wine"
    return LaunchPlan(target, "wine", label or _("Wine"), [wine, str(exe)] + args, {"WINEPREFIX": str(prefix)}, str(exe.parent))


def detect(addons_dir, target="wow", roots=None):
    """Startweg fuer die Installation -> LaunchPlan; LaunchError, wenn keiner erkennbar ist."""
    if target not in TARGETS:
        raise ValueError(target)
    if not addons_dir:
        raise LaunchError(_("Keine Installation gewählt."))
    dc = drive_c(addons_dir)
    bnet = battlenet_dir(dc) if dc else None
    game = None
    if target == "game":
        game = game_exe(addons_dir)
        if game is None:
            raise LaunchError(_("Wow.exe wurde im Ordner _forever_ nicht gefunden."))
    compat, appid = steam_compat(addons_dir)
    if compat is not None:
        return _steam_plan(target, compat, appid, bnet, roots if roots is not None else _steam_roots(), game)
    if dc is None:
        raise LaunchError(_("Die Installation liegt nicht in einem Wine-Prefix; der Startweg ist nicht erkennbar. "
                            "Trage unter „Startbefehl anpassen …“ einen eigenen Befehl ein."))
    if bnet is None and target != "game":
        raise LaunchError(_("Battle.net wurde im Prefix nicht gefunden ({path}). Trage unter „Startbefehl "
                            "anpassen …“ einen eigenen Befehl ein.").format(path=dc.parent))
    prefix = dc.parent
    low = str(prefix).lower()
    g = _lutris_game(prefix)
    if g is not None:
        wine = _lutris_wine(g["configpath"]) if g.get("configpath") else None
        if wine is not None:
            return _wine_plan(target, prefix, bnet, wine, _("Lutris ({name})").format(name=g["name"]), game)
        if target == "game":
            raise LaunchError(_("Die Wine-Version des Lutris-Eintrags ist nicht erkennbar. Trage unter „Startbefehl "
                                "anpassen …“ einen eigenen Befehl ein."))
        return LaunchPlan(target, "lutris", _("Lutris ({name})").format(name=g["name"]),
                          ["lutris", f"lutris:rungameid/{g['id']}"],
                          note=_("Lutris startet den Eintrag so, wie er dort eingerichtet ist."))
    if "/bottles/bottles/" in low:
        if target == "game":
            exe, args = game, []
        else:
            exe = bnet / ("Battle.net.exe" if target == "wow" and (bnet / "Battle.net.exe").is_file()
                          else "Battle.net Launcher.exe")
            args = ["-a", f'--exec="launch {PRODUCT}"'] if target == "wow" and exe.name == "Battle.net.exe" else []
        if "com.usebottles.bottles" in low:
            base = ["flatpak", "run", "--command=bottles-cli", "com.usebottles.bottles"]
        else:
            base = [shutil.which("bottles-cli") or "bottles-cli"]
        return LaunchPlan(target, "bottles", _("Bottles ({name})").format(name=prefix.name),
                          base + ["run", "-b", prefix.name, "-e", str(exe)] + args)
    umu = shutil.which("umu-run")
    if umu and ("/heroic/" in low or "/umu/" in low or "/faugus/" in low):
        p = _wine_plan(target, prefix, bnet, umu, _("umu ({name})").format(name=prefix.name), game)
        p.env["GAMEID"] = "umu-0"
        return p
    return _wine_plan(target, prefix, bnet, label=_("Wine ({path})").format(path=prefix), game=game)


def custom_plan(target, cmd):
    return LaunchPlan(target, "custom", _("eigenen Befehl"), ["sh", "-c", cmd])   # "Starte WoW über eigenen Befehl"


def plan_for(cfg, addons_dir, target="wow"):
    """Eigener Befehl aus der Config (launch_cmds[addons_dir][target]) oder erkannter Startweg."""
    own = ((cfg["launch_cmds"] or {}).get(str(addons_dir)) or {}).get(target, "").strip() if addons_dir else ""
    if own:
        return custom_plan(target, own)
    return detect(addons_dir, target)


# ---------------------------------------------------------------- Ausfuehren

def _clean_env(extra):
    """Umgebung fuer Kindprozesse: die Release-Datei (PyInstaller) biegt Bibliothekspfade auf ihr Entpackverzeichnis
    um, das darf Steam/Wine nicht erben."""
    env = dict(os.environ)
    mei = getattr(sys, "_MEIPASS", None)
    if getattr(sys, "frozen", False) and mei:
        for k in list(env):
            if k.endswith("_ORIG"):
                continue
            if mei in env[k]:
                orig = env.get(k + "_ORIG")
                if orig is not None:
                    env[k] = orig
                else:
                    del env[k]
    env.update(extra)
    return env


def run(plan, log_path=None, open_uri=None):
    """Startet den Plan losgeloest (eigene Sitzung, laeuft nach dem Beenden des Managers weiter).
    -> subprocess.Popen oder None (bei URI). open_uri(uri) oeffnet Adressen; Standard: xdg-open."""
    if plan.uri:
        if open_uri is not None:
            open_uri(plan.uri)
            return None
        argv = ["xdg-open", plan.uri]
        env = {}
        cwd = None
    else:
        argv, env, cwd = list(plan.argv), dict(plan.env), plan.cwd
    if in_flatpak():
        if not host_spawn_available():
            raise LaunchError(_("Im Flatpak darf der Manager keine Programme außerhalb starten. Freigabe:\n{cmd}")
                              .format(cmd="flatpak override --user --talk-name=org.freedesktop.Flatpak "
                                          "io.github.m3rtl.WowForeverAddonManager"))
        argv = ["flatpak-spawn", "--host"] + [f"--env={k}={v}" for k, v in env.items()] \
            + ([f"--directory={cwd}"] if cwd else []) + argv
        env, cwd = {}, None
    out = subprocess.DEVNULL
    if log_path is not None:
        try:
            Path(log_path).parent.mkdir(parents=True, exist_ok=True)
            out = open(log_path, "ab")  # noqa: SIM115 - bleibt beim Kindprozess offen
            out.write("\n=== {} {}\n".format(time.strftime("%Y-%m-%d %H:%M:%S"), plan.display()).encode())
            out.flush()
        except OSError:
            out = subprocess.DEVNULL
    try:
        if cwd and not Path(cwd).is_dir():
            cwd = None
        return subprocess.Popen(argv, env=_clean_env(env), cwd=cwd, stdin=subprocess.DEVNULL, stdout=out,
                                stderr=subprocess.STDOUT, start_new_session=True)
    except OSError as e:
        raise LaunchError(_("Start fehlgeschlagen: {error}").format(error=e)) from e
    finally:
        if out is not subprocess.DEVNULL:
            out.close()


def log_tail(log_path, n=15):
    try:
        lines = Path(log_path).read_text("utf-8", "replace").splitlines()
    except OSError:
        return ""
    return "\n".join(lines[-n:])
