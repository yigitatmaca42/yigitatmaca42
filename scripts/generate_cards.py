#!/usr/bin/env python3
"""Generate the profile statistics cards as SVG files.

Runs in GitHub Actions with the built-in GITHUB_TOKEN (no extra secrets).
Usage:
    python3 scripts/generate_cards.py --user yigitatmaca42 --out dist
    python3 scripts/generate_cards.py --mock data.json --out dist   # offline test
"""
import argparse
import datetime as dt
import json
import os
import urllib.request
from html import escape
from pathlib import Path

# ----------------------------------------------------------------- theme ---
BG = "#0d1117"
BORDER = "#30363d"
TITLE = "#f7c948"
TEXT = "#c9d1d9"
MUTED = "#8b949e"
ACCENT = "#f7c948"
FONT = "'Segoe UI', Ubuntu, 'Helvetica Neue', Sans-Serif"
CARD_W, CARD_H = 495, 195

API = "https://api.github.com/graphql"


# ------------------------------------------------------------------ data ---
def gql(query, token, variables=None):
    body = json.dumps({"query": query, "variables": variables or {}}).encode()
    req = urllib.request.Request(API, data=body, headers={
        "Authorization": f"bearer {token}",
        "Content-Type": "application/json",
        "User-Agent": "profile-cards",
    })
    with urllib.request.urlopen(req, timeout=60) as r:
        data = json.load(r)
    if data.get("errors"):
        raise RuntimeError(data["errors"])
    return data["data"]


def fetch(login, token):
    base = gql("""
    query($login: String!) {
      user(login: $login) {
        createdAt
        followers { totalCount }
        pullRequests { totalCount }
        issues { totalCount }
        repositories(ownerAffiliations: OWNER, isFork: false, first: 100) {
          totalCount
          nodes {
            stargazerCount
            languages(first: 10, orderBy: {field: SIZE, direction: DESC}) {
              edges { size node { name color } }
            }
          }
        }
      }
    }""", token, {"login": login})["user"]

    created = dt.datetime.fromisoformat(base["createdAt"].replace("Z", "+00:00"))
    now = dt.datetime.now(dt.timezone.utc)
    commits, days = 0, {}
    start = created
    while start < now:
        end = min(start + dt.timedelta(days=365), now)
        cc = gql("""
        query($login: String!, $from: DateTime!, $to: DateTime!) {
          user(login: $login) {
            contributionsCollection(from: $from, to: $to) {
              totalCommitContributions
              restrictedContributionsCount
              contributionCalendar { weeks { contributionDays { date contributionCount } } }
            }
          }
        }""", token, {"login": login, "from": start.isoformat(), "to": end.isoformat()})
        c = cc["user"]["contributionsCollection"]
        commits += c["totalCommitContributions"] + c["restrictedContributionsCount"]
        for w in c["contributionCalendar"]["weeks"]:
            for d in w["contributionDays"]:
                days[d["date"]] = d["contributionCount"]
        start = end

    langs = {}
    stars = 0
    for repo in base["repositories"]["nodes"]:
        stars += repo["stargazerCount"]
        for e in repo["languages"]["edges"]:
            n = e["node"]["name"]
            prev = langs.get(n, {"size": 0, "color": e["node"]["color"] or MUTED})
            prev["size"] += e["size"]
            langs[n] = prev

    return {
        "commits": commits,
        "prs": base["pullRequests"]["totalCount"],
        "issues": base["issues"]["totalCount"],
        "stars": stars,
        "repos": base["repositories"]["totalCount"],
        "followers": base["followers"]["totalCount"],
        "languages": langs,
        "days": days,
        "today": now.date().isoformat(),
    }


# ----------------------------------------------------------------- cards ---
def frame(title, inner, w=CARD_W, h=CARD_H):
    return f"""<svg xmlns="http://www.w3.org/2000/svg" width="{w}" height="{h}" viewBox="0 0 {w} {h}" role="img" aria-label="{escape(title)}">
<style>
  .t {{ font: 600 18px {FONT}; fill: {TITLE}; }}
  .l {{ font: 400 14px {FONT}; fill: {TEXT}; }}
  .v {{ font: 700 14px {FONT}; fill: {TEXT}; }}
  .m {{ font: 400 12px {FONT}; fill: {MUTED}; }}
  .big {{ font: 700 28px {FONT}; fill: {TEXT}; }}
  .bigA {{ font: 700 28px {FONT}; fill: {ACCENT}; }}
</style>
<rect x="0.5" y="0.5" rx="6" width="{w - 1}" height="{h - 1}" fill="{BG}" stroke="{BORDER}"/>
<text x="25" y="35" class="t">{escape(title)}</text>
{inner}
</svg>
"""


