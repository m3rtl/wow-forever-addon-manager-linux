"""API-Stand aus Blizzards Oberflaechen-Code (Gethe/wow-ui-source): was sich zwischen zwei Spielstaenden fuer Addons
aendert. GUI-frei. Geladen werden nur die Dateien, die sich unterscheiden, nie das ganze Repo."""
from __future__ import annotations

import json
import os
import re
import tempfile
import time
import urllib.parse
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import wfa_http
from wfa_base import ApiError
from wfa_i18n import _

REPO = "Gethe/wow-ui-source"
LIVE, PTR = "forever", "forever_ptr"
ROOT = "Interface/AddOns/"
DOCS = ROOT + "Blizzard_APIDocumentationGenerated/"
FORMAT = 4                  # erhoehen, wenn sich der Inhalt des Zwischenspeichers aendert
REFS_AGE = 6 * 3600         # so lange gelten die Zweigstaende ohne neue Abfrage
PARALLEL = 8
# Forever ist der Spieltyp "camelot" aus der Familie "mainline"
GAME_TYPES = frozenset({"camelot", "mainline"})

# ---------------------------------------------------------------- Lua-Zerlegung

_TOKEN = re.compile(r"""
   (?P<ws>\s+)
 | (?P<lc>--\[(?P<lq>=*)\[.*?(?:\](?P=lq)\]|\Z))
 | (?P<c>--[^\n]*)
 | (?P<n>[A-Za-z_\x80-\uffff][\w\x80-\uffff]*)
 | (?P<s>"(?:\\.|[^"\\\n])*"?|'(?:\\.|[^'\\\n])*'?)
 | (?P<ls>\[(?P<sq>=*)\[.*?(?:\](?P=sq)\]|\Z))
 | (?P<d>0[xX][0-9A-Fa-f]+|\d+(?:\.\d*)?(?:[eE][+-]?\d+)?|\.\d+(?:[eE][+-]?\d+)?)
 | (?P<o>\.\.\.|\.\.|==|~=|<=|>=|.)
""", re.S | re.X)

KEYWORDS = frozenset("and break do else elseif end false for function goto if in local nil not or repeat return then "
                     "true until while".split())


def tokenize(text):
    """-> Liste (Art, Wert, Zeile). Art: n Name, k Schluesselwort, s Zeichenkette (ohne Anfuehrungszeichen), d Zahl,
    o Zeichen. Kommentare fallen weg."""
    out = []
    line = 1
    for m in _TOKEN.finditer(text):
        kind = m.lastgroup
        if kind in ("lq", "sq"):
            kind = "lc" if m.group("lc") is not None else "ls"
        v = m.group()
        if kind == "n":
            out.append(("k" if v in KEYWORDS else "n", v, line))
        elif kind == "o":
            out.append(("o", v, line))
        elif kind == "s":
            out.append(("s", v[1:-1] if len(v) > 1 and v[-1] == v[0] else v[1:], line))
        elif kind == "d":
            out.append(("d", v, line))
        elif kind == "ls":
            n = len(m.group("sq")) + 2
            out.append(("s", v[n:-n], line))
        if kind in ("ws", "lc", "ls", "s"):
            line += v.count("\n")
    return out


_COMMENTS = re.compile(r"--\[(=*)\[.*?\]\1\]|--[^\n]*", re.S)


def strip_comments(text):
    return _COMMENTS.sub("", text)


# ---------------------------------------------------------------- Dokumentationsdateien (Lua-Tabellen)

def _table(toks, i):
    """Liest ab toks[i] == '{' eine Tabelle. -> (dict oder list, naechste Position)."""
    keys, items = {}, []
    i += 1
    n = len(toks)
    while i < n:
        kind, v, _l = toks[i]
        if kind == "o" and v == "}":
            return (keys or items), i + 1
        if kind == "o" and v in (",", ";"):
            i += 1
            continue
        if kind == "n" and i + 1 < n and toks[i + 1][1] == "=":
            val, i = _value(toks, i + 2)
            keys[v] = val
        else:
            val, i = _value(toks, i)
            items.append(val)
    return (keys or items), i


def _value(toks, i):
    kind, v, _l = toks[i]
    if v == "{" and kind == "o":
        val, i = _table(toks, i)
    elif kind == "s":
        val, i = v, i + 1
    elif v in ("true", "false"):
        val, i = v == "true", i + 1
    else:
        val, i = v, i + 1
    # Ausdruecke wie "A + 1" oder "Enum.X.Y" nur ueberlesen
    while i < len(toks) and not (toks[i][0] == "o" and toks[i][1] in (",", ";", "}")):
        if toks[i][1] == "{":
            _x, i = _table(toks, i)
        else:
            i += 1
    return val, i


