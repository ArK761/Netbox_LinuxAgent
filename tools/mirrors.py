#!/usr/bin/env python3
"""Makes netbox_linux_agent/mirrors.json from the official lists of Debian and Ubuntu. Run it before a release."""
import html
import json
import pathlib
import re
import urllib.request

DEBIAN, UBUNTU = "https://www.debian.org/mirror/list-full", "https://launchpad.net/ubuntu/+archivemirrors"
OTHER = {"united kingdom": "GB", "united states": "US", "russia": "RU", "russian federation": "RU", "south korea": "KR", "korea, republic of": "KR", "korea": "KR", "iran": "IR", "iran, islamic republic of": "IR",
         "vietnam": "VN", "viet nam": "VN", "taiwan, province of china": "TW", "taiwan": "TW", "czech republic": "CZ", "czechia": "CZ", "turkey": "TR", "türkiye": "TR", "moldova, republic of": "MD",
         "moldova": "MD", "hong kong": "HK", "macedonia, republic of": "MK", "north macedonia": "MK", "bosnia and herzegovina": "BA", "réunion": "RE", "tanzania, united republic of": "TZ",
         "bolivia, plurinational state of": "BO", "venezuela, bolivarian republic of": "VE", "macao": "MO"}
CODES = {**{n.lower(): c for c, n in (x.split("\t") for x in open("/usr/share/zoneinfo/iso3166.tab", encoding="utf-8").read().splitlines() if x and x[0] != "#")}, **OTHER}
GOOD = re.compile(r"https?://[A-Za-z0-9][A-Za-z0-9.-]*(:\d{1,5})?(/[A-Za-z0-9._~-]+)*")


def page(url):
    with urllib.request.urlopen(url, timeout=60) as r:
        return r.read().decode("utf-8")


def add(out, country, system, url):
    code, url = CODES.get(country.strip().lower()), url.rstrip("/")
    if not code:
        print("unknown country:", country)
    elif GOOD.fullmatch(url) and url not in out.setdefault(code, {"debian": [], "ubuntu": []})[system]:
        out[code][system].append(url)


out = {}
text = html.unescape(re.sub(r"<[^>]+>", "", re.sub(r"<h3[^>]*>(.*?)</h3>", r"\n@@\1\n", page(DEBIAN), flags=re.S)))
for part in text.split("\n@@")[1:]:
    country, _, rest = part.partition("\n")
    for site in re.split(r"\n\s*Site:", "\n" + rest)[1:]:
        path, arch = re.search(r"Packages over HTTP:\s*(/\S*)", site), re.search(r"architectures:(.*)", site)
        if path and arch and "amd64" in arch[1].split():
            add(out, country, "debian", "http://" + re.split(r"[\s,]", site.strip())[0] + path[1])
country = ""
for row in re.findall(r"<tr.*?</tr>", page(UBUNTU), re.S):
    head = re.search(r"<th[^>]*>\s*([^<]+?)\s*</th>", row)
    if head:
        country = html.unescape(head[1])
    links = re.findall(r'href="(https?://[^"]+)"', row)
    if links and "Up to date" in row:
        add(out, country, "ubuntu", next((x for x in links if x.startswith("https:")), links[0]))
assert len(out) > 40 and out["SK"]["debian"] and out["SK"]["ubuntu"]
pathlib.Path(__file__).parent.parent.joinpath("netbox_linux_agent", "mirrors.json").write_text(
    json.dumps(dict(sorted(out.items())), indent=0, sort_keys=True) + "\n")
print(len(out), "countries,", *(f"{s}: {sum(len(c[s]) for c in out.values())}" for s in ("debian", "ubuntu")), out["SK"])
