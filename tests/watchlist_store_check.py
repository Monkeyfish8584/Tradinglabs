import base64, json, os, sys, urllib.error
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import watchlist_store as w


def err(code):
    return urllib.error.HTTPError("u", code, "x", {}, None)


def test_clean():
    assert w.clean([" nvda", "NVDA", "bad ticker!", "brk-b", "", None]) == ["NVDA", "BRK-B"]
    assert len(w.clean([f"T{i}" for i in range(300)])) == 100


def test_read_distinguishes_unavailable_from_empty():
    assert w.read_remote(lambda m, u, b, t: {"tickers": []}) == []
    def boom(m, u, b, t): raise OSError("down")
    assert w.read_remote(boom) is None


def test_write_creates_branch_then_file_and_sends_clean_tickers():
    calls = []
    def http(method, url, body, token):
        calls.append((method, url.replace(w.API, ""), body))
        if method == "GET" and "/contents/" in url: raise err(404)
        if method == "GET" and url.endswith("/branches/" + w.BRANCH): raise err(404)
        if method == "GET" and url == w.API: return {"default_branch": "main"}
        if "/git/ref/heads/main" in url: return {"object": {"sha": "abc"}}
        return {}
    ok, _ = w.write_remote(["nvda", "msft"], "tok", http, names={"NVDA": "NVIDIA", "OTHER": "x"})
    assert ok
    kinds = [(m, u.split("?")[0]) for m, u, _ in calls]
    assert ("POST", "/git/refs") in kinds and kinds[-1] == ("PUT", "/contents/watchlist.json")
    put = calls[-1][2]
    assert put["branch"] == w.BRANCH and "sha" not in put
    saved = json.loads(base64.b64decode(put["content"]))
    assert saved["tickers"] == ["NVDA", "MSFT"] and saved["names"] == {"NVDA": "NVIDIA"}  # names only for saved tickers


def test_write_updates_existing_file_with_sha_and_reports_refusals():
    seen = {}
    def http(method, url, body, token):
        if method == "GET": return {"sha": "s1"}
        seen.update(body); return {}
    assert w.write_remote(["AAPL"], "tok", http)[0] and seen["sha"] == "s1"
    def refuse(method, url, body, token): raise err(403)
    ok, msg = w.write_remote(["AAPL"], "tok", refuse)
    assert not ok and "403" in msg
    assert w.write_remote(["AAPL"], None)[0] is False


def test_merge_save_keeps_other_tabs_changes():
    saved = {"tickers": ["USAR", "NVDA", "UUUU"], "names": {"UUUU": "Energy Fuels"}}
    puts = []
    def http(method, url, body, token):
        if method == "GET": return {"sha": "s", "content": base64.b64encode(json.dumps(saved).encode()).decode()}
        puts.append(json.loads(base64.b64decode(body["content"]))); return {}
    out = {}
    # A stale tab that only knows USAR adds NFLX: NVDA and UUUU saved by another tab survive.
    assert w.write_remote(["USAR", "NFLX"], "tok", http, added=["NFLX"], removed=[], result=out)[0]
    assert puts[-1]["tickers"] == ["USAR", "NVDA", "UUUU", "NFLX"] and out["tickers"] == puts[-1]["tickers"] and puts[-1]["names"] == {"UUUU": "Energy Fuels"}
    # An explicit removal removes only that ticker.
    assert w.write_remote(["USAR"], "tok", http, added=[], removed=["NVDA"])[0]
    assert puts[-1]["tickers"] == ["USAR", "UUUU"]
    # Legacy call (no added/removed) still overwrites.
    assert w.write_remote(["AAPL"], "tok", http)[0] and puts[-1]["tickers"] == ["AAPL"]
    assert w.merge_lists([], ["A", "B"], [], ["B"]) == ["A"]


if __name__ == "__main__":
    for k, f in list(globals().items()):
        if k.startswith("test_"):
            f()
    print("Watchlist store checks passed.")