def parse_doc(text):
    """Blizzard_APIDocumentationGenerated-Datei -> dict (leer, wenn keine Tabelle gefunden)."""
    toks = tokenize(text)
    for i, t in enumerate(toks):
        if t[1] == "{" and t[0] == "o":
            val, _i = _table(toks, i)
            return val if isinstance(val, dict) else {}
    return {}


_RESTRICT = re.compile(r"^(HasRestrictions|SecretWhen\w+|SecretReturns\w*|Requires\w+|SecretPayloads\w*|Protected\w*)$")
_OPEN = (None, "All")


def _list(v):
    return v if isinstance(v, list) else []


def doc_entries(docs):
    """Alle Funktionen, Ereignisse und Aufzaehlungen aus geparsten Dokumentationen."""
    funcs, events, enums = {}, {}, {}
    for d in docs:
        if d.get("Type") == "ScriptObject":   # Methoden von Spielobjekten lassen sich nicht sicher zuordnen
            continue
        ns = d.get("Namespace")
        for f in _list(d.get("Functions")):
            if not isinstance(f, dict) or not f.get("Name"):
                continue
            own = f.get("Namespace", ns)     # einzelne Eintraege sind trotz Namensraum global ("")
            name = f"{own}.{f['Name']}" if own else f["Name"]
            args = [a for a in _list(f.get("Arguments")) if isinstance(a, dict)]
            need = 0
            for k, a in enumerate(args):
                if a.get("Nilable") is False and "Default" not in a:
                    need = k + 1
            funcs[name] = {"open": f.get("Environment", d.get("Environment")) in _OPEN, "need": need,
                           "args": [[a.get("Name", "?"), a.get("Type", "?")] for a in args],
                           "flags": sorted(k for k, v in f.items() if _RESTRICT.match(k) and v not in (False, None))}
        for e in _list(d.get("Events")):
            if isinstance(e, dict) and e.get("LiteralName"):
                events[e["LiteralName"]] = True
        for t in _list(d.get("Tables")):
            if isinstance(t, dict) and t.get("Type") == "Enumeration" and t.get("Name"):
                enums[t["Name"]] = [x.get("Name") for x in _list(t.get("Fields")) if isinstance(x, dict)]
    return funcs, events, enums


# ---------------------------------------------------------------- Definitionen im Blizzard-Code

_DEF_FUNC = re.compile(r"^function\s+([A-Za-z_]\w*(?:\.[A-Za-z_]\w*)*)\s*\(", re.M)
_DEF_SET = re.compile(r"^(?:_G\.)?([A-Za-z_]\w*(?:\.[A-Za-z_]\w*)?)[ \t]*=(?!=)[ \t]*(.*?)[ \t]*;?[ \t]*$", re.M)
_DEF_FUNC_IN = re.compile(r"^[ \t]*function\s+([A-Za-z_]\w*(?:\.[A-Za-z_]\w*)*)\s*\(", re.M)
_DEF_SET_IN = re.compile(r"^[ \t]*(?:_G\.)?([A-Za-z_]\w*(?:\.[A-Za-z_]\w*)?)[ \t]*=(?!=)[ \t]*(.*?)[ \t]*;?[ \t]*$", re.M)
_XML_COMMENT = re.compile(r"<!--.*?-->", re.S)
_XML_NAMED = re.compile(r'<(\w+)\b([^<>]*?\bname="([A-Za-z_]\w*)"[^<>]*)>')
_NOT_FRAMES = frozenset("Texture FontString Font Animation AnimationGroup Binding Attribute KeyValue".split())
_PLAIN = re.compile(r"^[A-Za-z_]\w*\.[A-Za-z_]\w*$")
_CALL_BARE = re.compile(r"(?<![\w.:])(C_\w+\.\w+|[A-Z]\w{2,})[ \t]*\(")
_WORD_BARE = re.compile(r"(?<![\w.:])(?:C_\w+\.\w+|[A-Z]\w{2,})")


def lua_defs(text, indented=False):
    """-> {Name: Zuweisungstext ('' bei function)} der globalen Definitionen. indented: auch eingerueckte Zeilen
    (Ersatzdateien von Blizzard definieren in do-Bloecken)."""
    out = {}
    local = set(re.findall(r"^\s*local\s+(?:function\s+)?([A-Za-z_]\w*)", text, re.M))
    for m in (_DEF_FUNC_IN if indented else _DEF_FUNC).finditer(text):
        out[m.group(1)] = ""
    for m in (_DEF_SET_IN if indented else _DEF_SET).finditer(text):
        out[m.group(1)] = m.group(2)
    return {k: v for k, v in out.items() if k.split(".")[0] not in local and k not in ("self", "_")}


