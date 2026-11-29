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


if __name__ == "__main__":
    for k, f in list(globals().items()):
        if k.startswith("test_"):
            f()
    print("Watchlist store checks passed.")
