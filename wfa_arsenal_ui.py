"""Ansicht „Charaktere“ (Arsenal, Gtk): eigene Charaktere mit Berufen, Ausrüstung und empfohlenen Addons.
Sie läuft als zweite Seite im Hauptfenster; der Dialog ist nur eine Hülle für Aufrufer ohne Hauptfenster.
Die Arbeit steckt in wfa_arsenal; hier nur Anzeige und Bedienung."""
from __future__ import annotations

import datetime
import math
import threading
import time
from pathlib import Path

import gi

gi.require_version("Gtk", "3.0")
gi.require_version("Gdk", "3.0")
from gi.repository import Gdk, GdkPixbuf, GLib, Gtk, Pango  # noqa: E402

try:
    # Ausdrücklicher Import, damit PyInstaller pycairo mitpackt; ohne ihn bleiben alle Zeichenflächen leer.
    import cairo  # noqa: E402,F401
    gi.require_foreign("cairo")
    HAVE_CAIRO = True
except Exception:  # noqa: BLE001 - fehlt die Anbindung, zeigen die Felder Ersatz statt nichts
    HAVE_CAIRO = False

import wfa_arsenal as A  # noqa: E402
import wfa_companion as C  # noqa: E402
import wfa_expert as X  # noqa: E402
import wfa_gui as G  # noqa: E402
import wfa_icons as I  # noqa: E402
from wfa_i18n import _, ngettext  # noqa: E402

# Spalten der Empfehlungsliste
R_CHECK, R_SENS, R_NAME, R_WHY, R_ID, R_STATE = range(6)

ACCOUNT_KEY = "__account__"
SLOT_PX = 44
# Anordnung wie im Charakterfenster des Spiels (Platznummern, siehe A.SLOT_NAMES)
LEFT_SLOTS = (1, 2, 3, 15, 5, 4, 19, 9)
RIGHT_SLOTS = (10, 6, 7, 8, 11, 12, 13, 14)
BOTTOM_SLOTS = (16, 17, 18)
PROF_BAR = (0.11, 0.42, 0.68)
GOLD = (0.9, 0.78, 0.4)

CSS = """
.wfa-doll { background-color: #14161c; background-image: none; border: 1px solid #5a4a22; border-radius: 6px; }
.wfa-doll label { color: #d9d4c3; }
.wfa-doll .wfa-doll-dim { color: #8d8a80; font-size: 85%; }
.wfa-doll .wfa-doll-name { color: #ffffff; font-size: 22px; font-weight: bold; text-shadow: 0 1px 3px #000000; }
.wfa-doll .wfa-doll-ilvl { color: #ffd100; font-size: 23px; font-weight: bold; text-shadow: 0 1px 3px #000000; }
.wfa-doll.wfa-hero { background-color: transparent; background-image: none; border: none; }
.wfa-bar-text { color: #ffffff; font-weight: bold; text-shadow: 0 1px 2px #000000; }
.wfa-card { border: 1px solid alpha(currentColor, 0.25); border-radius: 6px; padding: 8px; }
.wfa-note { background-color: alpha(#c9a227, 0.18); border: 1px solid alpha(#c9a227, 0.6); border-radius: 4px; padding: 4px 8px; }
.wfa-frame { border: 1px solid alpha(currentColor, 0.3); border-radius: 6px; padding: 3px; }
.wfa-frame scrolledwindow { border: none; }
list.wfa-clist, list.wfa-clist row { background-color: transparent; background-image: none; border: none; box-shadow: none; }
list.wfa-clist row { padding: 3px 4px; outline-style: none; }
list.wfa-clist row:selected, list.wfa-clist row:hover { background-color: transparent; }
.wfa-ccard { background-color: #161922; border: 1px solid #070810; border-radius: 6px; padding: 7px 9px 7px 7px; }
.wfa-ccard label { color: #d9d4c3; }
.wfa-ccard .wfa-cname { font-weight: bold; font-size: 110%; text-shadow: 0 1px 2px #000000; }
.wfa-ccard .wfa-csub { color: #cfcbbb; font-size: 90%; }
.wfa-ccard .wfa-cloc { color: #8d8a80; font-size: 82%; }
list.wfa-clist row:hover .wfa-ccard { border-color: alpha(#e6c66a, 0.45); }
list.wfa-clist row:selected .wfa-ccard { border-color: #f0d37a; box-shadow: 0 0 9px alpha(#f0d37a, 0.75), inset 0 0 0 1px alpha(#f0d37a, 0.55); }
.wfa-cc-account { background-image: linear-gradient(to right, alpha(#c9a227, 0.35), alpha(#c9a227, 0.05) 80%); border-left: 5px solid #c9a227; }
.wfa-panel { background-color: #14161c; border: 1px solid #5a4a22; border-radius: 6px; padding: 9px 11px; }
.wfa-panel label { color: #d9d4c3; }
.wfa-panel .wfa-pdim { color: #8d8a80; font-size: 88%; }
.wfa-panel .wfa-ptitle { color: #e6c66a; font-weight: bold; font-size: 105%; }
.wfa-panel .wfa-pnum { color: #ffffff; font-size: 24px; font-weight: bold; }
.wfa-panel .wfa-psub { color: #d9d4c3; font-size: 95%; }
.wfa-panel-hi { background-image: linear-gradient(#2a2412, #181a1f); border: 1px solid #c9a227; }
.wfa-chip { background-color: alpha(#c9a227, 0.22); border-radius: 9px; padding: 0 7px; }
.wfa-chip label { color: #f0d37a; font-size: 85%; }
.wfa-heading { font-weight: bold; font-size: 105%; margin-top: 4px; }
"""


def _class_css():
    """Je Klasse eine Karte mit Farbverlauf und Leiste in der Klassenfarbe sowie ein Namens-Farbton."""
    out = []
    for cf, hexc in A.CLASS_COLORS.items():
        r, g, b = (int(round(v * 255)) for v in _rgb(hexc))
        out.append(".wfa-cc-%s { background-image: linear-gradient(to right, rgba(%d,%d,%d,0.38), rgba(%d,%d,%d,0.06) 82%%); "
                   "border-left: 5px solid %s; }" % (cf, r, g, b, r, g, b, hexc))
        out.append(".wfa-ccard .wfa-cn-%s { color: %s; }" % (cf, hexc))
    return "\n".join(out)


_css = {"done": False}


def _apply_css():
    scr = Gdk.Screen.get_default()
    if _css["done"] or scr is None:
        return
    prov = Gtk.CssProvider()
    try:
        prov.load_from_data((CSS + _class_css()).encode())
    except GLib.Error:
        return
    Gtk.StyleContext.add_provider_for_screen(scr, prov, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION + 1)
    _css["done"] = True


def _rgb(hexcolor, default=(0.6, 0.6, 0.6)):
    c = Gdk.RGBA()
    return (c.red, c.green, c.blue) if hexcolor and c.parse(hexcolor) else default


def _dim(text="", **kw):
    lab = Gtk.Label(xalign=0, yalign=0, wrap=True, max_width_chars=70, label=text, **kw)
    lab.get_style_context().add_class("wfa-dim")
    return lab


def _head(text):
    lab = Gtk.Label(xalign=0, margin_top=6)
    lab.set_markup("<b>%s</b>" % X.esc(text))
    return lab


def _cls(widget, *names):
    for n in names:
        widget.get_style_context().add_class(n)
    return widget


def _reveal(widget):
    """Zeigt ein Widget samt Inhalt, obwohl es für show_all() des Dialogs gesperrt ist (no_show_all)."""
    widget.set_no_show_all(False)
    widget.show_all()
    widget.set_no_show_all(True)


def money_markup(copper):
    """Gold, Silber, Kupfer in Münzfarben."""
    g, rest = divmod(max(0, int(copper or 0)), 10000)
    s, c = divmod(rest, 100)
    bits = []
    if g:
        bits.append('<span foreground="#ffd700">%s %s</span>' % (f"{g:,}".replace(",", "."), X.esc(_("Gold"))))
    if s or g:
        bits.append('<span foreground="#c8ccd2">%d %s</span>' % (s, X.esc(_("Silber"))))
    bits.append('<span foreground="#c87533">%d %s</span>' % (c, X.esc(_("Kupfer"))))
    return "  ".join(bits)


def money_big(copper):
    """Für Kennzahl-Kacheln: großer Betrag (Gold, sonst Silber/Kupfer) und kleiner Rest, beides in Münzfarben."""
    g, rest = divmod(max(0, int(copper or 0)), 10000)
    s, c = divmod(rest, 100)
    if g:
        return ('<span foreground="#ffd700">%s %s</span>' % (f"{g:,}".replace(",", "."), X.esc(_("Gold"))),
                '<span foreground="#c8ccd2">%d %s</span>  <span foreground="#c87533">%d %s</span>' % (s, X.esc(_("Silber")), c, X.esc(_("Kupfer"))))
    if s:
        return ('<span foreground="#c8ccd2">%d %s</span>' % (s, X.esc(_("Silber"))), '<span foreground="#c87533">%d %s</span>' % (c, X.esc(_("Kupfer"))))
    return '<span foreground="#c87533">%d %s</span>' % (c, X.esc(_("Kupfer"))), ""


# ---------------------------------------------------------------- Zeichnen (Cairo, nichts Fremdes)

def _glyph(cr, slot, cx, cy, r):
    """Einfaches Platzsymbol aus Linien und Formen."""
    cr.set_line_width(max(1.5, r / 6))
    cr.set_line_cap(1)
    if slot == 1:       # Kopf: Helm
        cr.arc(cx, cy, r, math.pi, 0)
        cr.line_to(cx + r, cy + r * 0.8)
        cr.line_to(cx - r, cy + r * 0.8)
        cr.close_path()
    elif slot == 2:     # Hals: Kette
        cr.arc(cx, cy - r * 0.2, r * 0.8, 0.15 * math.pi, 0.85 * math.pi)
        cr.new_sub_path()
        cr.arc(cx, cy + r * 0.8, r * 0.25, 0, 2 * math.pi)
    elif slot == 3:     # Schultern
        cr.arc(cx - r * 0.55, cy + r * 0.2, r * 0.55, math.pi, 0)
        cr.new_sub_path()
        cr.arc(cx + r * 0.55, cy + r * 0.2, r * 0.55, math.pi, 0)
    elif slot == 15:    # Rücken: Umhang
        cr.move_to(cx - r * 0.5, cy - r)
        cr.line_to(cx + r * 0.5, cy - r)
        cr.line_to(cx + r, cy + r)
        cr.line_to(cx - r, cy + r)
        cr.close_path()
    elif slot in (4, 5):    # Hemd, Brust
        cr.move_to(cx - r, cy - r)
        cr.line_to(cx - r * 0.4, cy - r)
        cr.line_to(cx, cy - r * 0.5)
        cr.line_to(cx + r * 0.4, cy - r)
        cr.line_to(cx + r, cy - r)
        cr.line_to(cx + r * 0.7, cy + r)
        cr.line_to(cx - r * 0.7, cy + r)
        cr.close_path()
    elif slot == 19:    # Wappenrock: Fahne
        cr.rectangle(cx - r * 0.6, cy - r, r * 1.2, r * 1.3)
        cr.move_to(cx - r * 0.6, cy + r * 0.3)
        cr.line_to(cx, cy + r)
        cr.line_to(cx + r * 0.6, cy + r * 0.3)
    elif slot == 9:     # Handgelenke: zwei Spangen
        cr.rectangle(cx - r, cy - r * 0.7, r * 2, r * 0.45)
        cr.rectangle(cx - r, cy + r * 0.25, r * 2, r * 0.45)
    elif slot == 10:    # Hände: Handschuh
        cr.rectangle(cx - r * 0.6, cy - r * 0.1, r * 1.2, r * 1.0)
        for i in range(4):
            cr.rectangle(cx - r * 0.6 + i * r * 0.32, cy - r, r * 0.26, r * 0.9)
    elif slot == 6:     # Taille: Gürtel
        cr.rectangle(cx - r, cy - r * 0.3, r * 2, r * 0.6)
        cr.rectangle(cx - r * 0.3, cy - r * 0.5, r * 0.6, r)
    elif slot == 7:     # Beine
        cr.rectangle(cx - r * 0.8, cy - r, r * 0.7, r * 2)
        cr.rectangle(cx + r * 0.1, cy - r, r * 0.7, r * 2)
    elif slot == 8:     # Füße: Stiefel
        cr.move_to(cx - r * 0.5, cy - r)
        cr.line_to(cx - r * 0.5, cy + r * 0.4)
        cr.line_to(cx + r, cy + r * 0.4)
        cr.line_to(cx + r, cy + r)
        cr.line_to(cx - r * 0.5, cy + r)
        cr.line_to(cx - r * 0.5, cy + r * 0.4)
    elif slot in (11, 12):  # Ringe
        cr.arc(cx, cy + r * 0.2, r * 0.7, 0, 2 * math.pi)
        cr.new_sub_path()
        cr.arc(cx, cy - r * 0.7, r * 0.25, 0, 2 * math.pi)
    elif slot in (13, 14):  # Schmuck: Raute
        cr.move_to(cx, cy - r)
        cr.line_to(cx + r * 0.8, cy)
        cr.line_to(cx, cy + r)
        cr.line_to(cx - r * 0.8, cy)
        cr.close_path()
    elif slot == 16:    # Waffenhand: Schwert
        cr.move_to(cx - r * 0.8, cy + r * 0.8)
        cr.line_to(cx + r * 0.7, cy - r * 0.7)
        cr.move_to(cx - r * 0.6, cy + r * 0.1)
        cr.line_to(cx - r * 0.1, cy + r * 0.6)
    elif slot == 17:    # Nebenhand: Schild
        cr.move_to(cx - r * 0.8, cy - r * 0.8)
        cr.line_to(cx + r * 0.8, cy - r * 0.8)
        cr.line_to(cx + r * 0.8, cy)
        cr.curve_to(cx + r * 0.8, cy + r * 0.6, cx, cy + r, cx, cy + r)
        cr.curve_to(cx, cy + r, cx - r * 0.8, cy + r * 0.6, cx - r * 0.8, cy)
        cr.close_path()
    else:               # Distanz: Bogen
        cr.arc(cx - r * 0.3, cy, r, -0.45 * math.pi, 0.45 * math.pi)
        cr.move_to(cx - r * 0.3 + r * math.cos(-0.45 * math.pi), cy + r * math.sin(-0.45 * math.pi))
        cr.line_to(cx - r * 0.3 + r * math.cos(0.45 * math.pi), cy + r * math.sin(0.45 * math.pi))
    cr.stroke()


