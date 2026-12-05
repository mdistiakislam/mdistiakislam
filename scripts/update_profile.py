#!/usr/bin/env python3
"""Auto-update the profile README numbers, the snake graph, the monthly
chart, the latest blog posts and the 2026 goals progress.

Runs in GitHub Actions every morning. It fetches the public
contributions page for mdistiakislam, parses the real daily counts,
and updates README.md, stats-3d.svg, section-stats.svg, snake.svg and
monthly-chart.svg in place. It also fetches the latest published posts
from the public blog (istiakblog.vercel.app, Firestore) and refreshes
the "Latest on the blog" block in README.md.
If any fetch fails, it exits quietly without changing anything.
Only numbers that come from those pages are ever written.
"""
import json
import os
import re
import urllib.request
from collections import Counter
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
USER = "mdistiakislam"
URL = f"https://github.com/users/{USER}/contributions"
COLORS = ["#161b22", "#0e4429", "#006d32", "#26a641", "#39d353"]
BLOG_HOME = "https://istiakblog.vercel.app/"
DHAKA = timezone(timedelta(hours=6))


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


def monthly_totals(series):
    """Last 12 calendar months present in the series, oldest first."""
    mon = Counter()
    for s in series:
        mon[s["date"][:7]] += s["count"]
    months = sorted(mon)[-12:]
    return [(m, mon[m]) for m in months]


def monthly_chart_svg(series):
    months = monthly_totals(series)
    total = sum(c for _, c in months)
    first_m = datetime.strptime(months[0][0], "%Y-%m").strftime("%b %Y")
    last_m = datetime.strptime(months[-1][0], "%Y-%m").strftime("%b %Y")
    top = max(c for _, c in months) or 1
    baseline, max_h = 320, 200
    bars = []
    for i, (ym, count) in enumerate(months):
        x = 80 + i * 90
        h = round(count / top * max_h) if count else 0
        y = baseline - h
        label = datetime.strptime(ym, "%Y-%m").strftime("%b")
        bars.append(
            f'  <g font-family="Arial, sans-serif" text-anchor="middle">\n'
            f'    <rect x="{x}" y="{baseline}" width="64" height="{h}" rx="8" fill="#22c55e">\n'
            f'      <animate attributeName="y" from="{baseline}" to="{y}" dur="1s" fill="freeze"/>\n'
            f'      <animate attributeName="height" from="0" to="{h}" dur="1s" fill="freeze"/>\n'
            f'    </rect>\n'
            f'    <text x="{x + 32}" y="{y - 10}" font-size="18" font-weight="bold" fill="#ffffff">{count}</text>\n'
            f'    <text x="{x + 32}" y="{baseline + 28}" font-size="16" fill="#94a3b8">{label}</text>\n'
            f'  </g>')
    grid = "\n".join(bars)
    return f'''<svg xmlns="http://www.w3.org/2000/svg" width="1200" height="380" viewBox="0 0 1200 380">
  <rect width="1200" height="380" rx="24" fill="#0f172a"/>
  <text x="600" y="48" font-family="Arial, sans-serif" font-size="28" font-weight="bold" text-anchor="middle" fill="#ffffff">Monthly Contributions</text>
  <text x="600" y="74" font-family="Arial, sans-serif" font-size="17" text-anchor="middle" fill="#94a3b8">{first_m} – {last_m}  •  {total} contributions in the last 12 months</text>
{grid}
  <line x1="60" y1="{baseline}" x2="1140" y2="{baseline}" stroke="#334155" stroke-width="2"/>
</svg>'''


def fetch_firebase_config():
    """Firebase web config, read from the live public JS bundle at run time.

    The blog is a JS app backed by Firestore. Its Firebase web config
    (public web API key + database id) is shipped in the public JS
    bundle served to every visitor, so it is read from the live bundle
    instead of being stored in this repo.
    """
    req = urllib.request.Request(BLOG_HOME, headers={"User-Agent": "Mozilla/5.0"})
    home = urllib.request.urlopen(req, timeout=30).read().decode("utf-8", "ignore")
    m = re.search(r'src="(/assets/index-[^"]+\.js)"', home)
    if not m:
        raise ValueError("blog JS bundle not found on homepage")
    bundle_url = "https://istiakblog.vercel.app" + m.group(1)
    req = urllib.request.Request(bundle_url, headers={"User-Agent": "Mozilla/5.0"})
    bundle = urllib.request.urlopen(req, timeout=60).read().decode("utf-8", "ignore")
    keys = re.findall(r"AIza[0-9A-Za-z_\-]{20,}", bundle)
    dbm = re.search(r"firestoreDatabaseId:`([^`]+)`", bundle)
    projm = re.search(r"projectId:`([^`]+)`", bundle)
    if not keys or not dbm or not projm:
        raise ValueError("Firebase config not found in blog bundle")
    url = (f"https://firestore.googleapis.com/v1/projects/{projm.group(1)}"
           f"/databases/{dbm.group(1)}/documents:runQuery?key={keys[0]}")
    return url


