"""Keep the watchlist's ticker list on a GitHub branch so it survives app restarts and so the
nightly jobs can read it. Only ever writes watchlist.json on the watchlist-data branch.

Reads need no key (public repo). Writes need a fine-grained token in the app secrets.
"""
import base64
import json
import re
import urllib.error
import urllib.request
from datetime import datetime, timezone

REPO = "Monkeyfish8584/tradinglabs"
BRANCH = "watchlist-data"
PATH = "watchlist.json"
RAW_URL = f"https://raw.githubusercontent.com/{REPO}/{BRANCH}/{PATH}"
API = f"https://api.github.com/repos/{REPO}"
_TICKER = re.compile(r"^[A-Z0-9][A-Z0-9.\-^=]{0,14}$")


def clean(tickers):
    out = []
    for t in tickers or []:
        if t is None:
            continue
        t = str(t).strip().upper()
        if _TICKER.match(t) and t not in out:
            out.append(t)
    return out[:100]


def _call(method, url, token=None, body=None, timeout=15):
    headers = {"User-Agent": "tradinglabs-macro-desk", "Accept": "application/vnd.github+json"}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(url, data=data, headers=headers, method=method)
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read().decode() or "{}")


def read_remote(http=None):
    """Saved tickers, or None when the file cannot be read (so callers do not mistake it for empty)."""
    try:
        if http:
            payload = http("GET", RAW_URL, None, None)
        else:
            req = urllib.request.Request(RAW_URL, headers={"User-Agent": "tradinglabs-macro-desk"})
            with urllib.request.urlopen(req, timeout=5) as r:
                payload = json.loads(r.read().decode())
        return clean(payload.get("tickers"))
    except Exception:
        return None


def merge_lists(current, mine, added, removed):
    """The saved list is the base. Take out only what this session removed, add only what this session added,
    so a second open tab with an old copy can never wipe another tab's changes."""
    removed = set(clean(removed))
    if not current:
        return [t for t in clean(mine) if t not in removed]
    merged = [t for t in clean(current) if t not in removed]
    return merged + [t for t in clean(added) if t not in merged and t not in removed]


def write_remote(tickers, token, http=None, names=None, added=None, removed=None, result=None):
    """Save the ticker list. Returns (ok, message). Creates the branch on first use.

    With `added` / `removed` (what this session changed) the save is merged with whatever is saved now, instead of
    overwriting it. `result`, when given, receives the list that was actually saved under "tickers".
    """
    if not token:
        return False, "No GitHub token is set, so the watchlist is not synced."
    call = http or (lambda m, u, b, t: _call(m, u, t, b))
    body_tickers = clean(tickers)
    try:
        sha = None
        saved_names = {}
        try:
            cur = call("GET", f"{API}/contents/{PATH}?ref={BRANCH}", None, token)
            sha = cur.get("sha")
            if added is not None or removed is not None:
                try:
                    saved = json.loads(base64.b64decode(cur.get("content") or "").decode())
                    body_tickers = merge_lists(clean(saved.get("tickers")), tickers, added or [], removed or [])
                    saved_names = saved.get("names") if isinstance(saved.get("names"), dict) else {}
                except Exception:
                    body_tickers = merge_lists([], tickers, added or [], removed or [])
        except urllib.error.HTTPError as e:
            if e.code != 404:
                raise
            # branch or file missing: make the branch from the default branch head if needed
            try:
                call("GET", f"{API}/branches/{BRANCH}", None, token)
            except urllib.error.HTTPError as e2:
                if e2.code != 404:
                    raise
                repo = call("GET", API, None, token)
                head = call("GET", f"{API}/git/ref/heads/{repo['default_branch']}", None, token)
                call("POST", f"{API}/git/refs", {"ref": f"refs/heads/{BRANCH}", "sha": head["object"]["sha"]}, token)
        clean_names = {t: str(n)[:80] for t, n in {**saved_names, **(names or {})}.items() if t in body_tickers and n}
        if result is not None:
            result["tickers"] = body_tickers
        content = json.dumps({"tickers": body_tickers, "names": clean_names, "updated": datetime.now(timezone.utc).isoformat(timespec="seconds")})
        payload = {"message": "Update watchlist", "branch": BRANCH,
                   "content": base64.b64encode(content.encode()).decode()}
        if sha:
            payload["sha"] = sha
        call("PUT", f"{API}/contents/{PATH}", payload, token)
        return True, "Saved."
    except urllib.error.HTTPError as e:
        return False, f"GitHub refused the save (HTTP {e.code}). Check the token has Contents: write on this repo."
    except Exception as e:  # network trouble: the local copy is still fine
        return False, f"Could not reach GitHub: {e}"
