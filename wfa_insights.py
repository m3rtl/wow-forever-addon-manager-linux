"""Auswertungen und Handlungsempfehlungen zu den eigenen Charakteren (GUI-frei): Reihenfolge der Liste, Tipps,
eigene Aufgaben, Tempo und Gegenstandssuche. Alles wird nur aus den lokalen Spieldaten berechnet, nichts geht ins Netz.
Die Schwellen sind Faustregeln; wo Daten fehlen (altes Begleit-Addon), gibt es keinen Tipp statt eines geratenen."""
from __future__ import annotations

import time
from dataclasses import dataclass
from statistics import median

import wfa_arsenal as A
from wfa_i18n import N_, _, ngettext

LEVEL_CAP = 60
SKILL_CAP = 300
HIGH, MEDIUM, LOW = 0, 1, 2
MAX_TODOS = 50
COSMETIC = (4, 19)               # Hemd, Wappenrock
RELIC_CLASSES = ("DRUID", "PALADIN", "SHAMAN")

# Ab dieser Stufe ist ein leerer Platz auffaellig (Faustregel: vorher gibt es dafuer kaum Gegenstaende).
# Die Nebenhand fehlt mit Absicht: Ob die Waffe zweihaendig ist, steht nicht in den Daten.
EMPTY_FROM = {1: 25, 2: 22, 3: 20, 5: 5, 6: 5, 7: 5, 8: 5, 9: 10, 10: 5, 11: 20, 12: 25, 13: 40, 14: 45, 15: 10, 16: 2, 18: 15}
ENCHANT_SLOTS = (15, 5, 9, 10, 8, 16)
ENCHANT_FROM = 55

ENCHANTING, FIRST_AID, TAILORING = 333, 129, 197
PRIMARY = {171: N_("Alchemie"), 164: N_("Schmiedekunst"), 333: N_("Verzauberkunst"), 202: N_("Ingenieurskunst"), 182: N_("Kräuterkunde"),
           165: N_("Lederverarbeitung"), 186: N_("Bergbau"), 393: N_("Kürschnerei"), 197: N_("Schneiderei")}
SECONDARY = {185: N_("Kochkunst"), 356: N_("Angeln"), 129: N_("Erste Hilfe")}
_LINE_BY_NAME = {"alchemie": 171, "alchemy": 171, "schmiedekunst": 164, "blacksmithing": 164, "verzauberkunst": 333, "enchanting": 333,
                 "ingenieurskunst": 202, "engineering": 202, "kräuterkunde": 182, "herbalism": 182, "lederverarbeitung": 165,
                 "leatherworking": 165, "bergbau": 186, "mining": 186, "kürschnerei": 393, "skinning": 393, "schneiderei": 197,
                 "tailoring": 197, "kochkunst": 185, "cooking": 185, "angeln": 356, "fishing": 356, "erste hilfe": 129, "first aid": 129}
PARTNER = {182: 171, 171: 182, 186: 202, 202: 186, 164: 186, 393: 165, 165: 393, 197: 333, 333: 197}

CLOTH = (2589, 2592, 4306, 4338, 14047)
# Rohstoffe -> Berufe, die sie verarbeiten (Gegenstandsnummern des Grundspiels)
MATERIALS = (
    (N_("Stoffe"), CLOTH + (14256,), (197,)),
    (N_("Kräuter"), (2447, 765, 2449, 785, 2450, 3820, 2453, 3369, 3355, 3356, 3357, 3818, 3821, 3358, 3819, 4625, 8831, 8836, 8838, 8839,
                     8845, 8846, 13464, 13463, 13465, 13466, 13467, 13468), (171,)),
    (N_("Erze und Barren"), (2770, 2771, 2772, 3858, 10620, 2775, 2776, 2840, 2841, 2842, 3575, 3576, 3577, 3859, 3860, 6037, 12359), (164, 202)),
    (N_("Leder"), (2318, 2319, 4234, 4304, 8170), (165,)),
    (N_("Verzauberungsmaterial"), (10940, 10938, 10939, 11083, 11137, 11176, 16204), (333,)),
)


# ---------------------------------------------------------------- Reihenfolge der Charakterliste

