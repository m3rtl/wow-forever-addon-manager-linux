"""Liest den Lua-Code der Addons und sagt, ob ein Spiel-Patch sie trifft: wo (Datei:Zeile), warum und was hilft.
GUI-frei; schreibt nichts in den AddOns-Ordner."""
from __future__ import annotations

import json
import os
import re
from dataclasses import asdict, dataclass, field
from pathlib import Path

import wfa_patchapi as api
from wfa_base import COMPANION_FOLDER
from wfa_i18n import N_, _

BROKEN, RISK, UNKNOWN, FINE = "bricht", "gefaehrdet", "unbekannt", "laeuft"
SAFE = "abgesichert"        # nur an Fundstellen: betroffener Name, aber vorher geprueft
NOTE = "hinweis"            # nur an Fundstellen: trifft nicht mit diesem Patch, aendert das Urteil nicht
ORDER = {BROKEN: 0, RISK: 1, UNKNOWN: 2, FINE: 3, NOTE: 4, SAFE: 5}
LABELS = {BROKEN: N_("nutzt Entferntes"), RISK: N_("nach dem Patch testen"), UNKNOWN: N_("teilweise nicht prüfbar"),
          FINE: N_("nichts gefunden")}
MAX_FILE = 16 << 20
SCAN_FORMAT = 3
MAX_DEPTH = 250             # tiefer verschachtelt laedt auch das Spiel nicht
MAX_ARGS = 4000             # so weit wird hoechstens nach dem Ende eines Aufrufs gesucht


@dataclass
class Finding:
    state: str          # BROKEN | RISK | UNKNOWN | SAFE
    name: str
    file: str           # relativ zum AddOns-Ordner
    line: int
    use: str            # call | ref | index | event | template | dynamic
    via: str = ""       # lokaler Name, unter dem aufgerufen wird
    why: str = ""       # Grund bei RISK/SAFE: branch | ref | other
    info: dict = field(default_factory=dict)   # Eintrag aus den Aenderungen


@dataclass
class AddonResult:
    folder: str
    verdict: str = FINE
    findings: list = field(default_factory=list)
    files: int = 0
    skipped: int = 0    # Dateien, die sich nicht lesen liessen


# ---------------------------------------------------------------- Welche Dateien laedt das Spiel?

_TAG = re.compile(r"\[([A-Za-z]+)(?:\s+([^\]]*))?\]")


def _types(text):
    return {x.strip().lower() for x in text.split(",") if x.strip()}


def toc_lines(text, game_types=api.GAME_TYPES):
    """-> Dateien (mit /) aus einem TOC-Text, die fuer diese Spieltypen geladen werden."""
    games = {g.lower() for g in game_types}
    family = "Mainline" if "mainline" in games else "Classic"
    game = "Camelot" if "camelot" in games else ("Standard" if "standard" in games else family)
    out = []
    for raw in text.lstrip("\ufeff").splitlines():
        line = raw.strip()
        if line.startswith("##"):
            m = re.match(r"##\s*AllowLoadGameType\s*:\s*(.*)", line, re.I)
            if m and not _types(m.group(1)) & games:
                return []
            continue
        if not line or line.startswith("#"):
            continue
        line = re.sub(r"\[Family\]", family, re.sub(r"\[Game\]", game, line, flags=re.I), flags=re.I)
        skip = False
        for tag, value in _TAG.findall(line):
            tag = tag.lower()
            if tag == "allowloadgametype" and not _types(value) & games:
                skip = True
            elif tag == "excludeloadgametype" and _types(value) & games:
                skip = True
            elif tag == "allowload" and "glue" in value.lower():
                skip = True
        line = _TAG.sub("", line).strip()
        if not skip and line:
            out.append(line.replace("\\", "/"))
    return out


_XML_FILE = re.compile(r'<(?:Include|Script)\s+file\s*=\s*["\']([^"\']+)["\']', re.I)


class _Folder:
    """Ordnerinhalt ohne Ruecksicht auf Gross-/Kleinschreibung, wie Windows und Wine."""

    def __init__(self, root):
        self.root = Path(root)
        self._dirs = {}

    def find(self, base, rel):
        cur = base
        for part in re.split(r"[\\/]", rel):
            if part in ("", "."):
                continue
            if part == "..":
                cur = cur.parent
                continue
            names = self._dirs.get(cur)
            if names is None:
                try:
                    names = self._dirs[cur] = {n.lower(): n for n in os.listdir(cur)}
                except OSError:
                    names = self._dirs[cur] = {}
            hit = names.get(part.lower())
            if hit is None:
                return None
            cur = cur / hit
        return cur if cur.is_file() else None


