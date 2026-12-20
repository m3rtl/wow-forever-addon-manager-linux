"""Interne Grafik-Prüfung des Einstiegspunkts (läuft im Release-Workflow gegen das Binary)."""
import importlib.util
import io
import unittest
import unittest.mock
from contextlib import redirect_stderr, redirect_stdout

from helpers import ROOT


def _entry():
    spec = importlib.util.spec_from_file_location("wfa_entry", ROOT / "wow-forever-addon-manager.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


class TestSelftestGfx(unittest.TestCase):
    def test_ok_with_cairo(self):
        try:
            import cairo  # noqa: F401
            import gi
            gi.require_foreign("cairo")
        except Exception:  # noqa: BLE001
            self.skipTest("pycairo/GTK nicht installiert")
        out = io.StringIO()
        with redirect_stdout(out):
            self.assertEqual(_entry().main(["--selftest-gfx"]), 0)
        self.assertIn("ok", out.getvalue())

    def test_missing_cairo_fails(self):
        import builtins
        real = builtins.__import__

        def no_cairo(name, *a, **k):
            if name == "cairo":
                raise ImportError("no cairo")
            return real(name, *a, **k)
        err = io.StringIO()
        entry = _entry()
        with unittest.mock.patch("builtins.__import__", no_cairo), redirect_stderr(err):
            self.assertEqual(entry.main(["--selftest-gfx"]), 1)
        self.assertIn("selftest-gfx", err.getvalue())


if __name__ == "__main__":
    unittest.main()
