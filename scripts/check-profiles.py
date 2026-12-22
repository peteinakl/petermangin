"""Compare the published profile sources offline. Run with python3 scripts/check-profiles.py."""
import json
import re
import sys
import xml.etree.ElementTree as ET
from datetime import date
from html import unescape
from pathlib import Path

root = Path(__file__).resolve().parents[1]
site = (root / "index.html").read_text(encoding="utf-8")
profiles = {name: (root / name).read_text(encoding="utf-8")
            for name in ("llms.txt", "llms-full.txt")}
schema = re.search(r'<script type="application/ld\+json">(.*?)</script>', site, re.S)
nodes = {n["@type"]: n for n in json.loads(schema[1])["@graph"]}
person = nodes["Person"]
page = nodes["ProfilePage"]
dates = {u.findtext("{*}loc"): u.findtext("{*}lastmod")
         for u in ET.parse(root / "sitemap.xml").getroot()}
errors = []


def check(ok, message):
    if not ok:
        errors.append(message)


def check_date(path, value):
    check(dates.get(page["url"] + path) == value,
          f"sitemap.xml: expected {value} for {path or 'homepage'}")
    date.fromisoformat(value)


def plain(markup):
    return " ".join(unescape(re.sub(r"<[^>]*>", "", markup)).split())


check_date("", page["dateModified"])
# Read the visible questions as well as the answers, including nested links.
items = re.findall(r'<details class="faq-item"[^>]*>\s*<summary>(.*?)</summary>\s*<p>(.*?)</p>',
                   site, re.S)
faq = [(plain(q), plain(a)) for q, a in items]
structured = [(q["name"], q["acceptedAnswer"]["text"]) for q in nodes["FAQPage"]["mainEntity"]]
check(faq and faq == structured, "index.html: visible FAQ and JSON-LD differ")
full = profiles["llms-full.txt"]
for question, answer in faq:
    check(f"### {question}\n{answer}\n" in full, f"llms-full.txt: check {question}")

# Several homepage links list two projects, each with its own repository.
projects = set()
for label in re.findall(r'<p class="repo__name">(.*?)</p>', site):
    projects.update(plain(label).split(" & "))

# The satellite scene points to the running app as well as its source.
featured = {row["item"].get("name"): row["item"] for row in nodes["ItemList"]["itemListElement"]}
demo = featured.get("Looking Up", {})
demo_url = demo.get("url")
source_url = "https://github.com/peteinakl/looking-up"
check(demo.get("@type") == "WebApplication" and demo.get("author", {}).get("@id") == person["@id"],
      "index.html: expected a Looking Up web app by Peter Mangin")
check(demo.get("isBasedOn", {}).get("codeRepository") == source_url,
      "index.html: check the Looking Up source repository")
card = re.search(r'<article [^>]*id="looking-up"[^>]*>(.*?)</article>', site, re.S)
card_links = re.findall(r'<a [^>]*href="([^"]+)"', card[1]) if card else []
check(demo_url and demo_url != source_url and {demo_url, source_url}.issubset(card_links),
      "index.html: expected separate Looking Up demo and source links in the hero")

writing = re.search(r'<ul class="writing">(.*?)</ul>', site, re.S)[1]
essays = re.findall(r'<a href="([^"]+)"[^>]*>(.*?)</a>', writing)
check(projects and essays, "index.html: could not read projects or essays")
repo_count = re.search(r'github.com/peteinakl · (\d+) public repos', site)[1]
facts = [
    person["name"], person["email"], person["identifier"]["value"], person["jobTitle"],
    re.search(r'[\d,]+\+ Workshop Participants', site)[0],
    re.search(r'[\d,]+\+ New Zealand organisations', site)[0],
    "Walkable Aotearoa", page["url"] + "#contact",
]
for name, text in profiles.items():
    updated = re.search(r"Last updated: (\d{4}-\d{2}-\d{2})", text)
    check(updated, f"{name}: missing Last updated date")
    if updated:
        check_date(name, updated[1])
    counts = re.findall(r"(\d+) public (?:open-source )?repos(?:itories)?\b", text, re.I)
    check(set(counts) == {repo_count}, f"{name}: expected {repo_count} public repositories")
    for fact in facts:
        check(fact.casefold() in text.casefold(), f"{name}: missing {fact}")
    links = re.findall(r'\[([^\]]+)\]\((https://[^)]+)\)', text)
    check(("Looking Up", demo_url) in links, f"{name}: check the Looking Up demo URL")
    for project in projects:
        check((project, "https://github.com/peteinakl/" + project) in links,
              f"{name}: check repository link for {project}")
    for url, title in essays:
        check((plain(title), url) in links, f"{name}: check essay link for {title}")

if errors:
    sys.exit("\n".join(errors))
print(f"Profiles match the site across {len(projects)} projects, {len(essays)} essays, "
      f"{len(faq)} FAQs, key facts and sitemap dates.")