def run_posts_query(url, limit):
    body = json.dumps({"structuredQuery": {
        "from": [{"collectionId": "posts"}],
        "where": {"fieldFilter": {"field": {"fieldPath": "status"},
                                  "op": "EQUAL", "value": {"stringValue": "published"}}},
        "orderBy": [{"field": {"fieldPath": "createdAt"}, "direction": "DESCENDING"}],
        "limit": limit}}).encode()
    last_exc = None
    for _attempt in range(3):
        try:
            req = urllib.request.Request(url, data=body,
                                         headers={"Content-Type": "application/json",
                                                  "User-Agent": "Mozilla/5.0"})
            out = json.load(urllib.request.urlopen(req, timeout=20))
            break
        except Exception as exc:  # noqa: BLE001 - retry once more
            last_exc = exc
    else:
        raise ValueError(f"Firestore query failed: {last_exc}")
    docs = []
    for item in out:
        doc = item.get("document")
        if not doc:
            continue
        f = doc.get("fields", {})
        title = f.get("title", {}).get("stringValue", "")
        # createdAt is stored as an ISO string in this blog, not a timestamp
        created = (f.get("createdAt", {}).get("stringValue", "")
                   or f.get("createdAt", {}).get("timestampValue", ""))
        if not title or not created:
            continue
        day = datetime.fromisoformat(created.replace("Z", "+00:00")).astimezone(DHAKA)
        docs.append({"title": title, "date": day.strftime("%b %-d, %Y")})
    return docs


def fetch_latest_posts(limit=3):
    """Latest published posts from the public blog."""
    url = fetch_firebase_config()
    posts = run_posts_query(url, limit)
    if not posts:
        raise ValueError("no published posts returned")
    return posts


def fetch_published_count():
    """Total number of published posts on the public blog."""
    url = fetch_firebase_config()
    return len(run_posts_query(url, 100))


def fetch_github_user_stats():
    """Followers, total stars and total forks from the public GitHub API.

    Uses GITHUB_TOKEN when the workflow provides it (authenticated
    requests get a much higher rate limit); without a token the
    unauthenticated 60-requests-per-hour limit can return 403, and the
    caller falls back to the values already in the README.
    """
    headers = {"User-Agent": "Mozilla/5.0", "Accept": "application/vnd.github+json"}
    token = os.environ.get("GITHUB_TOKEN")
    if token:
        headers["Authorization"] = f"Bearer {token}"
    req = urllib.request.Request(
        f"https://api.github.com/users/{USER}", headers=headers)
    user = json.load(urllib.request.urlopen(req, timeout=20))
    req = urllib.request.Request(
        f"https://api.github.com/users/{USER}/repos?per_page=100", headers=headers)
    repos = json.load(urllib.request.urlopen(req, timeout=20))
    stars = sum(r.get("stargazers_count", 0) for r in repos)
    forks = sum(r.get("forks_count", 0) for r in repos)
    return {"followers": user.get("followers", 0), "stars": stars, "forks": forks}


def goals_block(total, current_streak, stars, followers, published, today):
    lines = ["<!-- GOALS-START -->",
             f"| Goal | Target | Progress ({today}) |",
             "| --- | --- | --- |",
             f"| **Contributions** — keep building every day | 250 by Dec 31 | **{total} / 250** |",
             f"| **Stars** — earn my first stars on GitHub | 5 stars | **{stars} / 5** |",
             f"| **Followers** — grow the people following my work | 5 followers | **{followers} / 5** |",
             f"| **December streak** — code every day until Dec 31 | Daily to Dec 31 | **{current_streak}-day streak** |",
             f"| **Blog articles** — publish on টেককথা ও টিপস | 15 by Dec 31 | **{published} / 15** |",
             "<!-- GOALS-END -->"]
    return "\n".join(lines)


