"""Zweite Quellen: offizielle Veroeffentlichungen der Autoren auf GitHub und WoWInterface.

Ohne CurseForge-Schluessel kommen Addons ueber die Zuordnung in assets/altsources.json (CurseForge-ID -> Quelle, je mit
Beleg, dass es dasselbe Addon ist). Ein Addon behaelt dabei dieselbe Paket-Kennung wie mit Schluessel, damit ein spaeter
hinterlegter Schluessel nichts doppelt anlegt. GitHub-Downloads kommen ohne API aus (Weiterleitung "latest" und
release.json), weil ohne Anmeldung nur 60 API-Anfragen je Stunde erlaubt sind.
"""
from __future__ import annotations

import functools
import json
import re
import time
import urllib.parse

from wfa_i18n import _
from wfa_base import ApiError, Candidate, CATALOG, DL_ATTEMPTS, DL_BACKOFF, FOREVER_IFACE, Remote
from wfa_files import asset_path
from wfa_http import _open, http_json
from wfa_sources import channel_types, gh_latest
from wfa_toc import short_version

GH_SITE = "https://github.com"


@functools.lru_cache(maxsize=1)
def load():
    """-> dict(addons={CF-ID: Eintrag}, replacements={CF-ID: CF-ID}). Eine fehlende Datei gilt als leer."""
    try:
        doc = json.loads(asset_path("altsources.json").read_text("utf-8"))
        addons = {int(k): dict(v, cf=int(k)) for k, v in doc["addons"].items()}
        repl = {int(k): int(v["cf"]) for k, v in doc.get("replacements", {}).items()}
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return dict(addons={}, replacements={})
    return dict(addons=addons, replacements=repl)


def entries():
    return load()["addons"]


def entry(cid):
    """Eintrag zu einer CurseForge-ID oder None."""
    return entries().get(int(cid)) if cid else None


def target(e):
    """Eintrag, der e tatsaechlich liefert (ein Datenpaket kommt im Download seines Hauptaddons mit)."""
    return entries().get(e["included_in"], e) if e and e.get("included_in") else e


def replacement(cid):
    """Eintrag eines gleichwertigen Addons fuer ein Addon, das es nur bei CurseForge gibt, oder None."""
    other = load()["replacements"].get(int(cid))
    return entry(other) if other else None


def by_repo(repo):
    low = str(repo or "").lower()
    return next((e for e in entries().values() if str(e.get("source", "")).lower() == "gh:" + low), None)


def by_folder(folder):
    """Eintrag, dessen Download diesen Ordner mitbringt (Abhaengigkeiten aus der TOC); Hauptordner zuerst."""
    low = folder.lower()
    for e in entries().values():
        if not e.get("included_in") and str(e.get("vfolder", "")).lower() == low:
            return e
    return next((e for e in entries().values()
                 if not e.get("included_in") and low in (f.lower() for f in e.get("folders") or [])), None)


def meta_of(e):
    """Paket-Angaben, ueber die Pruefung und Update die Quelle finden."""
    kind, ident = e["source"].split(":", 1)
    out = {kind: ident}
    if e.get("tag_prefix"):
        out["tag_prefix"] = e["tag_prefix"]
    return out


def page_of(e):
    kind, ident = e["source"].split(":", 1)
    return f"{GH_SITE}/{ident}/releases" if kind == "gh" else f"https://www.wowinterface.com/downloads/info{ident}"


def cf_page(cid):
    return f"https://www.curseforge.com/projects/{int(cid)}"


# ---------------------------------------------------------------- GitHub ohne API

def _retry(fn):
    """Kurze Netzaussetzer duerfen eine Installation nicht scheitern lassen (Rate-Limits: kein neuer Versuch)."""
    for attempt in range(1, DL_ATTEMPTS + 1):
        try:
            return fn()
        except ApiError as e:
            if attempt == DL_ATTEMPTS or not e.transient or e.kind == "rate":
                raise
            time.sleep(DL_BACKOFF[min(attempt, len(DL_BACKOFF)) - 1])


def _final_url(url):
    with _open(url) as r:
        return r.geturl()


def latest_tag(repo):
    """Tag der neuesten Veroeffentlichung aus der Weiterleitung von /releases/latest, oder None."""
    try:
        final = _retry(lambda: _final_url(f"{GH_SITE}/{repo}/releases/latest"))
    except ApiError as e:
        if e.kind == "http" and e.code == 404:
            return None
        raise
    m = re.search(r"/releases/tag/([^?#]+)$", final)
    return urllib.parse.unquote(m.group(1)) if m else None


def asset_url(repo, tag, name):
    return f"{GH_SITE}/{repo}/releases/download/{urllib.parse.quote(tag, safe='/+')}/{urllib.parse.quote(name)}"


def pick_release(doc):
    """release.json (BigWigs-Packager) -> Dateiname der Forever-Ausgabe, ohne nolib bevorzugt."""
    hits = []
    for r in doc.get("releases", []) if isinstance(doc, dict) else []:
        meta = r.get("metadata") or []
        if r.get("filename") and any(str(m.get("flavor")).lower() == "forever" or m.get("interface") in FOREVER_IFACE
                                     for m in meta):
            hits.append(r)
    hits.sort(key=lambda r: bool(r.get("nolib")))
    return hits[0]["filename"] if hits else None


