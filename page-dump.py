"""Prints the exact layout of the two working sources into the log (changes nothing)."""
import re, time
import requests

H = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0 Safari/537.36",
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "Accept-Language": "en-GB,en;q=0.9",
}
DATE = re.compile(r"(Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)[a-z]*\.? \d{1,2},? 20\d\d|\d{1,2}/\d{1,2}/(20)?\d\d", re.I)


def get(url):
    r = requests.get(url, headers=H, timeout=60)
    print(f"### {url}\n### status {r.status_code}, length {len(r.text)}")
    return r.text


for month in (12, 1):
    page = get(f"https://www.blu-ray.com/movies/releasedates.php?year=2026&month={month}")
    lines = page.splitlines()
    objs = [i for i, l in enumerate(lines) if l.strip().startswith("movies[")]
    print(f"### {len(objs)} movies[] lines")
    for i in objs[:3]:
        print("FULL>", lines[i].strip()[:3000])
    for i, l in enumerate(lines):
        if "Jerry Maguire" in l and i not in objs:
            print("JM>", l.strip()[:600])
    # what the page does with the movies[] data (the code that draws the list)
    for i, l in enumerate(lines):
        if re.search(r"movies\[i\]|movies\.length|for \(|releasetimestamp|releasedate", l) and not l.strip().startswith("movies["):
            print("JS>", l.strip()[:400])
    print("### last 2 movies[] lines:")
    for i in objs[-2:]:
        print("FULL>", lines[i].strip()[:3000])
    time.sleep(5)

page = get("https://hd-report.com/?p=89423")
lines = [l.strip() for l in page.splitlines() if l.strip()]
jm = [i for i, l in enumerate(lines) if "Jerry Maguire" in l or "Jerry Macguire" in l]
print("### lines around Jerry Maguire:")
for i in jm[:2]:
    for l in lines[max(0, i - 25):i + 5]:
        print("HDR>", l[:400])
    print("-----")
print("### every line with a date (first 60):")
n = 0
for l in lines:
    if DATE.search(l) and n < 60:
        print("DATE>", re.sub(r"<a [^>]*>.*?</a>", "[link]", l)[:300])
        n += 1
