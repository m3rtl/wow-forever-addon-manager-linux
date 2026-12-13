"""WoWInterface als dritte Quelle: Katalog (Ordner -> Datei), gebuendelte Datei-Details, Zuordnung."""
from __future__ import annotations

import contextlib
import json
import os
import re
import threading
import time
import urllib.parse
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone

from wfa_i18n import _
from wfa_base import ApiError, Candidate, CURRENT, FOREVER_RE, NEWER, Remote, UPDATE
from wfa_http import http_json
from wfa_sources import _html_to_text
from wfa_toc import _slug, short_version, toc_meta

# v3 ist der stabile Weg (Fremd-Clients nutzen ihn ebenso); v4 gilt dort als unfertig.
WI_API = "https://api.mmoui.com/v3/game/WOW"
WI_SITE = "https://www.wowinterface.com"
CATALOG_FILE = "wowi-catalog.json"
CATALOG_TTL = 24 * 3600     # Katalog hoechstens einmal am Tag neu laden
CATALOG_MIN = 3600          # der Server erlaubt 1 h Zwischenspeicher: nie oefter als stuendlich holen
FAIL_WAIT = 600             # nach einem Fehlschlag in dieser Sitzung so lange nicht erneut versuchen
DETAIL_BLOCK = 50           # IDs je filedetails-Anfrage
DETAIL_KEEP = 900           # Sekunden, die Details einer Pruefung fuer Einzelabfragen gelten
NOTES_MAX = 20000
ASSIGN_RETRY = 7 * 86400   # erfolglose Ordner fruehestens nach 7 Tagen erneut pruefen


def page_url(uid):
    """Projektseite einer WoWInterface-Datei (die GUI nutzt sie fuer Kontextmenues und Links)."""
    return f"{WI_SITE}/downloads/info{uid}"


_URL_ID = re.compile(r"(?:^|[?&])id=(\d+)")


def parse_wowi(s):
    """`wi:ID`, `wowi:ID` oder WoWInterface-Adresse (…/downloads/info<ID>-Name.html, fileinfo.php?id=) -> ID | None."""
    t = (s or "").strip()
    m = re.fullmatch(r"(?i)(?:wi|wowi):\s*(\d+)", t)
    if m:
        return m.group(1)
    u = urllib.parse.urlparse(t if "://" in t else "https://" + t)
    host = (u.hostname or "").lower()
    if not (host == "wowinterface.com" or host.endswith(".wowinterface.com")):
        return None
    m = re.search(r"/downloads/info[-_]?(\d+)", u.path)
    if m:
        return m.group(1)
    if re.search(r"/(?:downloads/)?(?:fileinfo|download|getfile)\.php$", u.path):
        m = _URL_ID.search(u.query)
        if m:
            return m.group(1)
    return None


