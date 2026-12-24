"""
Search config for a deal-flow news scraper: Closed Loop Partners - Catalytic Debt fund.
Thesis (as described by requester): catalytic loans to municipalities and companies financing
plastics recycling / packaging circularity infrastructure (collection, sortation, processing,
end-market manufacturing, flexibles, fiber/molded-fiber, bioplastics, reduction).

NOTE: Keywords are a starting hypothesis, not Closed Loop's official criteria. Validate with the
investment team and tune using a labelled sample of hits (precision/recall) before relying on it.
Source URLs/feeds should be verified before deployment (feeds change). Any outreach built on
scraped items should go through compliance review (Reg FD / MNPI: use only public information).
"""
import re
from itertools import product

# ---------------------------------------------------------------------------
# 1. TOPIC TERMS  (what kind of infrastructure/asset) - grouped by value-chain stage
# ---------------------------------------------------------------------------
TOPIC = {
    "collection": [
        "curbside recycling", "recycling collection", "recycling trucks", "recycling carts",
        "drop-off recycling", "glass and plastic collection", "film drop-off",
        "recycling bins", "organics and recycling", "recycling transfer station",
        "recycling collection fleet", "compactor",
    ],
    "sortation_mrf": [
        "MRF", "materials recovery facility", "material recovery facility",
        "MRF upgrade", "MRF retrofit", "MRF expansion", "new MRF", "single-stream",
        "optical sorter", "optical sorting", "AI sorting", "robotic sorting", "AMP Robotics",
        "near-infrared sorter", "NIR sorter", "sortation", "sorting facility",
        "film sorting", "flexible packaging sorting", "polypropylene sorting",
        "plastics recovery facility", "PRF", "residential recycling facility", "baler",
    ],
    "processing_reclaim": [
        "plastics reclaimer", "plastic reclaimer", "reclamation facility", "recycled resin",
        "PCR resin", "post-consumer resin", "PCR plastic", "rPET", "rHDPE", "rPP",
        "recycled polypropylene", "recycled polyethylene", "recycled HDPE", "recycled PET",
        "pellets", "pelletizing", "pelletizer", "extruder", "extrusion line",
        "washing line", "wash line", "grinder", "granulator", "shredder", "regrind", "flake",
        "bottle-to-bottle", "food-grade recycled", "decontamination", "film recycling",
        "film reclaimer", "agglomerator", "densifier",
    ],
    "flexibles": [
        "flexible packaging", "flexibles recycling", "plastic film recycling",
        "stretch film", "polyethylene film", "multilayer film", "mono-material packaging",
        "monomaterial", "pouches recycling", "store drop-off film", "wrap and bag",
        "end market for flexibles", "film-to-film",
    ],
    "fiber_molded": [
        "molded fiber", "moulded fibre", "molded pulp", "fiber-based packaging",
        "paper-based packaging", "recycled fiber", "recycled fibre", "recycled paperboard",
        "paper mill conversion", "pulp molding", "thermoformed fiber",
        "fiber barrier coating", "paper coating", "aqueous barrier coating",
        "PFAS-free coating", "PFAS-free packaging", "plastic-free packaging",
        "recyclable paper cup", "fiber replacement for plastic",
    ],
    "alt_materials_reduction": [
        "bioplastic", "bioplastics", "PHA", "PLA", "compostable packaging",
        "biodegradable packaging", "plant-based packaging", "seaweed packaging",
        "plastic reduction", "source reduction packaging", "lightweighting",
        "reusable packaging", "refill system", "reuse system", "packaging redesign",
        "plastic alternative", "bio-based resin", "bio-based plastic",
    ],
    "end_manufacturing": [
        "recycled content manufacturing", "recycled-content packaging",
        "recycled plastic manufacturing", "recycled plastic products",
        "recycled plastic lumber", "post-consumer recycled content", "PCR content",
        "closed-loop packaging", "bottle-to-bottle", "injection molding recycled",
        "thermoforming recycled", "blow molding recycled", "recycled resin plant",
    ],
    "general_circularity": [
        "plastics circularity", "packaging circularity", "circular packaging",
        "circular economy plastics", "recycling infrastructure", "recycling capacity",
        "recycling plant", "recycling facility", "plastics recycling", "plastic recycling facility",
        "recycling investment", "recycling capex", "domestic recycling capacity",
    ],
}

