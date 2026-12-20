"""Ansicht „Charaktere“ (Arsenal, Gtk): eigene Charaktere mit Berufen, Ausrüstung und empfohlenen Addons.
Sie läuft als zweite Seite im Hauptfenster; der Dialog ist nur eine Hülle für Aufrufer ohne Hauptfenster.
Die Arbeit steckt in wfa_arsenal; hier nur Anzeige und Bedienung."""
from __future__ import annotations

import math
import threading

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

# Spalten der Charakterliste
L_KEY, L_NAME, L_LEVEL, L_CLASS, L_COLOR = range(5)
# Spalten der Empfehlungsliste
R_CHECK, R_SENS, R_NAME, R_WHY, R_ID, R_STATE = range(6)

SLOT_PX = 44
# Anordnung wie im Charakterfenster des Spiels (Platznummern, siehe A.SLOT_NAMES)
LEFT_SLOTS = (1, 2, 3, 15, 5, 4, 19, 9)
RIGHT_SLOTS = (10, 6, 7, 8, 11, 12, 13, 14)
BOTTOM_SLOTS = (16, 17, 18)
PROF_BAR = (0.11, 0.42, 0.68)

CSS = b"""
.wfa-doll { background-color: #14161c; background-image: none; border: 1px solid #5a4a22; border-radius: 4px; }
.wfa-doll label { color: #d9d4c3; }
.wfa-doll .wfa-doll-dim { color: #8d8a80; font-size: 85%; }
.wfa-doll .wfa-doll-name { color: #ffffff; font-size: 22px; font-weight: bold; }
.wfa-doll .wfa-doll-ilvl { color: #ffd100; font-size: 26px; font-weight: bold; }
.wfa-bar-text { color: #ffffff; font-weight: bold; text-shadow: 0 1px 2px #000000; }
.wfa-card { border: 1px solid alpha(currentColor, 0.25); border-radius: 4px; padding: 8px; }
.wfa-note { background-color: alpha(#c9a227, 0.18); border: 1px solid alpha(#c9a227, 0.6); border-radius: 4px; padding: 4px 8px; }
"""
_css = {"done": False}


