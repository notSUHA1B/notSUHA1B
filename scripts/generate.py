#!/usr/bin/env python3
"""Builds the profile's animated "made of squares" SVG cards into dist/.

Live numbers (contributions, streak, languages, repos) come from the GitHub API.
Set GH_PAT (a token that can read private repos) to include private languages;
otherwise GITHUB_TOKEN is used and only public data is counted.
"""
import datetime as dt
import bisect
import hashlib
import json
import os
import random
import re
import textwrap
import urllib.request
from pathlib import Path
from xml.sax.saxutils import escape

from PIL import Image, ImageFilter

ROOT = Path(__file__).resolve().parent.parent
ASSETS = ROOT / "assets"
DIST = ROOT / "dist"
USER = os.environ.get("GH_USER", "notSUHA1B")
TOKEN = os.environ.get("GH_PAT") or os.environ.get("GITHUB_TOKEN", "")

W = 900
BG = "#0d1117"
PANEL = "#0d1117"
BORDER = "#21262d"
TEXT = "#e6edf3"
MUTED = "#8b949e"
RED = "#ff3b3b"
RED_HI = "#ffd2cc"
OFF = "#1c0b0e"  # unlit LED
RAMP = ["#1c0b0e", "#5c1018", "#9e1622", "#d8232f", "#ff3b3b"]
MONO = "'JetBrains Mono','SF Mono',Menlo,Consolas,'DejaVu Sans Mono','Liberation Mono',monospace"

# ---------------------------------------------------------------- 5x7 pixel font
FONT = {
    "A": "01110 10001 10001 11111 10001 10001 10001", "B": "11110 10001 10001 11110 10001 10001 11110",
    "C": "01110 10001 10000 10000 10000 10001 01110", "D": "11110 10001 10001 10001 10001 10001 11110",
    "E": "11111 10000 10000 11110 10000 10000 11111", "F": "11111 10000 10000 11110 10000 10000 10000",
    "G": "01110 10001 10000 10111 10001 10001 01111", "H": "10001 10001 10001 11111 10001 10001 10001",
    "I": "01110 00100 00100 00100 00100 00100 01110", "J": "00111 00010 00010 00010 00010 10010 01100",
    "K": "10001 10010 10100 11000 10100 10010 10001", "L": "10000 10000 10000 10000 10000 10000 11111",
    "M": "10001 11011 10101 10101 10001 10001 10001", "N": "10001 10001 11001 10101 10011 10001 10001",
    "O": "01110 10001 10001 10001 10001 10001 01110", "P": "11110 10001 10001 11110 10000 10000 10000",
    "Q": "01110 10001 10001 10001 10101 10010 01101", "R": "11110 10001 10001 11110 10100 10010 10001",
    "S": "01111 10000 10000 01110 00001 00001 11110", "T": "11111 00100 00100 00100 00100 00100 00100",
    "U": "10001 10001 10001 10001 10001 10001 01110", "V": "10001 10001 10001 10001 10001 01010 00100",
    "W": "10001 10001 10001 10101 10101 10101 01010", "X": "10001 10001 01010 00100 01010 10001 10001",
    "Y": "10001 10001 01010 00100 00100 00100 00100", "Z": "11111 00001 00010 00100 01000 10000 11111",
    "0": "01110 10001 10011 10101 11001 10001 01110", "1": "00100 01100 00100 00100 00100 00100 01110",
    "2": "01110 10001 00001 00010 00100 01000 11111", "3": "11111 00010 00100 00010 00001 10001 01110",
    "4": "00010 00110 01010 10010 11111 00010 00010", "5": "11111 10000 11110 00001 00001 10001 01110",
    "6": "00110 01000 10000 11110 10001 10001 01110", "7": "11111 00001 00010 00100 01000 01000 01000",
    "8": "01110 10001 10001 01110 10001 10001 01110", "9": "01110 10001 10001 01111 00001 00010 01100",
    " ": "00000 00000 00000 00000 00000 00000 00000", "/": "00001 00010 00010 00100 01000 01000 10000",
    "+": "00000 00100 00100 11111 00100 00100 00000",
    "n": "00000 00000 10110 11001 10001 10001 10001", "o": "00000 00000 01110 10001 10001 10001 01110",
    "t": "01000 01000 11100 01000 01000 01001 00110", "-": "00000 00000 00000 11111 00000 00000 00000",
}


def glyph_cells(text):
    """(col, row) of lit cells for text, 1 blank column between letters."""
    cells, x = [], 0
    for ch in text:
        rows = (FONT.get(ch) or FONT.get(ch.upper(), FONT[" "])).split()
        for r, row in enumerate(rows):
            for c, bit in enumerate(row):
                if bit == "1":
                    cells.append((x + c, r))
        x += 6
    return cells, max(x - 1, 0)


