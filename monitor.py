"""
Catalytic Credit news monitor + mini CRM  ->  one Google Sheet with two tabs.

TAB 1 "News Feed"  : every new article found (one row each, duplicates skipped).
TAB 2 "Companies"  : one row per company. Script-managed columns update automatically;
                     Stage / Owner / Notes / Aliases are YOURS and are never overwritten.
                     Each time new news appears for a company, a new "News N" column
                     fills in on the right of that company's row.

How a company gets a row:
  1. It is listed in watchlist.txt, OR
  2. You typed it in column A of the Companies tab, OR
  3. You typed it in the "Company" column of the News Feed tab (e.g. after spotting a
     good lead in the "Company Guess" column).
Discovery searches (the keyword combos in search_config.py) find NEW opportunities; the
script makes a best-effort guess at the company name but never creates a CRM row from a guess.
"""
import json
import os
import re
import sys
import time
import urllib.parse
import urllib.request
from collections import defaultdict
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime

import feedparser
import gspread
from gspread.utils import rowcol_to_a1

import search_config as cfg  # the keyword lists + scorer (edit that file to tune searching)

# ======================= SETTINGS (safe to edit) =========================
NEWS_TAB = "News Feed"
COMPANIES_TAB = "Companies"
LOOKBACK_DAYS = int(os.environ.get("LOOKBACK_DAYS") or 3)    # discovery searches
WATCHLIST_LOOKBACK_DAYS = max(LOOKBACK_DAYS, 7)             # named-company searches (rarer news)
TERMS_PER_GROUP = 12   # how many terms from each topic/trigger list go into a search.
                       # ORDER MATTERS: put the most important terms first in search_config.py
BROAD_CONTEXT = ('(recycling OR recycled OR "recycling facility" OR "plastics recycling" OR MRF OR '
                 '"materials recovery" OR "packaging" OR "plastic")')   # added to [broad] companies
PAUSE = 1.5            # seconds between Google requests (be polite, avoid blocks)

# Publisher feeds scanned directly. (url, also_open_each_article_page?)
# Waste Dive blocks page downloads (HTTP 403), so it is read from the feed text only.
SITE_FEEDS = [
    ("https://www.wastedive.com/feeds/news/", False),
    ("https://wasteadvantagemag.com/feed/", True),
    # ("https://www.packagingdive.com/feeds/news/", False),   # unverified: test in browser first
]

# Ambiguous one-word terms that flood Google results; still used in scoring, not in searches.
SKIP_IN_QUERIES = {"pla", "pha", "flake", "grinder", "pellets", "baler", "compactor", "shredder",
                   "extruder", "default", "delayed", "paused", "stalled", "raises", "raised",
                   "loan", "invest", "upgrade", "offtake", "off-take", "lender", "struggling",
                   "layoffs", "acquisition", "acquires", "procurement", "solicitation", "rfi",
                   "rfq", "idb", "p3", "pro", "drs", "epr"}
UA = "Mozilla/5.0 (catalytic-news-monitor)"
# =========================================================================

NEWS_HEADERS = ["Date Found (UTC)", "Company", "Company Guess (verify)", "Tier", "Score",
                "Signals", "Entity Type", "Published", "Title", "Source", "Link", "Found Via"]
N_DATE, N_COMPANY, N_GUESS, N_TIER, N_SCORE, N_SIGNALS, N_ENTITY, N_PUB, N_TITLE, N_SRC, N_LINK, N_VIA = range(12)

COMP_HEADERS = ["Company", "Most Recent News", "Last News Date", "Article Count", "Stage", "Owner",
                "Notes", "Aliases (optional, separate with ;)", "First Seen", "Most Recent Link"]
C_NAME, C_RECENT, C_LAST, C_COUNT, C_STAGE, C_OWNER, C_NOTES, C_ALIASES, C_FIRST, C_LINK = range(10)
C_NEWS_START = 10   # "News 1" lives in column K


# ----------------------------- helpers ---------------------------------
def pad(row, n):
    return (list(row) + [""] * n)[:n]


def norm_title(t):
    """Lowercase, drop the ' - Publisher' suffix, keep letters/digits only."""
    t = re.sub(r"\s+[-|–]\s+[^-|–]{2,40}$", "", t or "")
    return re.sub(r"[^a-z0-9]", "", t.lower())


def strip_publisher(t):
    return re.sub(r"\s+[-|–]\s+[^-|–]{2,40}$", "", t or "").strip()