SORTS = (("manual", N_("Eigene Reihenfolge")), ("last", N_("Zuletzt gespielt")), ("level", N_("Stufe")), ("name", N_("Name")),
         ("class", N_("Klasse")), ("ilvl", N_("Gegenstandsstufe")), ("money", N_("Gold")), ("played", N_("Spielzeit")))
_KEYS = {"last": lambda c: (-c.last,), "level": lambda c: (-c.level, -c.last), "name": lambda c: (c.display_name.casefold(),),
         "class": lambda c: (c.class_label.casefold(), -c.level), "ilvl": lambda c: (-c.ilvl, -c.level),
         "money": lambda c: (-c.money,), "played": lambda c: (-played(c),)}


def played(c) -> int:
    """Gesamtspielzeit aus /played, sonst die vom Begleit-Addon erfasste."""
    return int(getattr(c, "played_total", 0) or getattr(getattr(c, "stats", None), "seconds", 0) or 0)


def _texts(v) -> list:
    return list(dict.fromkeys(x for x in v if isinstance(x, str) and x)) if isinstance(v, list) else []


def sort_mode(settings) -> str:
    m = settings.get("sort")
    return m if m in dict(SORTS) else "last"


def hidden_keys(settings) -> set:
    return set(_texts(settings.get("hidden")))


def arrange(chars, settings, show_hidden=False) -> list:
    """Charaktere in der gewaehlten Reihenfolge, ohne ausgeblendete. Neue Charaktere stehen bei eigener Reihenfolge am Ende."""
    hidden = hidden_keys(settings)
    out = [c for c in chars if show_hidden or c.key not in hidden]
    mode = sort_mode(settings)
    if mode == "manual":
        rank = {k: i for i, k in enumerate(_texts(settings.get("order")))}
        return sorted(out, key=lambda c: (rank.get(c.key, len(rank)), -c.last))
    return sorted(out, key=_KEYS[mode])


def move(keys, key, target) -> list:
    """Neue Reihenfolge mit `key` an Position `target` (gezaehlt in der Liste ohne `key`)."""
    if key not in keys:
        return list(keys)
    rest = [k for k in keys if k != key]
    target = max(0, min(len(rest), target))
    return rest[:target] + [key] + rest[target:]


def merge_order(shown, old) -> list:
    """Sichtbare Reihenfolge speichern, ohne die Plaetze ausgeblendeter Charaktere zu verlieren (sie haengen am Vorgaenger)."""
    out = list(shown)
    prev = None
    for k in _texts(old):
        if k not in out:
            out.insert(out.index(prev) + 1 if prev in out else 0, k)
        prev = k
    return out


# ---------------------------------------------------------------- Tipps

@dataclass
class Tip:
    id: str
    prio: int
    kind: str               # gear | prof | bags | data | addons
    title: str
    text: str = ""
    tab: str = ""           # Reiter, der dazu passt
    char: str = ""          # Schluessel des Charakters

    @property
    def key(self):
        return self.char + "|" + self.id


def line_of(p) -> int:
    """Berufsnummer; bei unbekannter Nummer ueber den Namen."""
    if p.skill_line in PRIMARY or p.skill_line in SECONDARY:
        return p.skill_line
    return _LINE_BY_NAME.get(p.name.strip().lower(), p.skill_line)


def prof_with(c, line):
    return next((p for p in c.professions if line_of(p) == line), None)


def worn(c) -> list:
    return [g for g in c.gear if g.slot not in COSMETIC and g.ilvl > 0 and not (g.slot == 18 and c.class_file in RELIC_CLASSES)]


def weak_gear(c) -> list:
    """Teile, die deutlich hinter dem Rest oder hinter der eigenen Stufe liegen, schwaechstes zuerst."""
    items = worn(c)
    if len(items) < 5:
        return []
    behind = median(g.ilvl for g in items) - max(4, 0.12 * median(g.ilvl for g in items))
    outgrown = c.level - 5 if c.level < LEVEL_CAP else 0
    return sorted((g for g in items if g.ilvl <= behind or g.ilvl <= outgrown), key=lambda g: (g.ilvl, g.slot))


