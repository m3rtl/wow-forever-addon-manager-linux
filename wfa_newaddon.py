"""Dialog „Neues Addon“: Durchsuchen mit Kategorien, Filtern, Details und Rechtsklick-Menü – und Direkt-Eingabe."""
from __future__ import annotations

import threading
from pathlib import Path

import gi

gi.require_version("Gtk", "3.0")
gi.require_version("Gdk", "3.0")
from gi.repository import Gdk, GdkPixbuf, Gio, GLib, Gtk, Pango  # noqa: E402

import wfa_gui as G  # noqa: E402
from wfa_core import UPDATE, ApiError  # noqa: E402
from wfa_i18n import N_, _, current, ngettext  # noqa: E402
from wfa_wowi import page_url as wi_page_url  # noqa: E402

PAGE_SIZE = 20
SORTS = (("downloads", N_("Downloads")), ("popularity", N_("Beliebtheit")), ("updated", N_("Zuletzt aktualisiert")),
         ("name", N_("Name")))
INSTALL_CHANNELS = ((N_("Release"), "release"), (N_("Beta"), "beta"), (N_("Alpha"), "alpha"))
LOGO_SMALL, LOGO_BIG, SHOT_W, SHOT_H = 32, 96, 160, 110
PREF_DEFAULTS = dict(sort="downloads", desc=True, hide_installed=False, hide_noforever=False, details=True, pane=0)
CSS = """
.wfa-na-name { font-weight: bold; }
.wfa-na-tip-title { font-weight: bold; font-size: 14px; }
.wfa-na-muted { opacity: 0.7; }
.wfa-na-chip { border-radius: 12px; padding: 0 4px 0 10px; }
"""

# Spalten des Stores
COL_CAND, COL_LOGO, COL_NAME, COL_AUTHOR, COL_DL, COL_UPD, COL_STATUS = range(7)

_img_slots = threading.Semaphore(4)


def _fit_square(pb, size):
    """Pixbuf zentriert in ein festes size x size Feld (transparent) einpassen, Seitenverhaeltnis bleibt."""
    w, h = pb.get_width(), pb.get_height()
    if w <= 0 or h <= 0:
        return pb
    k = min(size / w, size / h)
    nw, nh = max(1, round(w * k)), max(1, round(h * k))
    if (nw, nh) != (w, h):
        pb = pb.scale_simple(nw, nh, GdkPixbuf.InterpType.BILINEAR)
    out = GdkPixbuf.Pixbuf.new(GdkPixbuf.Colorspace.RGB, True, 8, size, size)
    out.fill(0x00000000)
    pb.composite(out, (size - nw) // 2, (size - nh) // 2, nw, nh, (size - nw) // 2, (size - nh) // 2,
                 1, 1, GdkPixbuf.InterpType.NEAREST, 255)
    return out


def fmt_downloads(n):
    n = int(n or 0)
    if n >= 1_000_000:
        return (f"{n / 1_000_000:.1f}".replace(".", ",") if current() == "de" else f"{n / 1_000_000:.1f}") + _(" Mio.")
    return f"{n:,}".replace(",", ".") if current() == "de" else f"{n:,}"


def fmt_date(iso):
    p = (iso or "")[:10].split("-")
    return _("{day}.{month}.{year}").format(day=p[2], month=p[1], year=p[0]) if len(p) == 3 and all(p) else ""


def short_ref(c):
    """Kurzangabe wie in der Addon-Liste: cf:ID bzw. gh:owner/repo."""
    return f"cf:{c.ident}" if c.source == "CF" else (f"wi:{c.ident}" if c.source == "WI" else f"gh:{c.ident}")


def page_url(c):
    return c.page_url or (f"https://github.com/{c.ident}" if c.source == "GH" else (wi_page_url(c.ident) if c.source == "WI" else None))


