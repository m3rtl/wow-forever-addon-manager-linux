"""Staende aus einem lokalen Klon von wow-ui-source, mit derselben Schnittstelle wie wfa_patchapi.GitHubSource."""
import subprocess
import threading


def fetch_missing(repo, wanted, commits):
    """Laedt die fehlenden unter den gewuenschten Blobs eines Teilklons in einer Anfrage."""
    base = ["git", "-C", str(repo)]
    listing = subprocess.run(base + ["rev-list", "--objects", "--missing=print", "--no-walk", *commits],
                             capture_output=True, check=True).stdout.decode("utf-8", "replace")
    missing = [ln[1:] for ln in listing.splitlines() if ln.startswith("?") and ln[1:] in wanted]
    if missing:
        subprocess.run(base + ["-c", "fetch.negotiationAlgorithm=noop", "fetch", "origin", "--no-tags",
                               "--no-write-fetch-head", "--recurse-submodules=no", "--filter=blob:none", "--stdin"],
                       input="\n".join(missing).encode(), check=True, capture_output=True)


class GitSource:
    parallel = 1

    def __init__(self, repo):
        self.repo = str(repo)
        self._trees = {}
        self._lock = threading.Lock()
        self._cat = None

    def git(self, *args):
        return subprocess.run(["git", "-C", self.repo, *args], capture_output=True, check=True).stdout

    def tree(self, ref):
        if ref not in self._trees:
            out = {}
            for line in self.git("ls-tree", "-r", "-z", ref).split(b"\0"):
                if line:
                    meta, path = line.split(b"\t", 1)
                    out[path.decode("utf-8", "replace")] = meta.split()[2].decode()
            self._trees[ref] = out
        return self._trees[ref]

    def fetch(self, *refs):
        """Holt fehlende Dateiinhalte eines Teilklons in einem Rutsch."""
        wanted = {s for ref in refs for p, s in self.tree(ref).items() if p.startswith("Interface/AddOns/")
                  and p.lower().endswith((".lua", ".xml", ".toc"))}
        self.fetch_blobs(wanted, *refs)

    def fetch_blobs(self, wanted, *refs):
        fetch_missing(self.repo, wanted, refs)

    def read(self, ref, path):
        sha = self.tree(ref).get(path)
        if not sha:
            return ""
        with self._lock:
            if self._cat is None:
                self._cat = subprocess.Popen(["git", "-C", self.repo, "cat-file", "--batch"], stdin=subprocess.PIPE,
                                             stdout=subprocess.PIPE)
            self._cat.stdin.write(sha.encode() + b"\n")
            self._cat.stdin.flush()
            head = self._cat.stdout.readline().split()
            data = self._cat.stdout.read(int(head[2]) + 1)[:-1]
        return data.decode("utf-8", "replace")
