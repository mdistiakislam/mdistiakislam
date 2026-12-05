#!/usr/bin/env python3
"""Auto-update the profile README numbers and the snake graph.

Runs in GitHub Actions every morning. It fetches the public
contributions page for mdistiakislam, parses the real daily counts,
and updates README.md, stats-3d.svg and snake.svg in place.
If the fetch fails, it exits quietly without changing anything.
Only numbers that come from that page are ever written.
"""
import re
import urllib.request
from collections import Counter
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
USER = "mdistiakislam"
URL = f"https://github.com/users/{USER}/contributions"
COLORS = ["#161b22", "#0e4429", "#006d32", "#26a641", "#39d353"]


def fetch_series():
    req = urllib.request.Request(URL, headers={"User-Agent": "Mozilla/5.0"})
    html = urllib.request.urlopen(req, timeout=30).read().decode("utf-8", "ignore")
    m = re.search(r"(\d+)\s+contributions\s+in the last year", html)
    if not m:
        raise ValueError("total contributions not found in page")
    total = int(m.group(1))
    cells = re.findall(
        r'data-date="(\d{4}-\d{2}-\d{2})".*?<tool-tip[^>]*>([^<]+)</tool-tip>',
        html, re.S)
    series = []
    for iso, tip in cells:
        mm = re.match(r"(\d+) contributions?", tip)
        count = int(mm.group(1)) if mm else 0
        level = 0 if count == 0 else 1 if count <= 2 else 2 if count <= 5 else 3 if count <= 10 else 4
        series.append({"date": iso, "count": count, "level": level})
    series.sort(key=lambda s: s["date"])
    if sum(s["count"] for s in series) != total:
        raise ValueError(f"parsed total {sum(s['count'] for s in series)} != page total {total}")
    return total, series


def streaks(series):
    longest = cur = 0
    for s in series:
        cur = cur + 1 if s["count"] > 0 else 0
        longest = max(longest, cur)
    cur = 0
    for s in reversed(series):
        if s["count"] > 0:
            cur += 1
        else:
            break
    return longest, cur


def snake_svg(total, series):
    start = date(2025, 11, 30)
    rects = []
    for s in series:
        y, m, d = map(int, s["date"].split("-"))
        delta = (date(y, m, d) - start).days
        col, row = delta // 7, delta % 7
        x, yy = 60 + col * 20, 95 + row * 22
        rects.append(
            f'<rect x="{x}" y="{yy}" width="16" height="16" rx="3" '
            f'fill="{COLORS[s["level"]]}"><title>{s["count"]} contributions on {s["date"]}</title></rect>')
    pts = []
    for row in range(7):
        cols = range(53) if row % 2 == 0 else range(52, -1, -1)
        for col in cols:
            pts.append((60 + col * 20 + 8, 95 + row * 22 + 8))
    d = "M " + " L ".join(f"{x} {y}" for x, y in pts)
    best = max(series, key=lambda s: s["count"])
    mon = Counter()
    for s in series:
        mon[s["date"][:7]] += s["count"]
    best_month, best_month_count = max(mon.items(), key=lambda kv: kv[1])
    best_month_name = date(int(best_month[:4]), int(best_month[5:7]), 1).strftime("%b")
    best_day = date(*map(int, best["date"].split("-"))).strftime("%b %-d")
    active = sum(1 for s in series if s["count"] > 0)
    grid = "\n    ".join(rects)
    return f'''<svg xmlns="http://www.w3.org/2000/svg" width="1200" height="320" viewBox="0 0 1200 320">
  <rect width="1200" height="320" rx="24" fill="#0f172a"/>
  <text x="600" y="48" font-family="Arial, sans-serif" font-size="28" font-weight="bold" text-anchor="middle" fill="#ffffff">Contribution Snake</text>
  <text x="600" y="74" font-family="Arial, sans-serif" font-size="17" text-anchor="middle" fill="#94a3b8">{total} total contributions  •  {active} active days  •  The snake eats your contributions</text>
  {grid}
  <path id="snakepath" d="{d}" fill="none" stroke="#39d353" stroke-width="10" stroke-linecap="round" stroke-linejoin="round" opacity="0.55" pathLength="100" stroke-dasharray="100" stroke-dashoffset="100">
    <animate attributeName="stroke-dashoffset" values="100;0" dur="30s" repeatCount="indefinite"/>
  </path>
  <g>
    <circle r="11" fill="#39d353" stroke="#0f172a" stroke-width="2">
      <animateMotion dur="30s" repeatCount="indefinite" rotate="auto"><mpath href="#snakepath"/></animateMotion>
    </circle>
    <circle r="3" fill="#0f172a">
      <animateMotion dur="30s" repeatCount="indefinite" rotate="auto"><mpath href="#snakepath"/></animateMotion>
    </circle>
  </g>
  <g font-family="Arial, sans-serif" font-size="15" fill="#94a3b8">
    <text x="60" y="285">Less</text>
    <rect x="105" y="272" width="16" height="14" rx="3" fill="#161b22"/><rect x="127" y="272" width="16" height="14" rx="3" fill="#0e4429"/><rect x="149" y="272" width="16" height="14" rx="3" fill="#006d32"/><rect x="171" y="272" width="16" height="14" rx="3" fill="#26a641"/><rect x="193" y="272" width="16" height="14" rx="3" fill="#39d353"/>
    <text x="215" y="285">More</text>
    <text x="1140" y="285" text-anchor="end">Best day: {best["count"]} on {best_day}  •  Best month: {best_month_name}, {best_month_count}</text>
  </g>
</svg>'''