def pixel_text(text, x, y, cell, color, cls="", gap=0.12):
    cells, _ = glyph_cells(text)
    s = cell * (1 - gap)
    return "".join(
        f'<rect x="{x + c * cell:.1f}" y="{y + r * cell:.1f}" width="{s:.1f}" height="{s:.1f}" fill="{color}"{cls}/>'
        for c, r in cells)


def pixel_width(text, cell):
    return glyph_cells(text)[1] * cell


# ---------------------------------------------------------------- svg helpers
BASE_CSS = f"""
text{{font-family:{MONO};}}
.p{{opacity:0;animation:pop .45s ease-out forwards;}}
.s{{opacity:0;animation:slide .5s ease-out forwards;}}
@keyframes pop{{0%{{opacity:0}}60%{{opacity:1}}100%{{opacity:1}}}}
@keyframes slide{{from{{opacity:0;transform:translateX(-10px)}}to{{opacity:1;transform:none}}}}
@keyframes flick{{0%,100%{{opacity:1}}50%{{opacity:.35}}}}
.blink{{animation:flick 1.1s steps(1) infinite;}}
@media (prefers-reduced-motion: reduce){{.p,.s{{animation:none;opacity:1}}.blink{{animation:none}}}}
"""
if os.environ.get("STATIC"):  # local previews: show the final frame
    BASE_CSS += ".p,.s{animation:none!important;opacity:1!important}"


def delay_css(n, step, prefix="d"):
    return "".join(f".{prefix}{i}{{animation-delay:{i * step:.2f}s}}" for i in range(n))


def svg(w, h, body, css="", title=""):
    return (f'<svg xmlns="http://www.w3.org/2000/svg" width="{w}" height="{h}" viewBox="0 0 {w} {h}" role="img">'
            f'<title>{escape(title)}</title><style>{BASE_CSS}{css}</style>'
            f'<rect width="{w}" height="{h}" rx="12" fill="{PANEL}"/>'
            f'<rect x=".5" y=".5" width="{w - 1}" height="{h - 1}" rx="12" fill="none" stroke="{BORDER}"/>'
            f'{body}</svg>')


def header(x, y, title, cmd=""):
    out = f'<rect x="{x}" y="{y - 10}" width="10" height="10" fill="{RED}"/>'
    out += f'<text x="{x + 18}" y="{y}" fill="{TEXT}" font-size="15" font-weight="700">{escape(title)}</text>'
    if cmd:
        out += f'<text x="{x + 30 + len(title) * 9.2}" y="{y}" fill="{MUTED}" font-size="13">{escape(cmd)}</text>'
    return out


def write(name, content):
    DIST.mkdir(exist_ok=True)
    (DIST / name).write_text(content, encoding="utf-8")
    print(f"  wrote dist/{name} ({len(content) // 1024} KB)")


# ---------------------------------------------------------------- github data
def gql(query, variables=None):
    if not TOKEN:
        return None
    req = urllib.request.Request(
        "https://api.github.com/graphql",
        data=json.dumps({"query": query, "variables": variables or {}}).encode(),
        headers={"Authorization": f"bearer {TOKEN}", "Content-Type": "application/json",
                 "User-Agent": "profile-readme-generator"})
    with urllib.request.urlopen(req, timeout=30) as r:
        data = json.load(r)
    if "errors" in data:
        print("  graphql errors:", data["errors"])
    return data.get("data")


def fetch_data():
    q = """query($login:String!){ user(login:$login){
      followers{totalCount}
      repositories(first:100, ownerAffiliations:OWNER, isFork:false){ totalCount nodes{
        name description isPrivate stargazerCount url primaryLanguage{name}
        languages(first:10, orderBy:{field:SIZE, direction:DESC}){ edges{ size node{name} } } } }
      contributionsCollection{ contributionCalendar{ totalContributions
        weeks{ contributionDays{ date contributionCount weekday } } } } } }"""
    d = gql(q, {"login": USER})
    if not d or not d.get("user"):
        print("  no API data, using empty defaults")
        return {"followers": 0, "repos": [], "public_repos": 0, "total": 0, "weeks": [], "langs": []}
    u = d["user"]
    repos = u["repositories"]["nodes"]
    sizes = {}
    for r in repos:
        for e in r["languages"]["edges"]:
            sizes[e["node"]["name"]] = sizes.get(e["node"]["name"], 0) + e["size"]
    total = sum(sizes.values()) or 1
    langs = sorted(((n, s / total) for n, s in sizes.items()), key=lambda t: -t[1])
    cal = u["contributionsCollection"]["contributionCalendar"]
    return {
        "followers": u["followers"]["totalCount"],
        "repos": repos,
        "public_repos": sum(1 for r in repos if not r["isPrivate"]),
        "total": cal["totalContributions"],
        "weeks": [[(x["date"], x["contributionCount"]) for x in w["contributionDays"]] for w in cal["weeks"]],
        "langs": langs,
    }