def empty_slots(c) -> list:
    if not c.gear:
        return []
    have = {g.slot for g in c.gear}
    return [s for s, lv in EMPTY_FROM.items() if s not in have and c.level >= (50 if s == 18 and c.class_file in RELIC_CLASSES else lv)]


def unenchanted(c) -> list:
    """Verzauberbare Plaetze ohne Verzauberung; leer, wenn die Daten keine Verzauberungen kennen (Begleit-Addon vor 1.3.0)."""
    if c.level < ENCHANT_FROM or not any(g.icon or g.ench for g in c.gear):
        return []
    return [g for s in ENCHANT_SLOTS for g in c.gear if g.slot == s and not g.ench]


def _slots(slots) -> str:
    return ", ".join(_(A.SLOT_NAMES[s]) for s in slots)


def _better_tip(c, plan, add) -> bool:
    """Tipp aus der berechneten Ausruestung: nennt das Teil und den Grund. False = die Rechnung ist dazu nicht
    verlaesslich, dann gilt der Tipp nach Gegenstandsstufe."""
    import wfa_gear as G
    ready = sorted((x for x in plan.changes if x.name and x.source != G.CRAFT), key=lambda x: -x.gain)
    if not ready:
        # „nichts Besseres“ gilt nur, wenn alles bekannt war und nichts als zu unklar wegfiel
        return not (plan.unknown or plan.guess or plan.unsure or "nobags" in plan.notes)
    best = ready[0]
    text = G.change_text(best, _(A.SLOT_NAMES[best.slot]))
    reason = G.reason_text(best, plan.profile, 3)
    if reason:
        text += f" ({reason})"
    if len(ready) > 1:
        text += " " + _("und {n} weitere").format(n=len(ready) - 1)
    text = ". ".join([text] + G.loss_lines(plan))
    if c.level < LEVEL_CAP:
        text += " – " + _("Richtwert: Die Gewichte gelten für Stufe 60.")
    elif "heal" in plan.notes or "borrowed" in plan.notes:
        text += " – " + _("Richtwert.")
    add("better", HIGH, "gear", _("Bessere Ausrüstung liegt schon bereit"), text, "gear")
    return True


def _gear_tips(c, chars, add, plan=None):
    known = plan is not None and _better_tip(c, plan, add)
    if not known and c.ilvl_max - c.ilvl >= 0.3:
        # ohne bekannte Spielweise ist offen, ob „stärker“ auch besser ist
        add("better", MEDIUM if plan is not None and plan.guess else HIGH, "gear", _("Bessere Ausrüstung liegt schon bereit"),
            _("In den Taschen liegen stärkere Teile: Gegenstandsstufe {a} → {b} ist sofort möglich.").format(
                a=A._ilvl(c.ilvl), b=A._ilvl(c.ilvl_max)), "bags")
    empty = empty_slots(c)
    if empty:
        add("empty", HIGH, "gear", ngettext("Ein Ausrüstungsplatz ist leer", "{n} Ausrüstungsplätze sind leer", len(empty)).format(n=len(empty)),
            _slots(empty), "char")
    weak = weak_gear(c)
    if weak:
        add("weak", MEDIUM, "gear", _("Diese Teile zuerst ersetzen"),
            ", ".join(f"{_(g.slot_name)} ({g.ilvl})" for g in weak[:4])
            + (" " + _("und {n} weitere").format(n=len(weak) - 4) if len(weak) > 4 else ""), "char")
    bare = unenchanted(c)
    if bare:
        text = _slots(g.slot for g in bare)
        helper = max((x for x in chars if prof_with(x, ENCHANTING)), key=lambda x: prof_with(x, ENCHANTING).rank, default=None)
        if helper is not None:
            text += ". " + _("{name} kann Verzauberkunst ({rank}).").format(name=helper.name, rank=prof_with(helper, ENCHANTING).rank)
        add("enchant", MEDIUM, "gear", ngettext("Ein Teil ist nicht verzaubert", "{n} Teile sind nicht verzaubert", len(bare)).format(n=len(bare)),
            text, "char")