def web_latest(repo, e):
    """Neueste Veroeffentlichung eines Repos ohne API -> Remote | None. e: Eintrag mit `asset` (Dateiname mit {tag} oder
    {version} = Tag ohne fuehrendes v) fuer Repos ohne release.json."""
    tag = latest_tag(repo)
    prefix = (e or {}).get("tag_prefix") or ""
    if not tag or not tag.startswith(prefix):
        return None
    name = None
    try:
        name = pick_release(_retry(lambda: http_json(asset_url(repo, tag, "release.json"))))
    except ApiError as err:
        if not (err.kind == "http" and err.code == 404):
            raise
    if not name and (e or {}).get("asset"):
        name = e["asset"].replace("{tag}", tag).replace("{version}", tag[len(prefix):].lstrip("v"))
    if not name:
        return None
    return Remote(short_version(tag[len(prefix):]), tag, "GH", asset_url(repo, tag, name), tag, name,
                  f"{GH_SITE}/{repo}/releases/tag/{urllib.parse.quote(tag, safe='/+')}")


def gh_remote(repo, meta, allowed):
    """Wie wfa_sources.gh_latest, fuer zugeordnete Repos aber ohne API (nur Beta/Alpha braucht die Liste)."""
    e = by_repo(repo)
    if channel_types(allowed) == {1}:
        if e:
            return web_latest(repo, e)
        try:
            return gh_latest(repo, meta, allowed)
        except ApiError as err:
            if err.kind != "rate":
                raise
            rem = web_latest(repo, meta)
            if rem is None:
                raise
            return rem
    try:
        return gh_latest(repo, meta, allowed)
    except ApiError as err:
        if err.kind != "rate" or not e:
            raise
        return web_latest(repo, e)


# ---------------------------------------------------------------- Manager-Teil

class AltMixin:
    """Installieren, Suchen und Zuordnen ueber die zweiten Quellen, solange kein gueltiger Schluessel da ist."""

    def use_alt(self):
        return not self.api_key or self._key_invalid

    def alt_entry(self, cid):
        return entry(cid) if self.use_alt() else None

    def alt_missing_error(self, cid, name=""):
        rep = replacement(cid)
        if rep:
            return ApiError(_("„{name}“ gibt es nur bei CurseForge. Gleichwertig und ohne Schlüssel: {other}.").format(
                name=name or cid, other=rep["name"]), "nokey")
        return ApiError(_("„{name}“ gibt es nur bei CurseForge. Bitte dort im Browser laden.").format(name=name or cid),
                        "nokey")

    def alt_key(self, cid):
        """Paket-Kennung wie mit Schluessel: Katalog- bzw. gemerkte Kennung, sonst cf-ID. -> (key, meta)"""
        for spec in self._specs():
            if self._spec_cf_id(spec) == cid:
                return spec["key"], {k: spec.get(k) for k in ("vfolder", "gh", "tag_prefix", "wi") if spec.get(k)}
        return f"cf-{cid}", {}

    def plan_alt(self, cid, name, channel=None):
        e = entry(cid)
        if not e:
            raise self.alt_missing_error(cid, name)
        e = target(e)
        key, meta = self.alt_key(e["cf"])
        meta = {**meta, **meta_of(e), "cf": e["cf"]}
        if e.get("vfolder"):
            meta["vfolder"] = e["vfolder"]
        allowed = channel_types(channel) if channel else self.allowed_types(key)
        if "wi" in meta_of(e):
            meta.pop("gh", None)
            rem = self.wi_remote(meta["wi"])
        else:
            meta.pop("wi", None)
            rem = gh_remote(meta["gh"], meta, allowed)
        if not rem:
            raise ApiError(_("{name}: keine Forever-Version bei der Quelle des Autors gefunden.").format(name=e["name"]),
                           "nofile")
        return self._plan_remote(rem, key, e["name"], meta, e["cf"], save_package=key not in {c["key"] for c in CATALOG},
                                 channel=channel)

    def alt_candidate(self, e):
        return Candidate("CF", e["cf"], e["name"], e.get("author", ""), _(e["why"]) if e.get("why") else "", 0, True,
                         e["cf"] in self._installed_ids, page_of(e))

    def alt_search(self, q=""):
        """Alle Addons mit zweiter Quelle, deren Name oder Beschreibung passt."""
        q = (q or "").strip().lower()
        out = []
        for e in sorted(entries().values(), key=lambda e: e["name"].lower()):
            if e.get("included_in"):
                continue
            c = self.alt_candidate(e)
            if not q or q in c.name.lower() or q in c.summary.lower() or q in c.author.lower():
                out.append(c)
        return out

    def alt_add_included(self):
        """Mitgelieferte Datenpakete (z. B. QuestieDB in Questie) gelten als installiert, wenn ihre Ordner da sind."""
        have = {f.lower() for f in self._all_folders}
        for e in entries().values():
            if e.get("included_in") and e.get("folders") and all(f.lower() in have for f in e["folders"]):
                self._installed_ids.add(e["cf"])
