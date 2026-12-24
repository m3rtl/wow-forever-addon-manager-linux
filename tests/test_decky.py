"""Backend des Decky-Plugins (decky/main.py) mit nachgebautem decky-Modul und einem Schein-Manager."""
import asyncio
import importlib.util
import json
import logging
import os
import sys
import tempfile
import types
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
FAKE = """#!/bin/sh
echo "$@ HOME=$HOME LIB=$LD_LIBRARY_PATH MEI=$_MEIPASS2" >> "$HOME/calls"
if [ "$1" = --status ]; then cat "$HOME/status.json"; exit 0; fi
echo "Questie aktualisiert"; echo "Warnung" >&2; exit "$(cat "$HOME/code")"
"""


class TestDecky(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name) / "home"
        self.home.mkdir()
        fake = types.ModuleType("decky")
        fake.DECKY_USER_HOME = str(self.home)
        fake.DECKY_PLUGIN_SETTINGS_DIR = str(Path(tmp.name) / "settings")
        fake.logger = logging.getLogger("decky-test")
        fake.logger.disabled = True
        env = {k: v for k, v in os.environ.items() if not k.startswith("XDG_")}
        env.update(LD_LIBRARY_PATH="/tmp/_MEI1", _MEIPASS2="/tmp/_MEI1", PATH="/usr/bin:/bin")
        for p in (mock.patch.dict(sys.modules, {"decky": fake}), mock.patch.dict(os.environ, env, clear=True)):
            p.start()
            self.addCleanup(p.stop)
        spec = importlib.util.spec_from_file_location("decky_main", ROOT / "decky" / "main.py")
        self.m = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(self.m)
        self.status({"install": {"name": "x"}, "updates": []})
        (self.home / "code").write_text("0")

    def status(self, data):
        (self.home / "status.json").write_text(data if isinstance(data, str) else json.dumps(data))

    def manager(self, rel="Applications/wow-forever-addon-manager-x86_64-linux"):
        p = self.home / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(FAKE)
        p.chmod(0o755)
        return p

    def call(self, name, *args):
        async def go():
            return await getattr(self.m.Plugin(), name)(*args)
        return asyncio.run(go())

    def test_not_found(self):
        with mock.patch.object(self.m.shutil, "which", return_value=None), mock.patch.object(self.m.Path, "is_dir", return_value=False):
            self.assertEqual(self.call("status"), {"ok": False, "error": "not_found", "detail": ""})
            self.assertEqual(self.call("update")["code"], 1)

    def test_status_and_clean_environment(self):
        self.manager()
        r = self.call("status")
        self.assertTrue(r["ok"])
        self.assertEqual(r["data"]["updates"], [])
        self.assertEqual((self.home / "calls").read_text(), f"--status --json HOME={self.home} LIB= MEI=\n")

    def test_status_errors(self):
        self.manager()
        self.status({"install": None, "error": "Kein AddOns-Ordner"})
        self.assertEqual(self.call("status"), {"ok": False, "error": "no_setup", "detail": "Kein AddOns-Ordner"})
        for text in ("kaputt", "[]"):
            self.status(text)
            self.assertEqual(self.call("status")["error"], "failed")

    def test_status_timeout(self):
        p = self.manager()
        p.write_text("#!/bin/sh\nexec sleep 20\n")
        self.m.STATUS_TIMEOUT = 0.2
        self.assertEqual(self.call("status")["error"], "timeout")

    def test_update_passes_exit_code(self):
        self.manager()
        for code, text in ((0, "Questie aktualisiert"), (2, "Questie aktualisiert\nWarnung")):
            (self.home / "code").write_text(str(code))
            self.assertEqual(self.call("update"), {"code": code, "text": text})
        self.assertIn("--update --quiet", (self.home / "calls").read_text())

    def test_update_refuses_second_job(self):
        self.manager()

        async def go():
            plugin = self.m.Plugin()
            async with plugin.lock:
                return await plugin.update()
        self.assertEqual(asyncio.run(go())["code"], 3)
        self.assertFalse((self.home / "calls").exists())

    def test_desktop_entry_and_own_path(self):
        self.manager()
        special = self.manager("Meine Programme/wow-forever-addon-manager")
        apps = self.home / ".local/share/applications"
        apps.mkdir(parents=True)
        (apps / "wow-forever-addon-manager.desktop").write_text(f'[Desktop Entry]\nExec="{special}" %U\n')
        self.assertEqual(self.m.find_manager(), [str(special)])
        (apps / "wow-forever-addon-manager.desktop").write_text('Exec=python3 "/x y/wow-forever-addon-manager.py"\n')
        self.assertEqual(self.m.find_manager(), ["python3", "/x y/wow-forever-addon-manager.py"])      # aus dem Quellcode
        (apps / "wow-forever-addon-manager.desktop").write_text(f'Exec="{special}"\n')
        own = self.manager("anders")
        self.assertTrue(self.call("set_path", str(own)))
        self.assertEqual(self.m.find_manager(), [str(own)])
        self.assertFalse(self.call("set_path", str(self.home / "code")))
        own.unlink()
        self.assertIsNone(self.m.find_manager())      # die eigene Wahl wird nicht still ersetzt
        self.assertTrue(self.call("set_path", ""))
        self.assertEqual(self.m.find_manager(), [str(special)])

    def test_no_root(self):
        self.assertEqual(json.loads((ROOT / "decky" / "plugin.json").read_text())["flags"], [])


if __name__ == "__main__":
    unittest.main()
