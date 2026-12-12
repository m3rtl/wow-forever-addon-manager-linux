"""WoW starten: Erkennung des Startwegs (Steam/Proton, Wine, eigener Befehl) und Ausfuehren."""
import os
import sys
import time
from pathlib import Path
from unittest import mock

import wfa_core as core
import wfa_launch as L
from helpers import OfflineCase, write

APPID = 4238706716   # Nicht-Steam-Spiel (Battle.net), AppID mit gesetztem oberem Bit


def bvdf_shortcuts(entries):
    """Baut eine binaere shortcuts.vdf."""
    def s(k, v):
        return b"\x01" + k.encode() + b"\0" + v.encode() + b"\0"

    def i(k, v):
        return b"\x02" + k.encode() + b"\0" + int(v).to_bytes(4, "little")
    out = b"\x00shortcuts\0"
    for n, e in enumerate(entries):
        out += b"\x00" + str(n).encode() + b"\0"
        out += i("appid", e["appid"]) + s("AppName", e["name"]) + s("Exe", e["exe"]) + s("LaunchOptions", "")
        out += b"\x00tags\0\x08" + b"\x08"
    return out + b"\x08\x08"


class LaunchCase(OfflineCase):
    def setUp(self):
        super().setUp()
        self.steam = self.tmp / "home" / ".local" / "share" / "Steam"
        self.compat = self.steam / "steamapps" / "compatdata" / str(APPID)
        self.dc = self.compat / "pfx" / "drive_c"
        self.addons = self.dc / "Program Files (x86)" / "World of Warcraft" / "_forever_" / "Interface" / "AddOns"
        self.addons.mkdir(parents=True)
        self.bnet = self.dc / "Program Files (x86)" / "Battle.net"
        write(self.bnet / "Battle.net.exe", "x")
        write(self.bnet / "Battle.net Launcher.exe", "x")
        write(self.steam / "userdata" / "123" / "config" / "shortcuts.vdf",
              bvdf_shortcuts([dict(appid=APPID, name="Battle.net",
                                   exe=f'"{self.bnet / "Battle.net Launcher.exe"}"')]))

    def add_tool(self, name="GE-Proton11-7-x86_64", runtime=True):
        tool = self.steam / "compatibilitytools.d" / name
        write(tool / "proton", "#!/bin/sh\n")
        write(tool / "compatibilitytool.vdf", f'"compatibilitytools" {{ "compat_tools" {{ "{name}" {{ "install_path" "." }} }} }}')
        write(tool / "toolmanifest.vdf", '"manifest"\n{\n  "commandline" "/proton %verb%"\n  "require_tool_appid" "4183110"\n}\n')
        if runtime:
            write(self.steam / "steamapps" / "appmanifest_4183110.acf",
                  '"AppState"\n{\n\t"appid"\t\t"4183110"\n\t"installdir"\t\t"SteamLinuxRuntime_4"\n}\n')
            write(self.steam / "steamapps" / "common" / "SteamLinuxRuntime_4" / "_v2-entry-point", "#!/bin/sh\n")
        return tool

    def detect(self, target="wow"):
        return L.detect(self.addons, target, roots=[self.steam])