class NewAddonDialog(Gtk.Dialog):
    """Ergebnis in self.result:
    ("cand", Candidate[, dict(channel=…)]) | ("cands", [Candidate]) | ("version", Candidate) | ("browser_cand", Candidate)
    | ("show", Package) | ("zip", Path) | ("input", str) | ("browser", str) | None."""

    def __init__(self, parent, mgr, query="", packages=None):
        super().__init__(title=_("Neues Addon"), transient_for=parent, modal=True, use_header_bar=True)
        self.mgr = mgr
        self.result = None
        self.featured_loaded = False
        self.loaded = False
        self.destroyed = False
        self.gen = 0
        self.page = 0
        prefs = dict(PREF_DEFAULTS)
        saved = self._cfg_get("browse")
        if isinstance(saved, dict):
            prefs.update({k: v for k, v in saved.items() if k in PREF_DEFAULTS and type(v) is type(PREF_DEFAULTS[k])})
        if prefs["sort"] not in dict(SORTS):
            prefs["sort"] = "downloads"
        self.prefs = prefs
        self.sort = prefs["sort"]
        self.desc = prefs["desc"]
        self.query = ""
        self.category = None      # CF-Kategorie-ID
        self.author = None        # (ID, Name)
        self.categories = []      # [dict(id, name, parent)]
        self.forbidden = False
        self.fallback = False
        self.has_more = False
        self.shown = 0
        self.pix = {}       # (url, groesse) -> Pixbuf | None
        self.pending = set()
        self._debounce = 0
        self._flash = 0
        self._status_text = ""
        self._detail_cand = None
        self._syncing = False
        self.by_cf = {p.cf_mod_id: p for p in packages or [] if getattr(p, "cf_mod_id", None)}
        self.by_gh = {str(p.meta.get("gh")).lower(): p for p in packages or [] if getattr(p, "meta", None) and p.meta.get("gh")}
        self.by_wi = {str(p.meta.get("wi")): p for p in packages or [] if getattr(p, "meta", None) and p.meta.get("wi")}
        self.set_default_size(880, 760)
        self.connect("destroy", self._on_destroy)
        self.connect("key-press-event", self._on_key)
        css = Gtk.CssProvider()
        css.load_from_data(CSS.encode())
        Gtk.StyleContext.add_provider_for_screen(Gdk.Screen.get_default(), css, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)
        self._css = css
        self.add_button(_("Abbrechen"), Gtk.ResponseType.CANCEL)
        self.install_btn = G.add_button(self, _("Installieren"), Gtk.ResponseType.OK, suggested=True)
        self.install_btn.set_sensitive(False)
        box = self.get_content_area()
        box.set_spacing(8)
        for m in ("margin_start", "margin_end", "margin_top", "margin_bottom"):
            box.set_property(m, 12)
        self.stack = Gtk.Stack(transition_type=Gtk.StackTransitionType.CROSSFADE)
        box.pack_start(Gtk.StackSwitcher(stack=self.stack, halign=Gtk.Align.CENTER), False, False, 0)
        box.pack_start(self.stack, True, True, 0)
        self._build_browse()
        self._build_direct()
        self.stack.connect("notify::visible-child-name", lambda *_: self._update_btn())
        self.show_all()
        if self.alt:   # Sortierung und Kategorien gibt es nur mit der CurseForge-Suche
            self.sort_box.hide()
        self.hint_box.hide()
        self.chip_box.hide()
        self.cat_combo.hide()
        self.details_sw.set_visible(self.prefs["details"])
        if query:   # vorbelegte Suche
            self.entry.set_text(query)
            self.query = query.strip()
        self._show_details()
        self._load()
        self._load_categories()

    def _cfg_get(self, key):
        try:
            return self.mgr.cfg[key]
        except (KeyError, TypeError, AttributeError):
            return None

    def _on_destroy(self, *_):
        self.destroyed = True
        self.gen += 1
        for attr in ("_debounce", "_flash"):
            if getattr(self, attr):
                GLib.source_remove(getattr(self, attr))
                setattr(self, attr, 0)
        Gtk.StyleContext.remove_provider_for_screen(Gdk.Screen.get_default(), self._css)
        self._save_prefs()

    def _on_pane(self, *_):
        if self.paned.get_mapped() and self.details_sw.get_visible():
            self.prefs["pane"] = int(self.paned.get_position())

    def _save_prefs(self):
        self.prefs.update(sort=self.sort, desc=self.desc)
        if self._cfg_get("browse") == self.prefs:
            return
        try:
            self.mgr.cfg["browse"] = dict(self.prefs)
            self.mgr.cfg.save()
        except (OSError, TypeError, AttributeError, KeyError):
            pass

    # ------------------------------------------------------------ Durchsuchen
    def _build_browse(self):
        page = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        top = Gtk.Box(spacing=6)
        self.entry = Gtk.SearchEntry(hexpand=True, placeholder_text=_("Filtern oder suchen: Addon-Name …"))
        self.entry.connect("search-changed", self._on_filter)
        self.entry.connect("activate", self._on_filter_now)
        top.pack_start(self.entry, True, True, 0)

        self.cat_combo = Gtk.ComboBoxText(tooltip_text=_("Nur Addons dieser Kategorie zeigen"))
        self.cat_combo.append("", _("Alle Kategorien"))
        self.cat_combo.set_active_id("")
        self.cat_combo.connect("changed", self._on_category)
        top.pack_start(self.cat_combo, False, False, 0)

        self.sort_box = Gtk.Box(spacing=0)
        self.sort_box.get_style_context().add_class("linked")
        self.combo = Gtk.ComboBoxText(tooltip_text=_("Sortieren nach"))
        for k, t in SORTS:
            self.combo.append(k, _(t))
        self.combo.set_active_id(self.sort)
        self.combo.connect("changed", self._on_sort)
        self.sort_box.pack_start(self.combo, False, False, 0)
        self.dir_btn = Gtk.Button()
        self.dir_btn.connect("clicked", self._on_direction)
        self.sort_box.pack_start(self.dir_btn, False, False, 0)
        self._sync_direction()
        top.pack_start(self.sort_box, False, False, 0)
        top.pack_start(self._build_view_menu(), False, False, 0)
        page.pack_start(top, False, False, 0)

        # Aktive Filter, die nicht in den Bedienelementen oben stehen (Autor)
        self.chip_box = Gtk.Box(spacing=6)
        self.chip_label = Gtk.Label(xalign=0)
        chip = Gtk.Box(spacing=2)
        chip.get_style_context().add_class("wfa-na-chip")
        chip.get_style_context().add_class("frame")
        chip.pack_start(self.chip_label, False, False, 0)
        x = Gtk.Button.new_from_icon_name("window-close-symbolic", Gtk.IconSize.MENU)
        x.set_relief(Gtk.ReliefStyle.NONE)
        x.set_tooltip_text(_("Filter aufheben"))
        x.connect("clicked", lambda *_: self.set_author(None))
        chip.pack_start(x, False, False, 0)
        self.chip_box.pack_start(chip, False, False, 0)
        page.pack_start(self.chip_box, False, False, 0)

        # Kandidat, Logo, Name, Autor, Downloads, Aktualisiert, Status
        self.store = Gtk.ListStore(object, GdkPixbuf.Pixbuf, str, str, str, str, str)
        self.filtered = self.store.filter_new()
        self.filtered.set_visible_func(self._visible)
        tree = self.tree = Gtk.TreeView(model=self.filtered)
        col = Gtk.TreeViewColumn(_("Addon"))
        col.set_expand(True)
        rp = Gtk.CellRendererPixbuf(xpad=4, ypad=2)
        col.pack_start(rp, False)
        col.add_attribute(rp, "pixbuf", COL_LOGO)
        rt = Gtk.CellRendererText(ellipsize=Pango.EllipsizeMode.END)
        rt.set_property("xpad", 6)
        col.pack_start(rt, True)
        col.add_attribute(rt, "markup", COL_NAME)
        tree.append_column(col)
        for title, idx, align in ((_("Autor"), COL_AUTHOR, 0), (_("Downloads"), COL_DL, 1), (_("Aktualisiert"), COL_UPD, 0),
                                  ("", COL_STATUS, 0)):
            r = Gtk.CellRendererText(xalign=align / 2 if align else 0, xpad=6)
            c = Gtk.TreeViewColumn(title, r, text=idx)
            tree.append_column(c)
        sel = tree.get_selection()
        sel.set_mode(Gtk.SelectionMode.MULTIPLE)
        sel.connect("changed", self._on_selection)
        tree.connect("row-activated", self._on_activated)
        tree.connect("button-press-event", self._on_tree_button)
        tree.connect("popup-menu", self._on_tree_popup)
        tree.set_has_tooltip(True)
        tree.connect("query-tooltip", self._on_tooltip)
        sw = Gtk.ScrolledWindow(hexpand=True, vexpand=True)
        sw.set_shadow_type(Gtk.ShadowType.IN)
        sw.add(tree)

        self.details_sw = Gtk.ScrolledWindow(hexpand=True, hscrollbar_policy=Gtk.PolicyType.NEVER)
        self.details_sw.set_shadow_type(Gtk.ShadowType.IN)
        self.details_sw.set_size_request(-1, 170)
        self.details = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8, margin=10)
        self.details_sw.add(self.details)
        self.paned = Gtk.Paned(orientation=Gtk.Orientation.VERTICAL, wide_handle=True)
        self.paned.pack1(sw, True, False)
        self.paned.pack2(self.details_sw, False, False)
        self.paned.set_position(self.prefs["pane"] or 330)
        self.paned.connect("notify::position", self._on_pane)
        page.pack_start(self.paned, True, True, 0)

        self.hint_box = Gtk.Box(spacing=8)
        self.hint_box.pack_start(Gtk.Label(
            xalign=0, wrap=True, hexpand=True,
            label=_("Die Suche ist für diesen API-Key nicht freigeschaltet.")), True, True, 0)
        b = Gtk.Button(label=_("Im Browser suchen"))
        b.connect("clicked", self._browser_search)
        self.hint_box.pack_start(b, False, False, 0)
        page.pack_start(self.hint_box, False, False, 0)

        bar = Gtk.Box(spacing=6)
        self.status = Gtk.Label(xalign=0, hexpand=True, label=_("Lade Addons …"), ellipsize=Pango.EllipsizeMode.END)
        bar.pack_start(self.status, True, True, 0)
        self.alt = self.mgr.use_alt() and not self.mgr.api_key
        if self.alt:
            note = Gtk.Label(xalign=0, wrap=True, label=_(
                "Ohne CurseForge-Schlüssel siehst du hier die Addons, die ihre Autoren selbst bereitstellen. Mit "
                "Schlüssel (Einstellungen) kannst du alle durchsuchen."))
            note.get_style_context().add_class("wfa-dim")
            page.pack_start(note, False, False, 0)
        self.pager = Gtk.Box(spacing=6)
        self.prev_btn = Gtk.Button(label=_("‹ Zurück"), tooltip_text=_("Vorherige Seite (Alt+←)"))
        self.next_btn = Gtk.Button(label=_("Weiter ›"), tooltip_text=_("Nächste Seite (Alt+→)"))
        self.page_lbl = Gtk.Label(label=_("Seite {page}").format(page=1))
        self.prev_btn.connect("clicked", lambda *_: self._goto(self.page - 1))
        self.next_btn.connect("clicked", lambda *_: self._goto(self.page + 1))
        for w in (self.prev_btn, self.page_lbl, self.next_btn):
            self.pager.pack_start(w, False, False, 0)
        bar.pack_end(self.pager, False, False, 0)
        page.pack_start(bar, False, False, 0)
        self.stack.add_titled(page, "browse", _("Addons"))

    def _build_view_menu(self):
        btn = Gtk.MenuButton(tooltip_text=_("Filter und Ansicht"))
        btn.add(Gtk.Image.new_from_icon_name("view-more-symbolic", Gtk.IconSize.BUTTON))
        pop = Gtk.Popover()
        col = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4, margin=10)
        self.hide_inst_cb = Gtk.CheckButton(label=_("Installierte ausblenden"), active=self.prefs["hide_installed"])
        self.hide_nof_cb = Gtk.CheckButton(label=_("Addons ohne Forever-Datei ausblenden"),
                                           active=self.prefs["hide_noforever"])
        self.details_cb = Gtk.CheckButton(label=_("Details anzeigen"), active=self.prefs["details"])
        for cb, key in ((self.hide_inst_cb, "hide_installed"), (self.hide_nof_cb, "hide_noforever")):
            cb.connect("toggled", self._on_view_filter, key)
        self.details_cb.connect("toggled", self._on_details_toggled)
        note = Gtk.Label(label=_("Die Filter gelten für die angezeigte Seite."), xalign=0, wrap=True, max_width_chars=34)
        note.get_style_context().add_class("wfa-na-muted")
        for w in (self.hide_inst_cb, self.hide_nof_cb, note, Gtk.Separator(margin_top=4, margin_bottom=4), self.details_cb):
            col.pack_start(w, False, False, 0)
        col.show_all()
        pop.add(col)
        btn.set_popover(pop)
        return btn

    def _on_key(self, _w, ev):
        mods = ev.state & Gtk.accelerator_get_default_mod_mask()
        if mods == Gdk.ModifierType.CONTROL_MASK and ev.keyval in (Gdk.KEY_f, Gdk.KEY_F):
            self.stack.set_visible_child_name("browse")
            self.entry.grab_focus()
            return True
        if mods == Gdk.ModifierType.MOD1_MASK and self.stack.get_visible_child_name() == "browse":
            if ev.keyval == Gdk.KEY_Left and self.prev_btn.get_sensitive():
                self._goto(self.page - 1)
                return True
            if ev.keyval == Gdk.KEY_Right and self.next_btn.get_sensitive():
                self._goto(self.page + 1)
                return True
        return False

    def _on_filter(self, *_):
        if self._debounce:
            GLib.source_remove(self._debounce)
        self._debounce = GLib.timeout_add(450, self._apply_filter)

    def _on_filter_now(self, *_):
        if self._debounce:
            GLib.source_remove(self._debounce)
        self._apply_filter()

    def _apply_filter(self):
        self._debounce = 0
        q = self.entry.get_text().strip()
        if q != self.query:
            self.query, self.page = q, 0
            self._load()
        return False

    def _on_sort(self, *_):
        s = self.combo.get_active_id()
        if s and s != self.sort:
            self.sort, self.page = s, 0
            self.desc = s != "name"   # jede Sortierung startet in ihrer üblichen Richtung
            self._sync_direction()
            self._load()

    def _sync_direction(self):
        icon = "view-sort-descending-symbolic" if self.desc else "view-sort-ascending-symbolic"
        self.dir_btn.set_image(Gtk.Image.new_from_icon_name(icon, Gtk.IconSize.BUTTON))
        self.dir_btn.set_tooltip_text(_("Absteigend – klicken für aufsteigend") if self.desc
                                      else _("Aufsteigend – klicken für absteigend"))

    def _on_direction(self, *_):
        self.desc = not self.desc
        self.page = 0
        self._sync_direction()
        self._load()

    def _on_category(self, *_):
        if self._syncing:
            return
        cid = self.cat_combo.get_active_id()
        cid = int(cid) if cid else None
        if cid != self.category:
            self.category, self.page = cid, 0
            self._load()

    def set_category(self, cid):
        self.cat_combo.set_active_id(str(cid) if cid else "")

    def set_author(self, author):
        """author: (ID, Name) oder None."""
        if author == self.author:
            return
        self.author, self.page = author, 0
        if author:
            self.chip_label.set_text(_("Addons von {author}").format(author=author[1]))
            self.chip_box.show_all()
        else:
            self.chip_box.hide()
        self._load()

    def _on_view_filter(self, cb, key):
        self.prefs[key] = cb.get_active()
        self.filtered.refilter()
        self._update_status()
        self._on_selection()

    def _on_details_toggled(self, cb):
        self.prefs["details"] = cb.get_active()
        self.details_sw.set_visible(cb.get_active())
        self._show_details()

    def _visible(self, model, it, _data):
        c = model[it][COL_CAND]
        if c is None:
            return False
        if self.prefs["hide_installed"] and self._pkg(c) is not None:
            return False
        if self.prefs["hide_noforever"] and c.has_forever is False:
            return False
        return True

    def _goto(self, p):
        self.page = max(0, p)
        self._load()

    def _load_categories(self):
        def done(cats, err):
            if self.destroyed or err or not cats:
                return False
            self.categories = cats
            self._syncing = True
            names = {c["id"]: c["name"] for c in cats}
            for c in sorted(cats, key=lambda c: ((names.get(c["parent"]) or c["name"]).lower(), c["parent"] is not None,
                                                 c["name"].lower())):
                label = f"{names[c['parent']]} › {c['name']}" if c["parent"] in names else c["name"]
                self.cat_combo.append(str(c["id"]), label)
            self.cat_combo.set_active_id(str(self.category) if self.category else "")
            self._syncing = False
            self.cat_combo.set_visible(not self.fallback)
            return False
        G.run_in_thread(self.mgr.categories, done)

    def _load(self):
        self.gen += 1
        gen = self.gen
        self.status.set_text(_("Lade …") if not self.query else _("Suche …"))
        self.hint_box.hide()
        self.prev_btn.set_sensitive(False)
        self.next_btn.set_sensitive(False)
        q, sort, page, desc, cat = self.query, self.sort, self.page, self.desc, self.category
        author = self.author[0] if self.author else None
        if self.forbidden and not q:
            self._load_featured(gen)
            return
        self.fallback = False
        self._set_controls(True)

        def done(res, err):
            if self.destroyed or gen != self.gen:
                return False
            if isinstance(err, ApiError) and err.kind == "forbidden":
                self.forbidden = True
                if q:
                    self.store.clear()
                    self._set_status("")
                    self.hint_box.show_all()
                    self._finish_load()
                else:
                    self._load_featured(gen)
                return False
            if err:
                self._set_status(G.err_text(err))
                self._finish_load()
                return False
            cands, more = res
            self.has_more = more
            self._fill(cands)
            self._update_status()
            self._finish_load()
            return False
        G.run_in_thread(lambda: self.mgr.browse(q, sort, page, PAGE_SIZE, category=cat, author=author, desc=desc), done)

    def _load_featured(self, gen):
        self.fallback = True
        self.has_more = False
        self._set_controls(False)

        def done(res, err):
            if self.destroyed or gen != self.gen:
                return False
            if err:
                self._set_status(G.err_text(err))
            else:
                self._fill(res)
                self._update_status()
            self._finish_load()
            return False
        G.run_in_thread(self.mgr.featured, done)

    def _set_controls(self, full):
        self.sort_box.set_visible(full and not self.alt)
        self.pager.set_visible(full)
        self.cat_combo.set_visible(full and bool(self.categories))
        if not full and self.author:
            self.author = None
            self.chip_box.hide()

    def _finish_load(self):
        self.loaded = self.featured_loaded = True
        self.page_lbl.set_text(_("Seite {page}").format(page=self.page + 1))
        self.prev_btn.set_sensitive(self.page > 0 and not self.fallback)
        self.next_btn.set_sensitive(self.has_more and not self.fallback)

    def _set_status(self, text):
        self._status_text = text
        if not self._flash:
            self.status.set_text(text)

    def _flash_status(self, text):
        """Kurze Rückmeldung (z. B. „Kopiert“), danach wieder der normale Text."""
        if self._flash:
            GLib.source_remove(self._flash)
        self.status.set_text(text)

        def back():
            self._flash = 0
            if not self.destroyed:
                self.status.set_text(self._status_text)
            return False
        self._flash = GLib.timeout_add(2500, back)

    def _update_status(self):
        total = len(self.store)
        shown = len(self.filtered)
        if self.fallback:
            text = ngettext("1 Addon (Auswahl)", "{n} Addons (Auswahl)", total).format(n=total) if total else _("Keine Addons")
        elif self.query:
            text = ngettext("1 Treffer", "{n} Treffer", total).format(n=total) if total else _("Keine Treffer")
        else:
            text = ngettext("1 Addon", "{n} Addons", total).format(n=total) if total else _("Keine Addons")
        if total and shown < total:
            text += " · " + ngettext("1 ausgeblendet", "{n} ausgeblendet", total - shown).format(n=total - shown)
        self._set_status(text)

    def _pkg(self, c):
        """Installiertes Paket zum Kandidaten oder None."""
        if c.source == "CF":
            p = self.by_cf.get(c.ident)
        elif c.source == "WI":
            p = self.by_wi.get(str(c.ident))
        else:
            p = self.by_gh.get(str(c.ident).lower())
        if p is None and c.installed:
            return True   # installiert, aber ohne Paketdaten (z. B. Liste noch nicht geladen)
        return p

    def _status(self, c):
        p = self._pkg(c)
        if p is not None:
            if p is not True and p.status == UPDATE:
                return _("↑ Update verfügbar")
            return _("✓ installiert")
        return _("keine Forever-Datei") if c.has_forever is False else ""

    def _fill(self, cands):
        self.tree.get_selection().unselect_all()
        self.store.clear()
        ph = self._placeholder()
        for c in cands:
            pb = self.pix.get((c.thumbnail_url, LOGO_SMALL)) or ph
            name = f"<b>{GLib.markup_escape_text(c.name)}</b>"
            if c.has_forever is False:
                name = f"<span alpha='60%'>{name}</span>"
            self.store.append([c, pb, name, c.author or "", fmt_downloads(c.downloads) if c.downloads or not self.alt else "–", fmt_date(c.updated), self._status(c)])
            self._request(c.thumbnail_url, LOGO_SMALL)
        if len(self.filtered):
            self.tree.scroll_to_point(0, 0)

    def _placeholder(self):
        pb = getattr(self, "_ph", None)
        if pb is None:
            try:
                pb = Gtk.IconTheme.get_default().load_icon("package-x-generic", LOGO_SMALL, 0)
            except GLib.Error:
                pb = GdkPixbuf.Pixbuf.new(GdkPixbuf.Colorspace.RGB, True, 8, LOGO_SMALL, LOGO_SMALL)
                pb.fill(0x3a446800)
            pb = self._ph = _fit_square(pb, LOGO_SMALL)
        return pb

    # ------------------------------------------------------------ Bilder
    def _request(self, url, size):
        """Bild im Hintergrund holen und skalieren; danach Liste/Details/Tooltip aktualisieren."""
        if not url or (url, size) in self.pix or (url, size) in self.pending:
            return
        self.pending.add((url, size))

        def work():
            pb = None
            with _img_slots:
                path = self.mgr.fetch_image(url)
                if path:
                    try:
                        sq = size in (LOGO_SMALL, LOGO_BIG)
                        w, h = (size, size) if sq else (SHOT_W, SHOT_H)
                        pb = GdkPixbuf.Pixbuf.new_from_file_at_scale(str(Path(path)), w, h, True)
                        if sq:
                            pb = _fit_square(pb, size)
                    except GLib.Error:
                        pb = None
            return pb

        def done(pb, err):
            self.pending.discard((url, size))
            if self.destroyed:
                return False
            self.pix[(url, size)] = None if err else pb
            if pb and size == LOGO_SMALL:
                for row in self.store:
                    if row[COL_CAND].thumbnail_url == url:
                        row[COL_LOGO] = pb
            elif pb:
                c = self._detail_cand
                if c is not None and (c.thumbnail_url == url or any(s.get("thumb") == url for s in c.screenshots or [])):
                    self._show_details()
                if not self.prefs["details"]:
                    self.tree.trigger_tooltip_query()
            return False
        G.run_in_thread(work, done)

    # ------------------------------------------------------------ Auswahl, Details
    def selected(self):
        model, paths = self.tree.get_selection().get_selected_rows()
        return [model[p][COL_CAND] for p in paths]

    def _on_selection(self, *_):
        self._update_btn()
        self._show_details()

    def _on_activated(self, tree, path, _col):
        c = self.filtered[path][COL_CAND]
        self.result = ("cand", c)
        self.response(Gtk.ResponseType.OK)

    def _show_details(self):
        if not self.prefs["details"]:
            self._detail_cand = None
            return
        for w in self.details.get_children():
            self.details.remove(w)
        sel = self.selected()
        self._detail_cand = sel[0] if len(sel) == 1 else None
        if len(sel) == 1:
            self.details.pack_start(self._info_widget(sel[0], full=True), False, False, 0)
        else:
            if sel:
                text = ngettext("1 Addon ausgewählt", "{n} Addons ausgewählt", len(sel)).format(n=len(sel))
                names = ", ".join(c.name for c in sel)
            else:
                text = _("Wähle ein Addon, um Details zu sehen.")
                names = _("Mehrere Addons wählst du mit Strg- oder Umschalt-Klick. Rechtsklick öffnet das Menü.")
            t = Gtk.Label(label=text, xalign=0)
            t.get_style_context().add_class("wfa-na-tip-title")
            n = Gtk.Label(label=names, xalign=0, wrap=True)
            n.get_style_context().add_class("wfa-na-muted")
            self.details.pack_start(t, False, False, 0)
            self.details.pack_start(n, False, False, 0)
        self.details.show_all()

    def _info_widget(self, c, full=False):
        """Kopf, Beschreibung und Screenshots; full: im Detailbereich (wählbarer Text, klickbare Bilder, Knöpfe)."""
        outer = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8, margin=0 if full else 8)
        head = Gtk.Box(spacing=10)
        logo = self.pix.get((c.thumbnail_url, LOGO_BIG))
        if c.thumbnail_url and logo is None and (c.thumbnail_url, LOGO_BIG) not in self.pix:
            self._request(c.thumbnail_url, LOGO_BIG)
        if logo:
            head.pack_start(Gtk.Image.new_from_pixbuf(logo), False, False, 0)
        col = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=3, valign=Gtk.Align.START)
        t = Gtk.Label(label=c.name, xalign=0, wrap=True, max_width_chars=60 if full else 40, selectable=full)
        t.get_style_context().add_class("wfa-na-tip-title")
        col.pack_start(t, False, False, 0)
        if c.author:
            col.pack_start(Gtk.Label(label=_("von {author}").format(author=c.author), xalign=0), False, False, 0)
        meta = [] if self.alt and not c.downloads else [_("{count} Downloads").format(count=fmt_downloads(c.downloads))]
        if c.updated:
            meta.append(_("aktualisiert {date}").format(date=fmt_date(c.updated)))
        st = self._status(c)
        if st:
            meta.append(st)
        m = Gtk.Label(label=" · ".join(meta), xalign=0, wrap=True, max_width_chars=70 if full else 48)
        m.get_style_context().add_class("wfa-na-muted")
        col.pack_start(m, False, False, 0)
        if c.categories:
            col.pack_start(Gtk.Label(label=", ".join(c.categories), xalign=0, wrap=True, max_width_chars=70 if full else 48),
                           False, False, 0)
        head.pack_start(col, True, True, 0)
        if full:
            acts = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4, valign=Gtk.Align.START)
            for label, cb, en in ((_("Version wählen …"), lambda: self._finish_with("version", c), True),
                                  (_("Projektseite"), lambda: self._open(page_url(c)), bool(page_url(c)))):
                b = Gtk.Button(label=label, sensitive=en)
                b.connect("clicked", lambda _b, cb=cb: cb())
                acts.pack_start(b, False, False, 0)
            head.pack_end(acts, False, False, 0)
        outer.pack_start(head, False, False, 0)
        if c.summary:
            outer.pack_start(Gtk.Label(label=c.summary, xalign=0, wrap=True, selectable=full,
                                       max_width_chars=90 if full else 52, width_chars=40), False, False, 0)
        shots = [s for s in (c.screenshots or []) if s.get("thumb")][: 4 if full else 3]
        if shots:
            row = Gtk.Box(spacing=6)
            for s in shots:
                pb = self.pix.get((s["thumb"], SHOT_W))
                if pb:
                    img = Gtk.Image.new_from_pixbuf(pb)
                else:
                    if (s["thumb"], SHOT_W) not in self.pix:
                        self._request(s["thumb"], SHOT_W)
                    img = Gtk.Spinner(active=True, width_request=SHOT_W // 2)
                if full and s.get("url"):
                    b = Gtk.Button(relief=Gtk.ReliefStyle.NONE, tooltip_text=s.get("title") or _("Screenshot öffnen"))
                    b.add(img)
                    b.connect("clicked", lambda _b, u=s["url"]: self._open(u))
                    row.pack_start(b, False, False, 0)
                else:
                    row.pack_start(img, False, False, 0)
            outer.pack_start(row, False, False, 0)
        outer.show_all()
        return outer

    # ------------------------------------------------------------ Tooltip
    def _on_tooltip(self, tree, x, y, keyboard, tooltip):
        if self.prefs["details"]:   # die Details stehen schon unten
            return False
        if keyboard:
            path, _c = tree.get_cursor()
        else:
            bx, by = tree.convert_widget_to_bin_window_coords(x, y)
            hit = tree.get_path_at_pos(bx, by)
            path = hit[0] if hit else None
        if path is None:
            return False
        tooltip.set_custom(self._info_widget(self.filtered[path][COL_CAND]))
        tree.set_tooltip_row(tooltip, path)
        return True

    # ------------------------------------------------------------ Rechtsklick-Menü
    def _on_tree_button(self, tree, ev):
        if ev.type != Gdk.EventType.BUTTON_PRESS or ev.button != 3:
            return False
        hit = tree.get_path_at_pos(int(ev.x), int(ev.y))
        if not hit:
            return False
        sel = tree.get_selection()
        if not sel.path_is_selected(hit[0]):   # Rechtsklick außerhalb der Auswahl wählt nur diese Zeile
            sel.unselect_all()
            sel.select_path(hit[0])
            tree.set_cursor(hit[0], None, False)
        self.popup_menu(lambda m: m.popup_at_pointer(ev))
        return True

    def _on_tree_popup(self, tree):
        model, paths = tree.get_selection().get_selected_rows()
        if not paths:
            return False
        rect = tree.get_cell_area(paths[0], tree.get_column(0))
        self.popup_menu(lambda m: m.popup_at_rect(tree.get_bin_window(), rect, Gdk.Gravity.SOUTH_WEST,
                                                  Gdk.Gravity.NORTH_WEST, None))
        return True

    def menu_items(self, sel):
        """Einträge für das Menü: (Text, Aktion, aktiv) | (Text, [Untereinträge]) | None (Trenner)."""
        if len(sel) > 1:
            n = len(sel)
            return [
                (ngettext("1 Addon installieren", "{n} Addons installieren", n).format(n=n),
                 lambda: self._finish_with("cands", list(sel)), True),
                None,
                (_("Links kopieren"), lambda: self._copy("\n".join(u for u in map(page_url, sel) if u)),
                 any(map(page_url, sel))),
                (_("Als Addon-Liste kopieren (WFA1 …)"), lambda: self._copy("WFA1 " + " ".join(map(short_ref, sel))), True),
            ]
        c = sel[0]
        pkg = self._pkg(c)
        url = page_url(c)
        browse_ok = not self.fallback and not self.forbidden
        channels = [(_(label), (lambda ch=ch: self._finish_with("cand", c, dict(channel=ch))), True)
                    for label, ch in INSTALL_CHANNELS]
        items = [
            (_("Installieren") if pkg is None else (_("Aktualisieren") if pkg is not True and pkg.status == UPDATE
                                                     else _("Erneut installieren")),
             lambda: self._finish_with("cand", c), True),
            (_("Installieren als"), channels),
            (_("Version wählen …"), lambda: self._finish_with("version", c), True),
            (_("Im Browser herunterladen …"), lambda: self._finish_with("browser_cand", c), True),
        ]
        if pkg is not None:
            items.append((_("In der Hauptliste zeigen"), lambda: self._finish_with("show", pkg),
                          pkg is not True))
        items += [None, (_("Projektseite öffnen"), lambda: self._open(url), bool(url))]
        shots = [s for s in c.screenshots or [] if s.get("url")]
        if shots:
            items.append((_("Screenshots"), [(s.get("title") or _("Screenshot {n}").format(n=i + 1),
                                              (lambda u=s["url"]: self._open(u)), True) for i, s in enumerate(shots)]))
        items.append(None)
        if c.author and c.author_id:
            items.append((_("Weitere Addons von {author}").format(author=c.author),
                          lambda: self.set_author((c.author_id, c.author)), browse_ok and self.author != (c.author_id, c.author)))
        known = {cat["id"] for cat in self.categories}
        cats = [(name, cid) for name, cid in zip(c.categories, c.category_ids or []) if cid in known]
        if cats:
            items.append((_("Kategorie zeigen"), [(name, (lambda cid=cid: self.set_category(cid)),
                                                   browse_ok and cid != self.category) for name, cid in cats]))
        items.append((_("Ähnliche suchen"), lambda: self.entry.set_text(c.name), not self.forbidden))
        copy = [(_("Link"), lambda: self._copy(url), bool(url)),
                (_("Projekt-ID") if c.source == "CF" else (_("Datei-ID") if c.source == "WI" else _("Repository")), lambda: self._copy(str(c.ident)), True),
                (_("Kurzangabe ({ref})").format(ref=short_ref(c)), lambda: self._copy(short_ref(c)), True),
                (_("Name"), lambda: self._copy(c.name), True)]
        items += [None, (_("Kopieren"), copy)]
        return items

    def popup_menu(self, show):
        sel = self.selected()
        if not sel:
            return
        self.ctx_menu = self._menu(self.menu_items(sel))
        self.ctx_menu.show_all()
        show(self.ctx_menu)

    def _menu(self, items):
        m = Gtk.Menu()
        for it in items:
            if it is None:
                if m.get_children() and not isinstance(m.get_children()[-1], Gtk.SeparatorMenuItem):
                    m.append(Gtk.SeparatorMenuItem())
                continue
            if isinstance(it[1], list):
                mi = Gtk.MenuItem(label=it[0], sensitive=any(x[2] for x in it[1]))
                mi.set_submenu(self._menu(it[1]))
            else:
                label, cb, en = it
                mi = Gtk.MenuItem(label=label, sensitive=en)
                mi.connect("activate", lambda _w, cb=cb: cb())
            m.append(mi)
        return m

    def _finish_with(self, kind, value, opts=None):
        self.result = (kind, value, opts) if opts else (kind, value)
        self.response(Gtk.ResponseType.OK)

    def _copy(self, text):
        if not text:
            return
        Gtk.Clipboard.get(Gdk.SELECTION_CLIPBOARD).set_text(text, -1)
        short = text if len(text) <= 60 else text[:57] + "…"
        self._flash_status(_("Kopiert: {text}").format(text=short.replace("\n", " ")))

    def _open(self, url):
        if not url or not url.startswith(("http://", "https://")):
            return
        try:
            Gio.AppInfo.launch_default_for_uri(url, None)
        except GLib.Error as e:
            G.message(self, _("Öffnen fehlgeschlagen"), e.message, Gtk.MessageType.ERROR)

    # ------------------------------------------------------------ Direkt
    def _browser_search(self, *_):
        self.result = ("browser", self.entry.get_text().strip())
        self.response(Gtk.ResponseType.OK)

    def _build_direct(self):
        page = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        page.pack_start(Gtk.Label(
            xalign=0, wrap=True,
            label=_("CurseForge-Projekt-ID, gh:Besitzer/Repo, GitHub-URL, wi:ID, WoWInterface-Adresse oder direkter Zip-Link:")), False, False, 0)
        self.dentry = Gtk.Entry(placeholder_text=_("z. B. 3358  oder  gh:Besitzer/Repo  oder  wi:7032  oder  https://…/addon.zip"))
        self.dentry.connect("changed", lambda *_: self._update_btn())
        self.dentry.connect("activate", lambda *_: self.install_btn.get_sensitive() and self.response(Gtk.ResponseType.OK))
        page.pack_start(self.dentry, False, False, 0)
        b = Gtk.Button(label=_("Zip-Datei wählen …"), halign=Gtk.Align.START)
        b.connect("clicked", self._pick_zip)
        page.pack_start(b, False, False, 0)
        self.stack.add_titled(page, "direct", _("Direkt"))

    def _pick_zip(self, *_a):
        f = Gtk.FileFilter()
        f.set_name(_("Zip-Archive"))
        f.add_pattern("*.zip")
        f.add_pattern("*.ZIP")
        path = G.choose_file(self, _("Zip-Datei wählen"), Gtk.FileChooserAction.OPEN, _("Öffnen"), filters=(f,))
        if path:
            self.result = ("zip", Path(path))
            self.response(Gtk.ResponseType.OK)

    # ------------------------------------------------------------ Ergebnis
    def _update_btn(self):
        if self.stack.get_visible_child_name() == "direct":
            self.install_btn.set_label(_("Installieren"))
            self.install_btn.set_sensitive(bool(self.dentry.get_text().strip()))
            return
        n = len(self.selected())
        self.install_btn.set_label(_("Installieren") if n <= 1
                                   else ngettext("1 installieren", "{n} installieren", n).format(n=n))
        self.install_btn.set_sensitive(n > 0)

    def finish(self):
        """Ergebnis nach response OK festhalten."""
        if self.result:
            return
        if self.stack.get_visible_child_name() == "direct":
            self.result = ("input", self.dentry.get_text().strip())
        else:
            sel = self.selected()
            self.result = ("cand", sel[0]) if len(sel) == 1 else (("cands", sel) if sel else None)