# ---------------------------------------------------------------- 1. hero
def build_hero():
    h = 340
    random.seed(7)
    # portrait made of squares. The source is a cut-out (transparent background).
    # Local contrast is boosted (lum + k*(lum - blurred lum)) so the eyes, brows and mustache read clearly
    # despite harsh sunlight; skin/hair and shirt are toned separately so the face stays the brightest part.
    n, cell, ox, oy = 96, 224 / 96, 24, 58
    src = Image.open(ASSETS / "portrait-source.png").convert("RGBA").crop((80, 30, 460, 410))
    gray = src.convert("L")
    blur = gray.filter(ImageFilter.GaussianBlur(10))
    adj = Image.new("F", gray.size)
    ap, gp, bp = adj.load(), gray.load(), blur.load()
    for yy in range(gray.size[1]):
        for xx in range(gray.size[0]):
            ap[xx, yy] = gp[xx, yy] + 2.2 * (gp[xx, yy] - bp[xx, yy])
    adj = adj.resize((n, n), Image.LANCZOS)
    rgb = src.convert("RGB").resize((n, n), Image.LANCZOS)
    alpha = src.getchannel("A").resize((n, n), Image.BOX)
    skin, shirt = {}, {}
    for y in range(n):
        for x in range(n):
            if alpha.getpixel((x, y)) > 110:
                r, g, b = rgb.getpixel((x, y))
                v0 = r * .3 + g * .59 + b * .11
                (shirt if (b >= r - 4 and v0 > 120) else skin)[x, y] = adj.getpixel((x, y))
    s_order, h_order = sorted(skin.values()) or [0], sorted(shirt.values()) or [0]
    ramp = ["#3c0a12", "#821e1e", "#d6222e", "#ff4c46", "#ffe2da"]
    rects = []
    for y in range(n):
        for x in range(n):
            if (x, y) in skin:
                t = (bisect.bisect_left(s_order, skin[x, y]) / len(s_order)) ** .9
                i = min(3, int(t * 4))
                col = mix(ramp[i], ramp[i + 1], t * 4 - i)
            elif (x, y) in shirt:
                col = mix(ramp[0], ramp[2], .85 * bisect.bisect_left(h_order, shirt[x, y]) / len(h_order))
            else:
                col = OFF
            dist = ((x - n / 2) ** 2 + (y - n / 2.4) ** 2) ** .5
            d = min(39, int(dist / 2.4 + random.random() * 6))
            rects.append(f'<rect x="{ox + x * cell:.1f}" y="{oy + y * cell:.1f}" width="{cell - .5:.1f}" '
                         f'height="{cell - .5:.1f}" fill="{col}" class="p d{d}"/>')
    portrait = "".join(rects)

    # LED nickname board: "not" glows dimmer than "SUHA1B"
    name, lc = USER, 9.3
    lit, x0 = {}, 1
    for i, ch in enumerate(name):
        rows = (FONT.get(ch) or FONT.get(ch.upper(), FONT[" "])).split()
        dim = ch.islower()
        for r, row in enumerate(rows):
            for c, bit in enumerate(row):
                if bit == "1":
                    lit[x0 + c, r + 1] = RAMP[3] if dim else RED
        x0 += 6
    bx, by, bcols, brows = 308, 48, x0, 9
    board = []
    for r in range(brows):
        for c in range(bcols):
            x, y = bx + c * lc, by + r * lc
            col = lit.get((c, r))
            cls = f' class="p e{min(c // 2, 39)}"' if col else ""
            board.append(f'<rect x="{x:.1f}" y="{y:.1f}" width="{lc - 1.6:.1f}" height="{lc - 1.6:.1f}" fill="{col or OFF}"{cls}/>')
    board_w = bcols * lc

    tx = bx + 2
    chips = ["CRTP", "CRTA", "AD-RTS", "CAP", "CNSP", "HTB Puppet"]
    chip_svg, cx = [], tx
    for i, c in enumerate(chips):
        cw = len(c) * 7.8 + 22
        chip_svg.append(f'<g class="p f{i}"><rect x="{cx}" y="270" width="{cw:.0f}" height="26" rx="4" fill="none" stroke="{RAMP[2]}"/>'
                        f'<rect x="{cx + 8}" y="280" width="6" height="6" fill="{RED}"/>'
                        f'<text x="{cx + 19}" y="287.5" fill="{TEXT}" font-size="12">{escape(c)}</text></g>')
        cx += cw + 8
    body = (portrait + "".join(board)
            + f'<g class="s t0"><text x="{tx}" y="186" fill="{TEXT}" font-size="17" font-weight="700">Suhaib Telfah</text>'
            + f'<text x="{tx + 140}" y="186" fill="{MUTED}" font-size="14">@{USER}</text></g>'
            + f'<g class="s t1"><text x="{tx}" y="214" fill="{TEXT}" font-size="14">Penetration Tester · Red Teamer · CTF Player &amp; Author</text></g>'
            + f'<g class="s t2"><rect x="{tx}" y="231" width="8" height="8" fill="{RED}"/>'
            + f'<text x="{tx + 16}" y="239" fill="{MUTED}" font-size="13">Amman, Jordan  ·  Manager &amp; CTF Writer @ Bracken</text>'
            + f'<rect x="{tx + board_w - 8}" y="231" width="8" height="10" fill="{RED}" class="blink"/></g>'
            + "".join(chip_svg))
    css = delay_css(40, .045) + "".join(f".e{i}{{animation-delay:{1.4 + i * .05:.2f}s}}" for i in range(40))
    css += ".t0{animation-delay:2.4s}.t1{animation-delay:2.6s}.t2{animation-delay:2.8s}"
    css += "".join(f".f{i}{{animation-delay:{3.0 + i * .12:.2f}s}}" for i in range(len(chips)))
    write("hero.svg", svg(W, h, body, css, "Suhaib Telfah — Penetration Tester"))


