#!/usr/bin/env python3
"""Einstiegspunkt: GUI (falls verfuegbar), sonst Kommandozeile."""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from wfa_i18n import _  # noqa: E402

CLI_FLAGS = {"--cli", "--check", "--update", "--quiet", "--run", "--addons-dir", "--export", "--import", "--snapshot", "--snapshots", "--restore-snapshot",
             "--cleanup", "--weakauras", "--sync", "--yes", "--apply", "--sets", "--set", "--char", "--errors", "--installations", "--use", "--launch",
             "--no-wait", "--patchday", "--patchcheck", "--packs", "--starter", "--companion", "--chars", "--gear", "--peril", "--status", "--json",
             "--version", "-h", "--help"}


def _restore_library_path():
    """Die Release-Datei (PyInstaller) setzt LD_LIBRARY_PATH auf ihr Entpackverzeichnis. Fuer dieses Programm hat der
    Lader den Wert beim Start schon gelesen; geerbt wuerden Browser, /bin/sh oder gh die mitgelieferten statt der
    eigenen Bibliotheken laden und abbrechen. Deshalb hier den urspruenglichen Wert wiederherstellen."""
    if not getattr(sys, "frozen", False):
        return
    orig = os.environ.pop("LD_LIBRARY_PATH_ORIG", None)
    if orig:
        os.environ["LD_LIBRARY_PATH"] = orig
    else:
        os.environ.pop("LD_LIBRARY_PATH", None)


def _wants_cli(argv):
    return any(a.split("=", 1)[0] in CLI_FLAGS for a in argv)


def _gui(argv):
    """-> Exit-Code oder None, wenn keine GUI verfuegbar ist."""
    if not (os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY")):
        return None
    try:
        import gi
        gi.require_version("Gtk", "3.0")
        from gi.repository import Gtk
        if not Gtk.init_check()[0]:
            return None
        import wfa_gui
    except ModuleNotFoundError as e:
        if e.name not in ("gi", "wfa_gui"):
            print(_("GUI nicht startbar ({error}); verwende Kommandozeile.").format(error=e), file=sys.stderr)
        return None
    except Exception as e:
        print(_("GUI nicht startbar ({error}); verwende Kommandozeile.").format(error=e), file=sys.stderr)
        return None
    return wfa_gui.main(argv)


def _setup_language():
    """Sprache vor dem ersten Text festlegen: WFA_LANG, sonst Einstellung "language", sonst Locale."""
    import json
    import wfa_i18n
    lang = os.environ.get("WFA_LANG")
    if not lang:
        try:
            import wfa_paths
            with open(wfa_paths.Paths().config_file, encoding="utf-8") as f:
                lang = json.load(f).get("language")
        except (OSError, ValueError, AttributeError):
            lang = None
    wfa_i18n.setup(lang if isinstance(lang, str) else "auto")


def _selftest_gfx():
    """Interne Prüfung für den Release-Build: Cairo-Anbindung und Bildformate sind im Programm enthalten."""
    try:
        import gi
        gi.require_version("Gdk", "3.0")
        gi.require_version("GdkPixbuf", "2.0")
        import cairo
        from gi.repository import Gdk, GdkPixbuf
        gi.require_foreign("cairo")
        surface = cairo.ImageSurface(cairo.FORMAT_ARGB32, 4, 4)
        pix = GdkPixbuf.Pixbuf.new(GdkPixbuf.Colorspace.RGB, False, 8, 4, 4)
        Gdk.cairo_set_source_pixbuf(cairo.Context(surface), pix, 0, 0)
        formats = {f.get_name() for f in GdkPixbuf.Pixbuf.get_formats()}
        missing = {"png", "jpeg"} - formats
        if missing:
            print("selftest-gfx: missing pixbuf formats: " + ", ".join(sorted(missing)), file=sys.stderr)
            return 1
    except Exception as e:  # noqa: BLE001 - jede Ausnahme ist hier ein Befund
        print("selftest-gfx: %s: %s" % (type(e).__name__, e), file=sys.stderr)
        return 1
    print("selftest-gfx: ok")
    return 0


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    _restore_library_path()
    if argv == ["--selftest-gfx"]:
        return _selftest_gfx()
    _setup_language()
    if "--install-desktop-entry" in argv:
        import wfa_core
        try:
            print(_("Startmenü-Eintrag angelegt: {path}").format(path=wfa_core.install_desktop_entry()))
        except OSError as e:
            print(e, file=sys.stderr)
            return 1
        return 0
    if not _wants_cli(argv):
        code = _gui(argv)
        if code is not None:
            return code
    import wfa_cli
    return wfa_cli.main(argv)


if __name__ == "__main__":
    sys.exit(main())