def main():
    try:
        total, series = fetch_series()
    except Exception as exc:  # noqa: BLE001 - a failed fetch must not break the profile
        print(f"fetch failed, leaving profile unchanged: {exc}")
        return
    longest, current = streaks(series)
    active = sum(1 for s in series if s["count"] > 0)
    first, last = series[0]["date"], series[-1]["date"]
    changed = []

    readme = ROOT / "README.md"
    text = readme.read_text()
    new_text = re.sub(r"\b\d+ total contributions\b", f"{total} total contributions", text)
    new_text = re.sub(r"\b\d+ contributions\b", f"{total} contributions", new_text)
    # stats table row: total + date range + active days + best day
    best = max(series, key=lambda s: s["count"])
    best_day = date(*map(int, best["date"].split("-"))).strftime("%b %-d")
    first_fmt = date(*map(int, first.split("-"))).strftime("%b %-d, %Y")
    last_fmt = date(*map(int, last.split("-"))).strftime("%b %-d, %Y")
    new_text = re.sub(
        r"\*\*Total Contributions\*\* \| \*\*\d+\*\* \([^)]+\) — [^\n|]+",
        f"**Total Contributions** | **{total}** ({first_fmt} - {last_fmt}) — {active} active days, best day {best['count']} on {best_day} ",
        new_text)
    if new_text != text:
        readme.write_text(new_text)
        changed.append("README.md")

    stats = ROOT / "stats-3d.svg"
    st = stats.read_text()
    new_st = re.sub(r"\d+ contributions  •  \d+ active days", f"{total} contributions  •  {active} active days", st)
    new_st = re.sub(r">\d+</text>\n    <text x=\"225\" y=\"190\"", f">{total}</text>\n    <text x=\"225\" y=\"190\"", new_st)
    if new_st != st:
        stats.write_text(new_st)
        changed.append("stats-3d.svg")

    snake = ROOT / "snake.svg"
    new_snake = snake_svg(total, series)
    if snake.read_text() != new_snake:
        snake.write_text(new_snake)
        changed.append("snake.svg")

    print(f"total={total} active={active} longest_streak={longest} current_streak={current} changed={changed}")


if __name__ == "__main__":
    main()