def blog_block(posts):
    lines = ["<!-- BLOG-LATEST-START -->",
             "- 📝 **Latest on the blog:**"]
    for p in posts:
        lines.append(f"  - [{p['title']}]({BLOG_HOME}) — {p['date']}")
    lines.append("<!-- BLOG-LATEST-END -->")
    return "\n".join(lines)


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
    # stats table rows: total + date range + active days + best day, streaks
    best = max(series, key=lambda s: s["count"])
    best_day = date(*map(int, best["date"].split("-"))).strftime("%b %-d")
    first_fmt = date(*map(int, first.split("-"))).strftime("%b %-d, %Y")
    last_fmt = date(*map(int, last.split("-"))).strftime("%b %-d, %Y")
    last_day_fmt = date(*map(int, last.split("-"))).strftime("%b %-d")
    new_text = re.sub(
        r"\*\*Total Contributions\*\* \| \*\*\d+\*\* \([^)]+\) — [^\n|]+",
        f"**Total Contributions** | **{total}** ({first_fmt} - {last_fmt}) — {active} active days, best day {best['count']} on {best_day} ",
        new_text)
    new_text = re.sub(
        r"\*\*Current Streak\*\* \| \*\*\d+ days?\*\* \([^)]+\)",
        f"**Current Streak** | **{current} {'day' if current == 1 else 'days'}** ({last_day_fmt})",
        new_text)
    new_text = re.sub(
        r"\*\*Longest Streak\*\* \| \*\*\d+ days?\*\*",
        f"**Longest Streak** | **{longest} days**",
        new_text)
    # monthly text table under the chart (keep the 12-month row in sync)
    months = monthly_totals(series)
    header = "| Month | " + " | ".join(
        datetime.strptime(m, "%Y-%m").strftime("%b") for m, _ in months) + " |"
    row = "| **Contributions** | " + " | ".join(str(c) for _, c in months) + " |"
    new_text = re.sub(r"\| Month \|(?:[^|\n]+\|)+\n\| ---.*\n\| \*\*Contributions\*\* \|[^\n]*",
                      f"{header}\n| " + " | ".join(["---"] * (len(months) + 1)) + " |\n" + row,
                      new_text)
    # latest blog posts block (between markers); leave unchanged on failure
    published_count = None
    try:
        posts = fetch_latest_posts()
        block = blog_block(posts)
        new_text, n = re.subn(
            r"<!-- BLOG-LATEST-START -->.*?<!-- BLOG-LATEST-END -->",
            lambda _: block, new_text, flags=re.S)
        if n:
            print(f"blog latest: {[p['title'][:40] for p in posts]}")
        published_count = fetch_published_count()
    except Exception as exc:  # noqa: BLE001
        print(f"blog fetch failed, leaving blog list unchanged: {exc}")
    # 2026 goals block (between markers). Contributions, streak and date
    # come from the contributions page fetched above, so they are always
    # fresh; stars, followers and blog count fall back to the values
    # already in the README when their fetch fails.
    try:
        stars_m = re.search(r"\| \*\*Stars\*\*.*?\| \*\*(\d+) / 5\*\*", new_text)
        followers_m = re.search(r"\| \*\*Followers\*\*.*?\| \*\*(\d+) / 5\*\*", new_text)
        blog_m = re.search(r"\| \*\*Blog articles\*\*.*?\| \*\*(\d+) / 15\*\*", new_text)
        stars = int(stars_m.group(1)) if stars_m else 0
        followers = int(followers_m.group(1)) if followers_m else 0
        count = int(blog_m.group(1)) if blog_m else None
        try:
            stats = fetch_github_user_stats()
            stars, followers = stats["stars"], stats["followers"]
        except Exception as exc:  # noqa: BLE001 - keep the README values
            print(f"github api failed, keeping goals stars/followers: {exc}")
        try:
            count = published_count if published_count is not None else fetch_published_count()
        except Exception as exc:  # noqa: BLE001 - keep the README value
            print(f"blog count failed, keeping goals blog count: {exc}")
        if count is None:
            raise ValueError("no blog count available")
        today = datetime.now(DHAKA).strftime("%b %-d, %Y")
        block = goals_block(total, current, stars, followers, count, today)
        new_text, n = re.subn(
            r"<!-- GOALS-START -->.*?<!-- GOALS-END -->",
            lambda _: block, new_text, flags=re.S)
        if n:
            print(f"goals: contributions={total} stars={stars} "
                  f"followers={followers} streak={current} blog={count}")
    except Exception as exc:  # noqa: BLE001
        print(f"goals update failed, leaving goals unchanged: {exc}")
    if new_text != text:
        readme.write_text(new_text)
        changed.append("README.md")

    stats = ROOT / "stats-3d.svg"
    st = stats.read_text()
    new_st = re.sub(r"\d+ contributions  •  \d+ active days", f"{total} contributions  •  {active} active days", st)
    new_st = re.sub(r">\d+</text>\n    <text x=\"225\" y=\"190\"", f">{total}</text>\n    <text x=\"225\" y=\"190\"", new_st)
    new_st = re.sub(r"Streak: \d+ days?", f"Streak: {current} {'day' if current == 1 else 'days'}", new_st)
    new_st = re.sub(r"Longest: \d+ days?", f"Longest: {longest} days", new_st)
    if new_st != st:
        stats.write_text(new_st)
        changed.append("stats-3d.svg")

    section_stats = ROOT / "section-stats.svg"
    ss = section_stats.read_text()
    new_ss = re.sub(r">\d+ contributions</text>", f">{total} contributions</text>", ss)
    if new_ss != ss:
        section_stats.write_text(new_ss)
        changed.append("section-stats.svg")

    snake = ROOT / "snake.svg"
    new_snake = snake_svg(total, series)
    if snake.read_text() != new_snake:
        snake.write_text(new_snake)
        changed.append("snake.svg")

    chart = ROOT / "monthly-chart.svg"
    new_chart = monthly_chart_svg(series)
    if not chart.exists() or chart.read_text() != new_chart:
        chart.write_text(new_chart)
        changed.append("monthly-chart.svg")

    print(f"total={total} active={active} longest_streak={longest} current_streak={current} changed={changed}")


if __name__ == "__main__":
    main()