# Chemical / advanced recycling: policy-sensitive for many funds; surface for HUMAN REVIEW,
# do not auto-prioritise until the team confirms fit.
REVIEW_TOPIC = [
    "advanced recycling", "chemical recycling", "pyrolysis", "depolymerization",
    "depolymerisation", "solvent-based purification", "dissolution recycling",
    "mass balance", "plastic-to-plastic", "gasification",
]

# ---------------------------------------------------------------------------
# 2. TRIGGER TERMS  (why this is a *deal-flow signal*)
# ---------------------------------------------------------------------------
TRIGGER = {
    "grant_award": [
        "awarded grant", "receives grant", "receives funding", "grant recipient",
        "grant winner", "selected for grant", "wins grant", "awarded $", "announces award",
        "SWIFR", "Solid Waste Infrastructure for Recycling", "Recycling Infrastructure",
        "Recycling Education and Outreach", "EPA recycling grant", "EPA grant recycling",
        "Inflation Reduction Act recycling", "Bipartisan Infrastructure Law recycling",
        "state recycling grant", "DOE grant plastics", "Department of Energy plastics",
        "USDA grant recycling", "Recycling Partnership grant", "Closed Loop Infrastructure Fund",
        "EPR grant", "Circular Action Alliance", "CAA funding", "PRO funding",
        "CalRecycle grant", "Colorado EPR", "Oregon EPR", "Maine EPR", "Minnesota EPR",
        "Washington EPR", "Maryland EPR", "stewardship organization funding",
        "Alliance to End Plastic Waste", "Ocean Conservancy", "Walmart Foundation recycling",
    ],
    "rfp_procurement": [
        "request for proposals", "RFP", "request for qualifications", "RFQ",
        "request for information", "RFI", "invitation for bid", "solicitation",
        "bid notice", "procurement", "seeking proposals", "seeks proposals",
        "seeking vendors", "issues RFP", "releases RFP", "letter of intent",
        "design-build", "public-private partnership", "P3", "franchise agreement",
        "contract award", "city council approves", "board approves", "commissioners approve",
        "county approves", "authorizes bid", "bond measure", "solid waste authority",
    ],
    "expansion_build": [
        "plans to build", "plans new", "breaks ground", "groundbreaking", "ground-breaking",
        "construction begins", "under construction", "site selected", "announces facility",
        "announces plant", "announces expansion", "expands capacity", "capacity expansion",
        "new facility", "new plant", "retrofit", "upgrade", "modernization", "modernize",
        "replace aging", "replacement of", "commissioning", "ribbon cutting", "permit approved",
        "permitting", "site plan", "feasibility study", "engineering study", "FEED study",
        "proposed facility", "proposed plant", "seeking site",
    ],
    "capital_event": [
        "raises", "raised", "closes funding", "funding round", "Series A", "Series B",
        "Series C", "seed round", "secures financing", "secures $", "closes financing",
        "loan", "debt financing", "project finance", "venture debt", "bond issuance",
        "revenue bonds", "green bond", "tax-exempt bonds", "PABs", "private activity bonds",
        "CDFI", "catalytic capital", "blended finance", "concessional", "impact investment",
        "strategic investment", "equity investment", "offtake agreement", "offtake",
        "off-take", "purchase agreement", "brand commitment", "recycled content commitment",
        "joint venture", "acquisition", "acquires", "tax credit", "state incentive",
        "economic development grant", "IDB", "Invest",
    ],
    "capital_stress_or_need": [
        "seeking financing", "seeks financing", "seeking funding", "seeks funding",
        "funding gap", "financing gap", "capital needed", "capital shortfall",
        "cash constrained", "cash-strapped", "financial difficulty", "financial strain",
        "struggling", "cost overruns", "over budget", "budget shortfall", "delayed",
        "construction delayed", "paused", "stalled", "on hold", "idled", "mothballed",
        "curtails", "scales back", "layoffs", "closing facility", "shuttered", "shutters",
        "bankruptcy", "Chapter 11", "restructuring", "receivership", "going concern",
        "default", "lender", "refinance", "rescue financing", "recapitalize", "recapitalization",
        "low commodity prices", "virgin resin prices", "rPET prices", "weak PCR demand",
        "recycling market downturn", "tipping fees", "needs investment", "needs upgrade",
        "aging equipment", "aging infrastructure", "seeks partner", "seeks investors",
        "looking for investors", "looking for funding", "strategic alternatives",
    ],
    "policy_demand_pull": [
        "extended producer responsibility", "EPR", "packaging EPR", "recycled content mandate",
        "minimum recycled content", "plastic packaging tax", "plastic bag ban",
        "bottle bill", "deposit return", "DRS", "SB 54", "producer responsibility",
        "PCR mandate", "state recycling law", "needs assessment",
    ],
}