def ckey(name):
    """Company key: ignores case, punctuation and Inc/LLC/Corp style suffixes."""
    n = re.sub(r"\b(inc|llc|ltd|corp|corporation|co|company|plc|lp|llp)\b\.?", " ", (name or "").lower())
    return re.sub(r"[^a-z0-9]+", " ", n).strip()


_LEGAL = re.compile(r",?\s+(?:inc|llc|ltd|limited|corp|corporation|co|company|plc|lp|llp|oyj|oy|gmbh)\.?$", re.I)


def plain_name(name):
    """'Waste Management, Inc.' -> 'Waste Management' (only if 2+ words remain, so 'Cascades Inc.' stays)."""
    n = name.strip()
    for _ in range(2):
        n2 = _LEGAL.sub("", n).strip()
        if n2 == n:
            break
        n = n2
    return n if len(n.split()) >= 2 else name.strip()


def split_names(cell):
    return [x.strip() for x in (cell or "").split(";") if x.strip()]


def pub_date(published, fallback):
    try:
        return parsedate_to_datetime(published).astimezone(timezone.utc).strftime("%Y-%m-%d")
    except Exception:
        return (fallback or "")[:10]


def http_get(url, timeout=30):
    req = urllib.request.Request(url, headers={"User-Agent": UA})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read().decode("utf-8", errors="ignore")


def clean_html(s):
    return re.sub(r"\s+", " ", re.sub(r"(?s)<[^>]+>", " ", s or "")).strip()


# ------------------------- company registry ----------------------------
class Registry:
    """Known companies (name + aliases) and a way to spot them in text."""

    def __init__(self):
        self.c = {}      # key -> {"name": ..., "aliases": [...]}
        self._pats = []

    def add(self, name, aliases=(), broad=False):
        name = (name or "").strip()
        if not name:
            return
        k = ckey(name)
        if not k:
            return
        entry = self.c.setdefault(k, {"name": name, "aliases": [], "broad": False})
        entry["broad"] = entry["broad"] or broad
        for a in aliases:
            a = a.strip()
            if a and a.lower() != entry["name"].lower() and a not in entry["aliases"]:
                entry["aliases"].append(a)

    def build(self):
        self._pats = []
        for e in self.c.values():
            pats = []
            plain = plain_name(e["name"])
            alts = [(a, re.I if len(a) > 4 else 0) for a in [e["name"]] + e["aliases"]]
            if plain != e["name"]:
                alts.append((plain, 0))               # suffix-free name: match case exactly
            for alt, flags in alts:
                if len(alt) < 2:
                    continue
                pats.append(re.compile(r"(?<![A-Za-z0-9])" + re.escape(alt) + r"(?![A-Za-z0-9])", flags))
            self._pats.append((e["name"], pats))

    def find(self, text):
        return [name for name, pats in self._pats if any(p.search(text) for p in pats)]


def load_watchlist_file(reg, path="watchlist.txt"):
    if not os.path.exists(path):
        return
    for line in open(path, encoding="utf-8"):
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        broad = bool(re.search(r"\[broad\]", line, re.I))
        line = re.sub(r"\[broad\]", "", line, flags=re.I)
        parts = [p.strip() for p in line.split("|")]
        reg.add(parts[0], parts[1:], broad=broad)


# ---------------------- best-effort company guess ----------------------
_VERBS = (r"(?:raises?|secures?|closes?|lands?|receives?|awarded|wins?|announces?|plans?|unveils?|"
          r"opens?|launches?|expands?|acquires?|acquired|completes?|files?|idles?|seeks?|selected|"
          r"breaks?|begins?|signs?|gets?|nabs?|reveals?|buys?|invests?|backs?|taps?|"
          r"to build|to open|to acquire|to expand)")
_GENERIC = {"city", "county", "state", "startup", "start-up", "company", "recycler", "reclaimer", "new",
            "why", "how", "what", "the", "a", "an", "report", "study", "exclusive", "opinion", "watch",
            "bipartisan", "federal", "epa", "congress", "senate", "house", "feds", "town", "village"}


def guess_company(title):
    t = strip_publisher(title)
    m = re.match(r"^(.{3,60}?)\s+" + _VERBS + r"\b", t, re.I)
    if not m:
        return ""
    words = re.sub(r"^(the)\s+", "", m.group(1).strip(), flags=re.I).split()
    if not words or len(words) > 6:
        return ""
    first, last = words[0], words[-1]
    if not (first[0].isupper() or first[0].isdigit()) or not (last[0].isupper() or last[0].isdigit()):
        return ""
    name = " ".join(words)
    if name.lower() in _GENERIC or first.lower() in _GENERIC:
        return ""
    return name


# --------------------------- search queries ----------------------------
def _q(term):
    return f'"{term}"' if " " in term else term