def _letter(cr, text, w, h, rgb, size):
    cr.select_font_face("Sans", 0, 1)
    cr.set_font_size(size)
    ext = cr.text_extents(text)
    cr.move_to((w - ext.width) / 2 - ext.x_bearing, (h - ext.height) / 2 - ext.y_bearing)
    cr.set_source_rgb(*rgb)
    cr.show_text(text)
    cr.new_path()


def _put_pixbuf(cr, pix, x, y, w, h):
    sx, sy = w / pix.get_width(), h / pix.get_height()
    cr.save()
    cr.translate(x, y)
    cr.scale(sx, sy)
    Gdk.cairo_set_source_pixbuf(cr, pix, 0, 0)
    cr.paint()
    cr.restore()


class _DrawTile(Gtk.DrawingArea):
    """Quadratisches oder rundes Feld mit einem Zeichner; später lässt sich ein geladenes Bild einsetzen."""

    def __init__(self, size, painter):
        super().__init__()
        self.size, self.painter, self.pix = size, painter, None
        self.set_size_request(size, size)
        self.set_valign(Gtk.Align.START)
        self.connect("draw", self.on_draw)

    def on_draw(self, _w, cr):
        self.painter(cr, self.size, self.size, self.pix)
        return False

    def set_pixbuf(self, pix):
        self.pix = pix
        self.queue_draw()


_FALLBACK_CSS = set()