class SteamTest(LaunchCase):
    def test_launcher_uses_steam_shortcut_uri(self):
        p = self.detect("launcher")
        self.assertEqual(p.kind, "steam")
        self.assertEqual(p.uri, f"steam://rungameid/{(APPID << 32) | 0x02000000}")

    def test_shortcut_found_in_binary_vdf(self):
        sc = L.steam_shortcut(APPID, roots=[self.steam])
        self.assertEqual(sc["appname"], "Battle.net")
        self.assertIsNone(L.steam_shortcut(1234, roots=[self.steam]))

    def test_wow_via_proton_from_config_info_with_runtime(self):
        tool = self.add_tool()
        write(self.compat / "config_info", f"GE-Proton11-7\n{tool}/files/share/fonts/\n{tool}/files/lib/\n")
        p = self.detect("wow")
        self.assertEqual(p.kind, "proton")
        ep = self.steam / "steamapps" / "common" / "SteamLinuxRuntime_4" / "_v2-entry-point"
        self.assertEqual(p.argv, [str(ep), "--verb=run", "--", str(tool / "proton"), "run",
                                  str(self.bnet / "Battle.net.exe"), "--exec=launch WoWF"])
        self.assertEqual(p.env["STEAM_COMPAT_DATA_PATH"], str(self.compat))
        self.assertEqual(p.env["SteamAppId"], str(APPID))
        self.assertIn("GE-Proton11-7", p.label)

    def test_tool_from_compat_mapping_without_runtime(self):
        tool = self.add_tool(runtime=False)
        write(self.steam / "config" / "config.vdf",
              '"InstallConfigStore"\n{\n "Software"\n {\n  "Valve"\n  {\n   "Steam"\n   {\n    "CompatToolMapping"\n    {\n'
              f'     "{APPID}"\n     {{\n      "name"\t\t"GE-Proton11-7-x86_64"\n      "config"\t\t""\n     }}\n'
              '    }\n   }\n  }\n }\n}\n')
        p = self.detect("wow")
        self.assertEqual(p.argv[:2], [str(tool / "proton"), "run"])

    def test_valve_proton_by_internal_name(self):
        d = self.steam / "steamapps" / "common" / "Proton 10.0"
        write(d / "proton", "")
        self.assertEqual(L._tool_by_name("proton_10", [self.steam]), d)
        self.assertIsNone(L._tool_by_name("proton_9", [self.steam]))

    def test_no_proton_falls_back_to_steam_entry(self):
        p = self.detect("wow")
        self.assertEqual(p.kind, "steam")
        self.assertTrue(p.note)

    def test_display_is_shell_quoted(self):
        self.add_tool()
        write(self.compat / "config_info", "x\n{}/files/share/fonts/\n".format(self.steam / "compatibilitytools.d" / "GE-Proton11-7-x86_64"))
        line = self.detect().display()
        self.assertIn("'--exec=launch WoWF'", line)
        self.assertIn("STEAM_COMPAT_DATA_PATH=", line)


class GameTargetTest(LaunchCase):
    """Startart „game“: Wow.exe direkt, ohne Battle.net."""
    def test_steam_game_via_proton(self):
        tool = self.add_tool()
        write(self.compat / "config_info", f"GE-Proton11-7\n{tool}/files/share/fonts/\n")
        exe = write(self.addons.parent.parent / "Wow.exe", "x")
        p = self.detect("game")
        self.assertEqual(p.kind, "proton")
        self.assertEqual(p.argv[-3:], [str(tool / "proton"), "run", str(exe)])
        self.assertEqual(p.env["STEAM_COMPAT_INSTALL_PATH"], str(exe.parent))
        self.assertEqual(p.cwd, str(exe.parent))
        self.assertNotIn("--exec=launch WoWF", p.argv)

    def test_steam_game_without_proton_is_error(self):
        write(self.addons.parent.parent / "Wow.exe", "x")
        with self.assertRaises(L.LaunchError):
            self.detect("game")

    def test_missing_wow_exe_is_error(self):
        self.add_tool()
        with self.assertRaises(L.LaunchError):
            self.detect("game")

    def test_wine_game_needs_no_battlenet(self):
        pfx = self.tmp / "home" / ".wine"
        addons = pfx / "drive_c" / "Program Files (x86)" / "World of Warcraft" / "_forever_" / "Interface" / "AddOns"
        addons.mkdir(parents=True)
        exe = write(addons.parent.parent / "WOW.EXE", "x")    # Schreibweise egal
        p = L.detect(addons, "game", roots=[])
        self.assertEqual((p.kind, p.argv[-1], p.env), ("wine", str(exe), {"WINEPREFIX": str(pfx)}))