# ---------------------------------------------------------------------------
# 3. ENTITY TYPE HINTS (borrower archetypes) - used for tagging, not filtering
# ---------------------------------------------------------------------------
ENTITY_HINTS = {
    "municipal": ["city of", "county", "solid waste authority", "solid waste district",
                  "public works", "municipal", "town of", "regional authority", "JPA",
                  "sanitation department", "waste management authority"],
    "operator": ["MRF operator", "hauler", "recycler", "reclaimer", "processor",
                 "recycling company", "family-owned recycler", "independent recycler"],
    "manufacturer": ["converter", "packaging manufacturer", "molder", "thermoformer",
                     "film maker", "resin producer", "brand owner", "CPG"],
    "startup": ["startup", "start-up", "scale-up", "pilot plant", "demonstration plant",
                "first commercial", "commercial-scale", "scale up"],
}

# ---------------------------------------------------------------------------
# 4. EXCLUSIONS (noise) - applied as negative keywords / post-filter
# ---------------------------------------------------------------------------
EXCLUDE = [
    "stock price", "shares of", "analyst rating", "price target", "NYSE:", "NASDAQ:",
    "obituary", "horoscope", "crypto", "bitcoin", "e-waste only", "electronics recycling",
    "tire recycling", "scrap metal", "battery recycling", "lithium-ion", "catalytic converter",
    "mattress recycling", "textile recycling", "paint recycling", "used cooking oil",
    "renewable diesel", "biofuel", "waste-to-energy", "incineration", "landfill gas",
    "RNG", "coupon", "giveaway", "job opening", "hiring event",
]
# Soft-exclude (down-weight not drop): off-thesis streams that sometimes co-occur
SOFT_EXCLUDE = ["metal", "glass-only", "organics", "composting", "food waste", "construction debris"]

# ---------------------------------------------------------------------------
# 5. SOURCES  (verify URLs / feeds before use; respect robots.txt and each site's ToS)
# ---------------------------------------------------------------------------
SOURCES = {
    "trade_press": [
        {"name": "Waste Dive",                 "url": "https://www.wastedive.com/",                    "note": "check site for RSS/newsletter feed"},
        {"name": "Packaging Dive",             "url": "https://www.packagingdive.com/"},
        {"name": "Resource Recycling",         "url": "https://resource-recycling.com/"},
        {"name": "Plastics Recycling Update",  "url": "https://resource-recycling.com/plastics/"},
        {"name": "Recycling Today",            "url": "https://www.recyclingtoday.com/"},
        {"name": "Plastics News",              "url": "https://www.plasticsnews.com/",                 "note": "partly paywalled"},
        {"name": "Waste360",                   "url": "https://www.waste360.com/"},
        {"name": "Sustainable Plastics",       "url": "https://www.sustainableplastics.com/"},
        {"name": "Plastics Today",             "url": "https://www.plasticstoday.com/"},
        {"name": "Packaging World",            "url": "https://www.packworld.com/"},
        {"name": "Packaging Europe",           "url": "https://packagingeurope.com/",                  "note": "EU comps / tech"},
        {"name": "GreenBiz",                   "url": "https://www.greenbiz.com/"},
        {"name": "Smart Cities Dive",          "url": "https://www.smartcitiesdive.com/"},
        {"name": "Fastmarkets RISI / Pulp&Paper", "url": "https://www.risiinfo.com/", "note": "fiber; paywalled"},
        {"name": "Paper Advance / Paper360",   "url": "https://www.tappi.org/"},
    ],
    "press_release_wires": [
        {"name": "PR Newswire",   "url": "https://www.prnewswire.com/"},
        {"name": "Business Wire", "url": "https://www.businesswire.com/"},
        {"name": "GlobeNewswire", "url": "https://www.globenewswire.com/"},
    ],
    "government_and_grants": [
        {"name": "EPA SWIFR grants",        "url": "https://www.epa.gov/rcra/solid-waste-infrastructure-recycling-grant-program"},
        {"name": "EPA Recycling Grants",    "url": "https://www.epa.gov/recyclingstrategy"},
        {"name": "Grants.gov",              "url": "https://www.grants.gov/",  "note": "search RSS / API"},
        {"name": "SAM.gov Opportunities",   "url": "https://sam.gov/",         "note": "API key required"},
        {"name": "CalRecycle grants",       "url": "https://calrecycle.ca.gov/Funding/"},
        {"name": "State DEQ/DNR grant pages","url": None, "note": "OR, CO, WA, MN, ME, MD, NJ, NY, MI, TX, FL - add per state"},
        {"name": "Municipal bid portals",   "url": None, "note": "Bonfire, OpenGov, BidNet, PlanetBids, Periscope, DemandStar"},
    ],
    "ecosystem_orgs": [
        {"name": "The Recycling Partnership",   "url": "https://recyclingpartnership.org/"},
        {"name": "Circular Action Alliance",    "url": "https://circularactionalliance.org/"},
        {"name": "Closed Loop Partners",        "url": "https://www.closedlooppartners.com/", "note": "track portfolio + peers"},
        {"name": "Association of Plastic Recyclers", "url": "https://plasticsrecycling.org/"},
        {"name": "Plastics Industry Association", "url": "https://www.plasticsindustry.org/"},
        {"name": "SWANA",                       "url": "https://swana.org/"},
        {"name": "NWRA",                        "url": "https://wasteindustry.org/"},
    ],
    "aggregators": [
        {"name": "Google News RSS", "template": "https://news.google.com/rss/search?q={q}&hl=en-US&gl=US&ceid=US:en"},
        {"name": "Bing News RSS",   "template": "https://www.bing.com/news/search?q={q}&format=rss"},
    ],
}

