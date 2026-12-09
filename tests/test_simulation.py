import json
"""The Simulation workflow: real code path, stand-in TMDB and MDBList, nothing saved."""
import importlib
import importlib.util
import os
import shutil
import sys
import datetime as dt

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)


def test_simulation_shows_every_title_and_never_touches_real_files(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("TODAY", "2026-12-05")
    monkeypatch.setenv("LOOKAHEAD_DAYS", "7")     # (the scenario below was written for a week ahead)
    monkeypatch.setenv("TMDB_API_KEY", "simulated")
    monkeypatch.setenv("MDBLIST_API_KEY", "simulated")
    monkeypatch.delenv("SIM_REAL_TMDB", raising=False)
    monkeypatch.setenv("SIM_FRESH", "1")         # from nothing, whatever the real cache.json holds
    import scrape_to_mdblist as s
    s = importlib.reload(s)
    # the Simulation run from a copy, with its own fixes.json: a slip in your real fixes.json never fails the tests
    # (which would stop the nightly update) and your own fixes and manual adds can't change what's expected here
    src = tmp_path / "src"
    src.mkdir()
    shutil.copy(os.path.join(ROOT, "simulate.py"), src)
    (src / "fixes.json").write_text(json.dumps({"fixes": {}, "manual_adds": []}))
    spec = importlib.util.spec_from_file_location("simulate", src / "simulate.py")
    simulate = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(simulate)
    calls = []
    monkeypatch.setattr(s.time, "sleep", lambda *_: None)
    monkeypatch.setattr(s, "scrape_month", lambda y, u: [(dt.date(2026, 12, 1), "Alien (4K)"),
                                                         (dt.date(2026, 12, 3), "Heat (4K)")] if "2026/12" in u else [])
    cal = ("movies[1] = {title: 'Euphoria: Season Three', year: '2026', releasedate: 'December 09, 2026'};\n"
           "movies[2] = {title: 'Obscure Thing 4K', year: '2001', releasedate: 'December 04, 2026'};\n"
           "movies[3] = {title: 'Later Film 4K', year: '2026', releasedate: 'December 22, 2026'};\n"
           "movies[4] = {title: 'Too Far Film 4K', year: '2026', releasedate: 'January 12, 2027'};\n"
           "movies[5] = {id: 10, title: 'Old Film 4K', title_keywords: 'Old-Film-4K', year: '1990', releasedate: 'March 06, 2018'};\n"
           "movies[6] = {id: 11, title: 'Old Film 4K', title_keywords: 'Old-Film-4K', year: '1990', releasedate: 'December 20, 2026'};")
    specs = {"10": "HDR: HDR10", "11": "HDR: Dolby Vision, HDR10"}   # the new disc adds Dolby Vision

    def fetch(u, h=None, timeout=60):
        if "blu-ray.com/movies/releasedates" in u:
            return 200, cal
        if "-Blu-ray/" in u:
            return 200, "Resolution: Native 4K (2160p) " + specs[u.rstrip("/").rsplit("/", 1)[1]] + " Aspect ratio: 2.39:1"
        calls.append(u)
        return None, "offline"
    monkeypatch.setattr(s, "fetch", fetch)
    fixes_before = open(os.path.join(ROOT, "fixes.json")).read()
    cache_file = os.path.join(ROOT, "cache.json")
    cache_before = open(cache_file, "rb").read() if os.path.exists(cache_file) else None
    out = tmp_path / "sim.md"
    wanted, left, exit_msg = simulate.simulate(out_path=str(out))
    assert exit_msg is None
    titles = [e["title"] for e in wanted["4K"]]
    assert titles == ["[blu-ray.com] Obscure Thing (2001)", "Heat (4K)", "Alien (4K)"]   # newest first, every candidate
    assert [e["title"] for e in wanted["Blu-ray (no 4K)"]] == ["[blu-ray.com BD] Euphoria: Season Three"]
    report = out.read_text()
    assert "MDBList was never contacted" in report and "Heat (4K)" in report and "Euphoria" in report
    coming = report.split("## Coming up")[1].split("\n## ")[0]
    assert "Tue Dec 22 | Later Film (2026) | 4K" in coming     # a month ahead: shown, but not in the lists
    assert "Too Far Film" not in report.split("## 4K list")[0]  # beyond the month: not shown
    assert "| Sun Dec 27 | Old Film (1990) | adds Dolby Vision" in coming   # out Dec 20, goes in a week later
    assert not any("mdblist" in u for u in calls)
    assert open(os.path.join(ROOT, "fixes.json")).read() == fixes_before
    assert (open(cache_file, "rb").read() if os.path.exists(cache_file) else None) == cache_before   # untouched
    # run again with a cache.json saying the lists already hold exactly this: the stand-in lists start as those
    # real lists, so the preview shows no rebuild and only the calls a real run would make
    (src / "cache.json").write_text(json.dumps({
        "__synced__": [{"type": e["type"], "imdb": e["imdb"]} for e in wanted["4K"]],
        "__synced_bd__": [{"type": e["type"], "imdb": e["imdb"]} for e in wanted["Blu-ray (no 4K)"]]}))
    monkeypatch.setenv("SIM_FRESH", "0")
    spec.loader.exec_module(simulate)
    wanted2, _, exit2 = simulate.simulate(out_path=str(out))
    assert exit2 is None and [e["imdb"] for e in wanted2["4K"]] == [e["imdb"] for e in wanted["4K"]]
    assert not any("didn't match what was saved" in n for n in s.REPORT["notes"])