def _read(path):
    try:
        if path.stat().st_size > MAX_FILE:
            return None
        return path.read_bytes().decode("utf-8-sig", "replace")
    except OSError:
        return None


def loaded_files(folder, game_types=api.GAME_TYPES, suffixes=("_Forever", "-Forever")):
    """-> (Lua- und XML-Dateien, die das Spiel fuer diesen Addon-Ordner laedt, TOC-Datei oder None)."""
    folder = Path(folder)
    fs = _Folder(folder)
    toc = None
    for suffix in (*suffixes, ""):
        toc = fs.find(folder, f"{folder.name}{suffix}.toc")
        if toc:
            break
    if toc is None:
        return [], None
    out, seen = [], set()

    def add(path):
        if path is None or path in seen:
            return
        seen.add(path)
        low = path.suffix.lower()
        if low not in (".lua", ".xml"):
            return
        out.append(path)
        if low == ".xml":
            for rel in _XML_FILE.findall(api._XML_COMMENT.sub("", _read(path) or "")):
                add(fs.find(path.parent, rel) or fs.find(folder, rel))

    for rel in toc_lines(_read(toc) or "", game_types):
        add(fs.find(folder, rel))
    return out, toc


# ---------------------------------------------------------------- Lua-Analyse

_RETAIL = re.compile(r"retail|mainline|WOW_PROJECT_MAINLINE|midnight|warwithin|dragonflight", re.I)
_CLASSIC = re.compile(r"classic|\bera\b|vanilla|wrath|cata|mists|_mop|^mop|tbc|bcc|burning", re.I)
_VERSION = re.compile(r"GetBuildInfo|toc_?version|interface_?version|buildversion|gameversion|WOW_PROJECT_ID|LE_EXPANSION|"
                      r"GetExpansionLevel|clientversion|isForever|isCamelot", re.I)
_REGISTER = ("RegisterEvent", "RegisterUnitEvent", "RegisterAllEvents", "RegisterEventCallback", "RegisterFrameEvent")


class _Scope:
    __slots__ = ("kind", "locals", "guards", "safe", "branch", "tested", "api", "negated", "returned", "has_else",
                 "protected", "mark", "outer_safe", "outer_branch", "cond")

    def __init__(self, kind, parent=None):
        self.kind = kind
        self.locals = {}
        self.guards = set(parent.guards) if parent else set()
        self.safe = parent.safe if parent else False          # Zweig laeuft in diesem Spiel nicht
        self.branch = parent.branch if parent else False      # Zweig haengt von der Spielversion ab
        self.protected = parent.protected if parent else False
        self.outer_safe, self.outer_branch = self.safe, self.branch
        self.tested, self.api, self.negated, self.cond = set(), False, False, False
        self.returned = self.has_else = False
        self.mark = set(self.guards)


