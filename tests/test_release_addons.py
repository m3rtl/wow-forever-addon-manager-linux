"""tools/release_addons.py: installierbare, reproduzierbare Archive der eigenstaendigen Addons."""
import os
import subprocess
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TOOL = ROOT / "tools" / "release_addons.py"


class ReleaseAddonsTest(unittest.TestCase):
    def run_tool(self, *args):
        return subprocess.run([sys.executable, str(TOOL), *map(str, args)], capture_output=True, text=True)

    def test_reproducible_archives_with_addon_folder(self):
        with tempfile.TemporaryDirectory() as tmp:
            first, second = Path(tmp) / "a", Path(tmp) / "b"
            self.assertEqual(self.run_tool("--out", first).returncode, 0)
            self.assertEqual(self.run_tool("--out", second).returncode, 0)
            archives = sorted(p.name for p in first.iterdir())
            self.assertTrue(any(n.startswith("Culprit-") for n in archives), archives)
            for name in archives:
                self.assertEqual((first / name).read_bytes(), (second / name).read_bytes(), name)
                with zipfile.ZipFile(first / name) as z:
                    names = z.namelist()
                    tops = {n.split("/")[0] for n in names}
                    self.assertEqual(len(tops), 1)
                    top = tops.pop()
                    self.assertIn(f"{top}/{top}.toc", names)
                    self.assertIn(f"{top}/LICENSE", names)

    def test_leaves_out_editor_leftovers(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp) / "addons" / "Demo"
            os.makedirs(folder)
            (folder / "Demo.toc").write_text("## Version: 1\nDemo.lua\n", encoding="utf-8")
            for name in ("Demo.lua", "Demo.lua.bak", "Demo.lua.orig", "Demo.lua~", "Demo.lua.rej", ".Demo.lua.swp"):
                (folder / name).write_text("", encoding="utf-8")
            self.assertEqual(self.run_tool("--addons", folder.parent, "--out", Path(tmp) / "dist").returncode, 0)
            with zipfile.ZipFile(Path(tmp) / "dist" / "Demo-1.zip") as z:
                self.assertEqual(z.namelist(), ["Demo/Demo.lua", "Demo/Demo.toc"])

    def test_rejects_folder_that_does_not_match_the_toc(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp) / "addons" / "Wrong"
            os.makedirs(folder)
            (folder / "Right.toc").write_text("## Version: 1\n", encoding="utf-8")
            result = self.run_tool("--addons", folder.parent, "--out", Path(tmp) / "dist")
            self.assertEqual(result.returncode, 1)
            self.assertIn("Wrong.toc", result.stderr)


if __name__ == "__main__":
    unittest.main()