def xml_defs(text):
    """-> (benannte Fenster, Vorlagen) einer XML-Datei."""
    frames, templates = set(), set()
    for tag, attrs, name in _XML_NAMED.findall(_XML_COMMENT.sub("", text)):
        if 'virtual="true"' in attrs:
            templates.add(name)
        elif tag not in _NOT_FRAMES:
            frames.add(name)
    return frames, templates


# ---------------------------------------------------------------- Vergleich zweier Staende

def _addon_of(path):
    return path[len(ROOT):].split("/")[0]


def _is_code(path):
    return path.startswith(ROOT) and path.lower().endswith((".lua", ".xml"))


def _read_all(src, ref, paths):
    paths = list(paths)
    with ThreadPoolExecutor(max_workers=getattr(src, "parallel", PARALLEL)) as ex:
        return dict(zip(paths, ex.map(lambda p: src.read(ref, p), paths)))


def _loaded(src, ref, tree, folder, game_types):
    """-> Dateien einer Blizzard-Ersatzbibliothek, die dieser Spieltyp laedt."""
    import wfa_patchscan
    prefix = ROOT + folder + "/"
    out = set()
    for toc in (p for p in tree if p.startswith(prefix) and p.lower().endswith(".toc") and p.count("/") == 3):
        for rel in wfa_patchscan.toc_lines(src.read(ref, toc), game_types):
            out.add((prefix + rel).lower())
    return [p for p in tree if p.lower() in out]


def _fallbacks(src, ref, tree, game_types):
    """Namen, die Blizzard nur noch als Uebergangsloesung bereitstellt. -> {alter Name: Ersatz oder ''}"""
    out = {}
    folders = {_addon_of(p) for p in tree if p.startswith(ROOT) and "deprecat" in _addon_of(p).lower()}
    for folder in sorted(folders):
        for path, text in _read_all(src, ref, _loaded(src, ref, tree, folder, game_types)).items():
            if not path.lower().endswith(".lua"):
                continue
            for name, rhs in lua_defs(strip_comments(text), indented=True).items():
                if name[:2] == "C_" or name[:1].isupper():
                    out[name] = rhs if _PLAIN.match(rhs) else out.get(name, "")
    return out