class _Scan:
    """Ein Durchlauf ueber die Zeichen einer Datei."""

    def __init__(self, toks, rel, diff, defined):
        self.t, self.rel, self.diff, self.defined = toks, rel, diff, defined
        self.names, self.events, self.templates = diff["names"], diff["events"], diff["templates"]
        self.affected_ns = {n.split(".")[0] for n in self.names if "." in n}
        self.alias_rhs = set()     # "local f = X": erst die Verwendung von f zaehlt
        self.out = []
        self.defs = set()          # globale Namen, die das Addon selbst fuer dieses Spiel setzt
        self.braces = 0
        self.lists = {}            # Komma einer Namensliste -> gehoert zu einer Zuweisung?
        self.too_deep = False

    def v(self, i):
        return self.t[i][1] if 0 <= i < len(self.t) else ""

    def k(self, i):
        return self.t[i][0] if 0 <= i < len(self.t) else ""

    # -- Namen
    def chain(self, i):
        """Ab einem Namen: a.b["c"] -> (Teile, naechste Position)."""
        parts = [self.v(i)]
        i += 1
        while True:
            if self.v(i) == "." and self.k(i + 1) == "n":
                parts.append(self.v(i + 1))
                i += 2
            elif self.v(i) == "[" and self.k(i + 1) == "s" and self.v(i + 2) == "]":
                parts.append(self.v(i + 1))
                i += 3
            else:
                return parts, i

    def lookup(self, name):
        for s in reversed(self.stack):
            if name in s.locals:
                return True, s.locals[name]
        return False, None

    def resolve(self, parts):
        """-> (Teile des gemeinten globalen Namens oder None, lokaler Name)."""
        head = parts[0]
        found, alias = self.lookup(head)
        if found:
            return (None, "") if alias is None else (alias + parts[1:], ".".join(parts))
        if head == "_G" and len(parts) > 1:
            return parts[1:], ""
        return parts, ""

    def match(self, parts):
        """-> (betroffener Name, Eintrag, ganz getroffen) oder None."""
        for n in range(min(len(parts), 3), 0, -1):
            name = ".".join(parts[:n])
            entry = self.names.get(name)
            if entry:
                return name, entry, n == len(parts)
        return None

    # -- Funde
    def add(self, state, name, i, use, info, via="", why=""):
        self.out.append(Finding(state, name, self.rel, self.t[i][2], use, via, why, info))

    def and_guarded(self, i, name):
        """Steht davor im selben Ausdruck "name and ..."?"""
        seen_and = False
        depth = 0
        for j in range(i - 1, max(-1, i - 80), -1):
            kind, v = self.t[j][0], self.t[j][1]
            if v == "and":
                seen_and = True
            elif v in (")", "]", "}"):
                depth += 1
            elif v in ("(", "[", "{"):
                depth -= 1
            elif kind == "k" and v not in ("or", "not", "nil", "true", "false") or v in ("=", ";"):
                return False
            elif seen_and and kind == "n":
                k = j
                while self.v(k - 1) == "." and self.k(k - 2) == "n":
                    k -= 2
                if self.v(k - 1) not in (".", ":"):
                    target = self.resolve(self.chain(k)[0])[0]
                    if target and ".".join(target) == name:
                        return True
        return False

    def use(self, i, end, parts, via):
        """Eine Verwendung des globalen Namens parts, beginnend bei i, endend vor end."""
        hit = self.match(parts)
        if not hit:
            return
        name, info, whole = hit
        if name.split(".")[0] in self.defined or name in self.defined:
            return                                   # das Addon stellt den Namen selbst bereit
        nxt = self.v(end)
        called = nxt in ("(", "{", ":") or self.k(end) == "s"
        indexed = not whole or nxt in (".", "[")
        kind = info["k"]
        use = "call" if called and whole else ("index" if indexed else "ref")
        scope = self.stack[-1]
        if self.cond is not None and use == "ref":
            self.cond["tested"].add(name)
            self.cond["api"] = True
            return
        if use == "ref" and (i in self.alias_rhs or "or" in (nxt, self.v(i - 1)) or "and" == nxt):
            return
        if (name in scope.guards or scope.safe or scope.protected or self.pcall_arg(i)
                or self.and_guarded(i, name)):
            self.add(SAFE, name, i, use, info, via)
            return
        state, why = RISK, "other"
        if kind == "fallback":
            self.add(NOTE, name, i, use, info, via)
            return
        if kind == "locked":        # gesperrt, nicht entfernt: nie "nutzt Entferntes"
            why = "other" if use == "call" else "ref"
        elif kind in ("removed", "moved", "vanished"):
            if use == "index" and not whole:
                state = BROKEN
            elif use == "call":
                state = BROKEN if kind != "vanished" or info.get("new") else RISK
            else:
                why = "ref"
        elif kind == "frame":
            state = BROKEN if use in ("index", "call") else RISK
        elif kind == "enum":
            state = BROKEN if indexed else RISK
        elif kind in ("restricted", "signature"):
            if use != "call":
                return
            if kind == "signature":
                hit = self.signature_hit(end, info)
                if not hit:
                    return
                state = hit
        elif kind == "enumfield":
            why = "other"
        if state == BROKEN and scope.branch:
            state, why = RISK, "branch"
        if state == BROKEN and info.get("seen"):
            state, why = RISK, "seen"
        self.add(state, name, i, use, info, via, why)

    def pcall_arg(self, i):
        return self.v(i - 1) == "(" and self.v(i - 2) in ("pcall", "xpcall")

    def args(self, i):
        """Argumente ab "(": -> (Anzahl, offen) bzw. Liste der Startpositionen."""
        if self.v(i) != "(":
            return ([i], False) if self.k(i) == "s" or self.v(i) == "{" else ([], True)
        starts, depth, j = [], 0, i
        while j < min(len(self.t), i + MAX_ARGS):
            v = self.v(j) if self.k(j) != "s" else ""
            if v in ("(", "{", "[") or v == "function":
                depth += 1
            elif v in ("if", "do"):
                depth += 1
            elif v in (")", "}", "]", "end"):
                depth -= 1
                if depth == 0:
                    break
            if depth == 1 and (v == "," or (j == i and self.v(i + 1) != ")")):
                starts.append(j + 1)
            j += 1
        opened = bool(starts) and (self.v(j - 1) in (")", "..."))
        return starts, opened

    def signature_hit(self, i, info):
        """-> RISK bei falscher Anzahl, NOTE bei einem Wert der alten Grundart, sonst ""."""
        starts, opened = self.args(i)
        if "need" in info and len(starts) < info["need"] and not opened:
            return RISK
        if "max" in info and len(starts) > info["max"]:
            return RISK
        for p, old in info.get("types", ()):
            if p < len(starts):
                kind, v = self.k(starts[p]), self.v(starts[p])
                if old == {"s": "string", "d": "number"}.get(kind) or (old == "bool" and v in ("true", "false")):
                    return NOTE
        return ""

    # -- Bedingungen
    def flavor(self, start, end, scope):
        """Bewertet Versions- und Spielzweig-Abfragen in den Zeichen [start, end)."""
        negated = False
        classic = retail = version = False
        for j in range(start, end):
            v = self.v(j)
            if v in ("not", "~="):
                negated = True
            if self.k(j) not in ("n", "s"):
                continue
            if _VERSION.search(v):
                version = True
            elif _RETAIL.search(v):
                retail = True
            elif self.k(j) == "n" and _CLASSIC.search(v):
                classic = True
        if version or (classic and retail):
            return "version"
        if classic:
            return "retail" if negated else "classic"
        if retail:
            return "classic" if negated else "retail"
        return ""

    def open_branch(self, scope, cond, start, end):
        negated = any(self.v(j) == "not" or (self.v(j) == "==" and self.v(j + 1) == "nil") for j in range(start, end))
        scope.tested |= cond["tested"]
        scope.api |= cond["api"]
        scope.negated = negated
        scope.guards = scope.mark | scope.tested
        flav = self.flavor(start, end, scope)
        scope.safe = scope.outer_safe or flav == "classic"
        scope.branch = scope.outer_branch or flav == "version"
        scope.cond = flav

    def early_return(self, scope):
        """"if not X then return end": danach gilt X als geprueft."""
        if scope.has_else or not scope.returned or not self.stack:
            return
        parent = self.stack[-1]
        if scope.negated:
            parent.guards |= scope.tested
        if scope.cond == "retail":      # "if isRetail then return end": der Rest laeuft hier nicht
            parent.safe = True
        elif scope.cond == "version":
            parent.branch = True

    # -- Hauptschleife
    def run(self):
        t, n = self.t, len(self.t)
        self.stack = [_Scope("file")]
        self.cond = None          # offene Bedingung: {"tested", "api", "start"}
        loops = 0                 # for/while, deren "do" noch kommt
        i = 0
        while i < n:
            if len(self.stack) > MAX_DEPTH:
                self.too_deep = True
                break
            kind, v, _line = t[i]
            scope = self.stack[-1]
            if kind == "n":
                i = self.name(i)
                continue
            if kind == "s":
                self.string(i)
            elif kind == "k":
                if v == "if":
                    self.stack.append(_Scope("if", scope))
                    self.cond = {"tested": set(), "api": False, "start": i + 1}
                elif v == "elseif" and scope.kind == "if":
                    scope.has_else = True
                    scope.locals = {}
                    scope.safe, scope.branch = scope.outer_safe, scope.outer_branch
                    scope.guards = scope.mark | scope.tested
                    self.cond = {"tested": set(), "api": False, "start": i + 1}
                elif v == "then" and self.cond is not None:
                    self.open_branch(self.stack[-1], self.cond, self.cond["start"], i)
                    self.cond = None
                elif v == "else" and scope.kind == "if":
                    scope.has_else = True
                    scope.locals = {}
                    # Der Sonst-Zweig einer Pruefung auf vorhandene Funktionen ist der Weg fuer die alten Namen
                    scope.guards = scope.mark | scope.tested
                    if scope.api:
                        scope.guards |= set(self.names)
                    scope.safe = scope.outer_safe or scope.cond == "retail"
                    scope.branch = scope.outer_branch or scope.cond == "version"
                elif v == "function":
                    i = self.function(i)
                    continue
                elif v in ("for", "while"):
                    loops += 1
                    if v == "for":
                        i = self.for_vars(i)
                        continue
                elif v == "do":
                    self.stack.append(_Scope("do", scope))
                    loops = max(0, loops - 1)
                elif v == "repeat":
                    self.stack.append(_Scope("repeat", scope))
                elif v in ("end", "until") and len(self.stack) > 1:
                    done = self.stack.pop()
                    if done.kind == "if":
                        self.early_return(done)
                elif v == "return" and scope.kind == "if":
                    scope.returned = True
                elif v == "local":
                    i = self.local(i)
                    continue
            elif v in ("{", "}"):
                self.braces += 1 if v == "{" else -1
            i += 1
        return self.out

    def params(self, i, scope):
        if self.v(i) == "(":
            i += 1
            while i < len(self.t) and self.v(i) != ")":
                if self.k(i) == "n":
                    scope.locals[self.v(i)] = None
                i += 1
            i += 1
        return i

    def function(self, i):
        protected = self.pcall_arg(i)
        is_local = self.v(i - 1) == "local"
        j = i + 1
        if self.k(j) == "n":
            name = self.v(j)
            while self.v(j + 1) in (".", ":") and self.k(j + 2) == "n":
                j += 2
            if is_local:
                self.stack[-1].locals[name] = None
            else:
                self.define([self.v(x) for x in range(i + 1, j + 1, 2)], self.v(j - 1) == ":")
            j += 1
        scope = _Scope("function", self.stack[-1])
        scope.protected = scope.protected or protected
        self.stack.append(scope)
        return self.params(j, scope)

    def define(self, parts, method=False):
        """Eigene Definition merken, ausser sie steht in einem Zweig fuer andere Spielversionen."""
        scope = self.stack[-1]
        if scope.safe or scope.branch or method or self.braces > 0:
            return
        if parts[0] == "_G" and len(parts) > 1:
            parts = parts[1:]
        if not self.lookup(parts[0])[0]:
            self.defs.add(".".join(parts[:2]))

    def for_vars(self, i):
        j = i + 1
        names = []
        while self.k(j) == "n" or self.v(j) == ",":
            if self.k(j) == "n":
                names.append(self.v(j))
            j += 1
        for name in names:
            self.stack[-1].locals[name] = None     # gilt nur in der Schleife; verdeckt hoechstens zu viel
        return j

    def local(self, i):
        j = i + 1
        if self.v(j) == "function":
            return j
        names = []
        while self.k(j) == "n":
            names.append(self.v(j))
            j += 1
            if self.v(j) == "<":            # <const>
                j += 3
            if self.v(j) != ",":
                break
            j += 1
        scope = self.stack[-1]
        if self.v(j) != "=":
            for name in names:
                scope.locals[name] = None
            return j
        j += 1
        values, starts = [], []
        k = j
        for _name in names:
            value, after = None, k
            if self.k(k) == "n":
                parts, after = self.chain(k)
                if self.v(after) == ",":
                    value = self.resolve(parts)[0]
                elif self.v(after) not in ("(", ":", "{", "[", "or", "and", "..", "==", "~=", "+", "-", "*", "/") \
                        and self.k(after) != "s":
                    value = self.resolve(parts)[0]
            values.append(value)
            starts.append(k)
            if self.v(after) != ",":
                break
            k = after + 1
        values += [None] * (len(names) - len(values))
        for index, (name, value) in enumerate(zip(names, values)):
            if value is not None:
                hit = self.match(value)
                if hit:     # Alias auf einen betroffenen Namen: Zuweisung selbst ist noch kein Fehler
                    scope.locals[name] = value
                    self.alias_rhs.add(starts[index])
                    continue
                if len(value) == 1 and (value[0] in self.affected_ns):
                    scope.locals[name] = value
                    continue
            scope.locals[name] = None
        # die rechte Seite normal durchlaufen; ein reiner Alias wird dort als Verweis gemeldet
        return j

    def name(self, i):
        prev = self.v(i - 1) if self.k(i - 1) != "s" else ""
        if prev in (".", ":"):
            if prev == ":" and self.v(i) in _REGISTER:
                self.register(i + 1)
            return i + 1
        name = self.v(i)
        if name == "_G" and self.v(i + 1) == "[" and not (self.k(i + 2) == "s" and self.v(i + 3) == "]"):
            self.dynamic_global(i)
            return i + 2
        if name == "getglobal" and self.v(i + 1) == "(" and self.k(i + 2) == "s":
            self.use(i, i + 4 if self.v(i + 3) == ")" else i + 3, [self.v(i + 2)], "getglobal")
            return i + 3
        if name == "CreateFrame" and self.v(i + 1) == "(":
            self.template_call(i + 1)
        parts, end = self.chain(i)
        nxt = self.v(end)
        # Tabellenschluessel und Zuweisungsziele sind keine Verwendung
        if nxt == "=" and (len(parts) == 1 or self.v(i - 1) not in ("=",)):
            self.define(parts)
            return end
        if nxt == "," and self.assign_target(end):
            self.define(parts)
            return end
        target, via = self.resolve(parts)
        if target is None:
            return end
        if self.v(end) == "[" and len(target) == 1 and target[0] in self.affected_ns and self.k(end + 1) != "s":
            self.add(UNKNOWN, target[0], i, "dynamic", {"k": "dynamic"}, via)
        if self.cond is not None and target[0].startswith("C_") and nxt not in ("(", "{"):
            self.cond["api"] = True     # Abfrage, ob es die neue Funktion gibt
        self.use(i, end, target, via)
        return end

    def assign_target(self, i):
        """"a, b = ..." am Anfang einer Anweisung?"""
        commas = []
        while i not in self.lists and self.v(i) == "," and self.k(i + 1) == "n":
            commas.append(i)
            _parts, i = self.chain(i + 1)
        hit = self.lists.get(i)
        if hit is None:     # jede Liste nur einmal ablaufen
            hit = self.v(i) == "=" and not any(self.v(j) in ("(", "{") for j in range(max(0, i - 8), i))
        for c in commas:
            self.lists[c] = hit
        return hit

    def dynamic_global(self, i):
        prefix = self.v(i + 2) if self.k(i + 2) == "s" and self.v(i + 3) == ".." else ""
        if len(prefix) >= 4 and any(n.startswith(prefix) for n in self.names):
            self.add(UNKNOWN, prefix + "…", i, "dynamic", {"k": "dynamic"})

    def string(self, i):
        value = self.v(i)
        info = self.events.get(value)
        if info is None or self.v(i - 1) in ("==", "~=") or self.v(i + 1) in ("==", "~=", "="):
            return
        if self.v(i - 1) == "(" and self.v(i - 2) in _REGISTER or self.v(i - 2) in _REGISTER:
            return        # schon als Anmeldung gemeldet
        if self.cond is None and not self.stack[-1].safe:
            self.add(RISK, value, i, "event", info, why="ref")

    def register(self, i):
        if self.v(i) != "(":
            return
        for j in (i + 1, i + 3):     # RegisterEvent("X") bzw. RegisterEvent(frame, "X")
            if self.k(j) == "s" and self.v(j) in self.events:
                scope = self.stack[-1]
                name = self.v(j)
                if scope.safe or scope.protected or self.cond is not None or name in scope.guards:
                    self.add(SAFE, name, j, "event", self.events[name])
                else:
                    why = "branch" if scope.branch else "seen" if self.events[name].get("seen") else ""
                    self.add(RISK if why else BROKEN, name, j, "event", self.events[name], why=why)
                return

    def template_call(self, i):
        starts, _open = self.args(i)
        if len(starts) >= 4 and self.k(starts[3]) == "s":
            for tpl in self.v(starts[3]).split(","):
                self.template(tpl.strip(), starts[3])

    def template(self, tpl, i):
        info = self.templates.get(tpl)
        if info is None or tpl in self.defined:
            return
        scope = self.stack[-1]
        state = SAFE if scope.safe or scope.protected else (RISK if scope.branch else BROKEN)
        self.add(state, tpl, i, "template", {"k": "template"}, why="branch" if state == RISK else "")