def needs_cloth(c) -> bool:
    """Erste Hilfe liegt weit hinter der Stufe zurueck und kann noch steigen."""
    aid = prof_with(c, FIRST_AID)
    return aid is not None and aid.rank < min(SKILL_CAP, c.level * 5) * 0.4 and aid.rank < aid.max_rank


def _prof_tips(c, chars, add):
    for p in c.professions:
        if not 0 < p.max_rank < SKILL_CAP:
            continue
        if p.rank >= p.max_rank:
            add(f"cap{line_of(p)}", HIGH, "prof", _("{prof}: nächsten Rang lernen").format(prof=p.name),
                _("{rank}/{max} ist erreicht. Ohne den nächsten Rang vom Lehrer steigt der Beruf nicht weiter.").format(
                    rank=p.rank, max=p.max_rank), "addons")
        elif p.max_rank - p.rank <= 10:
            add(f"near{line_of(p)}", LOW, "prof", _("{prof}: bald am Limit").format(prof=p.name),
                _("Noch {n} Punkte bis {max}, dann brauchst du den nächsten Rang.").format(n=p.max_rank - p.rank, max=p.max_rank), "addons")
    main = [p for p in c.professions if p.kind == "primary"]
    if c.professions and len(main) < 2 and c.level >= 10:
        if main:
            text = _("Neben {prof} passt noch ein zweiter Hauptberuf.").format(prof=main[0].name)
            partner = PARTNER.get(line_of(main[0]))
        else:
            text, partner = _("Zwei Hauptberufe sind möglich."), None
        if partner and not any(prof_with(x, partner) for x in chars):
            text += " " + _("{prof} ergänzt ihn gut und fehlt noch auf dem Konto.").format(prof=_(PRIMARY[partner]))
        elif partner:
            text += " " + _("{prof} ergänzt ihn gut.").format(prof=_(PRIMARY[partner]))
        add("freeprof", MEDIUM, "prof", ngettext("Ein Hauptberuf ist noch frei", "{n} Hauptberufe sind noch frei", 2 - len(main)).format(
            n=2 - len(main)), text, "addons")
    if needs_cloth(c):
        aid = prof_with(c, FIRST_AID)
        cloth = amount(c, CLOTH)
        text = _("Erst bei {rank}, das ist wenig für Stufe {level}.").format(rank=aid.rank, level=c.level)
        if cloth:
            text += " " + ngettext("1 Stoff dafür liegt schon in Taschen und Bank.", "{n} Stoffe dafür liegen schon in Taschen und Bank.",
                                   cloth).format(n=_num(cloth))
        add("firstaid", MEDIUM if cloth >= 20 else LOW, "prof", _("Erste Hilfe nachziehen"), text, "addons")


def _num(n) -> str:
    return f"{int(n):,}".replace(",", ".")


def amount(c, ids) -> int:
    ids = set(ids)
    return sum(i.count for box in (c.bags, c.bank) if box for i in box.items if i.item_id in ids)


def _bag_tips(c, chars, add):
    if c.bags is None:
        if c.gear:
            add("nobags", LOW, "data", _("Taschen noch unbekannt"),
                _("Einmal mit {name} einloggen und wieder abmelden, dann erscheinen Taschen und Verzauberungen.").format(name=c.name), "bags")
        return
    free = c.bags.slots - c.bags.used
    if c.bags.slots and (free <= 4 or c.bags.used >= 0.9 * c.bags.slots):
        add("full", HIGH, "bags", _("Taschen fast voll"), ngettext("Nur noch 1 Platz frei.", "Nur noch {n} Plätze frei.", free).format(n=max(0, free)), "bags")
    junk = [i for i in c.bags.items if i.quality == 0]
    if junk:
        n = sum(i.count for i in junk)
        add("junk", LOW, "bags", _("Graue Gegenstände verkaufen"), ngettext("1 Stück liegt in den Taschen.", "{n} Stück liegen in den Taschen.", n).format(
            n=_num(n)), "bags")
    if c.bank is None:
        add("nobank", LOW, "data", _("Bankinhalt noch unbekannt"), _("Im Spiel einmal die Bank öffnen, danach zeigt der Manager den Inhalt."), "bags")
    for label, ids, lines in MATERIALS:
        n = amount(c, ids)
        if n < 20 or any(prof_with(c, ln) for ln in lines) or (TAILORING in lines and needs_cloth(c)):
            continue
        takers = [x for x in chars if x.key != c.key and x.realm == c.realm and x.faction == c.faction and any(prof_with(x, ln) for ln in lines)]
        if takers:
            t = max(takers, key=lambda x: max(p.rank for ln in lines if (p := prof_with(x, ln))))
            p = next(p for ln in lines if (p := prof_with(t, ln)))
            add(f"mats{lines[0]}", MEDIUM, "bags", _("Material für {name}").format(name=t.name),
                _("{n} × {what} liegen ungenutzt hier. {name} kann sie für {prof} brauchen.").format(
                    n=_num(n), what=_(label), name=t.name, prof=p.name), "bags")