def mix(a, b, t):
    t = max(0, min(1, t))
    a, b = [int(a[i:i + 2], 16) for i in (1, 3, 5)], [int(b[i:i + 2], 16) for i in (1, 3, 5)]
    return "#" + "".join(f"{round(x + (y - x) * t):02x}" for x, y in zip(a, b))


# ---------------------------------------------------------------- 2. git log
LOG = [
    ("HEAD -> main", "fought fraud with AI at the CBJ AI Hackathon", "Dec 2026"),
    ("", "wrote 6 crypto & misc challenges for OVERPASS 2026", "Nov 2026"),
    ("tag: 1st-place", "Silent Hill took 1st at CatCTF · 5746 pts", "Oct 2026"),
    ("", "5th at BSides Amman 2026 Treasure Hunt with R4BB!T$", "Oct 2026"),
    ("", "9th of 50 teams at MetaCTF 2026 qualifiers", "Sep 2026"),
    ("", "closed my IEEE Jadara chapter · Vice Chair & Tech Lead", "Sep 2026"),
    ("", "joined Bracken as Manager", "Aug 2026"),
    ("tag: ad-rts", "Active Directory Red Team Specialist", "Oct 2025"),
    ("", "started writing CTF challenges (JCTF, JUCTF v2, ZUCTF v2)", "Oct 2025"),
    ("tag: crta", "Certified Red Team Analyst", "Aug 2025"),
    ("tag: cnsp", "Certified Network Security Practitioner", "Jun 2025"),
    ("", "Masar red & blue team training @ NCSC Jordan", "Apr 2025"),
    ("tag: cap", "Certified AppSec Practitioner", "Mar 2025"),
    ("tag: crtp", "Certified Red Team Professional", "Feb 2025"),
    ("", "first CTF. never looked back", "Oct 2024"),
    ("", "init: Python developer intern @ Tuned Applications", "May 2024"),
]


def build_about():
    top, row = 58, 26
    h = top + len(LOG) * row + 14
    gx = 34
    body = [header(24, 34, "about", "git log --graph --oneline")]
    body.append(f'<rect x="{gx - 1}" y="{top - 4}" width="2" height="{(len(LOG) - 1) * row + 8}" fill="{RAMP[1]}"/>')
    for i, (ref, msg, date) in enumerate(LOG):
        y = top + i * row
        sha = hashlib.sha1(msg.encode()).hexdigest()[:7]
        node = RED if i == 0 else RAMP[3]
        g = [f'<rect x="{gx - 5}" y="{y - 5}" width="10" height="10" fill="{node}"/>',
             f'<text x="{gx + 20}" y="{y + 4.5}" font-size="13" fill="{RED}">{sha}</text>']
        x = gx + 20 + 7 * 8.2 + 12
        if ref:
            label = f"({ref})"
            col = "#ff8a80" if ref.startswith("HEAD") else "#ffb4a8"
            g.append(f'<text x="{x}" y="{y + 4.5}" font-size="13" font-weight="700" fill="{col}">{escape(label)}</text>')
            x += len(label) * 7.85 + 8
        g.append(f'<text x="{x}" y="{y + 4.5}" font-size="13" fill="{TEXT}">{escape(msg)}</text>')
        g.append(f'<text x="{W - 24}" y="{y + 4.5}" font-size="12" fill="{MUTED}" text-anchor="end">{date}</text>')
        body.append(f'<g class="s r{i}">' + "".join(g) + "</g>")
    css = "".join(f".r{i}{{animation-delay:{.2 + i * .12:.2f}s}}" for i in range(len(LOG)))
    write("about.svg", svg(W, h, "".join(body), css, "about — git log"))