_WORD = re.compile(r"[A-Za-z_]\w*")
_INHERITS = re.compile(r'\binherits="([^"]*)"')
_RUNTIME = re.compile(r"""_G\[\s*["'][A-Za-z_]\w{3,}["']\s*\.\.""")
_XML_VIRTUAL = re.compile(r'<\w+\b[^<>]*?\bname="([A-Za-z_]\w*)"[^<>]*>')


def _keys(diff):
    keys = set()
    for n in diff["names"]:
        keys.add(n.rsplit(".", 1)[-1])
        keys.add(n.split(".", 1)[0])
    keys.discard("Enum")
    keys.update(diff["events"])
    keys.update(diff["templates"])
    return keys


def analyze(sources, diff, deep=None):
    """sources: {relativer Pfad: Text}. -> Liste der Fundstellen (auch abgesicherte). deep: sammelt Dateien, die zu
    tief verschachtelt sind."""
    keys = _keys(diff)
    hits = {rel: text for rel, text in sources.items() if not keys.isdisjoint(_WORD.findall(text))
            or _RUNTIME.search(text)}
    defined, findings = set(), []
    for rel, text in hits.items():
        if rel.lower().endswith(".lua"):
            scan = _Scan(api.tokenize(text), rel, diff, set())
            findings += scan.run()
            defined |= scan.defs
            if scan.too_deep and deep is not None:
                deep.append(rel)
            continue
        defined |= set(_XML_VIRTUAL.findall(api._XML_COMMENT.sub("", text)))
        clean = api._XML_COMMENT.sub(lambda m: "\n" * m.group().count("\n"), text)
        for m in _INHERITS.finditer(clean):
            for tpl in m.group(1).split(","):
                tpl = tpl.strip()
                if tpl in diff["templates"]:
                    findings.append(Finding(BROKEN, tpl, rel, clean.count("\n", 0, m.start()) + 1, "template",
                                            info={"k": "template"}))
    # was das Addon selbst bereitstellt, zaehlt nicht
    findings = [f for f in findings if f.use in ("event", "dynamic")
                or f.name not in defined and f.name.split(".")[0] not in defined]
    findings.sort(key=lambda f: (ORDER[f.state], f.file, f.line, f.name))
    return findings