class WineTest(OfflineCase):
    def test_plain_wine_prefix(self):
        pfx = self.tmp / "home" / ".wine"
        dc = pfx / "drive_c"
        addons = dc / "Program Files (x86)" / "World of Warcraft" / "_forever_" / "Interface" / "AddOns"
        addons.mkdir(parents=True)
        write(dc / "Program Files (x86)" / "Battle.net" / "Battle.net.exe", "x")
        p = L.detect(addons, "wow", roots=[])
        self.assertEqual(p.kind, "wine")
        self.assertEqual(p.env, {"WINEPREFIX": str(pfx)})
        self.assertEqual(p.argv[-1], "--exec=launch WoWF")
        self.assertEqual(L.detect(addons, "launcher", roots=[]).argv[-1], str(dc / "Program Files (x86)" / "Battle.net" / "Battle.net.exe"))

    def test_no_battlenet_or_no_prefix_is_error(self):
        addons = self.tmp / "WoW" / "World of Warcraft" / "_forever_" / "Interface" / "AddOns"
        addons.mkdir(parents=True)
        with self.assertRaises(L.LaunchError):
            L.detect(addons, roots=[])
        dc = self.tmp / "pfx" / "drive_c"
        a2 = dc / "Program Files (x86)" / "World of Warcraft" / "_forever_" / "Interface" / "AddOns"
        a2.mkdir(parents=True)
        with self.assertRaises(L.LaunchError):
            L.detect(a2, roots=[])
        with self.assertRaises(L.LaunchError):
            L.detect(None)


class CustomAndRunTest(OfflineCase):
    def test_custom_command_wins(self):
        m = core.Manager(addons_dir=None)
        m.cfg["launch_cmds"] = {"/x/AddOns": {"wow": "echo hi"}}
        p = L.plan_for(m.cfg, "/x/AddOns", "wow")
        self.assertEqual((p.kind, p.argv), ("custom", ["sh", "-c", "echo hi"]))
        with self.assertRaises(L.LaunchError):
            L.plan_for(m.cfg, "/x/AddOns", "launcher")   # kein Prefix, kein eigener Befehl

    def test_config_defaults(self):
        m = core.Manager(addons_dir=None)
        self.assertEqual(m.cfg["launch_target"], "wow")
        self.assertEqual(m.cfg["launch_cmds"], {})

    def test_run_detached_writes_log(self):
        log = self.tmp / "launch.log"
        proc = L.run(L.custom_plan("wow", "echo gestartet; exit 3"), log)
        self.assertEqual(proc.wait(10), 3)
        txt = log.read_text("utf-8")
        self.assertIn("gestartet", txt)
        self.assertIn("=== ", txt)

    def test_run_uri_uses_handler(self):
        seen = []
        self.assertIsNone(L.run(L.LaunchPlan("launcher", "steam", "Steam", uri="steam://rungameid/1"), open_uri=seen.append))
        self.assertEqual(seen, ["steam://rungameid/1"])

    def test_missing_program_is_launch_error(self):
        with self.assertRaises(L.LaunchError):
            L.run(L.LaunchPlan("wow", "wine", "Wine", argv=[str(self.tmp / "gibtsnicht")]))

    def test_clean_env_restores_pyinstaller_paths(self):
        env = {"LD_LIBRARY_PATH": "/tmp/_MEI123", "LD_LIBRARY_PATH_ORIG": "/usr/lib/x", "GI_TYPELIB_PATH": "/tmp/_MEI123/gi"}
        with mock.patch.dict(os.environ, env), mock.patch.object(sys, "frozen", True, create=True), \
                mock.patch.object(sys, "_MEIPASS", "/tmp/_MEI123", create=True):
            out = L._clean_env({"A": "1"})
        self.assertEqual(out["LD_LIBRARY_PATH"], "/usr/lib/x")
        self.assertNotIn("GI_TYPELIB_PATH", out)
        self.assertEqual(out["A"], "1")


if __name__ == "__main__":
    import unittest
    unittest.main()