def advise(c, chars=(), recs=(), gear=None) -> list:
    """Tipps fuer einen Charakter, wichtigste zuerst. `chars`: alle Charaktere (fuer Hilfe untereinander); `gear`:
    berechnete Ausruestung dieses Charakters (wfa_gear.CharPlan)."""
    out = []

    def add(ident, prio, kind, title, text="", tab=""):
        out.append(Tip(ident, prio, kind, title, text, tab, c.key))
    chars = list(chars) or [c]
    _gear_tips(c, chars, add, gear)
    _prof_tips(c, chars, add)
    _bag_tips(c, chars, add)
    missing = [r for r in recs if not r.installed]
    if missing:
        add("addons", LOW, "addons", ngettext("Ein passendes Addon fehlt", "{n} passende Addons fehlen", len(missing)).format(n=len(missing)),
            ", ".join(r.name for r in missing[:4]) + (" …" if len(missing) > 4 else ""), "addons")
    if not c.played_total and c.stats.sessions:
        add("played", LOW, "data", _("Gesamtspielzeit unbekannt"), _("Im Spiel einmal /played eingeben, dann steht sie in der Statistik."), "stats")
    return sorted(out, key=lambda t: t.prio)


def visible_tips(tips, settings) -> list:
    off = set(_texts(settings.get("tips_off")))
    return [t for t in tips if t.key not in off]


# ---------------------------------------------------------------- Eigene Aufgaben

def todos(settings, key) -> list:
    d = settings.get("todos")
    return _texts(d.get(key)) if isinstance(d, dict) else []


def with_todos(settings, key, items) -> dict:
    """Neues Aufgaben-Verzeichnis zum Speichern; leere Listen verschwinden."""
    d = settings.get("todos")
    d = dict(d) if isinstance(d, dict) else {}
    items = _texts([" ".join(str(x).split())[:200] for x in items])[:MAX_TODOS]
    if items:
        d[key] = items
    else:
        d.pop(key, None)
    return d


# ---------------------------------------------------------------- Auswertungen

def repair_levels(c) -> None:
    """Das Begleit-Addon verpasst manchmal den Aufstieg innerhalb einer Sitzung, zaehlt ihn in der Summe aber mit. Geht die
    Summe genau auf, gehoert die Luecke zwischen zwei Sitzungen zur frueheren; sonst bleibt alles, wie es ist."""
    s = c.sessions                              # neueste zuerst
    if len(s) < 2 or c.stats.sessions != len(s) or any(x.level_from <= 0 for x in s):
        return
    ends = [max(c.level, s[0].level_to)] + [x.level_from for x in s[:-1]]
    if any(e < x.level_to for e, x in zip(ends, s)) or ends[0] - s[-1].level_from != c.stats.levels:
        return
    for e, x in zip(ends, s):
        x.level_to = e


def pace(c, want=5) -> float:
    """Sekunden je Stufe aus den letzten Sitzungen (bis `want` Aufstiege zusammen sind); 0 = zu wenig Daten."""
    sec = levels = 0
    for x in c.sessions:
        sec += x.seconds
        levels += max(0, x.level_to - x.level_from)
        if levels >= want:
            break
    return sec / levels if levels >= 2 and sec >= 1800 else 0.0