def _group(terms, n):
    kept = [t for t in dict.fromkeys(terms) if t.lower() not in SKIP_IN_QUERIES]
    return "(" + " OR ".join(_q(t) for t in kept[:n]) + ")"


def discovery_queries():
    """(label, query) for every topic x trigger pair in search_config.py, plus the review query."""
    neg = " ".join(f'-"{x}"' for x in cfg.EXCLUDE if ":" not in x)[:260]
    out = []
    for t_name, t_terms in cfg.TOPIC.items():
        for g_name, g_terms in cfg.TRIGGER.items():
            out.append((f"{t_name}|{g_name}",
                        f"{_group(t_terms, TERMS_PER_GROUP)} {_group(g_terms, TERMS_PER_GROUP)} {neg}"))
    trig = _group(cfg.TRIGGER["grant_award"] + cfg.TRIGGER["capital_event"], TERMS_PER_GROUP)
    out.append(("REVIEW|advanced_recycling", f"{_group(cfg.REVIEW_TOPIC, 10)} {trig} {neg}"))
    return out


# ----------------------------- sources ---------------------------------
def google_items(query, days, label, company=None):
    url = ("https://news.google.com/rss/search?q=" + urllib.parse.quote(f"{query} when:{days}d")
           + "&hl=en-US&gl=US&ceid=US:en")
    out = []
    feed = feedparser.parse(url, agent=UA)
    if getattr(feed, "status", 200) >= 400:      # Google throttling/blocking: wait once and retry
        print(f"  Google returned HTTP {feed.status} - waiting 20s and retrying")
        time.sleep(20)
        feed = feedparser.parse(url, agent=UA)
        if getattr(feed, "status", 200) >= 400:
            print(f"  still HTTP {feed.status} for: {label}")
    for e in feed.entries:
        out.append(dict(link=e.get("link", ""), title=e.get("title", ""), published=e.get("published", ""),
                        source=(e.get("source") or {}).get("title", ""), summary="", via="Google News",
                        labels=[label], companies=[company] if company else [], fulltext=""))
    return out


def from_discovery():
    out = []
    for label, q in discovery_queries():
        out += google_items(q, LOOKBACK_DAYS, label)
        time.sleep(PAUSE)
    return out


def from_watchlist(reg):
    out = []
    for e in reg.c.values():
        # short aliases (WM, GFL...) are too ambiguous to search; they still match in headlines
        names = list(dict.fromkeys([plain_name(e["name"])] + [a for a in e["aliases"] if len(a) > 4]))
        q = "(" + " OR ".join(f'"{n}"' for n in names) + ")"
        if e.get("broad"):
            q += " " + BROAD_CONTEXT
        out += google_items(q, WATCHLIST_LOOKBACK_DAYS, "watchlist", company=e["name"])
        time.sleep(PAUSE)
    return out


def page_text(url):
    html = http_get(url)
    html = re.sub(r"(?is)<(script|style).*?</\1>", " ", html)
    return clean_html(html)[:20000]


def from_site_feeds():
    out = []
    for feed_url, open_pages in SITE_FEEDS:
        feed = feedparser.parse(feed_url, agent=UA)
        site = urllib.parse.urlparse(feed_url).netloc
        print(f"  feed {site}: {len(feed.entries)} entries")
        fails = 0
        for e in feed.entries[:40]:
            body = ""
            for c in e.get("content") or []:
                body += " " + c.get("value", "")
            full = clean_html(e.get("summary", "") + " " + body)
            if open_pages and e.get("link"):
                try:
                    full += " " + page_text(e["link"])
                except Exception as ex:
                    fails += 1
                    if fails <= 3:
                        print(f"  could not open {e['link']}: {ex}")
                time.sleep(1)
            out.append(dict(link=e.get("link", ""), title=e.get("title", ""), published=e.get("published", ""),
                            source=site, summary=clean_html(e.get("summary", "")), via="Site feed",
                            labels=["site feed"], companies=[], fulltext=full))
    return out