def _apply_css():
    scr = Gdk.Screen.get_default()
    if _css["done"] or scr is None:
        return
    prov = Gtk.CssProvider()
    try:
        prov.load_from_data(CSS)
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
        self.recs = []
        self.filter_key = None
        self.filter_name = ""
        self.gen = 0
        self.tiles = {}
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
        self.main = Gtk.Paned(orientation=Gtk.Orientation.HORIZONTAL, no_show_all=True)
        self.main.pack1(self.build_list(), False, False)
        self.main.pack2(self.build_detail(), True, False)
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
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
        box.pack_start(_dim(_("Arsenal")), False, False, 0)
        self.list_store = Gtk.ListStore(str, str, int, str, str)
        self.tree = Gtk.TreeView(model=self.list_store)
        for title, col, expand in ((_("Name"), L_NAME, True), (_("Stufe"), L_LEVEL, False), (_("Klasse"), L_CLASS, False)):
            r = Gtk.CellRendererText(ellipsize=Pango.EllipsizeMode.END if expand else Pango.EllipsizeMode.NONE)
            c = Gtk.TreeViewColumn(title, r, text=col)
            if col != L_LEVEL:
                c.add_attribute(r, "foreground", L_COLOR)
            c.set_expand(expand)
            c.set_resizable(True)
            self.tree.append_column(c)
        self.tree.get_selection().connect("changed", lambda *_a: self.on_select())
        sw = X._scroller(self.tree)
        sw.set_min_content_width(235)
        box.pack_start(sw, True, True, 0)
        return box

    def build_detail(self):
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6, margin_start=8)
        self.banner = _cls(Gtk.Box(spacing=8, no_show_all=True), "wfa-note")
        lab = Gtk.Label(xalign=0, wrap=True, max_width_chars=70, label=_(
            "Symbole von Wowhead laden? Dann sieht das Charakterfenster aus wie im Spiel. Gesendet werden nur die "
            "Nummern der Gegenstände. Nichts davon ist im Manager enthalten."))
        self.banner.pack_start(lab, True, True, 0)
        self.button(self.banner, _("Laden"), lambda: self.set_icons(True), suggested=True)
        self.button(self.banner, _("Nein danke"), lambda: self.set_icons(False))
        box.pack_start(self.banner, False, False, 0)
        self.stack = Gtk.Stack(transition_type=Gtk.StackTransitionType.NONE, hexpand=True, vexpand=True)
        sw = Gtk.StackSwitcher(stack=self.stack, halign=Gtk.Align.CENTER)
        box.pack_start(sw, False, False, 0)
        self.stack.add_titled(self.build_doll(), "char", _("Charakter"))
        self.stack.add_titled(self.build_profs(), "profs", _("Berufe"))
        self.stack.add_titled(self.build_addons(), "addons", _("Addons"))
        box.pack_start(self.stack, True, True, 0)
        return box

    def build_doll(self):
        sw = Gtk.ScrolledWindow(hscrollbar_policy=Gtk.PolicyType.AUTOMATIC, vexpand=True, hexpand=True)
        self.doll = _cls(Gtk.Grid(column_spacing=14, row_spacing=6, margin=14, halign=Gtk.Align.CENTER), "wfa-doll")
        frame = _cls(Gtk.Box(), "wfa-doll")
        frame.pack_start(self.doll, True, True, 0)
        sw.add(frame)
        return sw

    def build_profs(self):
        sw = Gtk.ScrolledWindow(hscrollbar_policy=Gtk.PolicyType.NEVER, vexpand=True, hexpand=True)
        self.prof_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6, margin=8)
        sw.add(self.prof_box)
        return sw

    def build_addons(self):
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6, margin_top=6)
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
        box.pack_start(X._scroller(rec), True, True, 0)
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
            return A.characters(wtf) if wtf else []

        def done(chars, err):
            if not self.alive:
                return
            # Auch bei einem Fehler merken, sonst öffnet jedes Zurückkehren ins Fenster denselben Fehlerdialog erneut.
            self.sig = sig
            if err:
                self.fail(err)
            else:
                self.show(chars)
        self.work(read, done, _("Lese Spieldaten …"))

    def reload_if_changed(self):
        """Lädt neu, wenn seit dem letzten Laden neue Spieldaten da sind (oder noch nie geladen wurde)."""
        if not self.busy and self.sig != self.data_sig():
            self.load()

    def select(self, char_key):
        """Wählt einen Charakter (Schlüssel oder Name); ist die Liste noch nicht geladen, geschieht es danach."""
        self.want_key = char_key
        for i, c in enumerate(self.chars):
            if char_key in (c.key, c.name):
                self.tree.get_selection().select_path(Gtk.TreePath(i))
                return

    def show(self, chars):
        self.chars = chars
        if not chars:
            self.show_empty()
            return
        self.empty.hide()
        _reveal(self.main)
        _reveal(self.footer)
        self.sync_icons_ui()
        self.list_store.clear()
        for c in chars:
            self.list_store.append([c.key, c.display_name, c.level, c.class_label, A.CLASS_COLORS.get(c.class_file, "")])
        pick = 0
        for i, c in enumerate(chars):
            if self.want_key and self.want_key in (c.key, c.name):
                pick = i
        self.tree.get_selection().select_path(Gtk.TreePath(pick))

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

    def on_select(self):
        model, it = self.tree.get_selection().get_selected()
        if it is None:
            return
        key = model[it][L_KEY]
        self.cur = next((c for c in self.chars if c.key == key), None)
        if self.cur is not None:
            self.want_key = self.cur.key    # bleibt in der Sitzung gewählt, auch nach dem Neuladen
            self.filter_key = None
            self.show_char(self.cur)

    def show_char(self, c):
        self.gen += 1
        self.tiles = {}
        self.url = A.armory_url(c, A.region(self.mgr))
        self.armory_btn.set_visible(bool(self.url))
        self.recs = A.recommend(c, A.installed_keys(self.mgr))
        self.fill_doll(c)
        self.fill_professions(c)
        self.fill_recs(c)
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
            name = Gtk.Label(xalign=xa, ellipsize=Pango.EllipsizeMode.END, width_chars=16, max_width_chars=16)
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
        self.doll.attach(self.build_center(c), 1, 0, 1, len(LEFT_SLOTS))
        self.doll.show_all()

    def build_center(self, c):
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=5, valign=Gtk.Align.CENTER, halign=Gtk.Align.CENTER)
        box.set_size_request(260, -1)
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
            il = self._label(max_width_chars=30)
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
            cr.set_source_rgb(0.08, 0.09, 0.11)
            cr.rectangle(0, 0, w, h)
            cr.fill()
            cr.set_source_rgb(*PROF_BAR)
            cr.rectangle(1, 1, (w - 2) * frac, h - 2)
            cr.fill()
            cr.set_source_rgb(0.79, 0.64, 0.15)
            cr.set_line_width(1)
            cr.rectangle(0.5, 0.5, w - 1, h - 1)
            cr.stroke()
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
