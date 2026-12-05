"""The Test sources workflow still runs against the main script's readers (nothing real is contacted)."""
import importlib
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)


def test_source_test_runs_the_daily_readers(monkeypatch):
    monkeypatch.setenv("TMDB_API_KEY", "x")
    monkeypatch.setenv("MDBLIST_API_KEY", "x")
    import scrape_to_mdblist as s
    s = importlib.reload(s)
    import source_test
    source_test = importlib.reload(source_test)
    monkeypatch.setattr(s, "fetch", lambda *a, **k: (None, "offline"))
    monkeypatch.setattr(s.time, "sleep", lambda *_: None)
    monkeypatch.setattr(s, "scrape_month", lambda y, u: [])
    names = [n for n, _ in source_test.real_sources()]
    assert {"physicalmedia.news", "blu-ray.com calendar", "releases.com", "HD Report"} <= set(names)