# ---------------------------------------------------------------- 3. stack
STACK = [("Kali Linux", "kalilinux"), ("Burp Suite", "burpsuite"), ("Metasploit", "metasploit"),
         ("BloodHound", "BH"), ("Nmap", "NM"), ("Wireshark", "wireshark"), ("Splunk", "splunk"),
         ("Hack The Box", "hackthebox"), ("TryHackMe", "tryhackme"), ("Python", "python"),
         ("Bash", "gnubash"), ("TypeScript", "typescript"), ("JavaScript", "javascript"),
         ("React", "react"), ("Docker", "docker"), ("Git", "git")]


def icon_paths(slug):
    raw = (ASSETS / "icons" / f"{slug}.svg").read_text()
    return re.findall(r'<path d="([^"]+)"', raw)


def build_stack():
    per, tw, th, gap = 8, 100, 86, 8
    left = (W - (per * tw + (per - 1) * gap)) / 2
    top = 56
    rows = (len(STACK) + per - 1) // per
    h = top + rows * (th + gap) + 12
    body = [header(24, 34, "stack", "ls ~/arsenal")]
    for i, (label, slug) in enumerate(STACK):
        r, c = divmod(i, per)
        x, y = left + c * (tw + gap), top + r * (th + gap)
        g = [f'<rect x="{x}" y="{y}" width="{tw}" height="{th}" rx="6" fill="#11161d" stroke="{BORDER}"/>',
             f'<rect x="{x + tw - 10}" y="{y + 4}" width="6" height="6" fill="{RAMP[2]}"/>']
        if slug.isupper():
            pw = pixel_width(slug, 3)
            g.append(pixel_text(slug, x + (tw - pw) / 2, y + 16, 3, TEXT, gap=.15))
        else:
            s = 28 / 24
            g.append(f'<g transform="translate({x + (tw - 28) / 2},{y + 16}) scale({s:.4f})" fill="{TEXT}">'
                     + "".join(f'<path d="{d}"/>' for d in icon_paths(slug)) + "</g>")
        g.append(f'<text x="{x + tw / 2}" y="{y + th - 16}" font-size="11" fill="{MUTED}" text-anchor="middle">{escape(label)}</text>')
        body.append(f'<g class="p k{i}">' + "".join(g) + "</g>")
    css = "".join(f".k{i}{{animation-delay:{.2 + i * .07:.2f}s}}" for i in range(len(STACK)))
    write("stack.svg", svg(W, h, "".join(body), css, "stack"))


# ---------------------------------------------------------------- 4. stats + languages
CERTS = 7          # CRTP, AD-RTS, CRTA, CNSP, CAP, Ethical Hacker, HTB ProLab Puppet
CTF_TOP10 = 3      # CatCTF 1st, BSides TH 5th, MetaCTF quals 9th


def build_stats(d):
    h = 236
    body = [header(24, 34, "stats"), header(W / 2 + 12, 34, "languages")]
    tiles = [(str(d["total"]), "contributions this year"), (str(CERTS), "certifications"),
             (str(CTF_TOP10), "CTF top-10 finishes"), (str(d["public_repos"]), "public repos")]
    for i, (val, label) in enumerate(tiles):
        r, c = divmod(i, 2)
        x, y = 24 + c * 205, 58 + r * 84
        body.append(f'<g class="p v{i}"><rect x="{x}" y="{y}" width="195" height="74" rx="6" fill="#11161d" stroke="{BORDER}"/>'
                    + pixel_text(val, x + 14, y + 14, 4, RED)
                    + f'<text x="{x + 14}" y="{y + 60}" font-size="11.5" fill="{MUTED}">{escape(label)}</text></g>')
    # languages: 60 squares split by share, shades of red
    lx, ly = W / 2 + 12, 62
    langs = d["langs"][:5]
    other = 1 - sum(s for _, s in langs)
    if other > .005:
        langs.append(("Other", other))
    shades = ["#ff3b3b", "#ff7a6b", "#c41e2a", "#ffb4a8", "#7a1420", "#4a1418"]
    total_sq, per_row, sq = 60, 30, 13
    counts = [max(1, round(s * total_sq)) for _, s in langs] if langs else []
    while counts and sum(counts) > total_sq:
        counts[counts.index(max(counts))] -= 1
    while counts and sum(counts) < total_sq:
        counts[0] += 1
    k = 0
    for li, cnt in enumerate(counts):
        for _ in range(cnt):
            r, c = divmod(k, per_row)
            body.append(f'<rect x="{lx + c * sq}" y="{ly + r * sq}" width="{sq - 2}" height="{sq - 2}" fill="{shades[li]}" class="p q{min(k // 3, 19)}"/>')
            k += 1
    if not langs:
        body.append(f'<text x="{lx}" y="{ly + 20}" font-size="12" fill="{MUTED}">no language data yet</text>')
    for li, (name, share) in enumerate(langs):
        r, c = divmod(li, 2)
        x, y = lx + c * 200, ly + 52 + r * 24
        body.append(f'<g class="p w{li}"><rect x="{x}" y="{y}" width="10" height="10" fill="{shades[li]}"/>'
                    f'<text x="{x + 18}" y="{y + 9.5}" font-size="12.5" fill="{TEXT}">{escape(name)}</text>'
                    f'<text x="{x + 180}" y="{y + 9.5}" font-size="12" fill="{MUTED}" text-anchor="end">{share * 100:.1f}%</text></g>')
    css = "".join(f".v{i}{{animation-delay:{.2 + i * .15:.2f}s}}" for i in range(4))
    css += "".join(f".q{i}{{animation-delay:{.4 + i * .06:.2f}s}}" for i in range(20))
    css += "".join(f".w{i}{{animation-delay:{1.5 + i * .1:.2f}s}}" for i in range(6))
    write("stats.svg", svg(W, h, "".join(body), css, "stats and languages"))