class _PlainTile(Gtk.EventBox):
    """Ersatz ohne Cairo: Rahmen per CSS, darin Bild oder Anfangsbuchstabe."""

    def __init__(self, size, painter):
        super().__init__()
        self.size, self.pix = size, None
        rgb, text = getattr(painter, "fallback", ((0.6, 0.55, 0.4), "?"))
        hexc = "#%02x%02x%02x" % tuple(int(max(0, min(1, v)) * 255) for v in rgb)
        cls = "wfa-tile-" + hexc[1:]
        if cls not in _FALLBACK_CSS:
            _FALLBACK_CSS.add(cls)
            css = Gtk.CssProvider()
            css.load_from_data(("." + cls + " { border: 2px solid " + hexc + "; background-color: #14161c; }").encode())
            Gtk.StyleContext.add_provider_for_screen(Gdk.Screen.get_default(), css, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION + 1)
        self.get_style_context().add_class(cls)
        self.set_size_request(size, size)
        self.set_valign(Gtk.Align.START)
        self.set_halign(Gtk.Align.START)
        self.image = Gtk.Image()
        self.label = Gtk.Label()
        self.label.set_markup('<span foreground="%s" weight="bold" size="%d">%s</span>' % (hexc, max(8, size // 3) * 1024, GLib.markup_escape_text(text or "")))
        self.stack = Gtk.Stack()
        self.stack.add_named(self.label, "text")
        self.stack.add_named(self.image, "image")
        self.add(self.stack)
        self.show_all()
        self.stack.set_visible_child_name("text")

    def set_pixbuf(self, pix):
        self.pix = pix
        if pix is None:
            self.stack.set_visible_child_name("text")
            return
        n = max(8, self.size - 6)
        self.image.set_from_pixbuf(pix.scale_simple(n, n, GdkPixbuf.InterpType.BILINEAR))
        self.stack.set_visible_child_name("image")


def Tile(size, painter):
    return (_DrawTile if HAVE_CAIRO else _PlainTile)(size, painter)


def slot_painter(slot, item):
    color = _rgb(A.QUALITY_COLORS.get(item.quality) if item else None, (0.35, 0.33, 0.3))

    def paint(cr, w, h, pix):
        cr.set_source_rgb(0.08, 0.09, 0.11)
        cr.rectangle(0, 0, w, h)
        cr.fill()
        if item is None:
            cr.set_source_rgba(0.55, 0.52, 0.42, 0.55)
            _glyph(cr, slot, w / 2, h / 2, w * 0.25)
        elif pix is not None:
            _put_pixbuf(cr, pix, 2, 2, w - 4, h - 4)
        else:
            cr.set_source_rgba(color[0], color[1], color[2], 0.18)
            cr.rectangle(2, 2, w - 4, h - 4)
            cr.fill()
            _letter(cr, (item.name or "?")[:1].upper(), w, h, color, h * 0.5)
        cr.set_line_width(2)
        cr.set_source_rgba(color[0], color[1], color[2], 1.0 if item else 0.5)
        cr.rectangle(1, 1, w - 2, h - 2)
        cr.stroke()
    paint.fallback = (color if item else (0.45, 0.43, 0.36),
                      (item.name or "?")[:1].upper() if item else _(A.SLOT_NAMES.get(slot, "?"))[:1])
    return paint


def crest_painter(class_file, label):
    color = _rgb(A.CLASS_COLORS.get(class_file), (0.7, 0.65, 0.4))

    def paint(cr, w, h, pix):
        c = w / 2
        cr.set_source_rgb(0.08, 0.09, 0.11)
        cr.arc(c, c, c - 2, 0, 2 * math.pi)
        cr.fill()
        if pix is not None:
            cr.save()
            cr.arc(c, c, c - 8, 0, 2 * math.pi)
            cr.clip()
            _put_pixbuf(cr, pix, 8, 8, w - 16, h - 16)
            cr.restore()
        else:
            cr.set_source_rgba(color[0], color[1], color[2], 0.22)
            cr.arc(c, c, c - 8, 0, 2 * math.pi)
            cr.fill()
            _letter(cr, (label or "?")[:1].upper(), w, h, color, h * 0.5)
        cr.set_source_rgb(*color)
        cr.set_line_width(4)
        cr.arc(c, c, c - 3, 0, 2 * math.pi)
        cr.stroke()
        cr.set_line_width(1)
        cr.set_source_rgba(1, 1, 1, 0.35)
        cr.arc(c, c, c - 8, 0, 2 * math.pi)
        cr.stroke()
    paint.fallback = (color, (label or "?")[:1].upper())
    return paint


def prof_painter(name):
    def paint(cr, w, h, pix):
        cr.set_source_rgb(0.08, 0.09, 0.11)
        cr.rectangle(0, 0, w, h)
        cr.fill()
        if pix is not None:
            _put_pixbuf(cr, pix, 2, 2, w - 4, h - 4)
        else:
            _letter(cr, (name or "?")[:1].upper(), w, h, (0.85, 0.72, 0.3), h * 0.5)
        cr.set_source_rgb(0.79, 0.64, 0.15)
        cr.set_line_width(2)
        cr.rectangle(1, 1, w - 2, h - 2)
        cr.stroke()
    paint.fallback = ((0.79, 0.64, 0.15), (name or "?")[:1].upper())
    return paint


def shield_painter(cr, w, h, _pix):
    cr.set_source_rgb(0.9, 0.78, 0.35)
    cr.move_to(w * 0.15, h * 0.1)
    cr.line_to(w * 0.85, h * 0.1)
    cr.line_to(w * 0.85, h * 0.5)
    cr.curve_to(w * 0.85, h * 0.8, w * 0.5, h * 0.95, w * 0.5, h * 0.95)
    cr.curve_to(w * 0.5, h * 0.95, w * 0.15, h * 0.8, w * 0.15, h * 0.5)
    cr.close_path()
    cr.fill()
    cr.set_source_rgb(0.5, 0.35, 0.05)
    cr.set_line_width(1.5)
    cr.move_to(w * 0.3, h * 0.45)
    cr.line_to(w * 0.46, h * 0.62)
    cr.line_to(w * 0.72, h * 0.3)
    cr.stroke()


shield_painter.fallback = ((0.9, 0.78, 0.35), "✓")


def trim(text, n):
    return text if len(text) <= n else text[:n - 1] + "…"


# ---------------------------------------------------------------- Statistik: Zeit, Symbole, Diagramme

def fmt_duration(seconds):
    """Spielzeit kurz und lesbar: „2 T. 3 Std.“, „5 Std. 12 Min.“, „40 Min.“."""
    sec = max(0, int(seconds or 0))
    d, rest = divmod(sec, 86400)
    h, rest = divmod(rest, 3600)
    m = rest // 60
    if d:
        return _("{d} T. {h} Std.").format(d=d, h=h)
    if h:
        return _("{h} Std. {m} Min.").format(h=h, m=m)
    return _("{m} Min.").format(m=m)


def fmt_day(ts):
    return time.strftime(_("%d.%m.%Y, %H:%M"), time.localtime(ts))


def fmt_num(n):
    return f"{int(n):,}".replace(",", ".")


KIND_COLORS = {"level": "#ffd100", "achievement": "#f0d37a", "loot": "#a335ee", "ilvl": "#40d060", "quests": "#ffd100",
               "money": "#ffd700", "zones": "#4aa8ff", "deaths": "#c9c6b8", "time": "#c9c6b8", "sessions": "#c9c6b8",
               "chars": "#e6c66a"}


def kind_painter(kind):
    """Kleines gezeichnetes Symbol je Art von Kennzahl oder Highlight (nichts Fremdes)."""
    color = _rgb(KIND_COLORS.get(kind, "#c9c6b8"))

    def paint(cr, w, h, _pix):
        cx, cy, r = w / 2, h / 2, min(w, h) * 0.34
        cr.set_source_rgba(color[0], color[1], color[2], 0.16)
        cr.arc(cx, cy, min(w, h) / 2 - 1, 0, 2 * math.pi)
        cr.fill()
        cr.set_source_rgb(*color)
        cr.set_line_width(max(1.4, r / 4.5))
        cr.set_line_cap(1)
        cr.set_line_join(1)
        if kind == "level":         # Pfeil nach oben
            cr.move_to(cx, cy + r)
            cr.line_to(cx, cy - r * 0.9)
            cr.move_to(cx - r * 0.8, cy - r * 0.1)
            cr.line_to(cx, cy - r * 0.95)
            cr.line_to(cx + r * 0.8, cy - r * 0.1)
            cr.stroke()
        elif kind == "achievement":  # Stern
            for i in range(10):
                rad = r * (1.05 if i % 2 == 0 else 0.45)
                ang = -math.pi / 2 + i * math.pi / 5
                (cr.move_to if i == 0 else cr.line_to)(cx + rad * math.cos(ang), cy + rad * math.sin(ang))
            cr.close_path()
            cr.fill()
        elif kind == "loot":        # Edelstein
            cr.move_to(cx - r * 0.8, cy - r * 0.3)
            cr.line_to(cx - r * 0.45, cy - r * 0.85)
            cr.line_to(cx + r * 0.45, cy - r * 0.85)
            cr.line_to(cx + r * 0.8, cy - r * 0.3)
            cr.line_to(cx, cy + r * 0.95)
            cr.close_path()
            cr.fill()
        elif kind == "ilvl":        # zwei Winkel nach oben
            for dy in (-0.25, 0.4):
                cr.move_to(cx - r * 0.8, cy + r * (dy + 0.3))
                cr.line_to(cx, cy + r * (dy - 0.4))
                cr.line_to(cx + r * 0.8, cy + r * (dy + 0.3))
            cr.stroke()
        elif kind == "quests":      # Ausrufezeichen
            cr.move_to(cx, cy - r * 0.9)
            cr.line_to(cx, cy + r * 0.25)
            cr.stroke()
            cr.arc(cx, cy + r * 0.78, r * 0.16, 0, 2 * math.pi)
            cr.fill()
        elif kind == "money":       # Münze
            cr.arc(cx, cy, r * 0.85, 0, 2 * math.pi)
            cr.stroke()
            cr.arc(cx, cy, r * 0.4, 0, 2 * math.pi)
            cr.fill()
        elif kind == "zones":       # Fahne
            cr.move_to(cx - r * 0.55, cy + r)
            cr.line_to(cx - r * 0.55, cy - r)
            cr.stroke()
            cr.move_to(cx - r * 0.55, cy - r * 0.9)
            cr.line_to(cx + r * 0.85, cy - r * 0.45)
            cr.line_to(cx - r * 0.55, cy)
            cr.close_path()
            cr.fill()
        elif kind == "deaths":      # Totenkopf
            cr.arc(cx, cy - r * 0.2, r * 0.75, 0, 2 * math.pi)
            cr.fill()
            cr.rectangle(cx - r * 0.4, cy + r * 0.3, r * 0.8, r * 0.6)
            cr.fill()
            cr.set_source_rgb(0.08, 0.09, 0.11)
            for dx in (-0.3, 0.3):
                cr.arc(cx + r * dx, cy - r * 0.25, r * 0.2, 0, 2 * math.pi)
                cr.fill()
        elif kind in ("time", "sessions"):  # Uhr
            cr.arc(cx, cy, r * 0.9, 0, 2 * math.pi)
            cr.stroke()
            cr.move_to(cx, cy - r * 0.55)
            cr.line_to(cx, cy)
            cr.line_to(cx + r * 0.4, cy + r * 0.25)
            cr.stroke()
        else:                        # Charaktere: drei Köpfe
            for dx, k in ((-0.6, 0.55), (0.6, 0.55), (0, 0.75)):
                cr.arc(cx + r * dx, cy + r * (0.15 if dx else -0.05), r * k * 0.6, 0, 2 * math.pi)
                cr.fill()
    paint.fallback = (color, {"level": "↑", "loot": "◆", "quests": "!", "money": "●", "deaths": "☠"}.get(kind, "•"))
    return paint


def account_painter(w_unused=None):
    """Wappen der Kontokarte: Goldring mit drei Köpfen."""
    paint = kind_painter("chars")

    def draw(cr, w, h, pix):
        c = w / 2
        cr.set_source_rgb(0.08, 0.09, 0.11)
        cr.arc(c, c, c - 2, 0, 2 * math.pi)
        cr.fill()
        cr.save()
        cr.translate(w * 0.11, h * 0.11)
        paint(cr, w * 0.78, h * 0.78, pix)
        cr.restore()
        cr.set_source_rgb(0.79, 0.64, 0.15)
        cr.set_line_width(3)
        cr.arc(c, c, c - 3, 0, 2 * math.pi)
        cr.stroke()
    draw.fallback = ((0.79, 0.64, 0.15), "∑")
    return draw


def circle_crop(pix, size):
    """Quadratischer Ausschnitt aus der oberen Mitte eines Bildes (dort ist meist das Gesicht), size x size."""
    w, h = pix.get_width(), pix.get_height()
    side = min(w, h)
    x = (w - side) // 2
    y = int((h - side) * 0.3)
    sq = pix.new_subpixbuf(x, y, side, side)
    return sq.scale_simple(size, size, GdkPixbuf.InterpType.BILINEAR)


def _round_rect(cr, x, y, w, h, r):
    cr.new_sub_path()
    cr.arc(x + w - r, y + r, r, -math.pi / 2, 0)
    cr.arc(x + w - r, y + h - r, r, 0, math.pi / 2)
    cr.arc(x + r, y + h - r, r, math.pi / 2, math.pi)
    cr.arc(x + r, y + r, r, math.pi, 3 * math.pi / 2)
    cr.close_path()


class _Hero(Gtk.Box):
    """Rahmen mit Heldenbild als Hintergrund (Zuschnitt „cover“, Mitte, abgedunkelt) oder einem gezeichneten
    Verlauf in Klassenfarbe. Das auf die Fenstergröße skalierte Bild wird nur bei neuer Größe neu berechnet."""

    def __init__(self, **kw):
        super().__init__(**kw)
        self.pix = None
        self.color = (0.6, 0.55, 0.4)
        self.letter = "?"
        self.inner = None           # Widget, dessen Spalten abgedunkelt werden (Ausrüstungsplätze)
        self.cache = (None, None)   # ((Breite, Höhe), Oberfläche)
        self.timer = 0
        self.ready = False
        self.connect("draw", self.paint)

    def set_pixbuf(self, pix):
        self.pix = pix
        self.cache = (None, None)
        self.queue_draw()

    def set_class(self, class_file, letter):
        self.color = _rgb(A.CLASS_COLORS.get(class_file), (0.6, 0.55, 0.4))
        self.letter = (letter or "?")[:1].upper()
        self.queue_draw()

    def build_cover(self, w, h):
        pw, ph = self.pix.get_width(), self.pix.get_height()
        k = max(w / pw, h / ph)
        nw, nh = max(w, int(pw * k + 0.5)), max(h, int(ph * k + 0.5))
        big = self.pix.scale_simple(nw, nh, GdkPixbuf.InterpType.BILINEAR)
        crop = big.new_subpixbuf((nw - w) // 2, int((nh - h) * 0.35), w, h)
        surf = cairo.ImageSurface(cairo.FORMAT_RGB24, w, h)
        cr = cairo.Context(surf)
        Gdk.cairo_set_source_pixbuf(cr, crop, 0, 0)
        cr.paint()
        self.cache = ((w, h), surf)
        return surf

    def cover(self, w, h, now=False):
        """Zugeschnittene Fläche; bei neuer Größe (Fenster wird gezogen) erst nach kurzer Ruhe neu berechnet,
        bis dahin bleibt die alte stehen."""
        if self.cache[0] == (w, h):
            return self.cache[1]
        if now or self.cache[1] is None:
            return self.build_cover(w, h)
        if self.ready:
            self.ready = False
            return self.build_cover(w, h)
        if not self.timer:
            def later():
                self.timer, self.ready = 0, True
                self.queue_draw()
                return False
            self.timer = GLib.timeout_add(120, later)
        return self.cache[1]

    def paint(self, _w, cr):
        w, h = self.get_allocated_width(), self.get_allocated_height()
        if w < 8 or h < 8:
            return False
        cr.save()
        _round_rect(cr, 0.5, 0.5, w - 1, h - 1, 6)
        cr.clip_preserve()
        r, g, b = self.color
        if self.pix is not None:
            cr.set_source_surface(self.cover(w, h), 0, 0)
            cr.paint()
        else:
            grad = cairo.LinearGradient(0, 0, 0, h)
            grad.add_color_stop_rgb(0, 0.07 + r * 0.22, 0.07 + g * 0.22, 0.09 + b * 0.22)
            grad.add_color_stop_rgb(1, 0.05, 0.055, 0.07)
            cr.set_source(grad)
            cr.paint()
            glow = cairo.RadialGradient(w / 2, h * 0.38, 0, w / 2, h * 0.38, min(w, h) * 0.55)    # Leuchten in Klassenfarbe
            glow.add_color_stop_rgba(0, r, g, b, 0.26)
            glow.add_color_stop_rgba(1, r, g, b, 0.0)
            cr.set_source(glow)
            cr.paint()
            cr.set_source_rgba(r, g, b, 0.10)      # Wappen-Wasserzeichen: Ring und Anfangsbuchstabe
            cr.set_line_width(max(3.0, min(w, h) * 0.02))
            cr.arc(w / 2, h * 0.38, min(w, h) * 0.34, 0, 2 * math.pi)
            cr.stroke()
            _letter(cr, self.letter, w, h * 0.76, (r * 0.5, g * 0.5, b * 0.5), min(w, h) * 0.5)
        # Abdunkeln: außen (Ausrüstungsplätze) stark, in der Mitte leicht, unten für den Text
        x0, x1 = 0.0, float(w)
        if self.inner is not None and self.inner.get_allocated_width() > 1:
            al = self.inner.get_allocation()
            x0, x1 = float(al.x), float(al.x + al.width)
        span = max(1.0, x1 - x0)
        side = cairo.LinearGradient(0, 0, w, 0)
        for pos, a in ((0, 0.82), (x0 / w, 0.82), ((x0 + span * 0.3) / w, 0.74), ((x0 + span * 0.42) / w, 0.12),
                       ((x0 + span * 0.58) / w, 0.12), ((x0 + span * 0.7) / w, 0.74), (x1 / w, 0.82), (1, 0.82)):
            side.add_color_stop_rgba(min(1.0, max(0.0, pos)), 0.05, 0.055, 0.07, a)
        cr.set_source(side)
        cr.paint()
        if self.pix is not None:
            bot = cairo.LinearGradient(0, h * 0.45, 0, h)
            bot.add_color_stop_rgba(0, 0.05, 0.055, 0.07, 0.0)
            bot.add_color_stop_rgba(1, 0.05, 0.055, 0.07, 0.78)
            cr.set_source(bot)
            cr.paint()
        cr.restore()
        _round_rect(cr, 0.5, 0.5, w - 1, h - 1, 6)
        cr.set_source_rgb(0.35, 0.29, 0.13)
        cr.set_line_width(1)
        cr.stroke()
        return False


class _Bars(Gtk.DrawingArea):
    """Balkendiagramm (Spielzeit je Tag): Werte in Sekunden, Beschriftung unten, Stundenskala links."""

    def __init__(self, height=170):
        super().__init__()
        self.data = []
        self.color = GOLD
        self.set_size_request(260, height)
        self.set_hexpand(True)
        self.connect("draw", self.paint)

    def set_data(self, data, color=GOLD):
        """data: Liste (Beschriftung, Sekunden)."""
        self.data, self.color = list(data), color
        self.queue_draw()

    def paint(self, _w, cr):
        w, h = self.get_allocated_width(), self.get_allocated_height()
        n = len(self.data)
        cr.select_font_face("Sans", 0, 0)
        cr.set_font_size(11)
        left, bottom, top = 54, 22, 8
        if not n or w < left + 20:
            return False
        peak = max(v for _l, v in self.data) or 0
        step = 3600 if peak <= 4 * 3600 else 7200 if peak <= 10 * 3600 else 14400
        top_val = max(step, math.ceil(peak / step) * step)
        ph = h - bottom - top
        cr.set_line_width(1)
        for i in range(0, int(top_val // step) + 1):
            y = top + ph - ph * (i * step) / top_val
            cr.set_source_rgba(1, 1, 1, 0.10)
            cr.move_to(left, y + 0.5)
            cr.line_to(w - 4, y + 0.5)
            cr.stroke()
            cr.set_source_rgba(0.85, 0.83, 0.76, 0.85)
            txt = _("{h} Std.").format(h=i * step // 3600)
            ext = cr.text_extents(txt)
            cr.move_to(left - 6 - ext.width, y + 4)
            cr.show_text(txt)
        slot = (w - left - 4) / n
        every = 1 if slot >= 40 else 2
        for i, (lab, val) in enumerate(self.data):
            x = left + i * slot
            bw = max(4, slot * 0.62)
            bh = ph * val / top_val
            if val:
                grad = cairo.LinearGradient(0, top + ph - bh, 0, top + ph)
                grad.add_color_stop_rgb(0, *self.color)
                grad.add_color_stop_rgb(1, self.color[0] * 0.55, self.color[1] * 0.55, self.color[2] * 0.55)
                cr.set_source(grad)
                cr.rectangle(x + (slot - bw) / 2, top + ph - bh, bw, bh)
                cr.fill()
            if i % every == 0:
                cr.set_source_rgba(0.85, 0.83, 0.76, 0.85)
                ext = cr.text_extents(lab)
                cr.move_to(x + slot / 2 - ext.width / 2, h - 6)
                cr.show_text(lab)
        return False


class _HBar(Gtk.DrawingArea):
    """Waagerechter Balken (Anteil 0..1) in einer Farbe, für die Spielzeit je Charakter."""

    def __init__(self, frac, color):
        super().__init__()
        self.frac, self.color = frac, color
        self.set_size_request(80, 14)
        self.set_hexpand(True)
        self.set_valign(Gtk.Align.CENTER)
        self.connect("draw", self.paint)

    def paint(self, _w, cr):
        w, h = self.get_allocated_width(), self.get_allocated_height()
        _round_rect(cr, 0.5, 0.5, w - 1, h - 1, 4)
        cr.set_source_rgba(1, 1, 1, 0.07)
        cr.fill_preserve()
        cr.set_source_rgba(1, 1, 1, 0.12)
        cr.set_line_width(1)
        cr.stroke()
        if self.frac > 0:
            bw = max(8.0, (w - 2) * self.frac)
            _round_rect(cr, 1, 1, bw, h - 2, 3)
            grad = cairo.LinearGradient(0, 0, bw, 0)
            grad.add_color_stop_rgb(0, self.color[0] * 0.6, self.color[1] * 0.6, self.color[2] * 0.6)
            grad.add_color_stop_rgb(1, *self.color)
            cr.set_source(grad)
            cr.fill()
        return False


class _PlainHero(Gtk.Box):
    """Ersatz ohne Cairo: Rahmen ohne Hintergrundbild."""
    inner = None

    def set_pixbuf(self, pix):
        pass

    def set_class(self, class_file, letter):
        pass


def Hero(**kw):
    return (_Hero if HAVE_CAIRO else _PlainHero)(**kw)


def Bars(height=170):
    return _Bars(height) if HAVE_CAIRO else Gtk.Box()


def HBar(frac, color):
    return _HBar(frac, color) if HAVE_CAIRO else Gtk.Box()


def _day_label(day):
    return day.strftime("%d.%m.")


class ArsenalView(Gtk.Box):
    """Die Charakteransicht als eigenständiges Widget (eingebettet im Hauptfenster oder im Dialog)."""

    def __init__(self, app, char_key=None, margin=0):
        super().__init__(orientation=Gtk.Orientation.VERTICAL, spacing=8, margin=margin)
        _apply_css()
        self.app, self.mgr = app, app.mgr
        self.alive = True
        self.busy = False
        self.want_key = char_key
        self.sig = None          # Stand der Spieldateien beim letzten Laden, siehe data_sig
        self.chars = []
        self.cur = None
        self.account = False
        self.recs = []
        self.filter_key = None
        self.filter_name = ""
        self.gen = 0
        self.center = None
        self.tiles = {}
        self.rows = {}
        self.portraits = {}      # Charakterschlüssel -> Pfad des Heldenbilds
        self.crests = {}         # Charakterschlüssel -> rundes Bildchen für Karte und Wappen
        self.heroes = {}         # Charakterschlüssel -> (Stand der Datei, Pixbuf), höchstens drei gemerkt
        self.hver = {}           # Charakterschlüssel -> Zähler; veraltete Worker-Ergebnisse werden verworfen
        self.portrait_hint = ""
        self.cancel = threading.Event()

        def gone(*_a):
            self.alive = False
            self.cancel.set()
        self.connect("destroy", gone)
        self.body = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        self.pack_start(self.body, True, True, 0)
        row = Gtk.Box(spacing=8)
        self.spinner = Gtk.Spinner()
        self.status = _cls(Gtk.Label(xalign=0, ellipsize=Pango.EllipsizeMode.END), "wfa-dim")
        row.pack_start(self.spinner, False, False, 0)
        row.pack_start(self.status, True, True, 0)
        self.pack_start(row, False, False, 0)
        self.empty = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8, margin=12, no_show_all=True)
        self.empty_text = Gtk.Label(xalign=0, yalign=0, wrap=True, max_width_chars=80)
        self.empty.pack_start(self.empty_text, False, False, 0)
        self.setup_btn = self.button(self.empty, _("Begleit-Addon einrichten …"), self.on_setup, suggested=True)
        self.setup_btn.set_halign(Gtk.Align.START)
        self.body.pack_start(self.empty, True, True, 0)
        # Kein verschiebbarer Trenner: links feste Kartenspalte, rechts die Seite
        self.main = Gtk.Box(spacing=12, no_show_all=True)
        self.main.pack_start(self.build_list(), False, False, 0)
        self.main.pack_start(self.build_detail(), True, True, 0)
        self.body.pack_start(self.main, True, True, 0)
        self.build_footer()

    # -- Gerüst (Hintergrundarbeit, Meldungen)
    @property
    def parent(self):
        top = self.get_toplevel()
        return top if self.alive and isinstance(top, Gtk.Window) else self.app.win

    def work(self, fn, cb, text):
        """fn im Thread, danach cb(res, err) im GTK-Thread (auch nach dem Schließen; dann self.alive prüfen)."""
        if self.busy:
            return
        self.busy = True
        self.body.set_sensitive(False)
        self.spinner.start()
        self.status.set_text(text)

        def done(res, err):
            self.busy = False
            if self.alive:
                self.spinner.stop()
                self.status.set_text("")
                self.body.set_sensitive(True)
            cb(res, err)
        G.run_in_thread(fn, done)

    def fail(self, err):
        G.message(self.parent, _("Das hat nicht geklappt"), G.err_text(err), Gtk.MessageType.ERROR)

    button = X._Base.button

    # -- Aufbau
    def build_list(self):
        """Linke Spalte: Kontokarte und eine Karte je Charakter in Klassenfarbe (wie die Auswahl beim Spielstart)."""
        self.listbox = Gtk.ListBox(selection_mode=Gtk.SelectionMode.BROWSE, activate_on_single_click=True)
        _cls(self.listbox, "wfa-clist")
        self.listbox.connect("row-selected", lambda _b, row: self.on_select(row))
        sw = Gtk.ScrolledWindow(hscrollbar_policy=Gtk.PolicyType.NEVER, vexpand=True)
        sw.set_shadow_type(Gtk.ShadowType.NONE)
        sw.set_min_content_width(268)
        sw.set_size_request(268, -1)
        sw.add(self.listbox)
        return sw

    def card(self, key, crest_painter_, name, sub, loc, cls_names):
        """Eine Auswahlkarte: Wappen links, Name groß in Klassenfarbe, Stufe/Rasse/Klasse, Ort klein."""
        row = Gtk.ListBoxRow()
        row.key = key
        box = _cls(Gtk.Box(spacing=9), "wfa-ccard", *cls_names[0])
        tile = Tile(46, crest_painter_)
        tile.set_valign(Gtk.Align.CENTER)
        tile.key = ("card", key)
        self.tiles[tile.key] = tile
        box.pack_start(tile, False, False, 0)
        col = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=1, valign=Gtk.Align.CENTER)
        n = _cls(Gtk.Label(xalign=0, ellipsize=Pango.EllipsizeMode.END, label=name), "wfa-cname", *cls_names[1])
        col.pack_start(n, False, False, 0)
        col.pack_start(_cls(Gtk.Label(xalign=0, ellipsize=Pango.EllipsizeMode.END, label=sub), "wfa-csub"), False, False, 0)
        if loc:
            col.pack_start(_cls(Gtk.Label(xalign=0, ellipsize=Pango.EllipsizeMode.END, label=loc), "wfa-cloc"), False, False, 0)
        box.pack_start(col, True, True, 0)
        row.add(box)
        row.set_tooltip_text(name)
        return row

    def build_detail(self):
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        self.banner = _cls(Gtk.Box(spacing=8, no_show_all=True), "wfa-note")
        lab = Gtk.Label(xalign=0, wrap=True, max_width_chars=70, label=_(
            "Symbole von Wowhead laden? Dann sieht das Charakterfenster aus wie im Spiel. Gesendet werden nur die "
            "Nummern der Gegenstände. Nichts davon ist im Manager enthalten."))
        self.banner.pack_start(lab, True, True, 0)
        self.button(self.banner, _("Laden"), lambda: self.set_icons(True), suggested=True)
        self.button(self.banner, _("Nein danke"), lambda: self.set_icons(False))
        box.pack_start(self.banner, False, False, 0)
        # Zwei Seiten: ein Charakter (mit inneren Reitern) oder die Kontoübersicht
        self.detail = Gtk.Stack(transition_type=Gtk.StackTransitionType.NONE, hexpand=True, vexpand=True)
        one = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        self.stack = Gtk.Stack(transition_type=Gtk.StackTransitionType.NONE, hexpand=True, vexpand=True)
        self.tabs = _cls(Gtk.StackSwitcher(stack=self.stack, halign=Gtk.Align.CENTER), "wfa-tabs")
        one.pack_start(self.tabs, False, False, 0)
        self.stack.add_titled(self.build_doll(), "char", _("Charakter"))
        self.stack.add_titled(self.build_stats(), "stats", _("Statistik"))
        self.stack.add_titled(self.build_profs(), "profs", _("Berufe"))
        self.stack.add_titled(self.build_addons(), "addons", _("Addons"))
        self.stack.connect("notify::visible-child-name", lambda *_a: self.update_footer())
        one.pack_start(self.stack, True, True, 0)
        self.detail.add_named(one, "one")
        self.detail.add_named(self.build_account(), "account")
        box.pack_start(self.detail, True, True, 0)
        return box

    def build_doll(self):
        page = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        sw = Gtk.ScrolledWindow(hscrollbar_policy=Gtk.PolicyType.AUTOMATIC, vexpand=True, hexpand=True)
        sw.set_shadow_type(Gtk.ShadowType.NONE)
        self.doll = Gtk.Grid(column_spacing=14, row_spacing=5, margin=10, halign=Gtk.Align.CENTER, valign=Gtk.Align.CENTER)
        self.hero = Hero(orientation=Gtk.Orientation.VERTICAL)
        self.hero.inner = self.doll
        _cls(self.hero, "wfa-doll", "wfa-hero")
        self.hero.pack_start(self.doll, True, True, 0)
        sw.add(self.hero)
        page.pack_start(sw, True, True, 0)
        bar = Gtk.Box(spacing=8)
        self.portrait_btns = []
        for text, fn, need in ((_("Heldenbild wählen …"), self.on_pick_portrait, "set_portrait"),
                               (_("Aus WoW-Screenshot übernehmen"), self.on_import_portrait, "import_portrait"),
                               (_("Bild entfernen"), self.on_clear_portrait, "clear_portrait")):
            if hasattr(A, need):
                self.portrait_btns.append(self.button(bar, text, fn))
        self.portrait_note = _dim()
        self.portrait_note.set_valign(Gtk.Align.CENTER)
        self.portrait_note.set_yalign(0.5)
        bar.pack_start(self.portrait_note, True, True, 4)
        page.pack_start(bar, False, False, 0)
        return page

    def build_profs(self):
        sw = Gtk.ScrolledWindow(hscrollbar_policy=Gtk.PolicyType.NEVER, vexpand=True, hexpand=True)
        sw.set_shadow_type(Gtk.ShadowType.NONE)
        self.prof_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6, margin=8)
        sw.add(self.prof_box)
        return sw

    def build_addons(self):
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        row = Gtk.Box(spacing=8)
        self.filter_label = Gtk.Label(xalign=0, no_show_all=True)
        row.pack_start(self.filter_label, False, False, 0)
        self.filter_btn = self.button(row, _("Alle zeigen"), lambda: self.set_filter(None))
        self.filter_btn.set_no_show_all(True)
        self.all_btn = Gtk.Button(label=_("Alle fehlenden wählen"))
        self.all_btn.connect("clicked", lambda *_a: self.on_all())
        row.pack_end(self.all_btn, False, False, 0)
        box.pack_start(row, False, False, 0)
        self.rec_store = Gtk.ListStore(bool, bool, str, str, str, str)
        self.rec_filter = self.rec_store.filter_new()
        self.rec_filter.set_visible_func(self.row_visible)
        rec = Gtk.TreeView(model=self.rec_filter)
        tg = Gtk.CellRendererToggle()
        tg.connect("toggled", self.on_toggle)
        rec.append_column(Gtk.TreeViewColumn("", tg, active=R_CHECK, activatable=R_SENS, sensitive=R_SENS))
        for title, col in ((_("Addon"), R_NAME), (_("Warum"), R_WHY), ("", R_STATE)):
            r = Gtk.CellRendererText(ellipsize=Pango.EllipsizeMode.END if col == R_WHY else Pango.EllipsizeMode.NONE)
            cc = Gtk.TreeViewColumn(title, r, text=col, sensitive=R_SENS)
            cc.set_expand(col == R_WHY)
            cc.set_resizable(True)
            rec.append_column(cc)
        self.rec_tree = rec
        sw = X._scroller(rec)
        sw.set_shadow_type(Gtk.ShadowType.NONE)
        frame = _cls(Gtk.Box(), "wfa-frame")      # Innenrand, damit die Tabelle nicht über die runden Ecken ragt
        frame.pack_start(sw, True, True, 0)
        box.pack_start(frame, True, True, 0)
        self.rec_note = _dim()
        box.pack_start(self.rec_note, False, False, 0)
        return box

    def build_footer(self):
        """Feste Fußleiste: die Knöpfe sind immer sichtbar, auch bei kleinem Fenster."""
        self.footer = Gtk.Box(spacing=8, no_show_all=True)
        self.armory_btn = self.button(self.footer, _("Im Arsenal öffnen"), self.on_armory)
        self.icons_check = Gtk.CheckButton(label=_("Symbole von Wowhead laden"))
        self.icons_check.set_tooltip_text(_("Lädt kleine Bilder aus dem Internet und merkt sie sich auf diesem Rechner."))
        self.icons_check.connect("toggled", lambda b: self.set_icons(b.get_active()) if not self.syncing else None)
        self.footer.pack_start(self.icons_check, False, False, 12)
        self.install_btn = Gtk.Button(label=_("Ausgewählte installieren"))
        self.install_btn.get_style_context().add_class("suggested-action")
        self.install_btn.connect("clicked", lambda *_a: self.on_install())
        self.footer.pack_end(self.install_btn, False, False, 0)
        self.body.pack_start(self.footer, False, False, 0)
        self.syncing = False

    def update_footer(self):
        """Der Installieren-Knopf gehört nur zum Reiter Addons, der Arsenal-Link nur zu einem Charakter."""
        one = not self.account
        self.armory_btn.set_visible(one and bool(getattr(self, "url", None)))
        self.install_btn.set_visible(one and self.stack.get_visible_child_name() == "addons")

    # -- Daten
    def data_sig(self):
        """Stand der Spieldateien (Name, Änderungszeit, Größe); ändert sich, wenn das Spiel neue Daten schreibt."""
        wtf = self.mgr.wtf_dir() if self.mgr.addons_dir else None
        out = []
        try:
            for f in (C.sv_files(wtf) if wtf else ()):
                st = f.stat()
                out.append((str(f), st.st_mtime_ns, st.st_size))
        except OSError:
            pass
        return tuple(out)

    def load(self):
        """Liest die Spieldaten im Hintergrund und baut danach die Anzeige."""
        mgr = self.mgr
        wtf = mgr.wtf_dir() if mgr.addons_dir else None
        sig = self.data_sig()

        def read():
            chars = A.characters(wtf) if wtf else []
            return chars, self.scan_portraits(chars, wtf)

        def done(res, err):
            if not self.alive:
                return
            # Auch bei einem Fehler merken, sonst öffnet jedes Zurückkehren ins Fenster denselben Fehlerdialog erneut.
            self.sig = sig
            if err:
                self.fail(err)
            else:
                self.portraits, self.crests = res[1]
                for k in list(self.heroes):
                    if self.hero_pix(k) is None:      # Bild hat sich geändert: laufende Worker verwerfen
                        self.hver[k] = self.hver.get(k, 0) + 1
                self.show(res[0])
        self.work(read, done, _("Lese Spieldaten …"))

    def reload_if_changed(self):
        """Lädt neu, wenn seit dem letzten Laden neue Spieldaten da sind (oder noch nie geladen wurde)."""
        if not self.busy and self.sig != self.data_sig():
            self.load()

    # -- Heldenbilder (Dateien suchen/übernehmen und Skalieren laufen im Hintergrund)
    def cache_dir(self):
        return self.mgr.paths.cache

    def portrait_of(self, c, wtf=None, importing=True):
        """Pfad des Heldenbilds; übernimmt bei Bedarf das Bild des letzten /wfa bild aus den Screenshots."""
        if not hasattr(A, "portrait_path"):
            return None
        path = A.portrait_path(self.cache_dir(), c.key)
        if path is None and importing and wtf and getattr(c, "portrait_shot", 0) and hasattr(A, "import_portrait"):
            try:
                path = A.import_portrait(wtf, c, self.cache_dir())
            except (OSError, ValueError):
                path = None
        return path

    def scan_portraits(self, chars, wtf):
        """Im Worker: Bilder aller Charaktere finden/übernehmen und je ein rundes Bildchen bauen."""
        paths, crests = {}, {}
        for c in chars:
            path = self.portrait_of(c, wtf)
            if path is None:
                continue
            try:
                pix = GdkPixbuf.Pixbuf.new_from_file_at_scale(str(path), 640, 640, True)
                crests[c.key] = circle_crop(pix, 128)
                paths[c.key] = path
            except (GLib.Error, OSError, ValueError):
                continue
        return paths, crests

    @staticmethod
    def psig(path):
        """Stand einer Bilddatei (Pfad, Änderungszeit, Größe); ändert sich, wenn ein neues Bild übernommen wurde."""
        try:
            st = Path(path).stat()
            return (str(path), st.st_mtime_ns, st.st_size)
        except OSError:
            return None

    def hero_pix(self, key):
        got = self.heroes.get(key)
        path = self.portraits.get(key)
        if got is None or path is None or got[0] != self.psig(path):
            self.heroes.pop(key, None)
            return None
        return got[1]

    def load_hero(self, c):
        """Skaliert das Heldenbild des Charakters im Hintergrund auf höchstens 1920 Pixel und zeigt es danach."""
        path = self.portraits.get(c.key)
        if path is None:
            self.hero.set_pixbuf(None)
            return
        cached = self.hero_pix(c.key)
        if cached is not None:
            self.hero.set_pixbuf(cached)
            return
        gen, ver, sig = self.gen, self.hver.get(c.key, 0), self.psig(path)

        def run():
            try:
                pix = GdkPixbuf.Pixbuf.new_from_file_at_scale(str(path), 1920, 1080, True)
            except (GLib.Error, OSError, ValueError):
                pix = None
            GLib.idle_add(self.apply_hero, gen, c.key, pix, ver, sig)
        threading.Thread(target=run, daemon=True).start()

    def apply_hero(self, gen, key, pix, ver=0, sig=None):
        if not self.alive or ver != self.hver.get(key, 0):
            return False
        if pix is not None:
            while len(self.heroes) >= 3:
                self.heroes.pop(next(iter(self.heroes)))
            self.heroes[key] = (sig, pix)
        if gen == self.gen and self.cur is not None and self.cur.key == key:
            self.hero.set_pixbuf(pix)
            self.refresh_center()
        return False

    def apply_crests(self):
        for c in self.chars:
            t = self.tiles.get(("card", c.key))
            if t is not None:
                t.set_pixbuf(self.crests.get(c.key))

    def refresh_center(self):
        """Mit Heldenbild rückt der Textblock nach unten und das große Wappen entfällt."""
        crest = self.tiles.get(("crest",))
        have = self.cur is not None and self.hero_pix(self.cur.key) is not None
        if crest is not None:
            crest.set_visible(not have)
        if self.center is not None:
            self.center.set_valign(Gtk.Align.END if have else Gtk.Align.CENTER)

    def after_portrait_change(self, key):
        """Nach Wählen/Übernehmen/Entfernen: Bild neu bestimmen und Karte, Wappen und Hintergrund auffrischen."""
        self.heroes.pop(key, None)
        self.hver[key] = self.hver.get(key, 0) + 1
        c = next((x for x in self.chars if x.key == key), None)
        if c is None:
            return
        wtf = self.mgr.wtf_dir() if self.mgr.addons_dir else None

        def run():
            return self.scan_portraits([c], wtf)

        def done(res, err):
            if not self.alive:
                return
            self.portraits.pop(key, None)
            self.crests.pop(key, None)
            if not err:
                self.portraits.update(res[0])
                self.crests.update(res[1])
            self.apply_crests()
            if self.cur is not None and self.cur.key == key:
                self.show_char(self.cur)
        self.work(run, done, _("Bild wird vorbereitet …"))

    @staticmethod
    def decodable(path):
        """Magic Bytes allein reichen nicht: abgeschnittene oder ladelose Dateien fallen erst beim Dekodieren auf."""
        try:
            GdkPixbuf.Pixbuf.new_from_file_at_scale(str(path), 64, 64, True)
            return True
        except (GLib.Error, OSError, ValueError):
            return False

    def on_pick_portrait(self):
        c = self.cur
        if c is None:
            return
        flt = Gtk.FileFilter()
        flt.set_name(_("Bilder"))
        for pat in ("*.jpg", "*.jpeg", "*.png", "*.tga"):
            flt.add_pattern(pat)
            flt.add_pattern(pat.upper())
        src = G.choose_file(self.parent, _("Heldenbild wählen"), Gtk.FileChooserAction.OPEN, _("Auswählen"), [flt])
        if not src:
            return
        cache = self.cache_dir()

        def job():
            dest = A.set_portrait(cache, c.key, Path(src))
            if not self.decodable(dest):
                A.clear_portrait(cache, c.key)
                raise ValueError("undecodable")
            return dest

        def done(res, err):
            if not self.alive:
                return
            if err:
                if isinstance(err, (OSError, ValueError)):
                    self.portrait_hint = _("Diese Datei lässt sich nicht als Bild öffnen. Nimm ein JPG, PNG oder TGA unter 25 MB.")
                    self.portrait_note.set_text(self.portrait_hint)
                else:
                    self.fail(err)
                return
            self.portrait_note.set_text("")
            self.after_portrait_change(c.key)
        self.work(job, done, _("Bild wird übernommen …"))

    def on_import_portrait(self):
        c = self.cur
        wtf = self.mgr.wtf_dir() if self.mgr.addons_dir else None
        if c is None or not wtf:
            return
        cache = self.cache_dir()

        before = self.psig(self.portraits[c.key]) if c.key in self.portraits else None

        def job():
            res = A.import_portrait(wtf, c, cache)
            if res is not None and self.psig(res) != before and not self.decodable(res):
                A.clear_portrait(cache, c.key)
                raise ValueError("undecodable")
            return res

        def done(res, err):
            if not self.alive:
                return
            if err and not isinstance(err, (OSError, ValueError)):
                self.fail(err)
                return
            if err:
                self.portrait_note.set_text(_("Diese Datei lässt sich nicht als Bild öffnen. Nimm ein JPG, PNG oder TGA unter 25 MB."))
                self.after_portrait_change(c.key)
                return
            if res is not None and self.psig(res) == before:
                self.portrait_note.set_text(_("Kein neueres Bild gefunden – im Spiel /wfa bild eingeben."))
                return
            if res is None:
                self.portrait_note.set_text(_("Kein Screenshot gefunden. Gib im Spiel /wfa bild ein und versuche es danach noch einmal.")
                                            if getattr(c, "portrait_shot", 0) else
                                            _("Im Spiel /wfa bild eingeben, dann hier übernehmen."))
                return
            self.portrait_note.set_text("")
            self.after_portrait_change(c.key)
        self.work(job, done, _("Suche Screenshot …"))

    def on_clear_portrait(self):
        c = self.cur
        if c is None or c.key not in self.portraits:
            return
        cache = self.cache_dir()

        def done(_res, err):
            if not self.alive:
                return
            if err:
                self.fail(err)
                return
            self.portraits.pop(c.key, None)
            self.crests.pop(c.key, None)
            self.heroes.pop(c.key, None)
            self.hver[c.key] = self.hver.get(c.key, 0) + 1
            self.apply_crests()
            self.show_char(c)
        self.work(lambda: A.clear_portrait(cache, c.key), done, _("Bild wird entfernt …"))

    # -- Auswahl
    def select(self, char_key):
        """Wählt einen Charakter (Schlüssel oder Name); ist die Liste noch nicht geladen, geschieht es danach."""
        self.want_key = char_key
        for c in self.chars:
            if char_key in (c.key, c.name) and c.key in self.rows:
                self.listbox.select_row(self.rows[c.key])
                return

    def select_account(self):
        self.want_key = ACCOUNT_KEY
        if ACCOUNT_KEY in self.rows:
            self.listbox.select_row(self.rows[ACCOUNT_KEY])

    def show_tab(self, name):
        if name in ("char", "stats", "profs", "addons"):
            self.stack.set_visible_child_name(name)

    def show(self, chars):
        self.chars = chars
        if not chars:
            self.show_empty()
            return
        self.empty.hide()
        _reveal(self.main)
        _reveal(self.footer)
        self.sync_icons_ui()
        for w in self.listbox.get_children():
            self.listbox.remove(w)
        self.rows, self.tiles = {}, {}
        acc = self.account_card(chars)
        acc.set_margin_bottom(8)
        self.rows[ACCOUNT_KEY] = acc
        self.listbox.add(acc)
        for c in chars:
            row = self.char_card(c)
            self.rows[c.key] = row
            self.listbox.add(row)
        self.listbox.show_all()
        self.apply_crests()
        pick = self.rows[chars[0].key]
        for c in chars:
            if self.want_key and self.want_key in (c.key, c.name):
                pick = self.rows[c.key]
        if self.want_key == ACCOUNT_KEY:
            pick = acc
        self.listbox.select_row(pick)
        pick.grab_focus()

    def char_card(self, c):
        cf = c.class_file or ""
        bits = [b for b in (c.race, c.class_label) if b]
        sub = _("Stufe {level}").format(level=c.level) + (" · " + " ".join(bits) if bits else "")
        return self.card(c.key, crest_painter(c.class_file, c.class_label or c.name), c.display_name, sub, c.zone,
                         ((("wfa-cc-" + cf,) if cf in A.CLASS_COLORS else ()), (("wfa-cn-" + cf,) if cf in A.CLASS_COLORS else ())))

    def account_card(self, chars):
        info = A.account_summary(chars) if hasattr(A, "account_summary") else {"chars": len(chars), "played_total": 0, "sessions": 0}
        sub = ngettext("{n} Charakter", "{n} Charaktere", len(chars)).format(n=len(chars))
        if info.get("played_total"):
            sub += " · " + fmt_duration(info["played_total"])
        loc = ngettext("{n} Sitzung", "{n} Sitzungen", info["sessions"]).format(n=info["sessions"]) if info.get("sessions") else ""
        return self.card(ACCOUNT_KEY, account_painter(), _("Alle Charaktere"), sub, loc, (("wfa-cc-account",), ()))

    def show_empty(self):
        self.main.hide()
        self.footer.hide()
        self.empty_text.set_text(_(
            "Hier erscheinen deine Charaktere mit Berufen, Ausrüstung und passenden Addon-Empfehlungen. Die Daten "
            "kommen vom Begleit-Addon im Spiel. Es schreibt sie, wenn du dich abmeldest. Alles bleibt auf diesem "
            "Rechner."))
        have = bool(self.mgr.addons_dir and C.is_installed(self.mgr.addons_dir))
        if have:
            self.empty_text.set_text(self.empty_text.get_text() + "\n\n" + _(
                "Das Begleit-Addon ist eingerichtet. Spiele einmal mit einem Charakter und melde dich ab, dann "
                "erscheint er hier."))
        self.setup_btn.set_no_show_all(True)
        _reveal(self.empty)
        self.setup_btn.set_visible(not have)

    def on_select(self, row):
        if row is None:
            return
        key = getattr(row, "key", None)
        if key == ACCOUNT_KEY:
            self.account, self.cur = True, None
            self.want_key = ACCOUNT_KEY
            self.detail.set_visible_child_name("account")
            self.fill_account()
            self.update_footer()
            return
        self.cur = next((c for c in self.chars if c.key == key), None)
        if self.cur is not None:
            self.account = False
            self.want_key = self.cur.key    # bleibt in der Sitzung gewählt, auch nach dem Neuladen
            self.filter_key = None
            self.detail.set_visible_child_name("one")
            self.show_char(self.cur)

    def show_char(self, c):
        self.gen += 1
        for k in [k for k in self.tiles if k[0] != "card"]:
            del self.tiles[k]
        self.url = A.armory_url(c, A.region(self.mgr))
        self.recs = A.recommend(c, A.installed_keys(self.mgr))
        self.hero.set_class(c.class_file, c.class_label or c.name)
        self.fill_doll(c)
        self.fill_professions(c)
        self.fill_recs(c)
        self.fill_stats(c)
        self.load_hero(c)
        self.refresh_center()
        self.update_footer()
        self.start_icons(c)

    def _label(self, markup="", **kw):
        lab = Gtk.Label(xalign=kw.pop("xalign", 0.5), wrap=True, justify=Gtk.Justification.CENTER, **kw)
        if markup:
            lab.set_markup(markup)
        return lab

    def slot_row(self, slot, item, right):
        """Ein Ausrüstungsplatz: Symbolfeld und daneben Name (in Qualitätsfarbe) und Gegenstandsstufe."""
        tile = Tile(SLOT_PX, slot_painter(slot, item))
        tile.key = ("slot", slot)
        self.tiles[tile.key] = tile
        slot_name = _(A.SLOT_NAMES.get(slot, str(slot)))
        txt = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=1, valign=Gtk.Align.CENTER)
        xa = 1.0 if right else 0.0
        if item is None:
            name = Gtk.Label(xalign=xa, label=slot_name)
            _cls(name, "wfa-doll-dim")
            tile.set_tooltip_text(slot_name + " – " + _("leer"))
            txt.pack_start(name, False, False, 0)
        else:
            q = A.QUALITY_COLORS.get(item.quality, "#ffffff")
            name = Gtk.Label(xalign=xa, ellipsize=Pango.EllipsizeMode.END, width_chars=14, max_width_chars=14)
            name.set_markup('<span foreground="%s">%s</span>' % (q, X.esc(item.name or "?")))
            txt.pack_start(name, False, False, 0)
            sub = Gtk.Label(xalign=xa, ellipsize=Pango.EllipsizeMode.END, max_width_chars=20)
            _cls(sub, "wfa-doll-dim")
            sub.set_text(_("Gegenstandsstufe {n}").format(n=item.ilvl) if item.ilvl else slot_name)
            txt.pack_start(sub, False, False, 0)
            tile.set_tooltip_markup('<span foreground="%s"><b>%s</b></span>\n%s\n%s\n%s' % (
                q, X.esc(item.name or "?"),
                X.esc(_("Gegenstandsstufe {n}").format(n=item.ilvl)) if item.ilvl else "",
                X.esc(_(A.QUALITY_NAMES.get(item.quality, ""))), X.esc(slot_name)))
        row = Gtk.Box(spacing=8)
        if right:
            row.pack_start(txt, True, True, 0)
            row.pack_start(tile, False, False, 0)
        else:
            row.pack_start(tile, False, False, 0)
            row.pack_start(txt, True, True, 0)
        return row

    def fill_doll(self, c):
        for w in self.doll.get_children():
            self.doll.remove(w)
        by_slot = {g.slot: g for g in c.gear}
        for r, slot in enumerate(LEFT_SLOTS):
            self.doll.attach(self.slot_row(slot, by_slot.get(slot), False), 0, r, 1, 1)
        for r, slot in enumerate(RIGHT_SLOTS):
            self.doll.attach(self.slot_row(slot, by_slot.get(slot), True), 2, r, 1, 1)
        bottom = Gtk.Box(spacing=18, halign=Gtk.Align.CENTER, margin_top=6)
        for slot in BOTTOM_SLOTS:
            bottom.pack_start(self.slot_row(slot, by_slot.get(slot), False), False, False, 0)
        self.doll.attach(bottom, 0, len(LEFT_SLOTS), 3, 1)
        self.center = self.build_center(c)
        self.doll.attach(self.center, 1, 0, 1, len(LEFT_SLOTS))
        self.doll.show_all()
        crest = self.tiles.get(("crest",))
        if crest is not None and self.crests.get(c.key) is not None:
            crest.set_pixbuf(self.crests[c.key])

    def build_center(self, c):
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=5, valign=Gtk.Align.CENTER, halign=Gtk.Align.CENTER)
        box.set_size_request(270, -1)
        crest = Tile(120, crest_painter(c.class_file, c.class_label or c.name))
        crest.set_halign(Gtk.Align.CENTER)
        crest.key = ("crest",)
        crest.set_tooltip_text(c.class_label)
        self.tiles[crest.key] = crest
        box.pack_start(crest, False, False, 0)
        name = self._label(max_width_chars=26)
        name.set_text(c.display_name)
        _cls(name, "wfa-doll-name")
        box.pack_start(name, False, False, 0)
        color = A.CLASS_COLORS.get(c.class_file, "#d9d4c3")
        bits = [b for b in (c.race, c.class_label) if b]
        line = _("Stufe {level}").format(level=c.level) + (" " + " ".join(bits) if bits else "")
        role = _(A.ROLE_TEXT[c.role]) if c.role in A.ROLE_TEXT else ""
        if c.spec_label:
            line += " – " + c.spec_label + (" (%s)" % role if role else "")
        elif role:
            line += " (%s)" % role
        box.pack_start(self._label('<span foreground="%s">%s</span>' % (color, X.esc(line)), max_width_chars=34), False, False, 0)
        if c.guild:
            g = "&lt;%s&gt;" % X.esc(c.guild)
            box.pack_start(self._label('<span foreground="#40ff40">%s</span>' % g, max_width_chars=34), False, False, 0)
        if c.ilvl:
            il = self._label(max_width_chars=40)
            il.set_text(_("Gegenstandsstufe {ilvl}").format(ilvl=f"{c.ilvl:.0f}"))
            _cls(il, "wfa-doll-ilvl")
            il.set_margin_top(6)
            box.pack_start(il, False, False, 0)
            if c.ilvl_max:
                mx = self._label(max_width_chars=30)
                mx.set_text(_("max. {ilvl}").format(ilvl=f"{c.ilvl_max:.0f}"))
                _cls(mx, "wfa-doll-dim")
                box.pack_start(mx, False, False, 0)
        if c.money:
            box.pack_start(self._label(money_markup(c.money), max_width_chars=34), False, False, 0)
        for text in (c.zone, _("Zuletzt gespielt: {when}").format(when=G.fmt_time(c.last)) if c.last else ""):
            if text:
                lab = self._label(max_width_chars=34)
                lab.set_text(text)
                _cls(lab, "wfa-doll-dim")
                box.pack_start(lab, False, False, 0)
        if c.achievement_points:
            row = Gtk.Box(spacing=6, halign=Gtk.Align.CENTER)
            sh = Tile(18, shield_painter)
            sh.set_valign(Gtk.Align.CENTER)
            row.pack_start(sh, False, False, 0)
            lab = Gtk.Label(label=_("Erfolgspunkte: {n}").format(n=c.achievement_points))
            row.pack_start(lab, False, False, 0)
            box.pack_start(row, False, False, 0)
        if not (c.professions or c.gear or c.full_name):
            n = self._label(max_width_chars=34)
            n.set_text(_("Berufe und Ausrüstung kennt das Begleit-Addon erst in der neuen Version. Aktualisiere es "
                         "unter „Spiel & Leistung“ und spiele danach einmal mit diesem Charakter."))
            _cls(n, "wfa-doll-dim")
            box.pack_start(n, False, False, 6)
        elif not c.gear:
            n = self._label(max_width_chars=34)
            n.set_text(_("Keine Ausrüstung bekannt."))
            _cls(n, "wfa-doll-dim")
            box.pack_start(n, False, False, 0)
        return box

    def prof_card(self, i, p):
        card = _cls(Gtk.Box(spacing=10), "wfa-card")
        tile = Tile(44, prof_painter(p.name))
        tile.key = ("prof", i)
        self.tiles[tile.key] = tile
        card.pack_start(tile, False, False, 0)
        col = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
        name = Gtk.Label(xalign=0)
        name.set_markup("<b>%s</b>" % X.esc(p.name))
        col.pack_start(name, False, False, 0)
        over = Gtk.Overlay()
        bar = Gtk.DrawingArea()
        bar.set_size_request(-1, 20)
        frac = min(1.0, p.rank / p.max_rank) if p.max_rank else 0.0

        def draw(_w, cr, frac=frac):
            w, h = _w.get_allocated_width(), _w.get_allocated_height()
            _round_rect(cr, 0.5, 0.5, w - 1, h - 1, 5)
            cr.set_source_rgb(0.08, 0.09, 0.11)
            cr.fill_preserve()
            cr.set_source_rgb(0.79, 0.64, 0.15)
            cr.set_line_width(1)
            cr.stroke()
            if frac > 0:
                _round_rect(cr, 1.5, 1.5, max(6.0, (w - 3) * frac), h - 3, 4)
                cr.set_source_rgb(*PROF_BAR)
                cr.fill()
            return False
        bar.connect("draw", draw)
        over.add(bar)
        txt = Gtk.Label(label=f"{p.rank} / {p.max_rank}" if p.max_rank else str(p.rank))
        _cls(txt, "wfa-bar-text")
        over.add_overlay(txt)
        col.pack_start(over, False, False, 0)
        recs = A.recs_for_profession(self.recs, p)
        if recs:
            line = ", ".join(r.name for r in recs[:3]) + (f" +{len(recs) - 3}" if len(recs) > 3 else "")
            lab = _dim(_("Empfohlen: {names}").format(names=line))
            col.pack_start(lab, False, False, 0)
        else:
            col.pack_start(_dim(_("Keine eigene Empfehlung.")), False, False, 0)
        card.pack_start(col, True, True, 0)
        b = Gtk.Button(label=_("Ansehen"), valign=Gtk.Align.CENTER)
        b.connect("clicked", lambda *_a, p=p: self.set_filter(p))
        if not recs:        # Platz bleibt reserviert, damit alle Karten gleich breit sind
            b.set_sensitive(False)
            b.set_opacity(0)
        card.pack_start(b, False, False, 0)
        return card

    def fill_professions(self, c):
        for w in self.prof_box.get_children():
            self.prof_box.remove(w)
        if not c.professions:
            self.prof_box.pack_start(_dim(_("Keine Berufe bekannt.")), False, False, 0)
        groups = ((_("Hauptberufe"), [(i, p) for i, p in enumerate(c.professions) if p.kind != "secondary"]),
                  (_("Nebenberufe"), [(i, p) for i, p in enumerate(c.professions) if p.kind == "secondary"]))
        for title, items in groups:
            if not items:
                continue
            self.prof_box.pack_start(_head(title), False, False, 0)
            flow = Gtk.FlowBox(selection_mode=Gtk.SelectionMode.NONE, homogeneous=True, min_children_per_line=1,
                               max_children_per_line=2, column_spacing=8, row_spacing=8)
            for i, p in items:
                flow.add(self.prof_card(i, p))
            self.prof_box.pack_start(flow, False, False, 0)
        self.prof_box.show_all()

    def fill_recs(self, c):
        self.rec_store.clear()
        for r in self.recs:
            self.rec_store.append([False, not r.installed, r.name, r.why, r.id, _("schon installiert") if r.installed else ""])
        missing = sum(1 for r in self.recs if not r.installed)
        self.install_btn.set_sensitive(missing > 0)
        self.all_btn.set_sensitive(missing > 0)
        self.rec_note.set_text(_("Keine Empfehlungen für diesen Charakter.") if not self.recs else ngettext(
            "{n} empfohlenes Addon fehlt noch.", "{n} empfohlene Addons fehlen noch.", missing).format(n=missing)
            if missing else _("Alle empfohlenen Addons sind schon installiert."))
        self.apply_filter_ui()

    # -- Statistik
    def tile(self, kind, caption, value_markup, sub="", sub_markup=""):
        """Eine Kennzahl-Kachel: Symbol, Beschriftung und große Zahl."""
        box = _cls(Gtk.Box(spacing=9), "wfa-panel")
        box.set_size_request(190, -1)
        ic = Tile(34, kind_painter(kind))
        ic.set_valign(Gtk.Align.CENTER)
        box.pack_start(ic, False, False, 0)
        col = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=0, valign=Gtk.Align.CENTER)
        col.pack_start(_cls(Gtk.Label(xalign=0, label=caption, ellipsize=Pango.EllipsizeMode.END), "wfa-pdim"), False, False, 0)
        num = _cls(Gtk.Label(xalign=0, ellipsize=Pango.EllipsizeMode.END, max_width_chars=12), "wfa-pnum")
        num.set_markup(value_markup)
        col.pack_start(num, False, False, 0)
        if sub or sub_markup:
            lab = _cls(Gtk.Label(xalign=0, ellipsize=Pango.EllipsizeMode.END), "wfa-pdim")
            if sub_markup:
                lab.set_markup(sub_markup)
            else:
                lab.set_text(sub)
            col.pack_start(lab, False, False, 0)
        box.pack_start(col, True, True, 0)
        return box

    def money_tile(self, copper):
        if not copper:
            return (self.num("–"),)
        big, small = money_big(copper)
        return big, "", small

    @staticmethod
    def num(text):
        return X.esc(str(text))

    def flow(self, tiles, per_line=4):
        fb = Gtk.FlowBox(selection_mode=Gtk.SelectionMode.NONE, homogeneous=True, column_spacing=8, row_spacing=8,
                         valign=Gtk.Align.START, hexpand=True)
        fb.set_max_children_per_line(per_line)
        fb.set_min_children_per_line(1)
        for t in tiles:
            fb.add(t)
        return fb

    def clear(self, box):
        for w in box.get_children():
            box.remove(w)

    def build_stats(self):
        sw = Gtk.ScrolledWindow(hscrollbar_policy=Gtk.PolicyType.NEVER, vexpand=True, hexpand=True)
        sw.set_shadow_type(Gtk.ShadowType.NONE)
        self.stats_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10, margin=4, margin_end=8)
        sw.add(self.stats_box)
        return sw

    def highlight_row(self, kind, text):
        row = Gtk.Box(spacing=8)
        ic = Tile(22, kind_painter(kind))
        ic.set_valign(Gtk.Align.CENTER)
        row.pack_start(ic, False, False, 0)
        row.pack_start(Gtk.Label(xalign=0, label=text, wrap=True, max_width_chars=60), True, True, 0)
        return row

    def session_highlights(self, s, c):
        if not hasattr(A, "highlights"):
            return []
        try:
            return list(A.highlights(s, c))
        except Exception:  # noqa: BLE001 - Anzeige darf an einer unerwarteten Sitzung nicht scheitern
            return []

    def fill_stats(self, c):
        box = self.stats_box
        self.clear(box)
        st = getattr(c, "stats", None)
        sessions = list(getattr(c, "sessions", None) or [])
        played = int(getattr(c, "played_total", 0) or 0)
        if st is None or not (sessions or getattr(st, "sessions", 0) or played):
            hint = _cls(Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6), "wfa-panel")
            hint.pack_start(_cls(Gtk.Label(xalign=0, label=_("Noch keine Statistik")), "wfa-ptitle"), False, False, 0)
            hint.pack_start(Gtk.Label(xalign=0, wrap=True, max_width_chars=70, label=_(
                "Die Statistik wird erst ab dem Begleit-Addon 1.2.0 gesammelt. Aktualisiere es unter „Spiel & Leistung“ "
                "und spiele danach eine Sitzung mit diesem Charakter.")), False, False, 0)
            box.pack_start(hint, False, False, 0)
            box.show_all()
            return
        e = self.num
        t = [self.tile("time", _("Gesamtspielzeit"), e(fmt_duration(played)) if played else e("–")),
             self.tile("time", _("Erfasste Spielzeit"), e(fmt_duration(st.seconds)), _("seit dem Begleit-Addon")),
             self.tile("sessions", _("Sitzungen"), e(fmt_num(st.sessions))),
             self.tile("level", _("Stufenaufstiege"), e(fmt_num(st.levels))),
             self.tile("quests", _("Quests"), e(fmt_num(st.quests))),
             self.tile("deaths", _("Tode"), e(fmt_num(st.deaths))),
             self.tile("achievement", _("Erfolge"), e(fmt_num(st.achievements))),
             self.tile("money", _("Gold verdient"), *self.money_tile(st.money_gained)),
             self.tile("loot", _("Epische Beute"), e(fmt_num(st.epic_loot))),
             self.tile("ilvl", _("Beste Gegenstandsstufe"), e(f"{st.best_ilvl:.0f}") if st.best_ilvl else e("–"))]
        if st.first_seen:
            t.append(self.tile("time", _("Dabei seit"), e(time.strftime(_("%d.%m.%Y"), time.localtime(st.first_seen)))))
        box.pack_start(self.flow(t), False, False, 0)
        if sessions:
            last = sessions[0]
            card = _cls(Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6), "wfa-panel", "wfa-panel-hi")
            head = Gtk.Box(spacing=8)
            head.pack_start(_cls(Gtk.Label(xalign=0, label=_("Letzte Sitzung")), "wfa-ptitle"), False, False, 0)
            head.pack_start(_cls(Gtk.Label(xalign=0, label="%s · %s" % (fmt_day(last.start), fmt_duration(last.seconds))), "wfa-pdim"),
                            False, False, 6)
            if last.open:
                chip = _cls(Gtk.Box(), "wfa-chip")
                chip.pack_start(Gtk.Label(label=_("unterbrochen")), False, False, 0)
                head.pack_start(chip, False, False, 0)
            card.pack_start(head, False, False, 0)
            hl = self.session_highlights(last, c)
            if hl:
                for kind, text in hl[:8]:
                    card.pack_start(self.highlight_row(kind, text), False, False, 0)
            else:
                card.pack_start(_cls(Gtk.Label(xalign=0, label=_("Nichts Besonderes in dieser Sitzung.")), "wfa-pdim"), False, False, 0)
            box.pack_start(card, False, False, 0)
            box.pack_start(_cls(Gtk.Label(xalign=0, label=_("Sitzungsverlauf")), "wfa-heading"), False, False, 0)
            lst = _cls(Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=0), "wfa-panel")
            for i, s in enumerate(sessions):
                lst.pack_start(self.session_row(s, c, i), False, False, 0)
            box.pack_start(lst, False, False, 0)
        self.chart_section(box, _("Spielzeit je Tag"), A.playtime_by_day(c) if hasattr(A, "playtime_by_day") else [], GOLD)
        box.show_all()

    def session_row(self, s, c, i):
        row = Gtk.Box(spacing=10, margin_top=4, margin_bottom=4)
        row.pack_start(_cls(Gtk.Label(xalign=0, label=fmt_day(s.start), width_chars=17), "wfa-psub"), False, False, 0)
        row.pack_start(_cls(Gtk.Label(xalign=1, label=fmt_duration(s.seconds), width_chars=10), "wfa-pdim"), False, False, 0)
        text = "  ·  ".join(t for _k, t in self.session_highlights(s, c)[:3])
        row.pack_start(Gtk.Label(xalign=0, label=text, ellipsize=Pango.EllipsizeMode.END, tooltip_text=text), True, True, 0)
        if s.open:
            chip = _cls(Gtk.Box(), "wfa-chip")
            chip.pack_start(Gtk.Label(label=_("unterbrochen")), False, False, 0)
            row.pack_end(chip, False, False, 0)
        return row

    def chart_section(self, box, title, days, color):
        box.pack_start(_cls(Gtk.Label(xalign=0, label=title), "wfa-heading"), False, False, 0)
        panel = _cls(Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4), "wfa-panel")
        data = [(_day_label(d), sec) for d, sec in days]
        if data and any(v for _l, v in data):
            chart = Bars(170)
            if HAVE_CAIRO:
                chart.set_data(data, color)
            panel.pack_start(chart, False, False, 0)
            total = sum(v for _l, v in data)
            panel.pack_start(_cls(Gtk.Label(xalign=0, label=_("Zusammen in den letzten {n} Tagen: {t}").format(
                n=len(data), t=fmt_duration(total))), "wfa-pdim"), False, False, 0)
        else:
            panel.pack_start(_cls(Gtk.Label(xalign=0, label=_("In den letzten 14 Tagen wurde nichts erfasst.")), "wfa-pdim"), False, False, 0)
        box.pack_start(panel, False, False, 0)

    # -- Kontoübersicht
    def build_account(self):
        sw = Gtk.ScrolledWindow(hscrollbar_policy=Gtk.PolicyType.NEVER, vexpand=True, hexpand=True)
        sw.set_shadow_type(Gtk.ShadowType.NONE)
        self.account_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10, margin=4, margin_end=8)
        sw.add(self.account_box)
        return sw

    def fill_account(self):
        box = self.account_box
        self.clear(box)
        chars = self.chars
        info = A.account_summary(chars) if hasattr(A, "account_summary") else {}
        tot = lambda f: sum(int(getattr(getattr(c, "stats", None), f, 0) or 0) for c in chars)   # noqa: E731
        e = self.num
        t = [self.tile("chars", _("Charaktere"), e(len(chars))),
             self.tile("time", _("Gesamtspielzeit"), e(fmt_duration(info.get("played_total", 0))) if info.get("played_total") else e("–")),
             self.tile("sessions", _("Sitzungen"), e(fmt_num(info.get("sessions", tot("sessions"))))),
             self.tile("level", _("Stufenaufstiege"), e(fmt_num(info.get("levels", tot("levels"))))),
             self.tile("quests", _("Quests"), e(fmt_num(tot("quests")))),
             self.tile("deaths", _("Tode"), e(fmt_num(tot("deaths")))),
             self.tile("money", _("Gold verdient"), *self.money_tile(tot("money_gained"))),
             self.tile("loot", _("Epische Beute"), e(fmt_num(tot("epic_loot"))))]
        box.pack_start(self.flow(t), False, False, 0)
        box.pack_start(_cls(Gtk.Label(xalign=0, label=_("Spielzeit je Charakter")), "wfa-heading"), False, False, 0)
        panel = _cls(Gtk.Grid(column_spacing=10, row_spacing=7), "wfa-panel")
        times = [(c, int(getattr(c, "played_total", 0) or getattr(getattr(c, "stats", None), "seconds", 0) or 0)) for c in chars]
        times.sort(key=lambda x: -x[1])
        peak = max([v for _c, v in times] + [1])
        for r, (c, v) in enumerate(times):
            col = _rgb(A.CLASS_COLORS.get(c.class_file), (0.8, 0.75, 0.5))
            hexc = A.CLASS_COLORS.get(c.class_file, "#d9d4c3")
            name = Gtk.Label(xalign=0, ellipsize=Pango.EllipsizeMode.END, width_chars=16, max_width_chars=16)
            name.set_markup('<span foreground="%s" weight="bold">%s</span> <span foreground="#8d8a80">%s</span>' % (
                hexc, X.esc(c.name), X.esc(_("Stufe {level}").format(level=c.level))))
            panel.attach(name, 0, r, 1, 1)
            panel.attach(HBar(v / peak, col), 1, r, 1, 1)
            panel.attach(_cls(Gtk.Label(xalign=1, label=fmt_duration(v) if v else "–", width_chars=11), "wfa-psub"), 2, r, 1, 1)
        box.pack_start(panel, False, False, 0)
        days = A.playtime_by_day(chars) if hasattr(A, "playtime_by_day") else []
        self.chart_section(box, _("Spielzeit je Tag, alle Charaktere"), days, GOLD)
        box.show_all()

    # -- Filter (Reiter Addons)
    def row_visible(self, model, it, _data=None):
        if not self.filter_key:
            return True
        return self.filter_key in (model[it][R_WHY] or "").split("; ")

    def set_filter(self, prof):
        self.filter_key = _("für {profession}").format(profession=prof.name) if prof is not None else None
        self.filter_name = prof.name if prof is not None else ""
        self.rec_filter.refilter()
        self.apply_filter_ui()
        if prof is not None:
            self.stack.set_visible_child_name("addons")

    def apply_filter_ui(self):
        on = bool(self.filter_key)
        self.filter_label.set_no_show_all(False)
        self.filter_label.set_visible(on)
        self.filter_btn.set_visible(on)
        if on:
            self.filter_label.set_text(_("Nur Addons für {profession}").format(profession=self.filter_name))
        self.rec_filter.refilter()

    # -- Symbole
    def icons_on(self):
        return A.icons_choice(self.mgr) is True

    def sync_icons_ui(self):
        choice = A.icons_choice(self.mgr)
        self.syncing = True
        self.icons_check.set_active(choice is True)
        self.syncing = False
        if choice is None:
            _reveal(self.banner)
        self.banner.set_visible(choice is None)

    def set_icons(self, on):
        try:
            A.save_settings(self.mgr, icons=bool(on))
        except OSError:
            pass
        self.sync_icons_ui()
        if self.cur is not None:
            self.show_char(self.cur)

    def start_icons(self, c):
        if not self.icons_on():
            return
        cache, gen = self.mgr.paths.cache, self.gen
        # Das Klassenwappen bleibt gezeichnet: Wowheads „classicon_*“ zeigt nicht das Klassensymbol aus dem Spiel.
        jobs = []
        for i, p in enumerate(c.professions):
            n = I.profession_icon(p.name, p.skill_line, p.icon)
            if n:
                jobs.append((("prof", i), "icon", n))
        for g in c.gear:
            if g.item_id:
                jobs.append((("slot", g.slot), "item", g.item_id))

        def each(key, path):
            GLib.idle_add(self.apply_icon, gen, key, str(path))

        def run():
            try:
                I.load_many(cache, jobs, each, enabled=True, cancel=self.cancel)
            except Exception:  # noqa: BLE001 - Symbole sind Beiwerk, nie ein Grund für einen Absturz
                pass
        threading.Thread(target=run, daemon=True).start()

    def apply_icon(self, gen, key, path):
        tile = self.tiles.get(key) if gen == self.gen and self.alive else None
        if tile is not None:
            try:
                tile.set_pixbuf(GdkPixbuf.Pixbuf.new_from_file_at_size(path, 64, 64))
            except GLib.Error:
                pass
        return False

    # -- Bedienung
    def on_toggle(self, _cell, path):
        child = self.rec_filter.convert_path_to_child_path(Gtk.TreePath(path))
        row = self.rec_store[child]
        if row[R_SENS]:
            row[R_CHECK] = not row[R_CHECK]

    def on_all(self):
        for row in self.rec_store:
            if self.row_visible(self.rec_store, row.iter):
                row[R_CHECK] = bool(row[R_SENS])

    def on_armory(self):
        if getattr(self, "url", None):
            self.app.open_uri(self.url)

    def on_setup(self):
        """Begleit-Addon einrichten (die Frage kommt hier immer, weil der Nutzer es ausdrücklich möchte)."""
        mgr = self.mgr
        if not mgr.addons_dir or not C.bundled_version():
            G.message(self.parent, _("Kein AddOns-Ordner eingerichtet."))
            return
        if not G.ask(self.parent, _("Begleit-Addon einrichten?"), _(
                "Ein kleines Addon im Spiel merkt sich deine Charaktere mit Berufen und Ausrüstung. Der Manager "
                "liest die Daten danach aus den Spieldateien. Alles bleibt lokal auf diesem Rechner."), _("Einrichten"),
                _("Nicht jetzt")):
            return
        try:
            C.install(mgr)
            pkgs = getattr(self.app, "pkgs", None)
            if pkgs:
                C.write_data(mgr, pkgs)
        except C.CompanionError as e:
            G.message(self.parent, _("Das hat nicht geklappt"), str(e), Gtk.MessageType.ERROR)
            return
        C.mark_offered(mgr)
        self.show_empty()

    def on_install(self):
        c = self.cur
        ids = [row[R_ID] for row in self.rec_store if row[R_CHECK] and row[R_SENS]]
        if c is None or not ids:
            self.stack.set_visible_child_name("addons")
            G.message(self.parent, _("Nichts ausgewählt"), _("Setze zuerst Häkchen bei den Addons, die du möchtest."))
            return
        if not X.wow_guard(self.parent, self.mgr):
            return
        recs, lines = list(self.recs), []

        def job():
            return A.install(self.mgr, c, recs, ids, log=lines.append, wow_ok=True)

        def done(res, err):
            if err:
                if self.alive:
                    self.fail(err)
                return
            if self.alive:
                if self.cur is not None:
                    self.fill_recs(self.cur)
                G.message(self.parent, _("Fertig") if res.ok else _("Fertig, aber nicht alles hat geklappt"),
                          self.describe(res), Gtk.MessageType.INFO if res.ok else Gtk.MessageType.WARNING)
                if hasattr(self.app, "show_view") and not self.app.busy:   # die Addon-Liste soll das Neue gleich zeigen
                    self.app.rescan()
        self.work(job, done, _("Installiere …"))

    @staticmethod
    def describe(res):
        lines = [res.summary()]
        for i in res.items:
            mark = {"ok": "✓", "skipped": "–", "error": "✗"}.get(i.status, "–")
            lines.append(f"{mark} {i.name}" + (f": {i.message}" if i.message else ""))
        return "\n".join(lines)


class ArsenalDialog:
    """Hülle für Aufrufer ohne Hauptfenster-Ansicht: dieselbe Ansicht in einem Dialog."""

    def __init__(self, app, char_key=None):
        self.d = G.make_dialog(_("Charaktere"), app.win, 1080, 740)
        self.d.add_button(_("Schließen"), Gtk.ResponseType.CLOSE)
        self.view = ArsenalView(app, char_key)
        self.d.get_content_area().pack_start(self.view, True, True, 0)
        self.view.load()

    @property
    def alive(self):
        return self.view.alive

    def run(self):
        self.d.show_all()
        self.d.run()
        self.d.destroy()


def open_arsenal(app, char_key=None):
    """Zeigt die Charaktere (Arsenal); char_key wählt einen Charakter vor (Schlüssel oder Name).
    Mit Hauptfenster-Ansicht (app.show_view) schaltet es nur dorthin um, sonst öffnet es einen Dialog."""
    if not app.mgr.addons_dir:
        G.message(app.win, _("Kein AddOns-Ordner eingerichtet."))
        return None
    if hasattr(app, "show_view"):
        app.show_view("chars", char_key)
        return None
    dlg = ArsenalDialog(app, char_key)
    dlg.run()
    return dlg