# ------------------------- merge, score, rows --------------------------
def build_new_rows(items, reg, seen_links, seen_titles, now):
    merged, by_title, dups = {}, {}, 0
    for it in items:
        link, nt = it["link"], norm_title(it["title"])
        if not link or link in seen_links or (nt and nt in seen_titles):
            dups += 1
            continue
        key = link if link in merged else by_title.get(nt, link)
        if key in merged:
            m = merged[key]
            m["labels"] += [x for x in it["labels"] if x not in m["labels"]]
            m["companies"] += [x for x in it["companies"] if x not in m["companies"]]
            if it["via"] not in m["via_list"]:
                m["via_list"].append(it["via"])
            m["fulltext"] = m["fulltext"] or it["fulltext"]
        else:
            merged[link] = dict(it, via_list=[it["via"]])
            if nt:
                by_title[nt] = link

    rows, excluded, skipped_feed = [], 0, 0
    for link, m in merged.items():
        title = strip_publisher(m["title"])
        text = f"{title} {m['summary']} {m['fulltext']}"
        companies = list(m["companies"])
        for name in reg.find(text):
            if name not in companies:
                companies.append(name)
        s = cfg.score_item(title, m["summary"])
        if s["score"] == -99:
            if not companies:
                excluded += 1
                continue
            s = {"score": 0, "tier": "low", "tags": [], "entities": []}
        tier = "low" if s["tier"] == "drop" else s["tier"]
        # unfiltered publisher feeds: keep only company hits or reasonably on-thesis items
        if m["via_list"] == ["Site feed"] and not companies and tier == "low":
            skipped_feed += 1
            continue
        stages = sorted({l.split("|")[0] for l in m["labels"] if "|" in l and not l.startswith("REVIEW")})
        signals = "; ".join([f"topic:{x}" for x in stages] + s["tags"])
        rows.append([now, "; ".join(companies), "" if companies else guess_company(m["title"]), tier,
                     s["score"], signals, ", ".join(s["entities"]), m["published"], title,
                     m["source"], link, "; ".join(m["via_list"])])
    print(f"Skipped {dups} duplicate hit(s); {excluded} excluded as noise; {skipped_feed} off-topic feed item(s).")
    return rows


def retag(news_rows, reg):
    """Fill blank Company cells when a known company name appears in the title."""
    changes = []
    for i, r in enumerate(news_rows):
        if not r[N_COMPANY].strip():
            names = reg.find(r[N_TITLE])
            if names:
                r[N_COMPANY] = "; ".join(names)
                changes.append((i, r[N_COMPANY]))
    return changes


# ------------------------- Companies tab logic -------------------------
def _link_formula(url, text):
    text = (text or "").replace('"', '""')[:180]
    return f'=HYPERLINK("{url}","{text}")' if url else text


def plan_companies(existing_rows, news_rows):
    """Pure function: decides what the Companies tab should contain (easy to test)."""
    order, info = [], {}
    for idx, r in enumerate(existing_rows):
        r = pad(r, C_NEWS_START)
        name = r[C_NAME].strip()
        k = ckey(name)
        if k and k not in info:
            info[k] = {"name": name, "row": idx}
            order.append(k)
    arts = defaultdict(list)
    for i, r in enumerate(news_rows):
        for name in split_names(r[N_COMPANY]):
            k = ckey(name)
            if not k:
                continue
            if k not in info:
                info[k] = {"name": name, "row": None}
                order.append(k)
            arts[k].append((i, r))
    new_names = [info[k]["name"] for k in order if info[k]["row"] is None]

    recent_col, stats_col, first_col, news_cols = [], [], [], []
    for k in order:
        a = arts.get(k, [])
        if not a:
            recent_col.append(["", "", 0]); first_col.append(["", ""]); news_cols.append([])
            continue
        a = sorted(a, key=lambda x: (x[1][N_DATE], x[0]))       # stable: newest found = rightmost column
        best = max(a, key=lambda x: (pub_date(x[1][N_PUB], x[1][N_DATE]), x[1][N_DATE], x[0]))[1]
        recent_col.append([_link_formula(best[N_LINK], best[N_TITLE]),
                           pub_date(best[N_PUB], best[N_DATE]), len(a)])
        first_col.append([min(x[1][N_DATE] for x in a)[:10], best[N_LINK]])
        news_cols.append([_link_formula(r[N_LINK], f"{pub_date(r[N_PUB], r[N_DATE])} · {strip_publisher(r[N_TITLE])}")
                          for _, r in a])
    max_n = max([len(c) for c in news_cols] + [0])
    news_cols = [c + [""] * (max_n - len(c)) for c in news_cols]
    return dict(order=order, existing=len(existing_rows), new_names=new_names, bcd=recent_col,
                ij=first_col, news=news_cols, max_n=max_n)