def build_diff(src, old_ref, new_ref, game_types=GAME_TYPES, progress=None):
    """Vergleicht zwei Staende. src liefert tree(ref) -> {Pfad: Blob-ID} und read(ref, Pfad) -> Text."""
    old_tree, new_tree = src.tree(old_ref), src.tree(new_ref)
    changed = [p for p in set(old_tree) | set(new_tree) if _is_code(p) and old_tree.get(p) != new_tree.get(p)]
    if progress:
        progress(len(changed))
    old = _read_all(src, old_ref, (p for p in changed if p in old_tree))
    new = _read_all(src, new_ref, (p for p in changed if p in new_tree))

    def entries(files):
        return doc_entries([parse_doc(t) for p, t in files.items() if p.startswith(DOCS)])

    of, oe, on = entries(old)
    nf, ne, nn = entries(new)

    def code(files):
        defs, frames, templates, called, words = {}, {}, {}, {}, set()
        for p, t in files.items():
            if p.startswith(DOCS):
                continue
            folder = _addon_of(p)
            if p.lower().endswith(".xml"):
                fr, tp = xml_defs(t)
                frames.update({n: folder for n in fr})
                templates.update({n: folder for n in tp})
                continue
            t = strip_comments(t)
            for n in lua_defs(t, indented="deprecat" in p.lower()):
                defs[n] = folder
            for n in _CALL_BARE.findall(t):
                called.setdefault(n, folder)
            words.update(_WORD_BARE.findall(t))
        return defs, frames, templates, called, words

    od, ofr, otp, ocall, _ow = code(old)
    nd, nfr, ntp, _nc, nwords = code(new)
    fallbacks = _fallbacks(src, new_ref, new_tree, game_types)
    old_fallbacks = _fallbacks(src, old_ref, old_tree, game_types)
    names, events, templates = {}, {}, {}

    new_by_short = {}
    for n in nf:
        if "." in n and n not in of and nf[n]["open"]:
            new_by_short.setdefault(n.split(".", 1)[1], []).append(n)

    def target(name):
        rhs = fallbacks.get(name)
        if rhs and rhs in nf and nf[rhs]["open"]:
            return rhs
        cands = new_by_short.get(name.split(".")[-1], [])
        return cands[0] if len(cands) == 1 else ""

    def gone(name, kind, folder=""):
        e = {"k": kind}
        t = target(name)
        if t and t != name:
            e["new"] = t
            if fallbacks.get(name) == t:
                e["exact"] = True     # Blizzard setzt den alten Namen selbst gleich dem neuen
        if name in fallbacks:
            e["k"] = "deprecated"
        if folder:
            e["folder"] = folder
        names[name] = e

    for n, f in of.items():
        g = nf.get(n)
        if g is None:
            if n not in nd:
                gone(n, "removed")
        elif f["open"] and not g["open"]:
            gone(n, "locked")
        elif g["open"]:
            added = [x for x in g["flags"] if x not in f["flags"]]
            if any(x.startswith("Secret") for x in f["flags"]):   # schon vorher geheim: nur umbenannt oder verfeinert
                added = [x for x in added if not x.startswith("Secret")]
            sig = {}
            if g["need"] > f["need"]:
                sig["need"] = g["need"]
            if len(g["args"]) < len(f["args"]):
                sig["max"] = len(g["args"])
            retyped = [[i, b[0]] for i, (a, b) in enumerate(zip(f["args"], g["args"])) if a[1] != b[1]]
            if retyped:
                sig["types"] = retyped
            if added:
                names[n] = {"k": "restricted", "flags": added, **sig}
            elif sig:
                names[n] = {"k": "signature", **sig}

    for n, folder in od.items():
        if n not in nd and n not in nf and n not in names:
            gone(n, "removed", folder)
    for n, folder in ofr.items():
        if n not in nfr and n not in nd:
            names.setdefault(n, {"k": "frame", "folder": folder})
    for n, folder in otp.items():
        if n not in ntp:
            templates[n] = {"folder": folder}
    # Funktionen des Spielkerns stehen nirgends als Definition: aufgerufen im alten, verschwunden im neuen Code
    for n, folder in ocall.items():
        if n not in names and n not in nwords and n not in nd and n not in nf and n not in od and n not in nfr:
            # ohne gleichnamigen Ersatz ruft Blizzard die Funktion vielleicht nur nicht mehr auf: nur ein Risiko
            gone(n, "vanished", folder)
    for n in fallbacks:
        if n not in names and n not in nf:
            # schon vorher nur Uebergangsloesung: kein Teil dieses Patches, nur ein Hinweis
            gone(n, "deprecated")
            if n in old_fallbacks:
                names[n]["k"] = "fallback"
    for n in old_fallbacks:
        if n not in fallbacks and n not in nd and n not in nf and n not in names:
            gone(n, "removed")

    for n in oe:
        if n not in ne:
            events[n] = {"k": "event"}
    for n, fields in on.items():
        if n not in nn:
            names[f"Enum.{n}"] = {"k": "enum"}
        else:
            for x in fields:
                if x and x not in nn[n]:
                    names[f"Enum.{n}.{x}"] = {"k": "enumfield"}

    live_ns = {n.split(".")[0] for n in nf if "." in n} | {n.split(".")[0] for n in nd}
    for ns in {n.split(".")[0] for n in of if "." in n} - live_ns:
        names[ns] = {"k": "removed"}
    return {"format": FORMAT, "names": names, "events": events, "templates": templates, "changed": len(changed)}


def verify(src, diff, new_ref, wanted):
    """Prueft fuer die wirklich benutzten Namen, ob eine unveraenderte Datei derselben Blizzard-Bibliothek sie noch
    definiert (gleiche Funktion in mehreren Spielzweigen), und streicht sie dann."""
    todo = {}
    for n in wanted:
        e = diff["names"].get(n) or diff["templates"].get(n)
        if e and e.get("folder") and not e.get("checked"):
            todo.setdefault(e["folder"], []).append(n)
    if not todo:
        return False
    tree = src.tree(new_ref)
    for folder, wanted_names in todo.items():
        prefix = ROOT + folder + "/"
        files = _read_all(src, new_ref, (p for p in tree if p.startswith(prefix) and _is_code(p)))
        defined = set()
        for p, t in files.items():
            if p.lower().endswith(".xml"):
                fr, tp = xml_defs(t)
                defined |= fr | tp
            else:
                defined |= set(lua_defs(strip_comments(t)))
        for n in wanted_names:
            for table in (diff["names"], diff["templates"]):
                if n in table:
                    if n in defined:
                        del table[n]
                    else:
                        table[n]["checked"] = True
    return True


# ---------------------------------------------------------------- GitHub

