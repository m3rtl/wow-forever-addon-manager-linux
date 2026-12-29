"""Ansicht „Charaktere“ (Arsenal, Gtk): eigene Charaktere mit Berufen, Ausrüstung und empfohlenen Addons.
Sie läuft als zweite Seite im Hauptfenster; der Dialog ist nur eine Hülle für Aufrufer ohne Hauptfenster.
Die Arbeit steckt in wfa_arsenal; hier nur Anzeige und Bedienung."""
from __future__ import annotations

import datetime
import math
import re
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

import wfa_armory as R  # noqa: E402
import wfa_arsenal as A  # noqa: E402
import wfa_companion as C  # noqa: E402
import wfa_expert as X  # noqa: E402
import wfa_gear as E  # noqa: E402
import wfa_gear_ui  # noqa: E402
import wfa_gui as G  # noqa: E402
import wfa_icons as I  # noqa: E402
import wfa_insights as N  # noqa: E402
from wfa_i18n import N_, _, current, ngettext  # noqa: E402

# Spalten der Empfehlungsliste
R_CHECK, R_SENS, R_NAME, R_WHY, R_ID, R_STATE = range(6)

ACCOUNT_KEY = "__account__"
SLOT_PX = 44
# Anordnung wie im Charakterfenster des Spiels (Platznummern, siehe A.SLOT_NAMES)
LEFT_SLOTS = (1, 2, 3, 15, 5, 4, 19, 9)
RIGHT_SLOTS = (10, 6, 7, 8, 11, 12, 13, 14)
BOTTOM_SLOTS = (16, 17, 18)
PROF_BAR = (0.094, 0.478, 0.584)
GOLD = (0.275, 0.737, 0.839)      # Diagramme: Lagune
BRONZE = (0.55, 0.45, 0.35)       # Rahmen gezeichneter Felder
INK = (0.043, 0.071, 0.082)       # Grund gezeichneter Felder
STORES = (("bags", N_("Taschen")), ("bank", N_("Bank")), ("account", N_("Kontobank")))

CSS = """
.wfa-stage label { color: #ebe4d8; text-shadow: 0 1px 2px #000000; }
.wfa-stage .wfa-doll-dim { color: #a9b8bb; font-size: 88%; }
.wfa-charhead { background-color: #162126; border-radius: 8px 8px 0 0; padding: 10px 16px; }
.wfa-charhead label { color: #ebe4d8; }
.wfa-charhead .wfa-hname { font-family: Cinzel, "Liberation Serif", serif; font-weight: 700; font-size: 24px; }
.wfa-charhead .wfa-hdim { color: #93a4a8; font-size: 88%; }
.wfa-charhead .wfa-hnum { font-size: 20px; font-weight: bold; }
.wfa-bar-text { color: #ffffff; font-weight: bold; text-shadow: 0 1px 2px #000000; }
.wfa-card { background-color: alpha(currentColor, 0.05); border-radius: 8px; padding: 10px; }
.wfa-note { background-color: #17323c; border-left: 3px solid #46bcd6; padding: 6px 10px; }
.wfa-note label { color: #ebe4d8; }
.wfa-frame { border: 1px solid alpha(currentColor, 0.18); border-radius: 6px; padding: 3px; }
.wfa-frame scrolledwindow { border: none; }
list.wfa-clist, list.wfa-clist row { background-color: transparent; background-image: none; border: none; box-shadow: none; }
list.wfa-clist row { padding: 0 6px 4px 0; outline-style: none; }
list.wfa-clist row:selected, list.wfa-clist row:hover { background-color: transparent; }
.wfa-ccard { background-color: transparent; border-left: 3px solid transparent; border-radius: 0 8px 8px 0; padding: 7px 9px; }
.wfa-ccard label { color: #ebe4d8; }
.wfa-ccard .wfa-cname { font-weight: bold; font-size: 108%; }
.wfa-ccard .wfa-csub { color: #c3cbca; font-size: 90%; }
.wfa-ccard .wfa-cloc { color: #93a4a8; font-size: 84%; }
.wfa-ccard { background-color: #162126; }
list.wfa-clist row:hover .wfa-ccard { background-color: #1e2c32; }
list.wfa-clist row:selected .wfa-ccard { background-color: #1b4452; }
.wfa-panel { background-color: #162126; border-radius: 8px; padding: 11px 13px; }
.wfa-panel label { color: #ebe4d8; }
.wfa-panel .wfa-pdim { color: #93a4a8; font-size: 90%; }
.wfa-panel .wfa-ptitle { color: #ebe4d8; font-weight: bold; font-size: 110%; }
.wfa-panel .wfa-pnum { color: #ffffff; font-size: 22px; font-weight: bold; }
.wfa-panel .wfa-psub { color: #ebe4d8; font-size: 95%; }
.wfa-panel-hi { background-color: #17323c; }
.wfa-chip { background-color: alpha(#e8a04c, 0.2); border-radius: 9px; padding: 0 7px; }
.wfa-chip label { color: #f0b875; font-size: 85%; }
.wfa-ccard.wfa-ghost { opacity: 0.55; }
list.wfa-clist row.wfa-drop-before { box-shadow: inset 0 2px 0 0 #46bcd6; }
list.wfa-clist row.wfa-drop-after { box-shadow: inset 0 -2px 0 0 #46bcd6; }
.wfa-tip { background-color: #162126; border-left: 3px solid #2b3d44; border-radius: 0 8px 8px 0; padding: 8px 10px; }
.wfa-tip label { color: #ebe4d8; }
.wfa-tip .wfa-pdim { color: #a9b8bb; font-size: 94%; }
.wfa-tip-high { border-left-color: #e8a04c; }
.wfa-tip-own { border-left-color: #46bcd6; }
.wfa-stage .wfa-weak { color: #f0b875; }
.wfa-heading { font-weight: bold; font-size: 110%; margin-top: 6px; }
tooltip.background.wfa-itemtip, .wfa-itemtip { background-color: #0b1215; }
.wfa-itemtip box, .wfa-itemtip label { padding: 0; margin-top: 0; margin-bottom: 0; min-height: 0; }
.wfa-itemtip label { color: #ffffff; text-shadow: none; }
.wfa-bagflow flowboxchild { padding: 2px; min-width: 0; min-height: 0; }
"""


def _class_css():
    """Je Klasse eine schmale Leiste in der Klassenfarbe sowie der Farbton fuer den Namen."""
    out = []
    for cf, hexc in A.CLASS_COLORS.items():
        out.append(".wfa-cc-%s { border-left-color: %s; }" % (cf, hexc))
        out.append(".wfa-ccard .wfa-cn-%s, .wfa-charhead .wfa-cn-%s { color: %s; }" % (cf, cf, hexc))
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
        cr.set_source_rgb(*INK)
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


def bag_painter(item):
    """Feld in Tasche oder Bank: Symbol, Rahmen in Qualitätsfarbe, Anzahl unten rechts."""
    base = slot_painter(0, item)

    def paint(cr, w, h, pix):
        base(cr, w, h, pix)
        if item.quality <= 1:           # Gewöhnliches zurückhaltend, damit Seltenes auffällt
            cr.set_source_rgb(0.29, 0.36, 0.39)
            cr.set_line_width(2)
            cr.rectangle(1, 1, w - 2, h - 2)
            cr.stroke()
        if item.count > 1:
            text = str(item.count) if item.count < 10000 else "%dk" % (item.count // 1000)
            cr.select_font_face("Sans", 0, 1)
            cr.set_font_size(12)
            ext = cr.text_extents(text)
            x, y = w - ext.width - ext.x_bearing - 5, h - 6
            cr.set_source_rgb(0, 0, 0)
            for dx, dy in ((-1, 0), (1, 0), (0, -1), (0, 1), (1, 1)):
                cr.move_to(x + dx, y + dy)
                cr.show_text(text)
            cr.set_source_rgb(1, 1, 1)
            cr.move_to(x, y)
            cr.show_text(text)
            cr.new_path()
    paint.fallback = base.fallback
    return paint


TIP_KINDS = {"gear": "ilvl", "prof": "level", "bags": "loot", "data": "time", "addons": "achievement"}
TABS = ("char", "tips", "bags", "stats", "addons")
DRAG = [Gtk.TargetEntry.new("application/x-wfa-char", Gtk.TargetFlags.SAME_APP, 0)]

TIP_COLORS = {"q": "#ffd100", "q0": "#9d9d9d", "q1": "#ffffff", "q2": "#1eff00", "q3": "#3d94ff", "q4": "#c069ff", "q5": "#ff8000",
              "q6": "#e6cc80", "q7": "#00ccff", "q8": "#00ccff"}
COINS = {"moneygold": "#ffd700", "moneysilver": "#c8ccd2", "moneycopper": "#d98a4b"}
WORN = "#ffff98"


def tip_rows(lines, name="", quality=1, worn=()):
    """Tooltip-Zeilen von Wowhead -> [(Markup links, Markup rechts, eingerückt)]. Der Name kommt aus dem Spiel (Wowhead
    kennt manche Namen nur auf Englisch); Setteile und Setboni richten sich nach der angelegten Ausrüstung."""
    worn = set(worn)
    parts = {x[2] for ln in lines for x in ln.get("l", ()) if ln.get("indent") and x[2]}
    have = len(parts & worn)
    out = []
    for n, ln in enumerate(lines):
        if n == 0 and name:
            out.append(('<span foreground="%s" weight="bold" size="larger">%s</span>' % (
                TIP_COLORS.get("q%d" % quality, "#ffffff"), X.esc(name)), "", False))
            continue
        plain = "".join(x[0] for x in ln.get("l", ()))
        m = re.match(r"\s*\((\d+)\)", plain) if parts else None
        active = bool(m) and have >= int(m.group(1))
        side = []
        for k in ("l", "r"):
            buf = []
            for text, cls, item in ln.get(k, ()):
                if parts and not ln.get("indent"):
                    text = re.sub(r"\(0/(\d+)\)", lambda g: "(%d/%s)" % (have, g.group(1)), text)
                color = TIP_COLORS.get(cls, "#ffffff")
                if cls in COINS:
                    buf.append('%s<span foreground="%s">●</span>' % (X.esc(text), COINS[cls]))
                    continue
                if ln.get("indent") and item:
                    color = WORN if item in worn else TIP_COLORS["q0"]
                elif m:
                    color = TIP_COLORS["q2"] if active else TIP_COLORS["q0"]
                buf.append('<span foreground="%s">%s</span>' % (color, X.esc(text)))
            side.append("".join(buf))
        out.append((side[0], side[1], bool(ln.get("indent"))))
    return out


def tip_widget(rows, note=""):
    box = _cls(Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=1, margin=4), "wfa-itemtip")
    for left, right, indent in rows:
        row = Gtk.Box(spacing=24)
        a = Gtk.Label(xalign=0, wrap=True, max_width_chars=46, margin_start=12 if indent else 0)
        a.set_markup(left)
        row.pack_start(a, True, True, 0)
        if right:
            b = Gtk.Label(xalign=1)
            b.set_markup(right)
            row.pack_end(b, False, False, 0)
        box.pack_start(row, False, False, 0)
    if note:
        lab = Gtk.Label(xalign=0, wrap=True, max_width_chars=46, margin_top=4)
        lab.set_markup('<span foreground="#93a4a8" size="smaller">%s</span>' % X.esc(note))
        box.pack_start(lab, False, False, 0)
    box.show_all()
    return box