def sync_companies(ws, news_rows):
    values = ws.get_all_values()
    if not values or not (values[0] and values[0][0].strip()):
        ws.update(range_name="A1", values=[COMP_HEADERS])
        try:
            ws.freeze(rows=1)
            ws.format("1:1", {"textFormat": {"bold": True}})
        except Exception:
            pass
    existing = values[1:] if values else []
    plan = plan_companies(existing, news_rows)
    n_rows = len(plan["order"])
    need_cols = C_NEWS_START + max(plan["max_n"], 1)
    if ws.col_count < need_cols or ws.row_count < n_rows + 1:
        ws.resize(rows=max(ws.row_count, n_rows + 50), cols=max(ws.col_count, need_cols + 5))
    data = []
    if plan["new_names"]:
        start = plan["existing"] + 2
        data.append({"range": f"A{start}:A{start + len(plan['new_names']) - 1}",
                     "values": [[n] for n in plan["new_names"]]})
    if n_rows:
        data.append({"range": f"B2:D{n_rows + 1}", "values": plan["bcd"]})
        data.append({"range": f"I2:J{n_rows + 1}", "values": plan["ij"]})
    if plan["max_n"]:
        data.append({"range": f"{rowcol_to_a1(1, C_NEWS_START + 1)}:{rowcol_to_a1(1, C_NEWS_START + plan['max_n'])}",
                     "values": [[f"News {i}" for i in range(1, plan["max_n"] + 1)]]})
        data.append({"range": f"{rowcol_to_a1(2, C_NEWS_START + 1)}:{rowcol_to_a1(n_rows + 1, C_NEWS_START + plan['max_n'])}",
                     "values": plan["news"]})
    if data:
        ws.batch_update(data, value_input_option="USER_ENTERED")
    print(f"Companies tab: {n_rows} compan(ies), {len(plan['new_names'])} new row(s), up to {plan['max_n']} news column(s).")


# -------------------------------- main ---------------------------------
def get_tab(sh, name, first=False):
    try:
        return sh.worksheet(name)
    except gspread.WorksheetNotFound:
        tabs = sh.worksheets()
        if first and len(tabs) == 1 and not tabs[0].get_all_values():
            tabs[0].update_title(name)
            return sh.worksheet(name)
        return sh.add_worksheet(title=name, rows=1000, cols=20)


def main():
    creds = json.loads(os.environ["GOOGLE_SERVICE_ACCOUNT_JSON"])
    sh = gspread.service_account_from_dict(creds).open_by_key(os.environ["SHEET_ID"])
    news_ws = get_tab(sh, NEWS_TAB, first=True)
    comp_ws = get_tab(sh, COMPANIES_TAB)

    values = news_ws.get_all_values()
    if not values or values[0][:1] != [NEWS_HEADERS[0]]:
        if values:
            print("WARNING: row 1 of the News Feed tab is not the expected header row.")
        else:
            news_ws.update(range_name="A1", values=[NEWS_HEADERS])
            try:
                news_ws.freeze(rows=1)
                news_ws.format("1:1", {"textFormat": {"bold": True}})
            except Exception:
                pass
    news_rows = [pad(r, len(NEWS_HEADERS)) for r in (values[1:] if values else [])]
    seen_links = {r[N_LINK] for r in news_rows}
    seen_titles = {norm_title(r[N_TITLE]) for r in news_rows}

    # who are we tracking?
    reg = Registry()
    comp_values = comp_ws.get_all_values()[1:]
    for r in comp_values:
        r = pad(r, C_NEWS_START)
        reg.add(r[C_NAME], split_names(r[C_ALIASES]))
    load_watchlist_file(reg)
    for r in news_rows:
        for name in split_names(r[N_COMPANY]):
            reg.add(name)
    reg.build()
    print(f"Tracking {len(reg.c)} compan(ies). Lookback: {LOOKBACK_DAYS}d discovery / {WATCHLIST_LOOKBACK_DAYS}d watchlist.")

    found = []
    sources = [("Discovery searches", from_discovery), ("Watchlist searches", lambda: from_watchlist(reg)),
               ("Site feeds", from_site_feeds)]
    for name, fn in sources:
        try:
            got = fn()
            print(f"{name}: {len(got)} raw hits")
            found += got
        except Exception as ex:
            print(f"{name} FAILED: {ex}")

    now = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M")
    new_rows = build_new_rows(found, reg, seen_links, seen_titles, now)

    # existing articles that now match a tracked company
    changes = retag(news_rows, reg)
    if changes:
        news_ws.batch_update([{"range": f"B{i + 2}", "values": [[v]]} for i, v in changes],
                             value_input_option="USER_ENTERED")
        print(f"Tagged {len(changes)} existing article(s) with a company.")

    if new_rows:
        news_ws.append_rows(new_rows, value_input_option="USER_ENTERED")
    print(f"Added {len(new_rows)} new article(s).")

    sync_companies(comp_ws, news_rows + new_rows)


if __name__ == "__main__":
    main()
