"""Hilfen fuer festgehaltene/ausgelassene Versionen."""
from __future__ import annotations

import re
import time

from wfa_i18n import _
from wfa_toc import display_version

def _pin_record(mode, rem):
    pin = dict(mode=mode, since=time.strftime("%Y-%m-%dT%H:%M:%S"),
               ref=dict(ident=rem.ident, file_date=rem.file_date, display=rem.display, version=rem.version))
    source = getattr(rem, "source", None)   # beim Zuruecksetzen aus dem Verlauf unbekannt
    if source:
        pin["source"] = source
    return pin


def pin_text(pin):
    if not pin:
        return ""
    ref = pin.get("ref") or {}
    ver = display_version(ref.get("version")) or ref.get("display") or "?"
    since = (pin.get("since") or "?")[:10]
    if pin["mode"] == "hold":
        return _("Auf Version {version} festgehalten (seit {since}); Updates werden nicht angeboten.").format(version=ver, since=since)
    return _("Ausgelassen bis eine Version neuer als {version} erscheint (seit {since}).").format(version=ver, since=since)


def _ref_source(ref):
    """Pins ohne Quellenangabe verraten sie ueber die Form der Kennung."""
    ident = ref.get("ident")
    if isinstance(ident, int):
        return "CF"
    if isinstance(ident, str):
        return "WI" if re.match(r"\d+:", ident) else "GH"
    return None


def _version_newer(rem, ref):
    """Vergleich ueber die Versionsnummer. Nicht vergleichbar zaehlt als neuer: lieber einmal zu viel anbieten."""
    nums = []
    for text in (rem.version or rem.display, ref.get("version") or ref.get("display")):
        m = re.search(r"\d+(?:\.\d+)*", str(text or ""))
        if not m:
            return True
        nums.append([int(x) for x in m.group().split(".")])
    new, old = nums
    # "3.1" gegen "20261201" sind verschiedene Zaehlweisen
    if (len(new) == 1) != (len(old) == 1) or (new[0] >= 1000) != (old[0] >= 1000):
        return True
    width = max(len(new), len(old))
    return new + [0] * (width - len(new)) > old + [0] * (width - len(old))


def _remote_newer(rem, ref, source=None):
    """Ist `rem` neuer als die Referenz eines Pins? Bei gleicher Quelle ueber Datum bzw. Datei-ID, nach einem
    Quellenwechsel ueber die Versionsnummer."""
    if not isinstance(ref, dict) or rem.ident == ref.get("ident"):
        return not isinstance(ref, dict)
    source = source or _ref_source(ref)
    if source and source != rem.source:   # Quelle gewechselt: Datum und Kennung sagen nichts mehr
        return _version_newer(rem, ref)
    if rem.file_date and ref.get("file_date"):
        return rem.file_date > ref["file_date"]
    if isinstance(rem.ident, int) and isinstance(ref.get("ident"), int):
        return rem.ident > ref["ident"]
    return not isinstance(rem.ident, int) and not isinstance(ref.get("ident"), int)   # z. B. GitHub-Tags: ungleich = neuer
