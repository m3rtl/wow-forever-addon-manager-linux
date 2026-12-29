"""Release-Datei auf fremden Distributionen: Zertifikate, Bibliothekspfad; schon heruntergeladene Zips."""
import importlib.util
import os
import ssl
import sys
import unittest
import zipfile
from types import SimpleNamespace
from unittest import mock

from helpers import ROOT, OfflineCase

import wfa_cli
import wfa_core as core
import wfa_http
from wfa_base import Package, Remote


def _entry():
    spec = importlib.util.spec_from_file_location("wfa_entry", ROOT / "wow-forever-addon-manager.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


class TestCertificates(OfflineCase):
    def _paths(self, cafile=None, capath=None):
        return mock.patch.object(ssl, "get_default_verify_paths", lambda: SimpleNamespace(cafile=cafile, capath=capath))

    def test_falls_back_to_system_bundle(self):
        ctx = mock.Mock()
        bundle = self.tmp / "ca.crt"
        bundle.write_text("x")
        with self._paths(), mock.patch.object(ssl, "create_default_context", lambda: ctx), \
                mock.patch.object(wfa_http, "CA_FILES", (str(self.tmp / "fehlt"), str(bundle))):
            wfa_http.make_tls_context()
        ctx.load_verify_locations.assert_called_once_with(cafile=str(bundle))

    def test_empty_default_dir_counts_as_missing(self):
        empty = self.tmp / "leer"
        empty.mkdir()
        with self._paths(capath=str(empty)):
            self.assertFalse(wfa_http._has_default_cas())

    def test_default_location_wins(self):
        ctx = mock.Mock()
        with self._paths(cafile="/x/cert.pem"), mock.patch.object(ssl, "create_default_context", lambda: ctx):
            wfa_http.make_tls_context()
        ctx.load_verify_locations.assert_not_called()

    def test_context_still_verifies(self):
        with self._paths():
            ctx = wfa_http.make_tls_context()
        self.assertEqual(ctx.verify_mode, ssl.CERT_REQUIRED)
        self.assertTrue(ctx.check_hostname)


class TestLibraryPath(unittest.TestCase):
    def _run(self, env, frozen=True):
        with mock.patch.dict(os.environ, env), mock.patch.object(sys, "frozen", frozen, create=True):
            if "LD_LIBRARY_PATH_ORIG" not in env:
                os.environ.pop("LD_LIBRARY_PATH_ORIG", None)
            _entry()._restore_library_path()
            return os.environ.get("LD_LIBRARY_PATH")

    def test_removed(self):
        self.assertIsNone(self._run({"LD_LIBRARY_PATH": "/tmp/_MEI1"}))

    def test_original_restored(self):
        self.assertEqual(self._run({"LD_LIBRARY_PATH": "/tmp/_MEI1", "LD_LIBRARY_PATH_ORIG": "/opt/lib"}), "/opt/lib")

    def test_source_install_untouched(self):
        self.assertEqual(self._run({"LD_LIBRARY_PATH": "/opt/lib"}, frozen=False), "/opt/lib")


class TestFindDownloaded(OfflineCase):
    def setUp(self):
        super().setUp()
        self.dl = self.tmp / "dl"
        self.dl.mkdir()
        self.mgr = core.Manager()

    def _zip(self, name, body="x", age=86400):
        p = self.dl / name
        with zipfile.ZipFile(p, "w") as z:
            z.writestr("Lore/Lore.toc", body)
        t = p.stat().st_mtime - age
        os.utime(p, (t, t))
        return p

    def _find(self, filename, size=0, version="1.2"):
        pkg = Package("cf-1", "Lore", [], remote=Remote(version, version, "CF", None, 1, filename, size=size))
        return self.mgr.find_downloaded(pkg, [self.dl])

    def test_old_file_with_same_size(self):
        p = self._zip("Lore-1.2.zip")
        self.assertEqual(self._find("Lore-1.2.zip", p.stat().st_size), p)

    def test_browser_copy_newest_wins(self):
        self._zip("Lore-1.2.zip", age=9000)
        p = self._zip("Lore-1.2 (1).zip", age=10)
        self.assertEqual(self._find("Lore-1.2.zip", p.stat().st_size), p)

    def test_other_size_or_name_ignored(self):
        p = self._zip("Lore-1.2.zip")
        self.assertIsNone(self._find("Lore-1.2.zip", p.stat().st_size + 1))
        self.assertIsNone(self._find("Lore-1.3.zip", p.stat().st_size))

    def test_unknown_size_needs_version_in_name(self):
        p = self._zip("Lore-1.2.zip")
        self._zip("Lore.zip")
        self.assertEqual(self._find("Lore-1.2.zip"), p)
        self.assertIsNone(self._find("Lore.zip"))

    def test_broken_file_ignored(self):
        (self.dl / "Lore-1.2.zip").write_bytes(b"halb")
        self.assertIsNone(self._find("Lore-1.2.zip", 4))

    def test_no_remote(self):
        self.assertIsNone(self.mgr.find_downloaded(None, [self.dl]))
        self.assertIsNone(self.mgr.find_downloaded(Package("k", "n", []), [self.dl]))

    def test_cli_does_not_open_browser(self):
        p = self._zip("Lore-1.2.zip")
        pkg = Package("cf-1", "Lore", [], remote=Remote("1.2", "1.2", "CF", None, 1, "Lore-1.2.zip", size=p.stat().st_size))
        with mock.patch.object(self.mgr, "download_watch", lambda: dict(folders=[self.dl], ask=False)), \
                mock.patch.object(self.mgr, "open_browser") as browser, \
                mock.patch.object(self.mgr, "plan_zip", return_value="plan") as plan, \
                mock.patch.object(wfa_cli, "confirm_apply", return_value=[]):
            self.assertEqual(wfa_cli.browser_flow(self.mgr, "https://x", "cf-1", target=pkg), ("done", []))
        browser.assert_not_called()
        plan.assert_called_once_with(p, "cf-1")

    def test_gui_does_not_open_browser(self):
        try:
            import wfa_gui
        except (ImportError, ValueError):
            self.skipTest("GTK nicht installiert")
        p = self._zip("Lore-1.2.zip")
        pkg = Package("cf-1", "Lore", [], remote=Remote("1.2", "1.2", "CF", None, 1, "Lore-1.2.zip", size=p.stat().st_size))
        app = mock.Mock(mgr=self.mgr, fallback_pins={})
        with mock.patch.object(self.mgr, "download_watch", lambda: dict(folders=[self.dl], ask=False)), \
                mock.patch.object(self.mgr, "open_browser") as browser:
            wfa_gui.App.browser_queue(app, [("Lore", pkg, "https://x")])
        browser.assert_not_called()
        self.assertEqual(app.install_flow.call_args[0][0][0][0], p.name)


if __name__ == "__main__":
    unittest.main()