def judge(findings, skipped=0):
    """Urteil eines Ordners aus seinen Fundstellen."""
    states = {f.state for f in findings}
    for s in (BROKEN, RISK, UNKNOWN):
        if s in states:
            return s
    return UNKNOWN if skipped else FINE


def scan_addon(folder, diff, game_types=api.GAME_TYPES, suffixes=("_Forever", "-Forever")):
    folder = Path(folder)
    files, toc = loaded_files(folder, game_types, suffixes)
    res = AddonResult(folder.name, files=len(files))
    if toc is None:
        res.verdict = UNKNOWN
        return res
    sources = {}
    for path in files:
        text = _read(path)
        if text is None:
            res.skipped += 1
            continue
        sources[os.path.relpath(path, folder.parent).replace(os.sep, "/")] = text
    deep = []
    res.findings = analyze(sources, diff, deep)
    res.skipped += len(deep)
    res.verdict = judge(res.findings, res.skipped)
    return res


def _stamp(folder):
    """Aendert sich, sobald sich eine Code-Datei des Addons aendert."""
    total = newest = count = 0
    for root, _dirs, names in os.walk(folder):
        for n in names:
            if n.lower().endswith((".lua", ".xml", ".toc")):
                try:
                    st = os.stat(os.path.join(root, n))
                except OSError:
                    continue
                total += st.st_size
                newest = max(newest, st.st_mtime_ns)
                count += 1
    return [count, total, newest]