def crest_painter(class_file, label):
    color = _rgb(A.CLASS_COLORS.get(class_file), (0.7, 0.65, 0.4))

    def paint(cr, w, h, pix):
        c = w / 2
        cr.set_source_rgb(*INK)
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
        cr.set_source_rgb(*INK)
        cr.rectangle(0, 0, w, h)
        cr.fill()
        if pix is not None:
            _put_pixbuf(cr, pix, 2, 2, w - 4, h - 4)
        else:
            _letter(cr, (name or "?")[:1].upper(), w, h, (0.85, 0.72, 0.3), h * 0.5)
        cr.set_source_rgb(*BRONZE)
        cr.set_line_width(2)
        cr.rectangle(1, 1, w - 2, h - 2)
        cr.stroke()
    paint.fallback = (BRONZE, (name or "?")[:1].upper())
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
            cr.set_source_rgb(*INK)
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
        cr.set_source_rgb(*INK)
        cr.arc(c, c, c - 2, 0, 2 * math.pi)
        cr.fill()
        cr.save()
        cr.translate(w * 0.11, h * 0.11)
        paint(cr, w * 0.78, h * 0.78, pix)
        cr.restore()
        cr.set_source_rgb(*BRONZE)
        cr.set_line_width(3)
        cr.arc(c, c, c - 3, 0, 2 * math.pi)
        cr.stroke()
    draw.fallback = (BRONZE, "∑")
    return draw


def circle_crop(pix, size):
    """Quadratischer Ausschnitt aus der oberen Mitte eines Bildes (dort ist meist das Gesicht), size x size."""
    w, h = pix.get_width(), pix.get_height()
    side = min(w, h)
    x = (w - side) // 2
    y = int((h - side) * 0.3)
    sq = pix.new_subpixbuf(x, y, side, side)
    return sq.scale_simple(size, size, GdkPixbuf.InterpType.BILINEAR)