def fmt(n):
    return f"{n / 1000:.1f}k" if n >= 1000 else str(n)


def stats_card(d):
    rows = [
        ("Toplam Commit", d["commits"]),
        ("Toplam PR", d["prs"]),
        ("Toplam Issue", d["issues"]),
        ("Toplam Yıldız", d["stars"]),
        ("Açık Kaynak Depo", d["repos"]),
    ]
    out = []
    for i, (label, val) in enumerate(rows):
        y = 68 + i * 25
        out.append(f'<circle cx="31" cy="{y - 5}" r="4" fill="{ACCENT}"/>')
        out.append(f'<text x="45" y="{y}" class="l">{escape(label)}:</text>')
        out.append(f'<text x="220" y="{y}" class="v">{fmt(val)}</text>')
    # rank-style ring showing commits progress towards next hundred
    total = d["commits"]
    goal = max(100, ((total // 100) + 1) * 100)
    frac = total / goal
    r, cx, cy = 48, 400, 105
    import math
    circ = 2 * math.pi * r
    out.append(f'<circle cx="{cx}" cy="{cy}" r="{r}" fill="none" stroke="{BORDER}" stroke-width="7"/>')
    out.append(f'<circle cx="{cx}" cy="{cy}" r="{r}" fill="none" stroke="{ACCENT}" stroke-width="7" '
               f'stroke-linecap="round" stroke-dasharray="{circ * frac:.1f} {circ:.1f}" '
               f'transform="rotate(-90 {cx} {cy})"/>')
    out.append(f'<text x="{cx}" y="{cy + 2}" text-anchor="middle" class="big">{fmt(total)}</text>')
    out.append(f'<text x="{cx}" y="{cy + 22}" text-anchor="middle" class="m">commit</text>')
    return frame("Genel İstatistikler", "\n".join(out))


def lang_card(d, top=6):
    langs = sorted(d["languages"].items(), key=lambda kv: -kv[1]["size"])[:top]
    total = sum(v["size"] for _, v in langs) or 1
    out = []
    x, bar_w = 25, CARD_W - 50
    out.append('<mask id="bar"><rect x="25" y="55" width="%d" height="10" rx="5" fill="white"/></mask>' % bar_w)
    out.append('<g mask="url(#bar)">')
    for name, v in langs:
        w = bar_w * v["size"] / total
        out.append(f'<rect x="{x:.2f}" y="55" width="{w + 0.5:.2f}" height="10" fill="{v["color"]}"/>')
        x += w
    out.append("</g>")
    for i, (name, v) in enumerate(langs):
        col, row = i % 2, i // 2
        lx, ly = 25 + col * 230, 98 + row * 30
        pct = 100 * v["size"] / total
        out.append(f'<circle cx="{lx + 5}" cy="{ly - 5}" r="5" fill="{v["color"]}"/>')
        out.append(f'<text x="{lx + 18}" y="{ly}" class="l">{escape(name)}</text>')
        out.append(f'<text x="{lx + 200}" y="{ly}" text-anchor="end" class="m">%{pct:.1f}</text>')
    if not langs:
        out.append(f'<text x="25" y="100" class="m">Henüz dil verisi yok</text>')
    return frame("En Çok Kullandığım Diller", "\n".join(out))


def streaks(days, today):
    dates = sorted(days)
    longest = run = 0
    for ds in dates:
        run = run + 1 if days[ds] > 0 else 0
        longest = max(longest, run)
    # current streak: count back from today (today may still be empty)
    cur = 0
    day = dt.date.fromisoformat(today)
    if days.get(day.isoformat(), 0) == 0:
        day -= dt.timedelta(days=1)
    while days.get(day.isoformat(), 0) > 0:
        cur += 1
        day -= dt.timedelta(days=1)
    return cur, longest


def streak_card(d):
    total = sum(d["days"].values())
    cur, longest = streaks(d["days"], d["today"])
    cols = [("Toplam Katkı", total, "big"), ("Mevcut Seri", cur, "bigA"), ("En Uzun Seri", longest, "big")]
    out = []
    for i, (label, val, cls) in enumerate(cols):
        cx = 85 + i * 162
        out.append(f'<text x="{cx}" y="114" text-anchor="middle" class="{cls}">{fmt(val)}</text>')
        out.append(f'<text x="{cx}" y="162" text-anchor="middle" class="l">{escape(label)}</text>')
        unit = "katkı" if i == 0 else "gün"
        out.append(f'<text x="{cx}" y="180" text-anchor="middle" class="m">{unit}</text>')
    for i in (1, 2):
        x = 4 + i * 162
        out.append(f'<line x1="{x}" y1="62" x2="{x}" y2="182" stroke="{BORDER}"/>')
    out.append(f'<circle cx="247" cy="104" r="36" fill="none" stroke="{ACCENT}" stroke-width="3" opacity="0.35"/>')
    return frame("Katkı Serim", "\n".join(out))


def activity_card(d, n=30):
    today = dt.date.fromisoformat(d["today"])
    seq = [(today - dt.timedelta(days=n - 1 - i)) for i in range(n)]
    vals = [d["days"].get(x.isoformat(), 0) for x in seq]
    top = max(vals) or 1
    x0, x1, y0, y1 = 45, CARD_W - 20, 160, 60
    def px(i):
        return x0 + (x1 - x0) * i / (n - 1)
    def py(v):
        return y0 - (y0 - y1) * v / top
    pts = " ".join(f"{px(i):.1f},{py(v):.1f}" for i, v in enumerate(vals))
    area = f"{x0},{y0} {pts} {x1},{y0}"
    out = [
        '<defs><linearGradient id="g" x1="0" y1="0" x2="0" y2="1">'
        f'<stop offset="0" stop-color="{ACCENT}" stop-opacity="0.35"/>'
        f'<stop offset="1" stop-color="{ACCENT}" stop-opacity="0"/></linearGradient></defs>',
    ]
    for k in range(3):
        v = top * k / 2
        y = py(v)
        out.append(f'<line x1="{x0}" y1="{y:.1f}" x2="{x1}" y2="{y:.1f}" stroke="{BORDER}" stroke-dasharray="3 4"/>')
        out.append(f'<text x="{x0 - 8}" y="{y + 4:.1f}" text-anchor="end" class="m">{round(v)}</text>')
    out.append(f'<polygon points="{area}" fill="url(#g)"/>')
    out.append(f'<polyline points="{pts}" fill="none" stroke="{ACCENT}" stroke-width="2.2" stroke-linejoin="round"/>')
    for i, v in enumerate(vals):
        out.append(f'<circle cx="{px(i):.1f}" cy="{py(v):.1f}" r="2.4" fill="{ACCENT}"/>')
    for i in (0, n // 2, n - 1):
        out.append(f'<text x="{px(i):.1f}" y="{y0 + 20}" text-anchor="middle" class="m">{seq[i].strftime("%d.%m")}</text>')
    return frame("Son 30 Günlük Aktivitem", "\n".join(out))


# ------------------------------------------------------------------ main ---
def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--user", default=os.environ.get("GITHUB_REPOSITORY_OWNER", "yigitatmaca42"))
    ap.add_argument("--out", default="dist")
    ap.add_argument("--mock", help="JSON file with pre-fetched data (offline test)")
    a = ap.parse_args()

    if a.mock:
        data = json.loads(Path(a.mock).read_text(encoding="utf-8"))
    else:
        data = fetch(a.user, os.environ["GITHUB_TOKEN"])

    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    cards = {
        "stats.svg": stats_card(data),
        "languages.svg": lang_card(data),
        "streak.svg": streak_card(data),
        "activity.svg": activity_card(data),
    }
    for name, svg in cards.items():
        (out / name).write_text(svg, encoding="utf-8")
        print("wrote", out / name)


if __name__ == "__main__":
    main()