# ---------------------------------------------------------------- 5. streak heatmap
def streaks(weeks):
    days = [c for w in weeks for _, c in w]
    if not days:
        return 0, 0
    longest = run = 0
    for c in days:
        run = run + 1 if c else 0
        longest = max(longest, run)
    cur, i = 0, len(days) - 1
    if days[i] == 0:
        i -= 1  # today not counted yet
    while i >= 0 and days[i]:
        cur += 1
        i -= 1
    return cur, longest


def build_streak(d):
    cell, top, lx = 12, 70, 54
    h = top + 7 * cell + 34
    weeks = d["weeks"][-53:]
    body = [header(24, 34, "streak", "git log --since='1 year ago'")]
    mx = max([c for w in weeks for _, c in w] or [0])
    month_seen = set()
    for wi, week in enumerate(weeks):
        x = lx + wi * cell
        for date, cnt in week:
            wd = dt.date.fromisoformat(date).weekday()  # Mon=0
            row = (wd + 1) % 7  # Sun first, like GitHub
            if cnt == 0:
                col = RAMP[0]
            else:
                q = cnt / mx if mx else 0
                col = RAMP[1] if q < .25 else RAMP[2] if q < .5 else RAMP[3] if q < .75 else RAMP[4]
            body.append(f'<rect x="{x}" y="{top + row * cell}" width="{cell - 2}" height="{cell - 2}" rx="1.5" fill="{col}" class="p c{min(wi // 2, 26)}"/>')
        first = dt.date.fromisoformat(week[0][0])
        key = (first.year, first.month)
        if first.day <= 7 and key not in month_seen and wi < len(weeks) - 2:
            month_seen.add(key)
            body.append(f'<text x="{x}" y="{top - 8}" font-size="10.5" fill="{MUTED}">{first.strftime("%b")}</text>')
    for label, row in (("Mon", 1), ("Wed", 3), ("Fri", 5)):
        body.append(f'<text x="24" y="{top + row * cell + 9}" font-size="10" fill="{MUTED}">{label}</text>')
    cur, longest = streaks(weeks)
    px = lx + 53 * cell + 22
    body.append(f'<rect x="{px - 12}" y="{top - 14}" width="1" height="{7 * cell + 16}" fill="{BORDER}"/>')
    for i, (val, label) in enumerate([(d["total"], "contributions this year"), (f"{cur}", "day current streak"),
                                      (f"{longest}", "day longest streak")]):
        y = top - 6 + i * 34
        body.append(f'<g class="s z{i}">' + pixel_text(str(val), px, y, 2.6, RED)
                    + f'<text x="{px}" y="{y + 30}" font-size="10.5" fill="{MUTED}">{label}</text></g>')
    body.append(f'<text x="24" y="{h - 12}" font-size="10.5" fill="{MUTED}">less</text>')
    for i, c in enumerate(RAMP):
        body.append(f'<rect x="{56 + i * 13}" y="{h - 21}" width="10" height="10" rx="1.5" fill="{c}"/>')
    body.append(f'<text x="{56 + 5 * 13 + 4}" y="{h - 12}" font-size="10.5" fill="{MUTED}">more</text>')
    css = "".join(f".c{i}{{animation-delay:{.15 + i * .05:.2f}s}}" for i in range(27))
    css += "".join(f".z{i}{{animation-delay:{1.4 + i * .15:.2f}s}}" for i in range(3))
    write("streak.svg", svg(W, h, "".join(body), css, "contribution streak"))


# ---------------------------------------------------------------- 6. projects
PROJECTS = ["CTF-Writeups", "Food-Security-Jordan"]
FALLBACK_DESC = {
    "CTF-Writeups": "Official writeups for my OVERPASS 2026 CTF challenges.",
    "Food-Security-Jordan": "Bilingual (Arabic-English) web app about food security in Jordan.",
}


