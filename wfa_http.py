"""HTTP und Download."""
from __future__ import annotations

import gzip
import http.client
import json
import os
import shutil
import socket
import ssl
import subprocess
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import zipfile

from wfa_i18n import _, current
from wfa_base import ApiError, DL_TIMEOUT, MAX_DOWNLOAD, UA

# ---------------------------------------------------------------- HTTP

class _Redirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        new = super().redirect_request(req, fp, code, msg, headers, newurl)
        if new is not None and urllib.parse.urlparse(newurl).netloc != urllib.parse.urlparse(req.full_url).netloc:
            for h in ("Authorization", "X-api-key"):
                new.headers.pop(h, None)
                new.unredirected_hdrs.pop(h, None)
        return new


# Uebliche Zertifikatsbuendel. Die Release-Datei bringt das OpenSSL von Ubuntu mit, und das sucht nur unter
# /usr/lib/ssl; auf Arch, Fedora, openSUSE usw. gibt es diesen Ordner nicht.
CA_FILES = ("/etc/ssl/certs/ca-certificates.crt", "/etc/pki/tls/certs/ca-bundle.crt",
            "/etc/pki/ca-trust/extracted/pem/tls-ca-bundle.pem", "/etc/ssl/ca-bundle.pem", "/etc/ssl/cert.pem")
CA_DIRS = ("/etc/ssl/certs", "/etc/pki/tls/certs")


def _has_default_cas():
    """True, wenn OpenSSL an seinen eigenen Orten (oder ueber SSL_CERT_FILE/SSL_CERT_DIR) Zertifikate findet."""
    p = ssl.get_default_verify_paths()   # cafile/capath sind None, wenn es sie nicht gibt
    if p.cafile:
        return True
    try:
        return bool(p.capath and os.listdir(p.capath))
    except OSError:
        return False


def make_tls_context():
    """Pruefender TLS-Kontext; ohne Zertifikate am Standardort mit denen des Systems."""
    ctx = ssl.create_default_context()
    ctx.set_alpn_protocols(["http/1.1"])
    if not _has_default_cas():
        for f in CA_FILES:
            if os.path.isfile(f):
                try:
                    ctx.load_verify_locations(cafile=f)
                    return ctx
                except (OSError, ssl.SSLError):
                    continue
        for d in CA_DIRS:
            if os.path.isdir(d):
                ctx.load_verify_locations(capath=d)
                break
    return ctx


_tls = make_tls_context()


def build_opener(*handlers):
    """Wie urllib.request.build_opener, aber mit dem gemeinsamen TLS-Kontext."""
    return urllib.request.build_opener(urllib.request.HTTPSHandler(context=_tls), *handlers)


_opener = build_opener(_Redirect)
_gh_token = {"done": False, "value": None}


def github_token():
    if not _gh_token["done"]:
        _gh_token["done"] = True
        tok = os.environ.get("GITHUB_TOKEN")
        if not tok and shutil.which("gh"):
            try:
                tok = subprocess.run(["gh", "auth", "token"], capture_output=True, text=True, timeout=10).stdout.strip()
            except Exception:
                tok = None
        _gh_token["value"] = tok or None
    return _gh_token["value"]


def _headers(host, headers):
    h = {"User-Agent": UA}
    if host == "api.github.com":
        h["Accept"] = "application/vnd.github+json"
        if github_token():
            h["Authorization"] = f"Bearer {github_token()}"
    h.update(headers or {})
    return h


def _http_error(code, host):
    if host == "api.curseforge.com":
        if code == 401:
            return ApiError(_("CurseForge: nicht autorisiert (HTTP 401)"), "key")
        if code == 403:
            return ApiError(_("CurseForge: Zugriff verweigert (HTTP 403)"), "forbidden")
    if code == 429 or (code == 403 and host == "api.github.com"):
        return ApiError(_("Rate-Limit erreicht ({host})").format(host=host), "rate")
    return ApiError(_("HTTP {code} für {host}").format(code=code, host=host), "http", code)