def forecast(c):
    """(naechste runde Stufe, Sekunden bei gleichem Tempo) oder None."""
    p = pace(c)
    if not p or not 0 < c.level < LEVEL_CAP:
        return None
    goal = min(LEVEL_CAP, (c.level // 10 + 1) * 10)
    return goal, int(p * (goal - c.level))


def rates(c) -> dict:
    """Quests und verdientes Kupfer je Stunde; leer unter einer Stunde erfasster Zeit."""
    s = c.stats
    if s.seconds < 3600:
        return {}
    h = s.seconds / 3600
    return {"quests": s.quests / h, "money": int(s.money_gained / h)}


def weeks(chars, now=None) -> tuple:
    """Gespielte Sekunden der letzten 7 Tage und der 7 Tage davor."""
    days = [sec for _d, sec in A.playtime_by_day(chars, 14, now)]
    return sum(days[7:]), sum(days[:7])


def professions_overview(chars) -> tuple:
    """([(Berufsnummer, Name, [(Charakter, Beruf), ...])], [fehlende Hauptberufe]); bester Charakter zuerst."""
    have, missing = [], []
    for table in (PRIMARY, SECONDARY):
        for line, name in table.items():
            who = [(c, p) for c in chars if (p := prof_with(c, line))]
            if who:
                have.append((line, _(name), sorted(who, key=lambda x: -x[1].rank)))
            elif table is PRIMARY:
                missing.append(_(name))
    return have, missing


@dataclass
class Found:
    item: object            # BagItem oder GearItem
    char: object            # Character; None = Kontobank
    place: str              # gear | bags | bank | account
    count: int = 1


PLACES = {"gear": N_("Angelegt"), "bags": N_("Taschen"), "bank": N_("Bank"), "account": N_("Kontobank")}


def find_items(chars, banks=(), text="", limit=400) -> list:
    """Alle Gegenstaende des Kontos, deren Name `text` enthaelt; beste Qualitaet zuerst, dann nach Namen."""
    want = (text or "").strip().casefold()
    out = []
    for c in chars:
        for place, items in (("gear", c.gear), ("bags", c.bags.items if c.bags else ()), ("bank", c.bank.items if c.bank else ())):
            out += [Found(i, c, place, getattr(i, "count", 1)) for i in items if want in i.name.casefold()]
    for b in banks:
        out += [Found(i, None, "account", i.count) for i in b.items if want in i.name.casefold()]
    out.sort(key=lambda f: (-f.item.quality, f.item.name.casefold()))
    return out[:limit]


def summary_text(c, reg="eu", tips=()) -> str:
    """Steckbrief zum Kopieren (Klartext)."""
    lines = []
    bits = [b for b in (c.race, c.class_label, c.spec_label) if b]
    lines.append(f"{c.display_name} – " + _("Stufe {level}").format(level=c.level) + (" " + " ".join(bits) if bits else ""))
    if c.guild:
        lines.append(_("Gilde: {guild}").format(guild=c.guild))
    if c.ilvl:
        lines.append(_("Gegenstandsstufe: {ilvl}").format(ilvl=A._ilvl(c.ilvl)))
    if c.professions:
        lines.append(_("Berufe: {text}").format(text=A._prof_text(c)))
    if c.gear:
        lines.append(_("Ausrüstung:"))
        lines += [f"  {_(g.slot_name)}: {g.name}" + (f" ({g.ilvl})" if g.ilvl else "") for g in c.gear]
    lines += [f"- {t.title}: {t.text}" for t in tips]
    url = A.armory_url(c, reg)
    if url:
        lines.append(url)
    return "\n".join(lines)


def ago(ts, now=None) -> str:
    """„heute“, „gestern“, „vor 5 Tagen“ (nach Kalendertagen)."""
    if not ts:
        return ""
    now = time.time() if now is None else now
    try:
        a, b = time.localtime(ts), time.localtime(now)
        n = round((time.mktime((b.tm_year, b.tm_mon, b.tm_mday, 12, 0, 0, 0, 0, -1))
                   - time.mktime((a.tm_year, a.tm_mon, a.tm_mday, 12, 0, 0, 0, 0, -1))) / 86400)
    except (OverflowError, OSError, ValueError):
        return ""
    return _("heute") if n <= 0 else _("gestern") if n == 1 else _("vor {n} Tagen").format(n=n)