def build_projects(d):
    write("projects-header.svg", svg(W, 50, header(24, 32, "projects", "gh repo list --pinned"), "", "projects"))
    by_name = {r["name"]: r for r in d["repos"]}
    for name in PROJECTS:
        r = by_name.get(name, {})
        desc = (r.get("description") or FALLBACK_DESC.get(name, "")).strip()
        desc = re.sub(r"[^\x20-\x7E·—–]", "", desc).strip()
        lines = textwrap.wrap(desc, 52)[:3]
        if len(textwrap.wrap(desc, 52)) > 3:
            lines[-1] = lines[-1][:49].rstrip() + "..."
        w, h = 440, 170
        lang = (r.get("primaryLanguage") or {}).get("name", "")
        stars = r.get("stargazerCount", 0)
        body = [f'<rect x="20" y="22" width="12" height="15" rx="1.5" fill="none" stroke="{MUTED}" stroke-width="1.6"/>',
                f'<rect x="23" y="26" width="6" height="2" fill="{MUTED}"/>',
                f'<text x="42" y="35" font-size="15" font-weight="700" fill="{RED}">{escape(name)}</text>',
                f'<rect x="{50 + len(name) * 9.2}" y="20" width="52" height="20" rx="10" fill="none" stroke="{BORDER}"/>',
                f'<text x="{76 + len(name) * 9.2}" y="34" font-size="11" fill="{MUTED}" text-anchor="middle">Public</text>']
        for i, ln in enumerate(lines):
            body.append(f'<text x="20" y="{70 + i * 19}" font-size="12.5" fill="{TEXT}" class="s l{i}">{escape(ln)}</text>')
        body.append(f'<rect x="20" y="{h - 30}" width="10" height="10" fill="{RED}"/>'
                    f'<text x="36" y="{h - 21}" font-size="12" fill="{MUTED}">{escape(lang)}</text>'
                    f'<text x="{w - 20}" y="{h - 21}" font-size="12" fill="{MUTED}" text-anchor="end">★ {stars}</text>')
        for i in range(5):  # little pixel signature in the corner
            body.append(f'<rect x="{w - 30 - (i % 3) * 9}" y="{18 + (i // 3) * 9}" width="7" height="7" fill="{RAMP[1 + i % 3]}" class="p m{i}"/>')
        css = "".join(f".l{i}{{animation-delay:{.2 + i * .15:.2f}s}}" for i in range(3))
        css += "".join(f".m{i}{{animation-delay:{.6 + i * .12:.2f}s}}" for i in range(5))
        write(f"project-{name.lower()}.svg", svg(w, h, "".join(body), css, name))


# ---------------------------------------------------------------- 7. link buttons
BUTTONS = [("linkedin", "LinkedIn"), ("htb", "Hack The Box"), ("thm", "TryHackMe"), ("writeups", "CTF Writeups")]


def build_buttons():
    for key, label in BUTTONS:
        w, h = 158, 40
        body = (f'<rect x="14" y="15" width="10" height="10" fill="{RED}"/>'
                f'<text x="{(w + 18) / 2}" y="25" font-size="13" font-weight="700" fill="{TEXT}" text-anchor="middle">{escape(label)}</text>')
        out = (f'<svg xmlns="http://www.w3.org/2000/svg" width="{w}" height="{h}" viewBox="0 0 {w} {h}" role="img">'
               f'<title>{escape(label)}</title><style>text{{font-family:{MONO};}}</style>'
               f'<rect x=".5" y=".5" width="{w - 1}" height="{h - 1}" rx="6" fill="{PANEL}" stroke="{RAMP[2]}"/>{body}</svg>')
        write(f"btn-{key}.svg", out)