def _open(url, headers=None, timeout=25, data=None, opener=None):
    host = urllib.parse.urlparse(url).netloc
    try:
        return (opener or _opener).open(urllib.request.Request(url, headers=_headers(host, headers), data=data),
                                        timeout=timeout)
    except urllib.error.HTTPError as e:
        raise _http_error(e.code, host)
    except (urllib.error.URLError, OSError, TimeoutError) as e:
        raise ApiError(_("Netzwerkfehler ({reason})").format(reason=getattr(e, "reason", e)), "net")


# -- Offene Verbindungen fuer API-Anfragen: urllib baut fuer jede Anfrage eine neue TLS-Verbindung auf, das kostet
#    je Anfrage etwa so viel wie die Anfrage selbst. Downloads laufen weiter ueber urllib (Weiterleitungen zum CDN).
_POOL_MAX = 8        # unbenutzte Verbindungen je Host
_POOL_IDLE = 50      # Sekunden; laenger unbenutzte Verbindungen werden geschlossen (Server schliessen sie ohnehin)
_pool = {}           # Host -> [(Verbindung, zuletzt benutzt)]
_pool_lock = threading.Lock()


def _take_conn(host, timeout):
    """-> (Verbindung, wiederverwendet)."""
    now, stale = time.monotonic(), []
    found = None
    with _pool_lock:
        idle = _pool.get(host) or []
        while idle:
            c, t = idle.pop()
            if now - t < _POOL_IDLE:
                found = c
                break
            stale.append(c)
    for c in stale:
        c.close()
    if found is not None:
        return found, True
    return http.client.HTTPSConnection(host, timeout=timeout, context=_tls), False


def _give_conn(host, c):
    with _pool_lock:
        idle = _pool.setdefault(host, [])
        if len(idle) < _POOL_MAX:
            idle.append((c, time.monotonic()))
            return
    c.close()


def close_connections():
    """Schliesst alle unbenutzten offenen Verbindungen."""
    with _pool_lock:
        conns = [c for idle in _pool.values() for c, _t in idle]
        _pool.clear()
    for c in conns:
        c.close()


def _direct(host):
    """True, wenn fuer host kein Proxy eingestellt ist (Proxys beachtet nur urllib)."""
    proxies = urllib.request.getproxies()
    return not (proxies.get("https") or proxies.get("all")) or bool(urllib.request.proxy_bypass(host))


def _keepalive(url, headers=None, data=None, timeout=25):
    """Anfrage ueber eine offene Verbindung, Antwort gzip-komprimiert. -> Bytes des Inhalts, oder None, wenn urllib
    sie erledigen soll (Weiterleitung, Proxy, kein https). Fehler als ApiError wie bei _open."""
    u = urllib.parse.urlsplit(url)
    if u.scheme != "https" or not u.hostname or not _direct(u.hostname):
        return None
    host = u.netloc
    path = (u.path or "/") + ("?" + u.query if u.query else "")
    h = dict(_headers(host, headers), **{"Accept-Encoding": "gzip"})
    for attempt in (1, 2):
        c, reused = _take_conn(host, timeout)
        try:
            c.request("POST" if data is not None else "GET", path, body=data, headers=h)
            r = c.getresponse()
            raw = r.read()
        except (OSError, http.client.HTTPException) as e:
            c.close()
            # Der Server hat eine unbenutzte Verbindung inzwischen geschlossen: einmal mit neuer Verbindung
            if reused and attempt == 1 and isinstance(e, (ConnectionError, http.client.HTTPException, ssl.SSLError)):
                continue
            raise ApiError(_("Netzwerkfehler ({reason})").format(reason=e), "net") from e
        if r.will_close:
            c.close()
        else:
            _give_conn(host, c)
        if 300 <= r.status < 400:
            return None
        if r.status >= 400:
            raise _http_error(r.status, host)
        if (r.getheader("Content-Encoding") or "").lower() == "gzip":
            try:
                raw = gzip.decompress(raw)
            except (OSError, EOFError) as e:
                raise ApiError(_("Ungültige Antwort (kein JSON)"), "other") from e
        return raw
    return None


