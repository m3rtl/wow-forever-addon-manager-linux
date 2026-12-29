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
from wfa_http import _open, github_token, http_json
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


def source_entry(source, meta):
    """Zugeordneter Eintrag, aus dessen Quelle ein Download kommt (source "GH"/"WI"), sonst None."""
    if source == "GH" and meta.get("gh"):
        return by_repo(meta["gh"])
    if source == "WI" and meta.get("wi"):
        want = f"wi:{meta['wi']}"
        return next((e for e in entries().values() if e.get("source") == want), None)
    return None


# ---------------------------------------------------------------- Identitaet

def toc_project_ids(texts):
    return {int(m) for t in texts for m in re.findall(r"(?im)^##\s*X-Curse-Project-ID\s*:\s*(\d+)", t)}


def expected_folders(e):
    """Ordner, die der Download eines Eintrags mitbringen darf (samt mitgelieferter Datenpakete)."""
    out = set(e.get("folders") or [])
    for other in entries().values():
        if other.get("included_in") == e.get("cf"):
            out.update(other.get("folders") or [])
    return out


def check_identity(e, tocs, known=()):
    """Ist das Heruntergeladene das zugeordnete Addon? Ein uebernommenes oder umbenanntes Repo darf keine fremden
    Ordner ersetzen. tocs: {Ordnername: [TOC-Texte]}; known: Ordner, die schon zu diesem Paket gehoeren.
    -> (Grund der Ablehnung oder "", neue Zusatzordner desselben Addons, die eine Rueckfrage brauchen)."""
    main = e.get("vfolder") or ""
    if main not in tocs:
        return _("der Hauptordner „{folder}“ fehlt").format(folder=main), []
    proof = e.get("proof") or {}
    want = int(proof.get("toc_id") or e["cf"])
    ids = toc_project_ids(tocs[main])
    if not ids:   # manche Pakete (DBM) tragen die ID nur in ihren Nebenordnern
        ids = toc_project_ids(t for f in e.get("folders") or [] for t in tocs.get(f, []))
    # Ohne TOC-Beleg (README) darf die Angabe fehlen, aber nicht widersprechen
    if want not in ids and (ids or proof.get("kind") == "toc"):
        return _("die Projekt-ID in der Addon-Datei stimmt nicht"), []
    exact = expected_folders(e) | set(known)
    have = {f.lower() for f in exact}
    foreign = {f.lower() for o in entries().values() if o.get("cf") != e.get("cf") for f in o.get("folders") or []}
    stem = re.split(r"[-_ .]", main)[0].lower()
    extra = []
    for f in sorted(tocs, key=str.lower):
        low = f.lower()
        if low in have:
            if f not in exact:   # andere Schreibweise legt unter Linux einen zweiten Ordner an
                extra.append(f)
            continue
        if len(stem) < 3 or not low.startswith(stem) or low in foreign:
            return _("er enthält den fremden Ordner „{folder}“").format(folder=f), []
        extra.append(f)
    return "", extra


def _owner_of(url):
    m = re.match(r"https://github\.com/([^/]+)/", str(url or ""))
    return m.group(1) if m else None


def check_owner(repo, url):
    """Einer Weiterleitung auf ein anderes GitHub-Konto wird nicht stumm gefolgt."""
    owner = _owner_of(url)
    if owner and owner.lower() != repo.split("/")[0].lower():
        raise ApiError(_("Die Download-Quelle {repo} wurde an das GitHub-Konto „{owner}“ weitergeleitet. Aus "
                         "Sicherheitsgründen wurde nichts geändert.").format(repo=repo, owner=owner), "identity")


def release_info(repo, tag):
    """Aenderungstext und Datum einer Veroeffentlichung (ein API-Aufruf) -> (Text, Datum)."""
    r = http_json(f"https://api.github.com/repos/{repo}/releases/tags/{urllib.parse.quote(tag, safe='')}")
    r = r if isinstance(r, dict) else {}
    return str(r.get("body") or "").strip(), str(r.get("published_at") or "")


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
    check_owner(repo, final)
    m = re.search(r"/releases/tag/([^?#]+)$", final)
    return urllib.parse.unquote(m.group(1)) if m else None