def scan_all(addons_dir, diff, cache_file=None, progress=None, key=""):
    """Alle Addon-Ordner pruefen. cache_file merkt sich Ergebnisse unveraenderter Ordner (je Aenderungsstand key).
    -> {Ordner: AddonResult}"""
    addons_dir = Path(addons_dir)
    cache = api._load_json(cache_file) if cache_file else {}
    key = f"{SCAN_FORMAT}:{key}"
    old = cache.get("addons", {}) if cache.get("key") == key else {}
    try:
        folders = sorted((d for d in addons_dir.iterdir() if d.is_dir() and d.name != COMPANION_FOLDER
                          and not d.name.startswith((".", "Blizzard_"))), key=lambda d: d.name.lower())
    except OSError:
        return {}
    out, store = {}, {}
    for i, folder in enumerate(folders):
        if progress:
            progress(i + 1, len(folders))
        stamp = _stamp(folder)
        hit = old.get(folder.name)
        if hit and hit.get("stamp") == stamp:
            data = hit["result"]
            res = AddonResult(**{**data, "findings": [Finding(**f) for f in data["findings"]]})
        else:
            res = scan_addon(folder, diff)
        out[folder.name] = res
        store[folder.name] = {"stamp": stamp, "result": asdict(res)}
    if cache_file:
        try:
            api._save_json(cache_file, {"key": key, "addons": store})
        except OSError:
            pass
    return out