def http_json(url, headers=None, body=None):
    data = None
    h = dict(headers or {})
    if body is not None:
        data = json.dumps(body).encode()
        h["Content-Type"] = "application/json"
    raw = _keepalive(url, h, data)
    if raw is None:
        with _open(url, h, data=data) as r:
            raw = r.read()
    try:
        return json.loads(raw.decode("utf-8"))
    except ValueError:
        raise ApiError(_("Ungültige Antwort (kein JSON)"), "other")


def http_text(url, headers=None, limit=4 << 20, timeout=25):
    """Textseite (https, UTF-8) mit Groessengrenze."""
    if urllib.parse.urlparse(url).scheme != "https":
        raise ApiError(_("Download nur über https erlaubt"), "download")
    with _open(url, headers, timeout=timeout) as r:
        try:
            raw = r.read(limit + 1)
        except (OSError, http.client.HTTPException) as e:
            raise ApiError(_("Netzwerkfehler ({reason})").format(reason=e), "net") from e
    if len(raw) > limit:
        raise ApiError(_("Antwort zu groß"), "other")
    return raw.decode("utf-8", "replace")


def fmt_size(n):
    n = float(n or 0)
    for unit in ("B", "KB", "MB"):
        if n < 1024 or unit == "MB":
            if unit == "B":
                return f"{n:.0f} {unit}"
            text = f"{n:.1f} {unit}"
            return text.replace(".", ",") if current() == "de" else text
        n /= 1024
    return ""


def download_file(url, dest, limit=MAX_DOWNLOAD, cancel=None, headers=None, progress=None, timeout=DL_TIMEOUT):
    """Laedt url nach dest -> Bytes. progress(geladen, gesamt|None) nach jedem Block.
    Fehler als ApiError: stall (timeout s ohne Daten), net (Abbruch, unvollstaendig), cancel, http, ..."""
    if urllib.parse.urlparse(url).scheme != "https":
        raise ApiError(_("Download nur über https erlaubt"), "download")
    with _open(url, headers, timeout=timeout) as r:
        size = r.headers.get("Content-Length")
        size = int(size) if size and size.isdigit() else None
        if size and size > limit:
            raise ApiError(_("Download zu groß (>300 MB)"), "other")
        total = 0
        if progress:
            progress(0, size)
        with open(dest, "wb") as f:
            while True:
                if cancel is not None and cancel.is_set():
                    raise ApiError(_("Abgebrochen"), "cancel")
                try:
                    chunk = r.read(1 << 16)
                except (TimeoutError, socket.timeout) as e:
                    raise ApiError(_("keine Daten seit {seconds} s – Verbindung hängt").format(seconds=timeout), "stall") from e
                except (OSError, http.client.HTTPException) as e:
                    raise ApiError(_("Verbindung abgebrochen ({error})").format(error=e.__class__.__name__), "net") from e
                if not chunk:
                    break
                total += len(chunk)
                if total > limit:
                    raise ApiError(_("Download zu groß (>300 MB)"), "other")
                f.write(chunk)
                if progress:
                    progress(total, size)
    if size is not None and total < size:
        raise ApiError(_("Download unvollständig ({got} von {total})").format(got=fmt_size(total), total=fmt_size(size)), "net")
    return total


def check_zip(path):
    """Keine Zip -> kind=download (falsche Antwort, naechster Weg); CRC-Fehler -> kind=corrupt (neuer Versuch)."""
    if not zipfile.is_zipfile(path):
        raise ApiError(_("Antwort ist keine Zip-Datei"), "download")
    try:
        with zipfile.ZipFile(path) as z:
            bad = z.testzip()
    except Exception as e:  # noqa: BLE001 - jede Lese-/Entpack-Ausnahme heisst: Datei kaputt
        raise ApiError(_("Zip-Datei beschädigt ({error})").format(error=e), "corrupt") from e
    if bad:
        raise ApiError(_("Zip-Datei beschädigt ({error})").format(error=bad), "corrupt")