# Restrict Google News queries to key domains (use `site:` operator) for a higher-precision pass.
SITE_RESTRICTIONS = [
    "wastedive.com", "packagingdive.com", "resource-recycling.com", "recyclingtoday.com",
    "plasticsnews.com", "waste360.com", "sustainableplastics.com", "plasticstoday.com",
    "packworld.com", "greenbiz.com", "prnewswire.com", "businesswire.com", "globenewswire.com",
]

# ---------------------------------------------------------------------------
# 6. QUERY BUILDER
# ---------------------------------------------------------------------------
def _q(term: str) -> str:
    """Quote multi-word terms; leave single tokens bare."""
    return f'"{term}"' if " " in term else term

def or_group(terms, limit=None):
    terms = terms[:limit] if limit else terms
    return "(" + " OR ".join(_q(t) for t in terms) + ")"

def build_boolean_queries(max_len=1800):
    """
    Returns a list of (label, query) boolean strings = TOPIC group AND TRIGGER group, minus noise.
    Split per topic stage x trigger type so each query stays short enough for Google News (~2k chars)
    and so every hit arrives pre-labelled.
    """
    neg = " ".join(f'-"{x}"' for x in EXCLUDE[:12])  # keep a short negative list in-query
    out = []
    for (t_name, t_terms), (g_name, g_terms) in product(TOPIC.items(), TRIGGER.items()):
        q = f"{or_group(t_terms, 14)} AND {or_group(g_terms, 14)} {neg}"
        out.append((f"{t_name}|{g_name}", q[:max_len]))
    return out

def build_review_queries():
    trig = or_group(TRIGGER["grant_award"] + TRIGGER["capital_event"], 20)
    return [("REVIEW|advanced_recycling", f"{or_group(REVIEW_TOPIC)} AND {trig}")]

def google_news_url(query, when="7d"):
    from urllib.parse import quote_plus
    return SOURCES["aggregators"][0]["template"].format(q=quote_plus(f"{query} when:{when}"))

def site_restricted(query):
    return f"({' OR '.join('site:' + s for s in SITE_RESTRICTIONS)}) {query}"