class GitHubSource:
    """Liest Baum und einzelne Dateien von GitHub; geladene Dateien bleiben unter ihrer Blob-ID im Zwischenspeicher."""
    parallel = PARALLEL

    def __init__(self, cache_dir):
        self.cache = Path(cache_dir)
        self._trees = {}

    def tree(self, ref):
        if ref not in self._trees:
            path = self.cache / f"tree-{ref}.json"
            data = _load_json(path)
            if not data:
                r = wfa_http.http_json(f"https://api.github.com/repos/{REPO}/git/trees/{ref}?recursive=1")
                if not isinstance(r, dict) or r.get("truncated"):
                    raise ApiError(_("Die Dateiliste von Blizzards Oberfläche ist unvollständig."), "other")
                data = {e["path"]: e["sha"] for e in r.get("tree", []) if e.get("type") == "blob"}
                _save_json(path, data)
            self._trees[ref] = data
        return self._trees[ref]

    def read(self, ref, path):
        sha = self.tree(ref).get(path)
        if not sha:
            return ""
        cached = self.cache / "blobs" / sha
        try:
            return cached.read_text("utf-8")
        except (OSError, UnicodeDecodeError):
            pass
        url = f"https://raw.githubusercontent.com/{REPO}/{ref}/{urllib.parse.quote(path)}"
        # hunderte kleine Dateien: ueber offene Verbindungen ist das um ein Vielfaches schneller
        raw = wfa_http._keepalive(url)
        text = raw.decode("utf-8", "replace") if raw is not None else wfa_http.http_text(url, limit=16 << 20)
        _write(cached, text)
        return text


def _write(path, text):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=".tmp-")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(text)
        os.replace(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def _load_json(path):
    try:
        data = json.loads(Path(path).read_text("utf-8"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def _save_json(path, data):
    _write(path, json.dumps(data, separators=(",", ":")))


_VERSION = re.compile(r"^(\d+)\.(\d+)\.(\d+) \((\d+)\)")


def _builds(branch):
    """-> [(Version als Tupel, Versionstext, Commit)] neueste zuerst."""
    r = wfa_http.http_json(f"https://api.github.com/repos/{REPO}/commits?sha={branch}&per_page=100")
    out = []
    for c in r if isinstance(r, list) else []:
        m = _VERSION.match(c.get("commit", {}).get("message", ""))
        if m:
            out.append((tuple(int(x) for x in m.groups()[:3]), ".".join(m.groups()[:3]), c["sha"]))
    return out


def pick_refs(live, ptr):
    """Welche zwei Staende verglichen werden: ist der Teststand neuer, der kommende Patch; sonst der letzte."""
    if not live:
        raise ApiError(_("Kein Stand von Blizzards Oberfläche gefunden."), "other")
    cur = live[0]
    if ptr and ptr[0][0] > cur[0]:
        return {"old": cur[2], "old_version": cur[1], "new": ptr[0][2], "new_version": ptr[0][1], "upcoming": True}
    prev = next((b for b in live if b[0] < cur[0]), None)
    if prev is None:   # noch kein Patch auf diesem Zweig
        return {"old": cur[2], "old_version": cur[1], "new": cur[2], "new_version": cur[1], "upcoming": False}
    return {"old": prev[2], "old_version": prev[1], "new": cur[2], "new_version": cur[1], "upcoming": False}


def refs(cache_dir, force=False, now=None):
    path = Path(cache_dir) / "refs.json"
    data = _load_json(path)
    now = time.time() if now is None else now
    if data.get("new") and not force and now - data.get("at", 0) < REFS_AGE:
        return data
    try:
        fresh = pick_refs(_builds(LIVE), _builds(PTR))
    except ApiError:
        if data.get("new"):   # ohne Netz mit dem letzten Stand weiterarbeiten
            return data
        raise
    fresh["at"] = now
    _save_json(path, fresh)
    return fresh


def load(cache_dir, force=False, progress=None, source=None):
    """-> (Staende, Aenderungen, Quelle) fuer die Pruefung; Ergebnis wird je Paar von Staenden gespeichert."""
    cache_dir = Path(cache_dir)
    r = refs(cache_dir, force)
    src = source or GitHubSource(cache_dir)
    path = diff_path(cache_dir, r)
    diff = _load_json(path)
    if diff.get("format") != FORMAT:
        diff = build_diff(src, r["old"], r["new"], progress=progress)
        _save_json(path, diff)
    return r, diff, src


def diff_path(cache_dir, r):
    return Path(cache_dir) / f"diff-{r['old'][:12]}-{r['new'][:12]}.json"


def save_diff(cache_dir, r, diff):
    _save_json(diff_path(cache_dir, r), diff)