# ---------------------------------------------------------------- 8. achievements
ICONS = {
    "trophy": ["..XXXXXX..", "XXXXXXXXXX", "X.XXXXXX.X", "X.XXXXXX.X", ".XXXXXXXX.",
               "..XXXXXX..", "...XXXX...", "....XX....", "...XXXX...", "..XXXXXX.."],
    "medal":  ["XX......XX", ".XX....XX.", "..XX..XX..", "...XXXX...", "..XXXXXX..",
               ".XXXXXXXX.", ".XXX..XXX.", ".XXXXXXXX.", "..XXXXXX..", "...XXXX..."],
    "flag":   ["XX........", "XXXXXXXX..", "XXXXXXXXX.", "XXXXXXXX..", "XXXXXXX...",
               "XXXXXXXX..", "XX........", "XX........", "XX........", "XXXX......"],
    "shield": [".XXXXXXXX.", "XXXXXXXXXX", "XXXXXXXXXX", "XXXX..XXXX", "XXXX..XXXX",
               "XXXXX.XXXX", ".XXXXXXXX.", "..XXXXXX..", "...XXXX...", "....XX...."],
    "pen":    ["........XX", ".......XXX", "......XXX.", ".....XXX..", "....XXX...",
               "...XXX....", "..XXX.....", ".XXX......", "XX........", "X........."],
    "skull":  ["..XXXXXX..", ".XXXXXXXX.", "XXXXXXXXXX", "XX..XX..XX", "XX..XX..XX",
               "XXXXXXXXXX", ".XXX..XXX.", "..XXXXXX..", "..X.XX.X..", "..XXXXXX.."],
    "robot":  ["....XX....", "....XX....", ".XXXXXXXX.", "X........X", "X.XX..XX.X",
               "X.XX..XX.X", "X........X", "X..XXXX..X", "X........X", ".XXXXXXXX."],
    "bolt":   [".....XXX..", "....XXX...", "...XXX....", "..XXXXXXX.", ".XXXXXXX..",
               "....XXX...", "...XXX....", "..XXX.....", ".XX.......", "X........."],
}
ACHIEVEMENTS = [
    ("trophy", "1ST", "1st place · CatCTF", "Silent Hill · 5746 pts", "LEGENDARY"),
    ("medal", "TOP5", "5th · BSides Amman", "Treasure Hunt · R4BB!T$", "EPIC"),
    ("flag", "TOP10", "9th of 50 · MetaCTF", "2026 qualifiers · PSUT", "RARE"),
    ("shield", "X7", "7 certifications", "CRTP · CRTA · AD-RTS · CAP", "EPIC"),
    ("pen", "X4", "CTF challenge author", "4 CTFs incl. OVERPASS 2026", "EPIC"),
    ("skull", "PRO", "Pro Hacker", "HTB · ProLab Puppet", "RARE"),
    ("robot", "AI", "CBJ AI Hackathon", "AI x security vs. fraud", "RARE"),
    ("bolt", "LEAD", "IEEE Vice Chair", "Tech Lead · ran JUCTF v2", "RARE"),
]
RARITY = {"LEGENDARY": "#ffd6ce", "EPIC": "#ff4642", "RARE": "#d6222e"}


def build_achievements():
    per, gap, top = 4, 12, 56
    tw = (W - 48 - (per - 1) * gap) / per
    th = 132
    rows = (len(ACHIEVEMENTS) + per - 1) // per
    h = top + rows * (th + gap) + 8
    unlocked = len(ACHIEVEMENTS)
    body = [header(24, 34, "achievements", f"cat ~/.trophies   [{unlocked}/{unlocked} unlocked]")]
    for i, (icon, tier, title, sub, rarity) in enumerate(ACHIEVEMENTS):
        r, c = divmod(i, per)
        x, y = 24 + c * (tw + gap), top + r * (th + gap)
        rc = RARITY[rarity]
        g = [f'<rect x="{x}" y="{y}" width="{tw:.1f}" height="{th}" rx="6" fill="#11161d" stroke="{BORDER}"/>',
             f'<rect x="{x}" y="{y}" width="3" height="{th}" rx="1.5" fill="{rc}"/>']
        ic, iy, ix = 4, y + 16, x + 18
        for rr, row in enumerate(ICONS[icon]):  # LED icon: lit cells fade bright -> deep red top to bottom
            for cc, ch in enumerate(row):
                col = mix(RED_HI if rarity == "LEGENDARY" else RED, RAMP[2], rr / 9) if ch == "X" else OFF
                g.append(f'<rect x="{ix + cc * ic}" y="{iy + rr * ic}" width="{ic - .8}" height="{ic - .8}" fill="{col}"/>')
        tw_px = pixel_width(tier, 2.6)
        g.append(pixel_text(tier, x + tw - 16 - tw_px, y + 18, 2.6, rc))
        g.append(f'<text x="{x + tw - 16}" y="{y + 52}" font-size="9.5" fill="{MUTED}" text-anchor="end" letter-spacing="1">{rarity}</text>')
        g.append(f'<text x="{x + 18}" y="{y + 84}" font-size="13" font-weight="700" fill="{TEXT}">{escape(title)}</text>')
        g.append(f'<text x="{x + 18}" y="{y + 104}" font-size="11" fill="{MUTED}">{escape(sub)}</text>')
        for k in range(10):  # xp bar: full, it's unlocked
            g.append(f'<rect x="{x + 18 + k * 9}" y="{y + 116}" width="7" height="4" fill="{rc if k < 10 else OFF}" class="p x{k}"/>')
        body.append(f'<g class="p a{i}">' + "".join(g) + "</g>")
    css = "".join(f".a{i}{{animation-delay:{.2 + i * .14:.2f}s}}" for i in range(len(ACHIEVEMENTS)))
    css += "".join(f".x{k}{{animation-delay:{1.4 + k * .08:.2f}s}}" for k in range(10))
    write("achievements.svg", svg(W, h, "".join(body), css, "achievements"))


def main():
    print(f"building cards for {USER} (token: {'yes' if TOKEN else 'no'})")
    data = fetch_data()
    build_hero()
    build_achievements()
    build_about()
    build_stack()
    build_stats(data)
    build_streak(data)
    build_projects(data)
    build_buttons()


if __name__ == "__main__":
    main()