# ---------------------------------------------------------------- Texte

def reason(f):
    """Warum die Stelle betroffen ist, in einem Satz."""
    info = f.info
    k = info.get("k")
    new = info.get("new", "")
    n = f.name
    if k == "dynamic":
        return _("Der Name wird erst beim Spielen zusammengesetzt und lässt sich nicht prüfen.")
    if k == "event":
        text = _("Das Ereignis {name} gibt es nach dem Patch nicht mehr.").format(name=n)
    elif k == "template":
        text = _("Die Vorlage {name} gibt es nach dem Patch nicht mehr.").format(name=n)
    elif k == "locked":
        text = _("{name} ist nach dem Patch für Addons gesperrt.").format(name=n)
    elif k == "restricted":
        text = _("{name} bekommt neue Einschränkungen und kann im Kampf oder ohne Berechtigung fehlschlagen.").format(name=n)
    elif k == "signature":
        text = _("{name} erwartet nach dem Patch andere Angaben.").format(name=n)
    elif k == "vanished" and not new:
        text = _("{name} benutzt Blizzard selbst nicht mehr – möglicherweise fällt die Funktion weg.").format(name=n)
    elif k in ("deprecated", "fallback"):
        text = _("{name} gibt es nur noch als Übergangslösung; Blizzard wird sie entfernen.").format(name=n)
    elif k in ("enum", "enumfield"):
        text = _("Der Wert {name} fällt weg.").format(name=n)
    elif k == "frame":
        text = _("Das Fenster {name} gibt es nach dem Patch nicht mehr.").format(name=n)
    else:
        text = _("{name} gibt es nach dem Patch nicht mehr.").format(name=n)
    if f.why == "seen":
        text = _("{name} ist nach dem Patch nicht mehr vollständig vorhanden, Blizzards Code nennt den Namen aber noch.").format(name=n)
    if f.why == "branch":
        text += " " + _("Die Stelle läuft nur bei bestimmten Spielversionen.")
    return text