def alpha_box(pix, limit=40):
    """Ausschnitt mit dem sichtbaren Teil eines freigestellten Bildes; gesucht wird auf einer kleinen Kopie."""
    w, h = pix.get_width(), pix.get_height()
    if not pix.get_has_alpha() or w < 8 or h < 8:
        return pix
    k = max(1, max(w, h) // 200)
    small = pix.scale_simple(max(1, w // k), max(1, h // k), GdkPixbuf.InterpType.BILINEAR)
    sw, sh, stride, data = small.get_width(), small.get_height(), small.get_rowstride(), small.get_pixels()
    rows = [y for y in range(sh) if any(a > limit for a in data[y * stride + 3:y * stride + sw * 4:4])]
    cols = [x for x in range(sw) if any(data[y * stride + x * 4 + 3] > limit for y in rows)]
    if not rows or not cols:
        return pix
    fx, fy = w / sw, h / sh
    x0, y0 = max(0, int((cols[0] - 1) * fx)), max(0, int((rows[0] - 1) * fy))
    x1, y1 = min(w, int((cols[-1] + 2) * fx)), min(h, int((rows[-1] + 2) * fy))
    return pix.new_subpixbuf(x0, y0, x1 - x0, y1 - y0)


def _round_rect(cr, x, y, w, h, r):
    cr.new_sub_path()
    cr.arc(x + w - r, y + r, r, -math.pi / 2, 0)
    cr.arc(x + w - r, y + h - r, r, 0, math.pi / 2)
    cr.arc(x + r, y + h - r, r, math.pi / 2, math.pi)
    cr.arc(x + r, y + r, r, math.pi, 3 * math.pi / 2)
    cr.close_path()


class _Hero(Gtk.Box):
    """Bühne hinter den Ausrüstungsplätzen. Drei Fälle: eigenes Heldenbild (Zuschnitt „cover“), Charakter aus dem Arsenal
    vor der Landschaft seines Volkes, oder ein gezeichneter Verlauf in Klassenfarbe. Die auf die Fenstergröße
    skalierte Fläche wird nur bei neuer Größe neu berechnet."""

    def __init__(self, **kw):
        super().__init__(**kw)
        self.pix = None             # eigenes Heldenbild
        self.figure = None          # freigestellter Charakter
        self.back = None            # Landschaft dazu
        self.color = (0.6, 0.55, 0.4)
        self.letter = "?"
        self.inner = None
        self.foot = 70              # Pixel unten für die Waffenplätze
        self.cache = (None, None)   # ((Breite, Höhe), Oberfläche)
        self.timer = 0
        self.ready = False
        self.connect("draw", self.paint)

    def set_pixbuf(self, pix):
        self.pix = pix
        self.cache = (None, None)
        self.queue_draw()

    def set_scene(self, figure, back):
        self.figure, self.back = figure, back
        self.cache = (None, None)
        self.queue_draw()

    def set_class(self, class_file, letter):
        self.color = _rgb(A.CLASS_COLORS.get(class_file), (0.6, 0.55, 0.4))
        self.letter = (letter or "?")[:1].upper()
        self.cache = (None, None)
        self.queue_draw()

    def paint_gradient(self, cr, w, h):
        r, g, b = self.color
        grad = cairo.LinearGradient(0, 0, 0, h)
        grad.add_color_stop_rgb(0, 0.06 + r * 0.16, 0.09 + g * 0.16, 0.11 + b * 0.16)
        grad.add_color_stop_rgb(1, *INK)
        cr.set_source(grad)
        cr.paint()

    def build_cover(self, w, h):
        surf = cairo.ImageSurface(cairo.FORMAT_RGB24, w, h)
        cr = cairo.Context(surf)
        base = self.pix or self.back
        if base is None:
            self.paint_gradient(cr, w, h)
        else:
            pw, ph = base.get_width(), base.get_height()
            k = max(w / pw, h / ph)
            nw, nh = max(w, int(pw * k + 0.5)), max(h, int(ph * k + 0.5))
            big = base.scale_simple(nw, nh, GdkPixbuf.InterpType.BILINEAR)
            crop = big.new_subpixbuf((nw - w) // 2, int((nh - h) * (0.35 if self.pix else 0.45)), w, h)
            Gdk.cairo_set_source_pixbuf(cr, crop, 0, 0)
            cr.paint()
        if self.pix is None and self.figure is not None:
            self.paint_figure(cr, w, h)
        self.cache = ((w, h), surf)
        return surf

    def paint_figure(self, cr, w, h):
        fw, fh = self.figure.get_width(), self.figure.get_height()
        room = max(60, h - self.foot - 18)
        k = min(room / fh, max(120, w - 470) / fw)
        nw, nh = max(1, int(fw * k)), max(1, int(fh * k))
        x, ground = (w - nw) / 2, h - self.foot
        cr.save()                                       # weicher Schatten unter den Füßen
        cr.translate(w / 2, ground - 4)
        cr.scale(max(40, nw * 0.42), 15)
        shade = cairo.RadialGradient(0, 0, 0, 0, 0, 1)
        shade.add_color_stop_rgba(0, 0, 0, 0, 0.6)
        shade.add_color_stop_rgba(1, 0, 0, 0, 0.0)
        cr.set_source(shade)
        cr.arc(0, 0, 1, 0, 2 * math.pi)
        cr.fill()
        cr.restore()
        Gdk.cairo_set_source_pixbuf(cr, self.figure.scale_simple(nw, nh, GdkPixbuf.InterpType.BILINEAR), x, ground - nh)
        cr.paint()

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
        if self.pix is not None or self.figure is not None:
            cr.set_source_surface(self.cover(w, h), 0, 0)
            cr.paint()
        else:
            self.paint_gradient(cr, w, h)
            cr.set_source_rgba(r, g, b, 0.10)      # Wappen-Wasserzeichen: Ring und Anfangsbuchstabe
            cr.set_line_width(max(3.0, min(w, h) * 0.02))
            cr.arc(w / 2, h * 0.42, min(w, h) * 0.3, 0, 2 * math.pi)
            cr.stroke()
        # Abdunkeln: außen für die Namen der Ausrüstung, unten für die Waffen; die Mitte bleibt frei
        edge = min(0.42, 300.0 / w)
        side = cairo.LinearGradient(0, 0, w, 0)
        for pos, a in ((0, 0.86), (edge * 0.55, 0.62), (edge, 0.0), (1 - edge, 0.0), (1 - edge * 0.55, 0.62), (1, 0.86)):
            side.add_color_stop_rgba(pos, INK[0], INK[1], INK[2], a)
        cr.set_source(side)
        cr.paint()
        bot = cairo.LinearGradient(0, h - self.foot * 1.7, 0, h)
        bot.add_color_stop_rgba(0, INK[0], INK[1], INK[2], 0.0)
        bot.add_color_stop_rgba(1, INK[0], INK[1], INK[2], 0.9)
        cr.set_source(bot)
        cr.paint()
        cr.restore()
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


class _PlainHero(Gtk.Box):
    """Ersatz ohne Cairo: Rahmen ohne Hintergrundbild."""
    inner = None

    def set_pixbuf(self, pix):
        pass

    def set_scene(self, figure, back):
        pass

    def set_class(self, class_file, letter):
        pass


def Hero(**kw):
    return (_Hero if HAVE_CAIRO else _PlainHero)(**kw)


def Bars(height=170):
    return _Bars(height) if HAVE_CAIRO else Gtk.Box()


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
        self.banks = []          # Kontobanken (meist eine)
        self.gear = E.Result()   # berechnete Ausrüstung je Charakter (nur aus gemerkten Werten)
        self.looks = {}          # Charakterschlüssel -> Stand aus dem Online-Arsenal
        self.scenes = {}         # Charakterschlüssel -> (Stand, Figur, Landschaft), höchstens drei gemerkt
        self.tips = {}           # (Nummer, Verzauberung, Bonus) -> Tooltip von Wowhead oder None (nicht zu holen)
        self.tip_wait = set()
        self.look_run = 0
        self.settings = {}       # arsenal.json: Reihenfolge, Ausgeblendetes, Aufgaben
        self.advice = {}         # Charakterschlüssel -> Tipps (ohne Addon-Empfehlungen)
        self.rank = {}           # Charakterschlüssel -> Platz in der Liste
        self.show_hidden = False
        self.drag_key = None
        self.todo_undo = None    # (Schlüssel, Aufgaben vor dem letzten Abhaken)
        self.inv_for = None      # Charakter, für den der Reiter Inventar gefüllt ist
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
        row.show_all()
        row.set_no_show_all(True)
        row.hide()
        self.status_row = row           # nur während der Arbeit sichtbar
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
        self.status_row.show()

        def done(res, err):
            self.busy = False
            if self.alive:
                self.spinner.stop()
                self.status.set_text("")
                self.status_row.hide()
                self.body.set_sensitive(True)
            cb(res, err)
        G.run_in_thread(fn, done)

    def fail(self, err):
        G.message(self.parent, _("Das hat nicht geklappt"), G.err_text(err), Gtk.MessageType.ERROR)

    button = X._Base.button

    # -- Aufbau
    def build_list(self):
        """Linke Spalte: Sortierung, Kontokarte und eine Karte je Charakter in Klassenfarbe."""
        self.listbox = Gtk.ListBox(selection_mode=Gtk.SelectionMode.BROWSE, activate_on_single_click=True)
        _cls(self.listbox, "wfa-clist")
        self.listbox.set_sort_func(lambda a, b: self.rank.get(a.key, 0) - self.rank.get(b.key, 0))
        self.listbox.set_filter_func(lambda row: row.key == ACCOUNT_KEY or row.key in self.rank)
        self.listbox.connect("row-selected", lambda _b, row: self.on_select(row))
        self.listbox.connect("key-press-event", self.on_list_key)
        self.listbox.connect("popup-menu", lambda _b: self.char_menu(self.listbox.get_selected_row(), None))
        self.listbox.drag_dest_set(Gtk.DestDefaults(0), DRAG, Gdk.DragAction.MOVE)
        self.listbox.connect("drag-motion", self.on_drag_motion)
        self.listbox.connect("drag-leave", lambda *_a: self.mark_drop(None))
        self.listbox.connect("drag-drop", self.on_drag_drop)
        sw = self.list_scroll = Gtk.ScrolledWindow(hscrollbar_policy=Gtk.PolicyType.NEVER, vexpand=True)
        sw.set_shadow_type(Gtk.ShadowType.NONE)
        sw.set_min_content_width(268)
        sw.set_size_request(268, -1)
        sw.add(self.listbox)
        col = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        col.pack_start(self.build_sorter(), False, False, 0)
        col.pack_start(sw, True, True, 0)
        return col

    def build_sorter(self):
        btn = _cls(Gtk.MenuButton(halign=Gtk.Align.START), "wfa-flat")
        row = Gtk.Box(spacing=6)
        row.pack_start(Gtk.Image.new_from_icon_name("view-sort-ascending-symbolic", Gtk.IconSize.MENU), False, False, 0)
        self.sort_label = Gtk.Label()
        row.pack_start(self.sort_label, False, False, 0)
        row.pack_start(Gtk.Image.new_from_icon_name("pan-down-symbolic", Gtk.IconSize.MENU), False, False, 0)
        btn.add(row)
        btn.set_tooltip_text(_("Charaktere sortieren"))
        pop = Gtk.Popover()
        col = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4, margin=12)
        self.sort_radios, group = {}, None
        for mode, title in N.SORTS:
            b = Gtk.RadioButton.new_with_label_from_widget(group, _(title))
            group = group or b
            b.connect("toggled", lambda b, m=mode: self.set_sort(m) if b.get_active() and not self.syncing else None)
            self.sort_radios[mode] = b
            col.pack_start(b, False, False, 0)
        lab = _dim(_("Du kannst die Karten auch mit der Maus ziehen oder mit Alt+↑ und Alt+↓ verschieben."))
        lab.set_max_width_chars(30)
        col.pack_start(lab, False, False, 2)
        self.hidden_check = Gtk.CheckButton()
        self.hidden_check.connect("toggled", lambda b: self.set_show_hidden(b.get_active()) if not self.syncing else None)
        col.pack_start(self.hidden_check, False, False, 0)
        col.show_all()
        self.hidden_check.set_no_show_all(True)
        pop.add(col)
        btn.set_popover(pop)
        return btn

    def save(self, **changes):
        """Einstellungen merken und speichern; schlägt das Speichern fehl, gilt die Änderung bis zum Beenden."""
        self.settings.update(changes)
        try:
            self.settings = A.save_settings(self.mgr, **changes)
        except OSError as e:
            self.fail(e)

    def visible_chars(self):
        return N.arrange(self.chars, self.settings, self.show_hidden)

    def relist(self):
        """Reihenfolge, Ausgeblendete und die dritte Kartenzeile neu bestimmen; die Auswahl bleibt."""
        mode, hidden = N.sort_mode(self.settings), N.hidden_keys(self.settings)
        self.rank = {ACCOUNT_KEY: 0}
        for i, c in enumerate(self.visible_chars()):
            self.rank[c.key] = i + 1
        count = sum(1 for c in self.chars if c.key in hidden)
        self.syncing = True
        self.sort_radios[mode].set_active(True)
        self.hidden_check.set_active(self.show_hidden)
        self.syncing = False
        self.hidden_check.set_visible(count > 0)
        self.hidden_check.set_label(_("Ausgeblendete zeigen ({n})").format(n=count))
        self.sort_label.set_text(_(dict(N.SORTS)[mode]))
        for c in self.chars:
            row = self.rows.get(c.key)
            if row is not None:
                row.loc.set_markup(self.card_line(c, mode))
                (row.box.get_style_context().add_class if c.key in hidden else row.box.get_style_context().remove_class)("wfa-ghost")
                self.set_badge(c.key)
        self.listbox.invalidate_sort()
        self.listbox.invalidate_filter()

    @staticmethod
    def card_line(c, mode):
        """Dritte Zeile der Karte: der Wert, nach dem sortiert ist, sonst Ort und letzter Besuch."""
        if mode == "money":
            return money_markup(c.money)
        if mode == "ilvl" and c.ilvl:
            return X.esc(_("Gegenstandsstufe {n}").format(n=A._ilvl(c.ilvl)))
        if mode == "played":
            return X.esc(fmt_duration(N.played(c)))
        return X.esc(" · ".join(t for t in (N.ago(c.last), c.zone) if t))

    def open_tips(self, key):
        """Anstehendes eines Charakters: eigene Aufgaben und Tipps ohne reine Hinweise."""
        tips = [t for t in N.visible_tips(self.advice.get(key, ()), self.settings) if t.prio < N.LOW]
        return N.todos(self.settings, key), tips

    def set_badge(self, key):
        row = self.rows.get(key)
        if row is None or not hasattr(row, "badge"):
            return
        own, tips = self.open_tips(key)
        n = len(own) + len(tips)
        row.badge.set_visible(n > 0)
        row.badge_label.set_text(str(n))
        row.badge.set_tooltip_text("\n".join(["• " + t for t in own] + ["• " + t.title for t in tips]))

    def set_sort(self, mode):
        if mode == "manual":            # beginnt mit dem, was gerade zu sehen ist, solange es keine eigene Reihenfolge gibt
            if not self.settings.get("order"):
                self.save(order=[c.key for c in self.visible_chars()])
        self.save(sort=mode)
        self.relist()

    def set_show_hidden(self, on):
        self.show_hidden = bool(on)
        self.relist()
        self.keep_selection()

    def keep_selection(self):
        """Ist der gewählte Charakter nicht mehr zu sehen, den ersten sichtbaren wählen."""
        if self.cur is not None and self.cur.key not in self.rank:
            left = self.visible_chars()
            self.listbox.select_row(self.rows[left[0].key if left else ACCOUNT_KEY])

    def move_char(self, key, target):
        """Verschiebt eine Karte an Platz `target` (0 = ganz oben) und schaltet auf die eigene Reihenfolge um."""
        shown = [c.key for c in self.visible_chars()]
        if key not in shown:
            return
        every = [c.key for c in N.arrange(self.chars, self.settings, True)]     # samt Ausgeblendeten, damit ihr Platz bleibt
        self.save(order=N.merge_order(N.move(shown, key, target), every), sort="manual")
        self.relist()

    def hide_char(self, key, on=True):
        hidden = [k for k in self.settings.get("hidden") or [] if k != key] if isinstance(self.settings.get("hidden"), list) else []
        self.save(hidden=hidden + [key] if on else hidden)
        if not N.hidden_keys(self.settings):
            self.show_hidden = False
        self.relist()
        self.keep_selection()
        if self.account:
            self.fill_account()

    def on_list_key(self, _w, ev):
        row = self.listbox.get_selected_row()
        step = {Gdk.KEY_Up: -1, Gdk.KEY_Down: 1}.get(ev.keyval)
        if row is None or row.key == ACCOUNT_KEY or not step or not ev.state & Gdk.ModifierType.MOD1_MASK:
            return False
        self.move_char(row.key, self.rank[row.key] - 1 + step)
        return True

    def char_menu(self, row, ev):
        """Kontextmenü einer Karte."""
        c = next((x for x in self.chars if row is not None and x.key == row.key), None)
        if c is None:
            return False
        pos, last = self.rank[c.key] - 1, len(self.rank) - 2
        url = A.armory_url(c, A.region(self.mgr))
        off = c.key in N.hidden_keys(self.settings)
        menu = self.menu = Gtk.Menu()
        for entry in (
                (_("Ganz nach oben"), lambda: self.move_char(c.key, 0), pos > 0),
                (_("Nach oben"), lambda: self.move_char(c.key, pos - 1), pos > 0),
                (_("Nach unten"), lambda: self.move_char(c.key, pos + 1), pos < last),
                None,
                (_("Im Arsenal öffnen"), lambda: self.app.open_uri(url), bool(url)),
                (_("Steckbrief kopieren"), lambda: self.copy_summary(c), True),
                None,
                (_("Wieder einblenden") if off else _("Aus der Liste ausblenden"), lambda: self.hide_char(c.key, not off), True)):
            if entry is None:
                menu.append(Gtk.SeparatorMenuItem())
                continue
            text, fn, on = entry
            item = Gtk.MenuItem(label=text, sensitive=on)
            item.connect("activate", lambda _i, fn=fn: fn())
            menu.append(item)
        menu.attach_to_widget(self.listbox, None)
        menu.show_all()
        menu.popup_at_pointer(ev) if ev is not None else menu.popup_at_widget(row, Gdk.Gravity.SOUTH_WEST, Gdk.Gravity.NORTH_WEST, None)
        return True

    def copy_summary(self, c):
        tips = [t for t in N.visible_tips(self.advice.get(c.key, ()), self.settings) if t.prio < N.LOW]
        Gtk.Clipboard.get(Gdk.SELECTION_CLIPBOARD).set_text(N.summary_text(c, A.region(self.mgr), tips), -1)

    # -- Karten ziehen
    def make_draggable(self, widget, row):
        widget.drag_source_set(Gdk.ModifierType.BUTTON1_MASK, DRAG, Gdk.DragAction.MOVE)

        def begin(_w, ctx):
            self.drag_key = row.key
            if HAVE_CAIRO:
                surf = cairo.ImageSurface(cairo.FORMAT_ARGB32, row.get_allocated_width(), row.get_allocated_height())
                row.draw(cairo.Context(surf))
                Gtk.drag_set_icon_surface(ctx, surf)

        def end(*_a):
            self.drag_key = None
            self.mark_drop(None)
        widget.connect("drag-begin", begin)
        widget.connect("drag-end", end)
        # Nach dem Ziehen verschluckt die Liste den nächsten Klick (ihre Geste sah kein Loslassen), daher hier selbst wählen.
        widget.connect("button-release-event", lambda _w, ev: self.listbox.select_row(row) if ev.button == 1 else None)

    def drop_place(self, y):
        """(Karte, davor?) unter dem Zeiger; über der Kontokarte ist es der Platz vor dem ersten Charakter."""
        rows = [r for r in self.listbox.get_children() if r.key != ACCOUNT_KEY and r.key in self.rank]
        for r in rows:
            a = r.get_allocation()
            if y < a.y + a.height:
                return r, y < a.y + a.height / 2
        return (rows[-1], False) if rows else (None, False)

    def mark_drop(self, row, before=False):
        for r in self.rows.values():
            for name, on in (("wfa-drop-before", r is row and before), ("wfa-drop-after", r is row and not before)):
                (r.get_style_context().add_class if on else r.get_style_context().remove_class)(name)

    def on_drag_motion(self, _w, ctx, _x, y, when):
        if self.drag_key is None:
            return False
        self.mark_drop(*self.drop_place(y))
        adj = self.list_scroll.get_vadjustment()        # am Rand mitrollen
        top = y - adj.get_value()
        if top < 40:
            adj.set_value(adj.get_value() - 16)
        elif top > adj.get_page_size() - 40:
            adj.set_value(adj.get_value() + 16)
        Gdk.drag_status(ctx, Gdk.DragAction.MOVE, when)
        return True

    def on_drag_drop(self, _w, ctx, _x, y, when):
        key, (row, before) = self.drag_key, self.drop_place(y)
        self.mark_drop(None)
        if key is not None and row is not None and row.key != key:
            keys = [c.key for c in self.visible_chars() if c.key != key]
            self.move_char(key, keys.index(row.key) + (0 if before else 1))
        Gtk.drag_finish(ctx, key is not None, False, when)
        return True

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
        row.box, row.loc = box, _cls(Gtk.Label(xalign=0, ellipsize=Pango.EllipsizeMode.END, label=loc), "wfa-cloc")
        last = Gtk.Box(spacing=6)      # Ort und Zahl der Tipps; so bleibt dem Namen die ganze Breite
        last.pack_start(row.loc, True, True, 0)
        if loc or key != ACCOUNT_KEY:
            col.pack_start(last, False, False, 0)
        box.pack_start(col, True, True, 0)
        if key == ACCOUNT_KEY:
            row.add(box)
        else:
            row.badge = _cls(Gtk.Box(valign=Gtk.Align.CENTER, no_show_all=True), "wfa-chip")
            row.badge_label = Gtk.Label(visible=True)
            row.badge.pack_start(row.badge_label, False, False, 0)
            last.pack_start(row.badge, False, False, 0)
            grip = Gtk.EventBox(visible_window=False)
            grip.add(box)
            self.make_draggable(grip, row)
            grip.connect("button-press-event", lambda _w, ev: ev.button == 3 and self.char_menu(row, ev))
            row.add(grip)
        row.set_tooltip_text(name)
        return row

    def build_detail(self):
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        self.banner = _cls(Gtk.Box(spacing=8, no_show_all=True), "wfa-note")
        lab = Gtk.Label(xalign=0, wrap=True, max_width_chars=70, label=_(
            "Symbole und Tooltips von Wowhead laden? Dann siehst du beim Überfahren der Ausrüstung alle Werte wie im "
            "Spiel. Gesendet werden nur die Nummern der Gegenstände."))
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
        self.stack.add_titled(self.build_tips(), "tips", _("Tipps"))
        self.stack.add_titled(self.build_inventory(), "bags", _("Inventar"))
        self.stack.add_titled(self.build_stats(), "stats", _("Statistik"))
        self.stack.add_titled(self.build_addons(), "addons", _("Berufe & Addons"))
        self.stack.connect("notify::visible-child-name", lambda *_a: self.on_tab())
        one.pack_start(self.stack, True, True, 0)
        self.detail.add_named(one, "one")
        self.detail.add_named(self.build_account(), "account")
        box.pack_start(self.detail, True, True, 0)
        return box

    def build_doll(self):
        page = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        self.head = _cls(Gtk.Box(spacing=28), "wfa-charhead")
        page.pack_start(self.head, False, False, 0)
        sw = Gtk.ScrolledWindow(hscrollbar_policy=Gtk.PolicyType.AUTOMATIC, vexpand=True, hexpand=True)
        sw.set_shadow_type(Gtk.ShadowType.NONE)
        self.doll = Gtk.Grid(column_spacing=12, row_spacing=5, margin=12)
        self.hero = Hero(orientation=Gtk.Orientation.VERTICAL)
        self.hero.inner = self.doll
        _cls(self.hero, "wfa-stage")
        self.hero.pack_start(self.doll, True, True, 0)
        sw.add(self.hero)
        page.pack_start(sw, True, True, 0)
        return page

    def build_inventory(self):
        """Reiter Inventar: Taschen, Bank und Kontobank als Felder wie im Spiel, darüber die Suche."""
        page = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        self.store_stack = Gtk.Stack(transition_type=Gtk.StackTransitionType.NONE, hexpand=True, vexpand=True)
        row = Gtk.Box(spacing=8)
        row.pack_start(Gtk.StackSwitcher(stack=self.store_stack), False, False, 0)
        self.bag_search = Gtk.SearchEntry(placeholder_text=_("Gegenstand suchen …"), width_chars=24, valign=Gtk.Align.CENTER)
        self.bag_search.connect("search-changed", lambda *_a: self.filter_bags())
        row.pack_end(self.bag_search, False, False, 0)
        self.everywhere = self.button(row, _("Bei allen Charakteren suchen"), lambda: self.search_all(self.bag_search.get_text()))
        self.everywhere.set_valign(Gtk.Align.CENTER)
        self.everywhere.set_no_show_all(True)
        row.set_child_packing(self.everywhere, False, False, 0, Gtk.PackType.END)
        page.pack_start(row, False, False, 0)
        self.store_boxes, self.flows = {}, {}
        for key, title in STORES:
            sw = Gtk.ScrolledWindow(hscrollbar_policy=Gtk.PolicyType.NEVER, vexpand=True, hexpand=True)
            sw.set_shadow_type(Gtk.ShadowType.NONE)
            box = self.store_boxes[key] = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8, margin=4)
            sw.add(box)
            self.store_stack.add_titled(sw, key, _(title))
        page.pack_start(self.store_stack, True, True, 0)
        return page

    def build_tips(self):
        """Reiter Tipps: eigene Aufgaben und was die Spieldaten nahelegen."""
        sw = Gtk.ScrolledWindow(hscrollbar_policy=Gtk.PolicyType.NEVER, vexpand=True, hexpand=True)
        sw.set_shadow_type(Gtk.ShadowType.NONE)
        page = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8, margin=4, margin_end=8)
        self.todo_entry = Gtk.Entry(placeholder_text=_("Eigene Aufgabe notieren und Enter drücken …"), max_length=200)
        self.todo_entry.connect("activate", lambda e: self.add_todo(e.get_text()))
        page.pack_start(self.todo_entry, False, False, 0)
        self.tips_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        page.pack_start(self.tips_box, False, False, 0)
        sw.add(page)
        return sw

    def build_addons(self):
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        self.prof_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        box.pack_start(self.prof_box, False, False, 0)
        row = Gtk.Box(spacing=8)
        self.rec_note = _dim()
        self.rec_note.set_valign(Gtk.Align.CENTER)
        row.pack_start(self.rec_note, False, False, 0)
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
        return box

    def build_footer(self):
        """Feste Fußleiste: die Knöpfe sind immer sichtbar, auch bei kleinem Fenster."""
        self.footer = Gtk.Box(spacing=8, no_show_all=True)
        self.gear_btn = self.button(self.footer, _("Beste Ausrüstung"), self.on_gear)
        self.armory_btn = self.button(self.footer, _("Im Arsenal öffnen"), self.on_armory)
        self.look_btn = Gtk.MenuButton(label=_("Bild und Symbole"), direction=Gtk.ArrowType.UP)
        pop = Gtk.Popover()
        col = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6, margin=12)
        self.look_check = Gtk.CheckButton(label=_("Charakterbild aus dem Online-Arsenal"))
        self.look_check.set_tooltip_text(_("Lädt das Bild von Blizzards öffentlicher Arsenal-Seite. Gesendet werden nur "
                                           "Region und Charaktername."))
        self.look_check.connect("toggled", lambda b: self.set_armory(b.get_active()) if not self.syncing else None)
        self.icons_check = Gtk.CheckButton(label=_("Symbole und Tooltips von Wowhead"))
        self.icons_check.set_tooltip_text(_("Lädt Symbole und Gegenstandswerte aus dem Internet und merkt sie sich auf diesem Rechner."))
        self.icons_check.connect("toggled", lambda b: self.set_icons(b.get_active()) if not self.syncing else None)
        col.pack_start(self.look_check, False, False, 0)
        col.pack_start(self.icons_check, False, False, 0)
        col.pack_start(Gtk.Separator(), False, False, 4)
        for text, fn in ((_("Eigenes Bild wählen …"), self.on_pick_portrait),
                         (_("Aus WoW-Screenshot übernehmen"), self.on_import_portrait),
                         (_("Eigenes Bild entfernen"), self.on_clear_portrait)):
            b = self.button(col, text, lambda fn=fn: (pop.popdown(), fn()))
            _cls(b, "wfa-flat")
            if fn == self.on_clear_portrait:
                self.clear_btn = b
        col.show_all()
        pop.add(col)
        self.look_btn.set_popover(pop)
        self.footer.pack_start(self.look_btn, False, False, 0)
        self.portrait_note = _dim()
        self.portrait_note.set_valign(Gtk.Align.CENTER)
        self.portrait_note.set_yalign(0.5)
        self.footer.pack_start(self.portrait_note, True, True, 4)
        self.install_btn = Gtk.Button(label=_("Ausgewählte installieren"))
        self.install_btn.get_style_context().add_class("suggested-action")
        self.install_btn.connect("clicked", lambda *_a: self.on_install())
        self.footer.pack_end(self.install_btn, False, False, 0)
        self.body.pack_start(self.footer, False, False, 0)
        self.syncing = False

    def update_footer(self):
        """Installieren gehört zum Reiter Addons, Arsenal-Link und Bild zur Charakterseite; sonst gibt es keine Fußleiste."""
        tab = "" if self.account else self.stack.get_visible_child_name()
        self.armory_btn.set_visible(tab == "char" and bool(getattr(self, "url", None)))
        self.gear_btn.set_visible(tab == "char")
        self.look_btn.set_visible(tab == "char")
        self.portrait_note.set_visible(tab == "char")
        self.clear_btn.set_sensitive(self.cur is not None and self.cur.key in self.portraits)
        self.install_btn.set_visible(tab == "addons")
        self.footer.set_visible(tab in ("char", "addons"))

    def on_tab(self):
        self.update_footer()
        if self.stack.get_visible_child_name() == "bags" and self.cur is not None and self.inv_for != self.cur.key:
            self.fill_inventory(self.cur)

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
            db = C.read_db(wtf) if wtf else None
            chars = A.characters(db if db is not None else wtf) if wtf else []
            banks = A.account_banks(db) if db is not None else []
            paths, crests = self.scan_portraits(chars, wtf)
            looks = self.scan_looks(chars, crests)
            return chars, (paths, crests), banks, looks, self.gear_plans(chars, banks)

        def done(res, err):
            if not self.alive:
                return
            # Auch bei einem Fehler merken, sonst öffnet jedes Zurückkehren ins Fenster denselben Fehlerdialog erneut.
            self.sig = sig
            if err:
                self.fail(err)
            else:
                self.portraits, self.crests = res[1]
                self.banks, self.looks, self.gear = res[2], res[3], res[4]
                for k in list(self.heroes):
                    if self.hero_pix(k) is None:      # Bild hat sich geändert: laufende Worker verwerfen
                        self.hver[k] = self.hver.get(k, 0) + 1
                self.show(res[0])
                self.refresh_looks()
        self.work(read, done, _("Lese Spieldaten …"))

    def gear_plans(self, chars, banks):
        """Ausrüstung für die Tipps: nur aus gemerkten Werten, ohne Netz. Fehler dürfen die Ansicht nicht verhindern."""
        try:
            return E.compute(self.mgr, chars, banks, enabled=False)
        except Exception:  # noqa: BLE001
            return E.Result()

    def on_gear(self):
        wfa_gear_ui.open_gear(self.app, self.chars, self.banks, self.cur.key if self.cur else None)
        if not (self.alive and self.chars):
            return
        chars, banks = self.chars, self.banks      # Werte, Spielweise oder Vorrang können sich geändert haben

        def done(res, err):
            if not self.alive or err:
                return
            self.gear = res
            self.advice = {c.key: N.advise(c, self.chars, gear=res.plan(c.key)) for c in self.chars}
            if self.cur is not None and not self.account:
                self.fill_tips()
        self.work(lambda: self.gear_plans(chars, banks), done, _("Rechne …"))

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

    # -- Online-Arsenal (Charakterbild)
    def scan_looks(self, chars, crests):
        """Im Worker, ohne Netz: gemerkte Arsenal-Bilder; ergänzt runde Bildchen für Charaktere ohne eigenes Bild."""
        if not A.armory_images(self.mgr):
            return {}
        looks, reg = {}, A.region(self.mgr)
        for c in chars:
            look = R.cached(self.cache_dir(), A.armory_url(c, reg))
            if look is not None:
                looks[c.key] = look
                self.look_crest(c.key, look, crests)
        return looks

    @staticmethod
    def look_crest(key, look, crests):
        if key in crests or look.avatar is None:
            return
        try:
            crests[key] = GdkPixbuf.Pixbuf.new_from_file_at_size(str(look.avatar), 128, 128)
        except GLib.Error:
            pass

    def refresh_looks(self, force=False):
        """Holt fällige Charakterbilder nacheinander im Hintergrund; der gezeigte Charakter kommt zuerst."""
        if not A.armory_images(self.mgr):
            return
        self.look_run += 1
        run_id, cache, reg = self.look_run, self.cache_dir(), A.region(self.mgr)
        order = sorted(self.chars, key=lambda c: c is not self.cur)
        todo = [(c.key, A.armory_url(c, reg), c.last) for c in order]
        todo = [t for t in todo if t[1] and (force or R.due(self.looks.get(t[0]), t[2]))]
        if not todo:
            return

        def run():
            for key, url, last in todo:
                if self.cancel.is_set() or run_id != self.look_run:
                    return
                try:
                    look = R.fetch(cache, url, last, force)
                except Exception:  # noqa: BLE001 - das Bild ist Beiwerk, nie ein Grund für einen Absturz
                    look = None
                if look is not None:
                    crests = {}
                    self.look_crest(key, look, crests)
                    GLib.idle_add(self.apply_look, run_id, key, look, crests.get(key))
        threading.Thread(target=run, daemon=True).start()

    def apply_look(self, run_id, key, look, crest):
        if not self.alive or run_id != self.look_run:
            return False
        self.looks[key] = look
        if crest is not None and key not in self.portraits:
            self.crests[key] = crest
            self.apply_crests()
        if self.cur is not None and self.cur.key == key:
            self.load_hero(self.cur)
            self.start_icons(self.cur)       # Verzauberungen und Zufallswerte können neu sein
        return False

    def load_scene(self, c):
        """Figur und Landschaft im Hintergrund laden und zuschneiden, danach zeigen."""
        look = self.looks.get(c.key)
        if look is None or look.figure is None:
            self.hero.set_scene(None, None)
            self.refresh_center()
            return
        sig = (self.psig(look.figure), str(look.backdrop))
        got = self.scenes.get(c.key)
        if got is not None and got[0] == sig:
            self.hero.set_scene(got[1], got[2])
            self.refresh_center()
            return
        self.hero.set_scene(None, None)
        gen = self.gen

        def run():
            fig = back = None
            try:
                fig = alpha_box(GdkPixbuf.Pixbuf.new_from_file(str(look.figure)))
                if look.backdrop is not None:
                    back = GdkPixbuf.Pixbuf.new_from_file_at_scale(str(look.backdrop), 1600, 1240, True)
            except (GLib.Error, OSError, ValueError):
                pass
            GLib.idle_add(self.apply_scene, gen, c.key, sig, fig, back)
        threading.Thread(target=run, daemon=True).start()

    def apply_scene(self, gen, key, sig, fig, back):
        if not self.alive or fig is None:
            return False
        while len(self.scenes) >= 3:
            self.scenes.pop(next(iter(self.scenes)))
        self.scenes[key] = (sig, fig, back)
        if gen == self.gen and self.cur is not None and self.cur.key == key and key not in self.portraits:
            self.hero.set_scene(fig, back)
            self.refresh_center()
        return False

    def set_armory(self, on):
        try:
            A.save_settings(self.mgr, armory=bool(on))
        except OSError:
            pass
        self.look_run += 1
        if not on:
            for k in self.looks:
                if k not in self.portraits:
                    self.crests.pop(k, None)
            self.looks = {}
            self.apply_crests()
        if self.cur is not None:
            self.show_char(self.cur)
        self.refresh_looks()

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
            self.load_scene(c)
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
        """Das große gezeichnete Wappen steht nur da, solange es kein Bild gibt."""
        crest = self.tiles.get(("crest",))
        if crest is not None:
            crest.set_visible(self.hero_pix(self.cur.key) is None and getattr(self.hero, "figure", None) is None
                              if self.cur is not None else True)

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
            if key in self.looks:
                self.look_crest(key, self.looks[key], self.crests)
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
            if c.key in self.looks:
                self.look_crest(c.key, self.looks[c.key], self.crests)
            self.apply_crests()
            self.show_char(c)
        self.work(lambda: A.clear_portrait(cache, c.key), done, _("Bild wird entfernt …"))

    # -- Auswahl
    def select(self, char_key):
        """Wählt einen Charakter (Schlüssel oder Name); ist die Liste noch nicht geladen, geschieht es danach."""
        self.want_key = char_key
        for c in self.chars:
            if char_key in (c.key, c.name) and c.key in self.rows:
                if c.key not in self.rank:              # ausgeblendet, aber ausdrücklich verlangt
                    self.set_show_hidden(True)
                self.listbox.select_row(self.rows[c.key])
                return

    def select_account(self):
        self.want_key = ACCOUNT_KEY
        if ACCOUNT_KEY in self.rows:
            self.listbox.select_row(self.rows[ACCOUNT_KEY])

    def show_tab(self, name):
        if name in TABS:
            self.stack.set_visible_child_name(name)

    def show(self, chars):
        self.chars = chars
        if not chars:
            self.show_empty()
            return
        self.empty.hide()
        _reveal(self.main)
        _reveal(self.footer)
        self.settings = A.load_settings(self.mgr)
        self.advice = {c.key: N.advise(c, chars, gear=self.gear.plan(c.key)) for c in chars}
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
        self.relist()
        self.apply_crests()
        shown = [c for c in chars if c.key in self.rank]        # chars: zuletzt gespielt zuerst
        pick = self.rows[shown[0].key] if shown else acc
        for c in shown:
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
        return self.card(c.key, crest_painter(c.class_file, c.class_label or c.name), c.display_name, sub, "",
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
        self.fill_head(c)
        self.fill_doll(c)
        self.fill_tips()
        self.inv_for = None
        if self.stack.get_visible_child_name() == "bags":
            self.fill_inventory(c)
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
            q = TIP_COLORS.get("q%d" % item.quality, "#ffffff")       # heller als der Rahmen, damit Blau lesbar bleibt
            name = Gtk.Label(xalign=xa, ellipsize=Pango.EllipsizeMode.END, max_width_chars=24)
            name.set_markup('<span foreground="%s">%s</span>' % (q, X.esc(item.name or "?")))
            txt.pack_start(name, False, False, 0)
            sub = Gtk.Label(xalign=xa, ellipsize=Pango.EllipsizeMode.END, max_width_chars=20)
            _cls(sub, "wfa-doll-dim")
            sub.set_text(f"{slot_name} · {item.ilvl}" if item.ilvl else slot_name)
            if slot in self.weak:
                _cls(sub, "wfa-weak")
            txt.pack_start(sub, False, False, 0)
        row = Gtk.Box(spacing=8)
        if right:
            row.pack_start(txt, True, True, 0)
            row.pack_start(tile, False, False, 0)
        else:
            row.pack_start(tile, False, False, 0)
            row.pack_start(txt, True, True, 0)
        if item is not None:
            self.add_tip(row, item)
        return row

    # -- Tooltips der Gegenstände
    def extras(self, item):
        """Verzauberung und Bonusnummern: vom Begleit-Addon (ab 1.3.0), sonst aus dem Online-Arsenal."""
        if item.icon or item.ench or item.bonus or self.cur is None or self.cur.key not in self.looks:
            return item.ench, item.bonus
        g = self.looks[self.cur.key].gear.get(str(item.item_id)) or {}
        ench, bonus = g.get("ench"), g.get("bonus")
        return ench if isinstance(ench, int) else 0, bonus if isinstance(bonus, str) else ""

    def add_tip(self, widget, item):
        widget.set_has_tooltip(True)
        widget.connect("query-tooltip", self.on_item_tip, item)

    def item_tip(self, item):
        """Tooltip aus Speicher oder Cache; fehlt er, wird er geholt (Rückgabe dann None)."""
        key = (item.item_id, *self.extras(item))
        if key not in self.tips:
            got = I.cached_tooltip(self.cache_dir(), *key, current())
            if got is None:
                return key, None
            self.tips[key] = got
        return key, self.tips[key]

    def on_item_tip(self, widget, _x, _y, _kb, tooltip, item):
        key, tip = self.item_tip(item)
        note = ""
        if tip is None and self.icons_on() and item.item_id and key not in self.tips:
            note = _("Werte werden geladen …")
            if key not in self.tip_wait:
                self.tip_wait.add(key)
                self.fetch_tip(widget, key)
        tooltip.set_custom(tip_widget(self.tip_lines(item, tip), note))
        return True

    def tip_lines(self, item, tip):
        if tip is not None:
            worn = [g.item_id for g in self.cur.gear] if self.cur is not None else ()
            rows = list(tip_rows(tip["lines"], item.name, item.quality, worn))
        else:
            rows = [('<span foreground="%s" weight="bold" size="larger">%s</span>' % (
                TIP_COLORS.get("q%d" % item.quality, "#ffffff"), X.esc(item.name or "?")), "", False)]
            if item.ilvl:
                rows.append(('<span foreground="#ffd100">%s</span>' % X.esc(_("Gegenstandsstufe {n}").format(n=item.ilvl)), "", False))
            rows.append((X.esc(_(A.QUALITY_NAMES.get(item.quality, ""))) if item.quality in A.QUALITY_NAMES else "",
                         X.esc(_(item.slot_name)) if isinstance(item, A.GearItem) else "", False))
        if isinstance(item, A.GearItem) and item.slot in getattr(self, "weak", ()):
            rows.append(('<span foreground="#f0b875">%s</span>' % X.esc(_("Schwächer als der Rest: zuerst ersetzen")), "", False))
        if getattr(item, "count", 1) > 1:
            rows.append((X.esc(_("Anzahl: {n}").format(n=fmt_num(item.count))), "", False))
        return rows

    def fetch_tip(self, widget, key):
        cache, lang = self.cache_dir(), current()

        def run():
            try:
                got = I.tooltip(cache, *key, lang, True)
            except Exception:  # noqa: BLE001 - ohne Werte bleibt der einfache Tooltip
                got = None
            GLib.idle_add(done, got)

        def done(got):
            self.tip_wait.discard(key)
            self.tips[key] = got            # None: in dieser Sitzung nicht noch einmal versuchen
            if self.alive and widget.get_mapped():
                widget.trigger_tooltip_query()
            return False
        threading.Thread(target=run, daemon=True).start()

    # -- Kopfzeile des Charakters
    def fill_head(self, c):
        self.clear(self.head)
        left = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=1, valign=Gtk.Align.CENTER)
        name = Gtk.Label(xalign=0, ellipsize=Pango.EllipsizeMode.END, label=c.display_name)
        _cls(name, "wfa-hname", *(("wfa-cn-" + c.class_file,) if c.class_file in A.CLASS_COLORS else ()))
        left.pack_start(name, False, False, 0)
        bits = [b for b in (c.race, c.class_label) if b]
        line = _("Stufe {level}").format(level=c.level) + (" " + " ".join(bits) if bits else "")
        role = _(A.ROLE_TEXT[c.role]) if c.role in A.ROLE_TEXT else ""
        if c.spec_label:
            line += " – " + c.spec_label + (" (%s)" % role if role else "")
        if c.guild:
            line += "  <%s>" % c.guild
        left.pack_start(Gtk.Label(xalign=0, ellipsize=Pango.EllipsizeMode.END, label=line), False, False, 0)
        seen = " · ".join(t for t in (c.zone, _("Zuletzt gespielt: {when}").format(when=fmt_day(c.last)) if c.last else "") if t)
        if seen:
            left.pack_start(_cls(Gtk.Label(xalign=0, ellipsize=Pango.EllipsizeMode.END, label=seen), "wfa-hdim"), False, False, 0)
        self.head.pack_start(left, True, True, 0)
        facts = []
        if c.achievement_points:
            facts.append((_("Erfolgspunkte"), X.esc(fmt_num(c.achievement_points)), ""))
        if c.ilvl:
            facts.append((_("Gegenstandsstufe"), f"{c.ilvl:.0f}", _("max. {ilvl}").format(ilvl=f"{c.ilvl_max:.0f}")
                          if c.ilvl_max and round(c.ilvl_max) != round(c.ilvl) else ""))
        if c.money:
            big, small = money_big(c.money)
            facts.append((_("Gold"), big, small))
        for title, big, small in facts:
            col = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=0, valign=Gtk.Align.CENTER)
            col.pack_start(_cls(Gtk.Label(xalign=1, label=title), "wfa-hdim"), False, False, 0)
            num = _cls(Gtk.Label(xalign=1), "wfa-hnum")
            num.set_markup(big)
            col.pack_start(num, False, False, 0)
            if small:
                sub = _cls(Gtk.Label(xalign=1), "wfa-hdim")
                sub.set_markup(small)
                col.pack_start(sub, False, False, 0)
            self.head.pack_start(col, False, False, 0)
        self.head.show_all()

    # -- Inventar
    def fill_inventory(self, c):
        self.inv_for = c.key
        for k in [k for k in self.tiles if k[0] == "bag"]:
            del self.tiles[k]
        self.flows = {}
        jobs = []
        reg = A.region(self.mgr)
        data = {"bags": [c.bags] if c.bags else [], "bank": [c.bank] if c.bank else [], "account": self.banks}
        empty = {"bags": _("Die Taschen kennt das Begleit-Addon ab Version 1.3.0. Der Manager richtet sie von selbst ein; spiele "
                           "danach einmal mit diesem Charakter und melde dich ab."),
                 "bank": _("Öffne im Spiel einmal die Bank dieses Charakters und melde dich danach ab. Der Inhalt bleibt "
                           "hier stehen, bis du sie wieder öffnest."),
                 "account": _("Öffne im Spiel einmal die Bank. Hast du eine Kontobank, erscheint ihr Inhalt danach hier.")}
        for key, _title in STORES:
            box = self.store_boxes[key]
            self.clear(box)
            for n, st in enumerate(data[key]):
                text = _("{used} von {slots} Plätzen belegt").format(used=st.used, slots=st.slots)
                when = _("Stand {when}").format(when=fmt_day(st.at))
                head = Gtk.Box(spacing=16)
                head.pack_start(_cls(Gtk.Label(xalign=0, label=text + " · " + when), "wfa-dim"), False, False, 0)
                if st.money:
                    lab = Gtk.Label(xalign=1)
                    lab.set_markup(money_markup(st.money))
                    head.pack_end(lab, False, False, 0)
                box.pack_start(head, False, False, 0)
                flow = Gtk.FlowBox(selection_mode=Gtk.SelectionMode.NONE, homogeneous=True, column_spacing=3, row_spacing=3,
                                   valign=Gtk.Align.START, halign=Gtk.Align.START, max_children_per_line=40, min_children_per_line=8)
                for i, it in enumerate(st.items):
                    tile = Tile(SLOT_PX, bag_painter(it))
                    tile.item = it
                    tk = ("bag", key, n, i)
                    self.tiles[tk] = tile
                    self.add_tip(tile, it)
                    flow.add(tile)
                    if it.icon:
                        jobs.append((tk, "file", (it.icon, reg)))
                    else:
                        jobs.append((tk, "item", it.item_id))
                _cls(flow, "wfa-bagflow")
                flow.set_filter_func(self.bag_match)
                self.flows.setdefault(key, []).append(flow)
                box.pack_start(flow, False, False, 0)
            if not data[key]:
                box.pack_start(_dim(empty[key]), False, False, 0)
            box.show_all()
        self.run_icons(jobs)

    def bag_match(self, child):
        want = self.bag_search.get_text().strip().lower()
        return not want or want in child.get_child().item.name.lower()

    def filter_bags(self):
        self.everywhere.set_visible(bool(self.bag_search.get_text().strip()))
        for flows in self.flows.values():
            for f in flows:
                f.invalidate_filter()

    def fill_doll(self, c):
        for w in self.doll.get_children():
            self.doll.remove(w)
        by_slot = {g.slot: g for g in c.gear}
        self.weak = {g.slot for g in N.weak_gear(c)}
        for r, slot in enumerate(LEFT_SLOTS):
            self.doll.attach(self.slot_row(slot, by_slot.get(slot), False), 0, r, 1, 1)
        for r, slot in enumerate(RIGHT_SLOTS):
            self.doll.attach(self.slot_row(slot, by_slot.get(slot), True), 2, r, 1, 1)
        bottom = Gtk.Box(spacing=18, halign=Gtk.Align.CENTER, valign=Gtk.Align.END, vexpand=True, margin_top=6)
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
        """Mitte der Bühne: Platz für die Figur; ohne Bild das gezeichnete Wappen und ein Hinweis, was fehlt."""
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=5, valign=Gtk.Align.CENTER, halign=Gtk.Align.CENTER, hexpand=True)
        box.set_size_request(200, -1)
        crest = Tile(140, crest_painter(c.class_file, c.class_label or c.name))
        crest.set_halign(Gtk.Align.CENTER)
        crest.key = ("crest",)
        crest.set_tooltip_text(c.class_label)
        self.tiles[crest.key] = crest
        box.pack_start(crest, False, False, 0)
        text = ""
        if not (c.professions or c.gear or c.full_name):
            text = _("Berufe und Ausrüstung kennt das Begleit-Addon erst in der neuen Version. Aktualisiere es "
                     "unter „Spiel & Leistung“ und spiele danach einmal mit diesem Charakter.")
        elif not c.gear:
            text = _("Keine Ausrüstung bekannt.")
        if text:
            n = self._label(max_width_chars=34)
            n.set_text(text)
            _cls(n, "wfa-doll-dim")
            box.pack_start(n, False, False, 6)
        return box

    def prof_card(self, i, p):
        card = _cls(Gtk.Box(spacing=10), "wfa-card")
        tile = Tile(38, prof_painter(p.name))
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
            cr.set_source_rgb(*INK)
            cr.fill_preserve()
            cr.set_source_rgb(*BRONZE)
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
        card.pack_start(col, True, True, 0)
        recs = A.recs_for_profession(self.recs, p)
        if recs:
            b = _cls(Gtk.Button(label=ngettext("{n} Addon", "{n} Addons", len(recs)).format(n=len(recs)), valign=Gtk.Align.CENTER), "wfa-flat")
            b.set_tooltip_text(_("Nur Addons für {profession}").format(profession=p.name))
            b.connect("clicked", lambda *_a, p=p: self.set_filter(p))
            card.pack_start(b, False, False, 0)
        return card

    def fill_professions(self, c):
        for w in self.prof_box.get_children():
            self.prof_box.remove(w)
        if not c.professions:
            self.prof_box.pack_start(_dim(_("Keine Berufe bekannt.")), False, False, 0)
        else:
            flow = Gtk.FlowBox(selection_mode=Gtk.SelectionMode.NONE, homogeneous=True, min_children_per_line=2,
                               max_children_per_line=2, column_spacing=8, row_spacing=6)
            for i, p in sorted(enumerate(c.professions), key=lambda x: x[1].kind == "secondary"):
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

    # -- Tipps und Aufgaben
    def tip_row(self, tip, char=None):
        """Eine Empfehlung mit Sprung zum passenden Reiter; mit `char` (Kontoübersicht) steht der Name davor."""
        row = _cls(Gtk.Box(spacing=10), "wfa-tip", *(("wfa-tip-high",) if tip.prio == N.HIGH else ()))
        ic = Tile(28, kind_painter(TIP_KINDS.get(tip.kind, "time")))
        ic.set_valign(Gtk.Align.CENTER)
        row.pack_start(ic, False, False, 0)
        row.pack_start(self.tip_text(tip.title, tip.text, char), True, True, 0)
        if tip.tab:
            b = self.button(row, _("Ansehen"), lambda: self.goto(tip.char, tip.tab))
            _cls(b, "wfa-flat").set_valign(Gtk.Align.CENTER)
        x = Gtk.Button.new_from_icon_name("window-close-symbolic", Gtk.IconSize.MENU)
        _cls(x, "wfa-flat").set_valign(Gtk.Align.CENTER)
        x.set_tooltip_text(_("Diesen Tipp ausblenden"))
        x.connect("clicked", lambda *_a: self.dismiss_tip(tip))
        row.pack_start(x, False, False, 0)
        return row

    @staticmethod
    def tip_text(title, text, char=None):
        col = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=1, valign=Gtk.Align.CENTER)
        head = Gtk.Label(xalign=0, wrap=True, max_width_chars=60)
        who = '<span foreground="%s" weight="bold">%s</span>  ' % (A.CLASS_COLORS.get(char.class_file, "#ebe4d8"), X.esc(char.name)) if char else ""
        head.set_markup(who + "<b>%s</b>" % X.esc(title))
        col.pack_start(head, False, False, 0)
        if text:
            col.pack_start(_cls(Gtk.Label(xalign=0, wrap=True, max_width_chars=70, label=text), "wfa-pdim"), False, False, 0)
        return col

    def todo_row(self, key, text, char=None):
        row = _cls(Gtk.Box(spacing=10), "wfa-tip", "wfa-tip-own")
        chk = Gtk.CheckButton(valign=Gtk.Align.CENTER, tooltip_text=_("Erledigt"))
        chk.connect("toggled", lambda *_a: self.finish_todo(key, text))
        row.pack_start(chk, False, False, 4)
        row.pack_start(self.tip_text(text, "", char), True, True, 0)
        return row

    def undo_row(self):
        row = Gtk.Box(spacing=8)
        row.pack_start(_cls(Gtk.Label(xalign=0, label=_("Aufgabe erledigt.")), "wfa-dim"), False, False, 0)
        _cls(self.button(row, _("Rückgängig"), self.undo_todo), "wfa-flat")
        return row

    def fill_tips(self):
        c = self.cur
        if c is None:
            return
        self.clear(self.tips_box)
        own = N.todos(self.settings, c.key)
        # Hinweis auf fehlende Addons nur hier: Er braucht die Empfehlungen des gezeigten Charakters.
        every = N.advise(c, self.chars, self.recs, self.gear.plan(c.key))
        tips = N.visible_tips(every, self.settings)
        for text in own:
            self.tips_box.pack_start(self.todo_row(c.key, text), False, False, 0)
        if self.todo_undo and self.todo_undo[0] == c.key:
            self.tips_box.pack_start(self.undo_row(), False, False, 0)
        for t in tips:
            self.tips_box.pack_start(self.tip_row(t), False, False, 0)
        if not own and not tips:
            self.tips_box.pack_start(_dim(_("Alles erledigt, hier steht gerade nichts an.")), False, False, 4)
        off = len(every) - len(tips)
        if off:
            b = self.button(self.tips_box, ngettext("{n} ausgeblendeten Tipp wieder zeigen", "{n} ausgeblendete Tipps wieder zeigen", off).format(n=off),
                            lambda: self.restore_tips(c.key))
            _cls(b, "wfa-flat").set_halign(Gtk.Align.START)
        self.tips_box.show_all()
        n = len(own) + sum(1 for t in tips if t.prio < N.LOW)
        page = self.stack.get_child_by_name("tips")
        self.stack.child_set_property(page, "title", _("Tipps ({n})").format(n=n) if n else _("Tipps"))

    def tips_changed(self, key):
        self.set_badge(key)
        if self.account:
            self.fill_account()
        else:
            self.fill_tips()

    def dismiss_tip(self, tip):
        old = self.settings.get("tips_off")
        self.save(tips_off=[k for k in (old if isinstance(old, list) else []) if k != tip.key] + [tip.key])
        self.tips_changed(tip.char)

    def restore_tips(self, key):
        old = self.settings.get("tips_off")
        self.save(tips_off=[k for k in (old if isinstance(old, list) else []) if not str(k).startswith(key + "|")])
        self.tips_changed(key)

    def set_todos(self, key, items):
        self.save(todos=N.with_todos(self.settings, key, items))

    def add_todo(self, text):
        if self.cur is None or not text.strip():
            return
        self.todo_undo = None
        self.set_todos(self.cur.key, N.todos(self.settings, self.cur.key) + [text])
        self.todo_entry.set_text("")
        self.tips_changed(self.cur.key)

    def finish_todo(self, key, text):
        old = N.todos(self.settings, key)
        self.todo_undo = (key, old)
        self.set_todos(key, [t for t in old if t != text])
        GLib.idle_add(lambda: self.alive and self.tips_changed(key) and False)     # nicht mitten im Klick umbauen

    def undo_todo(self):
        if self.todo_undo:
            (key, items), self.todo_undo = self.todo_undo, None
            self.set_todos(key, items)
            self.tips_changed(key)

    def goto(self, key, tab):
        if self.cur is None or self.cur.key != key:
            self.select(key)
        self.set_filter(None)
        if tab == "gear":
            self.on_gear()
        else:
            self.show_tab(tab)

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
        rate, speed = N.rates(c), N.pace(c)
        t = [self.tile("time", _("Spielzeit"), e(fmt_duration(played or st.seconds)),
                       _("davon erfasst: {time}").format(time=fmt_duration(st.seconds)) if played else _("seit dem Begleit-Addon")),
             self.tile("level", _("Stufenaufstiege"), e(fmt_num(st.levels)),
                       _("zuletzt {time} je Stufe").format(time=fmt_duration(speed)) if speed else ""),
             self.tile("quests", _("Quests"), e(fmt_num(st.quests)),
                       _("{n} je Stunde").format(n=f"{rate['quests']:.1f}".replace(".", "," if current() == "de" else ".")) if rate else ""),
             self.tile("money", _("Gold verdient"), self.money_tile(st.money_gained)[0],
                       _("{n} je Stunde").format(n=A.fmt_money(rate["money"])) if rate and rate["money"] else ""),
             self.tile("deaths", _("Tode"), e(fmt_num(st.deaths))),
             self.tile("ilvl", _("Beste Gegenstandsstufe"), e(A._ilvl(st.best_ilvl)) if st.best_ilvl else e("–"))]
        if st.achievements:
            t.append(self.tile("achievement", _("Erfolge"), e(fmt_num(st.achievements))))
        if st.epic_loot:
            t.append(self.tile("loot", _("Epische Beute"), e(fmt_num(st.epic_loot))))
        box.pack_start(self.flow(t), False, False, 0)
        goal = N.forecast(c)
        if goal:
            box.pack_start(self.highlight_row("level", _("Bei diesem Tempo erreichst du Stufe {level} nach etwa {time} Spielzeit.").format(
                level=goal[0], time=fmt_duration(goal[1]))), False, False, 0)
        if sessions:
            last = sessions[0]
            card = _cls(Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6), "wfa-panel", "wfa-panel-hi")
            head = Gtk.Box(spacing=8)
            head.pack_start(_cls(Gtk.Label(xalign=0, label=_("Letzte Sitzung")), "wfa-ptitle"), False, False, 0)
            head.pack_start(_cls(Gtk.Label(xalign=0, label="%s · %s" % (fmt_day(last.start), fmt_duration(last.seconds))), "wfa-pdim"),
                            False, False, 6)
            if last.open:
                head.pack_start(self.open_chip(), False, False, 0)
            card.pack_start(head, False, False, 0)
            self.session_lines(card, last, c)
            box.pack_start(card, False, False, 0)
        self.chart_section(box, _("Spielzeit je Tag"), A.playtime_by_day(c), GOLD)
        if len(sessions) > 1:
            box.pack_start(_cls(Gtk.Label(xalign=0, label=_("Frühere Sitzungen")), "wfa-heading"), False, False, 0)
            lst = _cls(Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=0), "wfa-panel")
            for s in sessions[1:]:
                lst.pack_start(self.session_row(s, c), False, False, 0)
            box.pack_start(lst, False, False, 0)
        if st.first_seen:
            box.pack_start(_dim(ngettext("Aufgezeichnet seit {date}: {n} Sitzung", "Aufgezeichnet seit {date}: {n} Sitzungen", st.sessions).format(
                date=time.strftime(_("%d.%m.%Y"), time.localtime(st.first_seen)), n=st.sessions)), False, False, 0)
        box.show_all()

    def session_lines(self, box, s, c):
        hl = [x for x in self.session_highlights(s, c) if x[0] != "time"]
        for kind, text in hl[:8]:
            box.pack_start(self.highlight_row(kind, text), False, False, 0)
        if not hl:
            box.pack_start(_cls(Gtk.Label(xalign=0, label=_("Nichts Besonderes in dieser Sitzung.")), "wfa-pdim"), False, False, 0)

    @staticmethod
    def open_chip():
        chip = _cls(Gtk.Box(valign=Gtk.Align.CENTER, tooltip_text=_("Ohne Abmelden beendet, zum Beispiel nach /reload oder einem Absturz")), "wfa-chip")
        chip.pack_start(Gtk.Label(label=_("unterbrochen")), False, False, 0)
        return chip

    def session_row(self, s, c):
        """Eine Zeile des Verlaufs; aufgeklappt stehen alle Einzelheiten untereinander."""
        row = Gtk.Box(spacing=10, margin_top=4, margin_bottom=4)
        row.pack_start(_cls(Gtk.Label(xalign=0, label=fmt_day(s.start), width_chars=17), "wfa-psub"), False, False, 0)
        row.pack_start(_cls(Gtk.Label(xalign=1, label=fmt_duration(s.seconds), width_chars=13), "wfa-pdim"), False, False, 0)
        text = "  ·  ".join(t for k, t in self.session_highlights(s, c)[:3] if k != "time")
        row.pack_start(Gtk.Label(xalign=0, label=text, ellipsize=Pango.EllipsizeMode.END), True, True, 0)
        if s.open:
            row.pack_end(self.open_chip(), False, False, 0)
        ex = Gtk.Expander(label_widget=row, label_fill=True)

        def opened(*_a):                    # Inhalt erst beim Aufklappen bauen
            if ex.get_expanded() and ex.get_child() is None:
                inner = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4, margin_start=26, margin_bottom=8)
                self.session_lines(inner, s, c)
                ex.add(inner)
                inner.show_all()
        ex.connect("notify::expanded", opened)
        return ex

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
        page = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        self.acc_stack = Gtk.Stack(transition_type=Gtk.StackTransitionType.NONE, hexpand=True, vexpand=True)
        page.pack_start(_cls(Gtk.StackSwitcher(stack=self.acc_stack, halign=Gtk.Align.CENTER), "wfa-tabs"), False, False, 0)
        sw = Gtk.ScrolledWindow(hscrollbar_policy=Gtk.PolicyType.NEVER, vexpand=True, hexpand=True)
        sw.set_shadow_type(Gtk.ShadowType.NONE)
        self.account_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10, margin=4, margin_end=8)
        sw.add(self.account_box)
        self.acc_stack.add_titled(sw, "over", _("Übersicht"))
        self.acc_stack.add_titled(self.build_items(), "items", _("Alle Gegenstände"))
        page.pack_start(self.acc_stack, True, True, 0)
        return page

    def build_items(self):
        """Suche über Ausrüstung, Taschen und Bank aller Charaktere samt Kontobank."""
        page = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        self.item_search = Gtk.SearchEntry(placeholder_text=_("Auf allen Charakteren suchen …"))
        self.item_search.connect("search-changed", lambda *_a: self.fill_items())
        page.pack_start(self.item_search, False, False, 0)
        # Name, Farbe, Anzahl, Ort, Charakter, Klassenfarbe, Schlüssel, Art des Orts, Qualität
        self.item_store = Gtk.ListStore(str, str, int, str, str, str, str, str, int)
        tree = Gtk.TreeView(model=self.item_store, enable_search=False)
        for title, col, color, sort in ((_("Gegenstand"), 0, 1, 8), (_("Anzahl"), 2, None, 2), (_("Ort"), 3, None, 3), (_("Charakter"), 4, 5, 4)):
            cell = Gtk.CellRendererText(ellipsize=Pango.EllipsizeMode.END if col == 0 else Pango.EllipsizeMode.NONE, xalign=1.0 if col == 2 else 0.0, xpad=8)
            tc = Gtk.TreeViewColumn(title, cell, text=col, **({"foreground": color} if color else {}))
            tc.set_expand(col == 0)
            tc.set_sort_column_id(sort)
            tree.append_column(tc)
        tree.connect("row-activated", self.on_item_row)
        sw = X._scroller(tree)
        sw.set_shadow_type(Gtk.ShadowType.NONE)
        frame = _cls(Gtk.Box(), "wfa-frame")
        frame.pack_start(sw, True, True, 0)
        page.pack_start(frame, True, True, 0)
        self.item_note = _dim()
        page.pack_start(self.item_note, False, False, 0)
        return page

    def fill_items(self):
        limit = 2000
        found = N.find_items(self.chars, self.banks, self.item_search.get_text(), limit)
        self.item_store.clear()
        for f in found:
            self.item_store.append([f.item.name or "?", TIP_COLORS.get("q%d" % f.item.quality, "#ffffff"), f.count, _(N.PLACES[f.place]),
                                    f.char.name if f.char else "", A.CLASS_COLORS.get(f.char.class_file, "#ebe4d8") if f.char else "#ebe4d8",
                                    f.char.key if f.char else "", f.place, f.item.quality])
        self.item_note.set_text(_("Nichts gefunden. Taschen und Bank erscheinen erst, wenn das Begleit-Addon sie im Spiel gesehen hat.")
                                if not found else ngettext("{n} Eintrag, zusammen {sum} Stück", "{n} Einträge, zusammen {sum} Stück", len(found)).format(
                                    n=fmt_num(len(found)), sum=fmt_num(sum(f.count for f in found))) + (" …" if len(found) == limit else ""))

    def search_all(self, text):
        self.select_account()
        self.acc_stack.set_visible_child_name("items")
        self.item_search.set_text(text)
        self.fill_items()

    def on_item_row(self, tree, path, _col):
        name, _c, _n, _p, _who, _cc, key, place, _q = self.item_store[path]
        if not key:
            return
        self.goto(key, "char" if place == "gear" else "bags")
        if place != "gear":
            self.store_stack.set_visible_child_name(place)
            self.bag_search.set_text(name)

    def fill_account(self):
        box = self.account_box
        self.clear(box)
        self.fill_items()
        chars = self.chars
        e = self.num
        gold = sum(c.money for c in chars) + sum(b.money for b in self.banks)
        week, before = N.weeks(chars)
        box.pack_start(self.flow([
            self.tile("money", _("Gold gesamt"), *self.money_tile(gold)),
            self.tile("time", _("Spielzeit"), e(fmt_duration(sum(N.played(c) for c in chars)))),
            self.tile("time", _("Letzte 7 Tage"), e(fmt_duration(week)), _("7 Tage davor: {time}").format(time=fmt_duration(before))),
        ]), False, False, 0)
        self.account_tips(box)
        self.heading(box, _("Charaktere im Vergleich"))
        box.pack_start(self.compare_table(), False, False, 0)
        self.account_profs(box)
        self.chart_section(box, _("Spielzeit je Tag, alle Charaktere"), A.playtime_by_day(chars), GOLD)
        box.show_all()

    @staticmethod
    def heading(box, text):
        box.pack_start(_cls(Gtk.Label(xalign=0, label=text), "wfa-heading"), False, False, 0)

    def account_tips(self, box, limit=6):
        """Das Wichtigste über alle sichtbaren Charaktere: erst eigene Aufgaben, dann Tipps nach Dringlichkeit."""
        rows, tips = [], []
        for c in N.arrange(self.chars, self.settings):
            own, got = self.open_tips(c.key)
            rows += [self.todo_row(c.key, t, c) for t in own]
            tips += [(t, c) for t in got]
        rows += [self.tip_row(t, c) for t, c in sorted(tips, key=lambda x: x[0].prio)]
        undo = self.todo_undo is not None
        if not rows and not undo:
            return
        self.heading(box, _("Was als Nächstes ansteht"))
        col = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        if undo:
            col.pack_start(self.undo_row(), False, False, 0)
        for r in rows[:limit]:
            col.pack_start(r, False, False, 0)
        if len(rows) > limit:
            rest = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
            for r in rows[limit:]:
                rest.pack_start(r, False, False, 0)
            ex = Gtk.Expander(label=ngettext("{n} weiterer Tipp", "{n} weitere Tipps", len(rows) - limit).format(n=len(rows) - limit))
            ex.add(rest)
            col.pack_start(ex, False, False, 0)
        box.pack_start(col, False, False, 0)

    def compare_table(self):
        """Alle Charaktere nebeneinander; Klick auf eine Spalte sortiert, Doppelklick öffnet den Charakter."""
        # Name, Farbe, Stufe, Gegenstandsstufe (Text, Wert), Gold (Text, Wert), Spielzeit (Text, Wert), frei (Text, Wert), zuletzt (Text, Wert), Berufe, Schlüssel
        store = Gtk.ListStore(str, str, int, str, float, str, float, str, float, str, int, str, float, str, str)
        for c in N.arrange(self.chars, self.settings, True):
            free = c.bags.slots - c.bags.used if c.bags else -1
            profs = ", ".join("%s %d" % (p.name, p.rank) for p in c.professions if p.kind == "primary")
            secs = N.played(c)
            store.append([c.name, A.CLASS_COLORS.get(c.class_file, "#ebe4d8"), c.level, A._ilvl(c.ilvl) if c.ilvl else "–", c.ilvl,
                          A.fmt_money(c.money), float(c.money), fmt_duration(secs), float(secs), str(free) if free >= 0 else "–", free,
                          N.ago(c.last) or "–", c.last, profs or "–", c.key])
        tree = Gtk.TreeView(model=store, enable_search=False)
        for title, col, sort, right in ((_("Name"), 0, 0, 0), (_("Stufe"), 2, 2, 1), (_("Ausrüstung"), 3, 4, 1), (_("Gold"), 5, 6, 1),
                                        (_("Spielzeit"), 7, 8, 1), (_("Taschen frei"), 9, 10, 1), (_("Zuletzt"), 11, 12, 0),
                                        (_("Hauptberufe"), 13, 13, 0)):
            cell = Gtk.CellRendererText(xalign=float(right), xpad=8)
            if col == 13:
                cell.set_property("ellipsize", Pango.EllipsizeMode.END)
            tc = Gtk.TreeViewColumn(title, cell, text=col, **({"foreground": 1} if col == 0 else {}))
            tc.set_alignment(float(right))
            tc.set_expand(col == 13)
            tc.set_sort_column_id(sort)
            tree.append_column(tc)
        tree.connect("row-activated", lambda _t, path, _c: self.select(store[path][14]))
        frame = _cls(Gtk.Box(), "wfa-frame")
        sw = Gtk.ScrolledWindow(vscrollbar_policy=Gtk.PolicyType.NEVER, hscrollbar_policy=Gtk.PolicyType.AUTOMATIC)
        sw.add(tree)
        frame.pack_start(sw, True, True, 0)
        self.compare = store
        return frame

    def account_profs(self, box):
        have, missing = N.professions_overview(self.chars)
        if not have:
            return
        self.heading(box, _("Berufe auf dem Konto"))
        panel = _cls(Gtk.Grid(column_spacing=18, row_spacing=6), "wfa-panel")
        for i, (_line, name, who) in enumerate(have):
            panel.attach(_cls(Gtk.Label(xalign=0, label=name), "wfa-psub"), i % 2 * 2, i // 2, 1, 1)
            lab = Gtk.Label(xalign=0, ellipsize=Pango.EllipsizeMode.END, hexpand=True)
            lab.set_markup("   ".join('<span foreground="%s">%s</span> %d' % (A.CLASS_COLORS.get(c.class_file, "#ebe4d8"), X.esc(c.name), p.rank)
                                      for c, p in who))
            panel.attach(lab, i % 2 * 2 + 1, i // 2, 1, 1)
        if missing:
            panel.attach(_cls(Gtk.Label(xalign=0, wrap=True, max_width_chars=90, label=_("Fehlt noch: {names}").format(names=", ".join(missing))),
                              "wfa-pdim"), 0, (len(have) + 1) // 2, 4, 1)
        box.pack_start(panel, False, False, 0)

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
        self.look_check.set_active(A.armory_images(self.mgr))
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
        # Das Klassenwappen bleibt gezeichnet: Wowheads „classicon_*“ zeigt nicht das Klassensymbol aus dem Spiel.
        jobs = []
        for i, p in enumerate(c.professions):
            n = I.profession_icon(p.name, p.skill_line, p.icon)
            if n:
                jobs.append((("prof", i), "icon", n))
        for g in c.gear:
            if g.item_id:
                jobs.append((("slot", g.slot), "gear", (g.item_id, *self.extras(g), current())))

        self.run_icons(jobs)

    def run_icons(self, jobs):
        """Symbole (bei Ausrüstung auch die Tooltips) im Hintergrund laden; nur mit Zustimmung."""
        if not self.icons_on() or not jobs:
            return
        cache, gen = self.mgr.paths.cache, self.gen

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