# ---------------------------------------------------------------------------
# 7. SCORING  (apply to title + snippet/body of each scraped item)
# ---------------------------------------------------------------------------
WEIGHTS = {
    # topic stage hits (on-thesis)
    "topic": 2, "review_topic": 1,
    # trigger hits
    "grant_award": 3, "rfp_procurement": 3, "expansion_build": 3,
    "capital_event": 2, "capital_stress_or_need": 4, "policy_demand_pull": 1,
    # co-occurrence bonuses
    "bonus_topic_and_stress": 4,      # on-thesis asset + capital need = best catalytic-debt signal
    "bonus_topic_and_grant": 3,       # recent grantee with likely capex gap
    "bonus_topic_and_rfp": 3,
    "bonus_title_hit": 2,             # topic term in headline
    "soft_exclude": -2,
}
THRESHOLDS = {"drop": 4, "review": 6, "priority": 12}  # starting values; recalibrate on labelled hits

def _compile(terms):
    return re.compile(r"\b(?:" + "|".join(re.escape(t) for t in sorted(terms, key=len, reverse=True)) + r")\b", re.I)

_TOPIC_RE   = _compile([t for v in TOPIC.values() for t in v])
_REVIEW_RE  = _compile(REVIEW_TOPIC)
_TRIG_RE    = {k: _compile(v) for k, v in TRIGGER.items()}
_EXCL_RE    = _compile(EXCLUDE)
_SOFT_RE    = _compile(SOFT_EXCLUDE)
_ENT_RE     = {k: _compile(v) for k, v in ENTITY_HINTS.items()}
# Short tokens like MRF/EPR/RFP/P3/IDB/Invest are noisy; require case-sensitive match for acronyms
_ACRONYMS   = re.compile(r"\b(MRF|PRF|RFP|RFQ|RFI|EPR|DRS|CAA|PRO|P3|CDFI|SWIFR|NIR|PHA|PLA|PCR)\b")

def score_item(title: str, body: str = ""):
    text = f"{title}\n{body}"
    if _EXCL_RE.search(text) and not _TOPIC_RE.search(title):
        return {"score": -99, "tier": "drop", "tags": [], "entities": []}

    score, tags = 0, []
    topic_hits = set(m.group(0).lower() for m in _TOPIC_RE.finditer(text))
    if topic_hits:
        score += WEIGHTS["topic"] * min(len(topic_hits), 4)
        tags.append("topic")
    if _TOPIC_RE.search(title):
        score += WEIGHTS["bonus_title_hit"]
    if _REVIEW_RE.search(text):
        score += WEIGHTS["review_topic"]; tags.append("review_advanced_recycling")

    trig_flags = {}
    for k, rx in _TRIG_RE.items():
        if rx.search(text):
            trig_flags[k] = True
            score += WEIGHTS[k]; tags.append(k)

    if topic_hits:
        if trig_flags.get("capital_stress_or_need"): score += WEIGHTS["bonus_topic_and_stress"]
        if trig_flags.get("grant_award"):            score += WEIGHTS["bonus_topic_and_grant"]
        if trig_flags.get("rfp_procurement"):        score += WEIGHTS["bonus_topic_and_rfp"]
    else:
        score = min(score, THRESHOLDS["drop"])        # no on-thesis topic -> cannot rank above 'drop'

    if _SOFT_RE.search(text):
        score += WEIGHTS["soft_exclude"]

    ents = [k for k, rx in _ENT_RE.items() if rx.search(text)]
    tier = ("priority" if score >= THRESHOLDS["priority"] else
            "review"   if score >= THRESHOLDS["review"]   else
            "low"      if score >  THRESHOLDS["drop"]     else "drop")
    return {"score": score, "tier": tier, "tags": sorted(set(tags)), "entities": ents}

# ---------------------------------------------------------------------------
if __name__ == "__main__":
    qs = build_boolean_queries()
    print(f"{len(qs)} boolean queries built; longest = {max(len(q) for _, q in qs)} chars")
    print(google_news_url(qs[0][1])[:160], "...")
    tests = [
        ("County awarded EPA SWIFR grant to upgrade MRF with optical sorters", ""),
        ("Film reclaimer idles plant amid low virgin resin prices, seeking financing", ""),
        ("City issues RFP for new materials recovery facility design-build", ""),
        ("Tesla stock price target raised", "NASDAQ: TSLA battery recycling"),
        ("Startup raises Series A for molded fiber packaging line", ""),
    ]
    for t, b in tests:
        print(score_item(t, b)["tier"].ljust(9), score_item(t, b)["score"], "|", t)