def asset_url(repo, tag, name):
    return f"{GH_SITE}/{repo}/releases/download/{urllib.parse.quote(tag, safe='/+')}/{urllib.parse.quote(name)}"


def pick_release(doc, regex=None):
    """release.json (BigWigs-Packager) -> Dateiname der Forever-Ausgabe, ohne nolib bevorzugt."""
    hits = []
    for r in doc.get("releases", []) if isinstance(doc, dict) else []:
        meta = r.get("metadata") or []
        if r.get("filename") and (not regex or re.search(regex, r["filename"])) and any(str(m.get("flavor")).lower() == "forever" or m.get("interface") in FOREVER_IFACE
                                     for m in meta):
            hits.append(r)
    hits.sort(key=lambda r: bool(r.get("nolib")))
    return hits[0]["filename"] if hits else None


def web_latest(repo, e):
    """Neueste Veroeffentlichung eines Repos ohne API -> Remote | None. e: Eintrag mit `asset` (Dateiname mit {tag} oder
    {version} = Tag ohne fuehrendes v) fuer Repos ohne release.json."""
    tag = latest_tag(repo)
    prefix = (e or {}).get("tag_prefix") or ""
    regex = (e or {}).get("asset_regex")
    if not tag or not tag.startswith(prefix):
        return None
    name = None
    try:
        name = pick_release(_retry(lambda: http_json(asset_url(repo, tag, "release.json"))), regex)
    except ApiError as err:
        if not (err.kind == "http" and err.code == 404):
            raise
    if not name and (e or {}).get("asset"):
        name = e["asset"].replace("{tag}", tag).replace("{version}", tag[len(prefix):].lstrip("v"))
        if regex and not re.search(regex, name):
            name = None
    if not name:
        return None
    return Remote(short_version(tag[len(prefix):]), tag, "GH", asset_url(repo, tag, name), tag, name,
                  f"{GH_SITE}/{repo}/releases/tag/{urllib.parse.quote(tag, safe='/+')}")


def gh_remote(repo, meta, allowed, prefer_api=False):
    """Wie wfa_sources.gh_latest. prefer_api: Wer schon bisher ueber die API kam, bleibt dabei (Datum, Aenderungstext);
    sonst gehen zugeordnete Repos ohne API, und nur Beta/Alpha braucht die Liste."""
    e = by_repo(repo)
    own = {k: meta[k] for k in ("tag_prefix", "asset_regex") if meta.get(k)}
    web = {**(e or {}), **own}
    stable = channel_types(allowed) == {1}
    if e and stable and not prefer_api:
        return web_latest(repo, web)
    try:
        rem = gh_latest(repo, {**web, **meta}, allowed)
    except ApiError as err:
        if not (err.kind == "rate" or err.transient) or not (e or stable):
            raise
        rem = web_latest(repo, web)
        if rem is None:
            raise
        return rem
    if rem is None and e and stable:   # release.json/Dateiname der Zuordnung kennt mehr als die Namenssuche
        return web_latest(repo, web)
    return rem


# ---------------------------------------------------------------- Manager-Teil

class AltMixin:
    """Installieren, Suchen und Zuordnen ueber die zweiten Quellen, solange kein gueltiger Schluessel da ist."""

    def use_alt(self):
        return not self.api_key or self._key_invalid

    def gh_prefer_api(self, repo):
        """Token oder Schluessel vorhanden, oder das Repo lief schon vor der Zuordnung ueber die API (Katalog, selbst
        angelegtes Paket)? Sonst werden die 60 Anfragen je Stunde ohne Anmeldung geschont."""
        if github_token() or self.api_key:
            return True
        low = str(repo).lower()
        own = [s for s in self.cfg["packages"].values() if not s.get("cf")]
        return any(str(s.get("gh") or "").lower() == low for s in [*CATALOG, *own])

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
            rem = gh_remote(meta["gh"], meta, allowed, self.gh_prefer_api(meta["gh"]))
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