def advice(f):
    """Was hilft."""
    new = f.info.get("new")
    k = f.info.get("k")
    if new:
        return _("Ersatz: {new}").format(new=new)
    if k == "dynamic":
        return _("Nach dem Patch im Spiel ausprobieren.")
    if k == "restricted":
        return _("Aufruf im Kampf vermeiden; der Autor muss ihn absichern.")
    if k == "signature":
        return _("Der Autor muss den Aufruf anpassen.")
    return _("Auf ein Update warten oder die Stelle absichern.")


def verdict_label(verdict):
    return _(LABELS[verdict])


def as_json(results):
    return json.dumps({k: asdict(v) for k, v in results.items()}, ensure_ascii=False, indent=1)


# ---------------------------------------------------------------- Gesamtpruefung

def check(mgr, force=False, progress=None, source=None):
    """Prueft alle installierten Addons gegen den kommenden (sonst den letzten) Patch.
    -> (Staende, {Ordner: AddonResult}), ohne Patch zum Vergleichen mit leerem Ergebnis.
    force: Zweigstaende neu abfragen."""
    cache = Path(mgr.paths.cache) / "patchscan"
    refs, diff = api.load(cache, force, source=source)
    if diff is None:
        return refs, {}
    return refs, scan_all(mgr.addons_dir, diff, cache / "scan.json", progress, refs["old"][:12] + refs["new"][:12]
                          + str(bool(refs.get("upcoming"))))


def headline(refs):
    if refs.get("old") and refs.get("old") == refs.get("new"):
        return _("Noch kein neuer Patch zum Vergleichen (Stand {version}).").format(version=refs["new_version"])
    if refs.get("upcoming"):
        return _("Kommender Patch {new} (jetzt {old})").format(new=refs["new_version"], old=refs["old_version"])
    return _("Letzter Patch {new} (davor {old})").format(new=refs["new_version"], old=refs["old_version"])


def summary(results):
    """-> Zaehler je Urteil."""
    out = {v: 0 for v in (BROKEN, RISK, UNKNOWN, FINE)}
    for r in results.values():
        out[r.verdict] += 1
    return out


def shown(result):
    """Fundstellen fuer die Anzeige, schlimmste zuerst, ohne die abgesicherten."""
    return sorted((f for f in result.findings if f.state != SAFE), key=lambda f: (ORDER[f.state], f.file, f.line))


DISCLAIMER = N_("Vorwarnung, keine Garantie. Nichts gefunden heißt nicht, dass das Addon läuft; ein Treffer heißt "
                "nicht, dass es ausfällt.")


def cli_check(mgr, out=print):
    """--patchcheck: Tabelle aller Addons mit Fundstellen. Exit-Code 0 geprueft, 1 nicht moeglich."""
    try:
        refs, results = check(mgr)
    except (api.ApiError, OSError) as e:
        out(_("Die Prüfung ging nicht: {error}").format(error=e))
        return 1
    out(headline(refs))
    if refs.get("old") and refs.get("old") == refs.get("new"):
        return 0
    counts = summary(results)
    out("  ".join(f"{verdict_label(v)}: {n}" for v, n in counts.items()))
    for folder, r in sorted(results.items(), key=lambda x: (ORDER[x[1].verdict], x[0].lower())):
        if r.verdict == FINE:
            continue
        out("")
        out(f"{folder}: {verdict_label(r.verdict)}")
        rows = shown(r)
        for f in rows[:8]:
            out(f"  {f.file}:{f.line}  {reason(f)} {advice(f)}")
        if len(rows) > 8:
            out("  " + _("und {n} weitere Stellen").format(n=len(rows) - 8))
        if r.skipped:
            out("  " + _("Einige Dateien ließen sich nicht lesen."))
    out("")
    out(_(DISCLAIMER))
    return 0