def _iso(ms):
    try:
        return datetime.fromtimestamp(int(ms) / 1000, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    except (TypeError, ValueError, OverflowError, OSError):
        return ""


def _int(v):
    try:
        return int(v)
    except (TypeError, ValueError):
        return 0


def is_forever(compat):
    """UICompatibility -> True, wenn der Eintrag fuer WoW: Forever gekennzeichnet ist."""
    for c in compat if isinstance(compat, list) else []:
        if isinstance(c, dict) and ("forever" in str(c.get("name") or "").lower()
                                    or FOREVER_RE.match(str(c.get("version") or ""))):
            return True
    return False


def remote_of(d):
    """filedetails-Eintrag -> Remote. Ident "<ID>:<Version>"; „neuer“ entscheidet das Datum (file_date)."""
    uid = str(d["UID"])
    ver = str(d.get("UIVersion") or "").strip()
    url = d.get("UIDownload")
    url = url if isinstance(url, str) and url.startswith("https://") else None
    name = str(d.get("UIFileName") or "")
    notes = str(d.get("UIChangeLog") or "").strip()[:NOTES_MAX]
    if re.search(r"(?i)<(?:br|p|li|ul|ol|div|h[1-6]|b|i|a)\b", notes):
        notes = _html_to_text(notes)
    return Remote(short_version(ver) or ver or uid, ver or name or uid, "WI", url, f"{uid}:{ver}", name,
                  page_url(uid), file_date=_iso(d.get("UIDate")), notes=notes)


def fetch_details(ids):
    """Gebuendelte Abfrage (<= DETAIL_BLOCK IDs je Anfrage, parallel) -> ({id: Eintrag}, {id: ApiError}).
    Ein Fehler betrifft nur die IDs seines Blocks."""
    ids = list(dict.fromkeys(str(i) for i in ids))
    blocks = [ids[i:i + DETAIL_BLOCK] for i in range(0, len(ids), DETAIL_BLOCK)]
    found, errs = {}, {}

    def one(block):
        data = http_json(f"{WI_API}/filedetails/{','.join(block)}.json")
        if isinstance(data, dict):
            data = [data]
        if not isinstance(data, list):
            raise ApiError(_("Ungültige Antwort (kein JSON)"), "other")
        return [d for d in data if isinstance(d, dict) and d.get("UID") is not None]

    if not blocks:
        return found, errs
    with ThreadPoolExecutor(max_workers=min(3, len(blocks))) as ex:
        futs = [(b, ex.submit(one, b)) for b in blocks]
        for b, f in futs:
            try:
                for d in f.result():
                    found[str(d["UID"])] = d
            except ApiError as e:
                errs.update({i: e for i in b})
    return found, errs


# ---------------------------------------------------------------- Katalog

def _slim(e):
    if not isinstance(e, dict) or e.get("UID") is None:
        return None
    dirs = [str(d) for d in e.get("UIDir") or [] if d]
    if not dirs:
        return None
    return dict(id=str(e["UID"]), name=str(e.get("UIName") or ""), author=str(e.get("UIAuthorName") or ""),
                ver=str(e.get("UIVersion") or ""), date=_int(e.get("UIDate")), dirs=dirs,
                fv=is_forever(e.get("UICompatibility")), dl=_int(e.get("UIDownloadTotal")))


class Catalog:
    """Schlanke Sicht auf die filelist: Suche nach Ordnermenge, ID und Name."""

    def __init__(self, entries):
        self.entries = entries
        self.by_id = {e["id"]: e for e in entries}
        self.by_dir = {}
        for e in entries:
            for d in e["dirs"]:
                self.by_dir.setdefault(d.lower(), []).append(e)

    def suggest(self, folder, local, toc_id=None):
        """Treffer fuer einen installierten Ordner -> [(Eintrag, eindeutig)]. Ein Eintrag passt, wenn alle seine Ordner
        installiert sind. Eindeutig = genau ein Forever-Eintrag (oder die ID steht im TOC und der Eintrag ist Forever)."""
        have = {x.lower() for x in local}
        if toc_id and str(toc_id) in self.by_id:
            e = self.by_id[str(toc_id)]
            return [(e, e["fv"])]
        ms = [e for e in self.by_dir.get(folder.lower(), []) if {d.lower() for d in e["dirs"]} <= have]
        fv = [e for e in ms if e["fv"]]
        rest = [e for e in ms if not e["fv"]]
        if len(fv) == 1:
            return [(fv[0], True)] + [(e, False) for e in rest]
        return [(e, False) for e in fv + rest]

    def search(self, q, limit=15):
        """Forever-Eintraege, deren Name passt (genau vor Teilstueck), meistgeladene zuerst."""
        key = _slug(q)
        if len(key) < 3:
            return []
        exact = [e for e in self.entries if e["fv"] and _slug(e["name"]) == key]
        part = [e for e in self.entries if e["fv"] and key in _slug(e["name"]) and e not in exact]
        part.sort(key=lambda e: -e["dl"])
        return (exact + part)[:limit]


def _read_cache(path):
    try:
        doc = json.loads(path.read_text("utf-8"))
        if isinstance(doc, dict) and isinstance(doc.get("entries"), list) and isinstance(doc.get("fetched"), (int, float)):
            return doc
    except (OSError, ValueError):
        pass
    return None


def load_catalog(cache_dir, now=None, force=False, errors=None):
    """Katalog aus dem Cache-Ordner; laedt hoechstens einmal am Tag (force: fruehestens nach einer Stunde) neu.
    Schlaegt das Laden fehl, gilt ein vorhandener alter Katalog weiter (der Fehler wird dann in `errors` gemeldet,
    damit der Aufrufer die Sperre setzen kann). -> (Catalog, geladen_am)."""
    now = time.time() if now is None else now
    path = cache_dir / CATALOG_FILE
    doc = _read_cache(path)
    age = now - doc["fetched"] if doc else None
    if doc and age >= 0 and age < (CATALOG_MIN if force else CATALOG_TTL):
        return Catalog(doc["entries"]), doc["fetched"]
    try:
        raw = http_json(f"{WI_API}/filelist.json")
        if not isinstance(raw, list):
            raise ApiError(_("Ungültige Antwort (kein JSON)"), "other")
        entries = [s for s in map(_slim, raw) if s]
        if not entries:
            raise ApiError(_("Ungültige Antwort (kein JSON)"), "other")
    except ApiError as e:
        if doc:
            if errors is not None:
                errors.append(e)
            return Catalog(doc["entries"]), doc["fetched"]
        raise
    with contextlib.suppress(OSError):
        cache_dir.mkdir(parents=True, exist_ok=True)
        tmp = path.with_name(path.name + ".tmp")
        tmp.write_text(json.dumps(dict(fetched=now, entries=entries), separators=(",", ":")), "utf-8")
        os.replace(tmp, path)
    return Catalog(entries), now


def candidate_of_entry(e, installed=False):
    return Candidate("WI", e["id"], e["name"] or e["id"], e["author"], "", e["dl"], e["fv"], installed,
                     page_url(e["id"]), updated=_iso(e["date"]))


# ---------------------------------------------------------------- Manager-Teil

class WowiMixin:
    """WoWInterface im Manager: Katalog, Einzelabfragen, Zuordnung, Statusvergleich."""

    def _wi_catalog(self, force=False):
        """Katalog (nur bei Bedarf geladen). Nach einem Fehlschlag wird in dieser Sitzung kurz nicht erneut versucht."""
        st = self.__dict__.setdefault("_wi_state", dict(cat=None, at=0, fail=None, fail_at=0, lock=threading.Lock()))
        with st["lock"]:
            now = time.time()
            if st["cat"] is not None and not force and now - st["at"] < CATALOG_TTL:
                return st["cat"]
            if st["fail"] is not None and now - st["fail_at"] < FAIL_WAIT:
                # Warum: nach einem Fehlschlag kein weiterer Netzversuch; ein Altcache bleibt nutzbar
                if st["cat"] is not None:
                    return st["cat"]
                raise st["fail"]
            errs = []
            try:
                st["cat"], st["at"] = load_catalog(self.paths.cache, now, force, errs)
                st["fail"], st["fail_at"] = (errs[0], now) if errs else (None, 0)
            except ApiError as e:
                st["fail"], st["fail_at"] = e, now
                raise
            return st["cat"]

    def _wi_detail(self, uid):
        """Datei-Details einer ID (kurz zwischengespeichert, von der Pruefung gebuendelt vorgeladen) -> dict | None."""
        pre = self.__dict__.setdefault("_wi_pre", {})
        hit = pre.get(str(uid))
        if hit and time.time() - hit[0] < DETAIL_KEEP:
            if isinstance(hit[1], ApiError):
                raise hit[1]
            return hit[1]
        found, errs = fetch_details([uid])
        if str(uid) in errs:
            raise errs[str(uid)]
        pre[str(uid)] = (time.time(), found.get(str(uid)))
        return found.get(str(uid))

    def _wi_prefetch(self, packages):
        """Details aller WoWInterface-Pakete in gebuendelten Anfragen vorladen (ersetzt die vorigen)."""
        ids = [str(p.meta["wi"]) for p in packages if p.meta.get("wi")]
        pre = self.__dict__["_wi_pre"] = {}
        if not ids:
            return
        found, errs = fetch_details(ids)
        now = time.time()
        for i in dict.fromkeys(ids):
            pre[i] = (now, errs[i] if i in errs else found.get(i))

    def wi_remote(self, uid):
        """Neueste Datei einer WoWInterface-ID -> Remote | None (Datei unbekannt)."""
        d = self._wi_detail(uid)
        return remote_of(d) if d else None

    def wi_candidate(self, uid):
        """Kandidat zu einer ID (Name aus den Datei-Details)."""
        d = self._wi_detail(uid)
        if not d:
            raise ApiError(_("Diese Datei gibt es bei WoWInterface nicht."), "nofile")
        return Candidate("WI", str(uid), str(d.get("UIName") or uid), str(d.get("UIAuthorName") or ""), "",
                         _int(d.get("UIHitCount")), None, str(uid) in self._installed_wi, page_url(uid),
                         updated=_iso(d.get("UIDate")))

    def _wi_status(self, p, rem):
        """Neuer = andere Version UND neueres Datum; gleiche Version mit neuerem Datum (neu hochgeladen) bleibt aktuell."""
        rec = self.cfg["installed"].get(p.key) or {}
        have = rec.get("wi_ident")
        if isinstance(have, str) and ":" in have:
            old = rec.get("wi_date") or ""
            ver = have.split(":", 1)[1]
            if not ver or not rem.ident.split(":", 1)[1]:
                # Warum: ohne UIVersion sind alle Idents gleich ("ID:"); dann entscheidet nur das Datum
                if not (old and rem.file_date) or rem.file_date == old:
                    return CURRENT
                return UPDATE if rem.file_date > old else NEWER
            if have == rem.ident or ver == rem.ident.split(":", 1)[1]:
                return CURRENT
            if old and rem.file_date and rem.file_date <= old:
                return NEWER
            return UPDATE
        return None   # nichts Eigenes installiert: Aufrufer vergleicht die TOC-Version

    def _wi_suggestions(self, pkg, add, verify):
        try:
            cat = self._wi_catalog()
        except ApiError as e:
            self.notes.append(_("WoWInterface: {error}").format(error=e))
            return
        local = self._folders or list(pkg.folders)
        for folder in pkg.folders:
            toc_id = (toc_meta(self.addons_dir / folder).get("x-wowi-id") or "").strip()
            toc_id = toc_id if toc_id.isdigit() else None
            for e, strong in cat.suggest(folder, local, toc_id):
                reason = _("WoWInterface-ID aus TOC") if toc_id else _("Ordnername passt (WoWInterface)")
                add(candidate_of_entry(e, e["id"] in self._installed_wi), reason, bool(toc_id and strong and verify))

    def _auto_assign_wi(self, packages):
        """Lose Ordner, deren TOC eine WoWInterface-ID (X-WoWI-ID) nennt, dieser Datei zuordnen. Kein Katalog:
        nur gebuendelte Datei-Details. Ordnernamen allein genuegen nie (eigene Forks tragen oft denselben Namen)."""
        ign = set(self.cfg["ignored"])
        loose = {p.folders[0] for p in packages if p.meta.get("unassigned") and p.folders
                 and p.key not in ign and ("folder:" + p.folders[0]) not in ign}
        by_id = {}
        for p in packages:
            f = p.folders[0] if p.folders else ""
            if not p.meta.get("unassigned") or p.forever == "nein" or f.lower().startswith("blizzard_"):
                continue
            if p.key in ign or ("folder:" + f) in ign:   # Ignorieren darf durch Zuordnung nie verloren gehen
                continue
            toc_id = (toc_meta(self.addons_dir / f).get("x-wowi-id") or "").strip()
            if not toc_id.isdigit():
                continue
            failed = self.cfg["assign_failed"].get("wi:" + f)
            if isinstance(failed, (int, float)) and time.time() - failed < ASSIGN_RETRY:
                continue
            by_id.setdefault(toc_id, []).append(f)
        if not by_id:
            return False
        found, errs = fetch_details(list(by_id))
        by_low = {x.lower(): x for x in self._folders}
        owned = {f.lower() for p in packages if not p.meta.get("unassigned") for f in p.folders}
        changed = False
        for uid, names in by_id.items():
            if uid in errs:
                self.notes.append(_("WoWInterface: {error}").format(error=errs[uid]))
                continue   # Netzfehler zaehlen nicht als Misserfolg
            d = found.get(uid)
            ok = d is not None
            if ok:
                # filedetails nennt meist KEIN UIDir; dann gilt nur die TOC-Angabe und der Schutz vor fremden
                # Ordnern liegt im Installationsweg (_build_plan). Kommt UIDir doch, wird hier schon abgelehnt.
                extra = [str(x) for x in (d.get("UIDir") or []) if x]
                if any(x.lower() in owned or (x.lower() in by_low and ("folder:" + by_low[x.lower()]) in ign) for x in extra):
                    ok = False
                names = names + [by_low[x.lower()] for x in extra
                                 if by_low.get(x.lower()) in loose and by_low[x.lower()] not in names]
            if ok:
                name = str(d.get("UIName") or uid)
                self.assign_folders(names, name, wi=uid)
                self.log(_("Automatisch zugeordnet: {folder} → {name} (WoWInterface {ident})").format(
                    folder=names[0], name=name, ident=uid))
                changed = True
            else:
                with self.cfg.lock:
                    for f in names:
                        self.cfg["assign_failed"]["wi:" + f] = int(time.time())
        with self.cfg.lock, contextlib.suppress(OSError):
            self.cfg.save()
        return changed

    def _wi_search(self, text):
        """Forever-Dateien bei WoWInterface nach Name -> [Candidate] (laedt bei Bedarf den Katalog)."""
        return [candidate_of_entry(e, e["id"] in self._installed_wi) for e in self._wi_catalog().search(text)]

