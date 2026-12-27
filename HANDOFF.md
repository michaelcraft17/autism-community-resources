# Handoff notes — autism-community-resources

Operational/engineering reference for whoever (human or Claude) picks this project up next.
The public-facing feature overview is in `README.md`; this file is about how the project
actually works under the hood and what to watch out for.

## What this is

A single-file React app (`index.html`, in-browser Babel, no build step) that maps and lists
autism/special-needs community resources worldwide. Deployed via GitHub Pages from `main` at
**autismcommunityorg.org**. Repo: `github.com/michaelcraft17/autism-community-resources`.

## Data pipeline

```
data/{us,europe,world}/*.json   (COMMITTED source of truth: one shard per US state / European
        │                        country, plus world/all.json; data/manifest.json lists them)
        │  python3 tools/join_regions.py      (only needed on a fresh clone / after pulling shard changes)
        ▼
community_resources.json        (LOCAL, gitignored flat array, 142k+ entries — what every
        │                        merge/fetch/fix tool in tools/ reads and writes)
        │  python3 tools/split_by_region.py
        ▼
data/…  shards + manifest       (rewritten; commit these)
        │  fetched in parallel by useCommunityData() in index.html
        ▼
the live app
```

**Workflow:** `python3 tools/join_regions.py` (skip if your flat file is current; add `--force`
after pulling new shards) → run fetchers/merge tools as before → `python3 tools/split_by_region.py`
→ commit `data/`. The flat file is gitignored on purpose: at 97MB it was about to hit GitHub's
100MB per-file block, and the old `community_resources_{us,europe,world}.json` and
`community_data_{us,europe,world}.js` copies were another ~200MB of derived data. They are gone;
`gen_community_data.js` and `tools/regen_community_data_js.py` are deleted. The split → join round
trip is lossless (verified entry-for-entry).

### Shard layout (added 2026-10-08)

`tools/split_by_region.py` first buckets each entry US / Europe / World (rules below), then:
- **US** → `data/us/<ST>.json` by the state in the address (`CA`, `FL`, … plus `PR`, `GU`, `AS`,
  `VI`, `MP`, `PW`); addresses naming no state → `data/us/national.json`.
- **Europe** → `data/europe/<ISO country>.json`. Country comes from the `source` string (each
  registry names its country), then address words / UK postcode, website ccTLD, description
  words; nothing found → `data/europe/other.json`. The ~10 US/Canadian orgs whose source string
  had pulled them into Europe are routed to their US state / World instead.
- **World** → single `data/world/all.json` (Brazil, Canada, Australia, …; 5.5k entries).
- `data/manifest.json` = `{total, files:[{file, region, code, count}]}` in load order
  (US states A–Z, Europe, World); the app joins shards in this order so entry ids stay stable.
- `data/` is rebuilt from scratch on every split, and each file is one entry per line so git
  diffs stay small. Biggest shard: `europe/FR.json` (~38MB, 40k France RNA rows); if France keeps
  growing, split it by département.

Current counts (142,774 total): US 70473 / Europe 66795 / World 5506 — see `data/manifest.json`.

### Region bucketing rules (US / Europe / World)

`tools/split_by_region.py` buckets every entry into US / Europe / World:
- **Source-string match first** (each fetcher's `source` field reliably names its registry/
  country — see `US_SOURCE_PATTERNS`/`EUROPE_SOURCE_PATTERNS`/`WORLD_SOURCE_PATTERNS` at the
  top of the script for the exact substring lists).
- **Fallback for entries with no recognized source** (mostly individually-curated orgs, not
  bulk-registry rows): address shape (US 2-letter-state+5-digit-zip, Canadian/UK postcode
  formats, Australian state+4-digit-postcode), then description text for placeless entries
  (Wikidata/GPT-Researcher rows often say "American nonprofit", "Irish nonprofit", "from
  Poland", etc.), then website ccTLD, then a small hardcoded `MANUAL_OVERRIDES` table for the
  handful nothing else resolved (checked against `name`, e.g. "Autism Society of America" → US,
  "Autism Anglia" → Europe).
- Anything with genuinely no signal defaults to World and is logged to
  `tools/logs/region_split_report.txt` (gitignored) for audit — as of this pass, 5 entries hit
  that path and all 5 were correctly World anyway (Somalia, Turkey ×2, a likely-Nigeria org,
  New Zealand).

Re-run the split any time the ratio matters (new fetchers may shift it); the shards are
derived/generated, never hand-edited.


### Data harvesting tools (all in `tools/`, all free/local, no API keys)

Preference order, most to least reliable — **official structured datasets beat LLM narration
every time**, verified concretely this session (LLM narration had a ~50%+ fabricated-URL rate;
government/encyclopedic structured sources were ~95%+ clean):

- `npi_taxonomy_fetch.py` → `_prefilter.py` → `_geocode.py` → `_merge.py` — 4-step, resumable
  pipeline against the US NPI Registry (npiregistry.cms.hhs.gov). Read the docstring in
  `npi_taxonomy_fetch.py` first; it documents real gotchas (taxonomy_description matching
  quirks, the 1000-result API ceiling, a known "whole chunk silently dropped on geocoder
  timeout" issue and its workaround).
- `cqc_uk_fetch.py` — UK's official Care Quality Commission care directory (free CSV,
  updated weekly, Open Government Licence). Only covers England; Scotland/Wales/NI have
  separate regulators (Care Inspectorate, CIW, RQIA) with presumably similar open data,
  not yet built.
- `wikidata_autism_fetch.py` (+ `wikidata_country_fetch.py` for a specific country list via
  native-language search terms) — searches Wikidata for real-world autism/disability orgs
  across ~6 organization classes (nonprofit, NGO, charity, advocacy group, foundation,
  disability association), globally, in one pass. Broad but shallow (only orgs notable enough
  for a Wikidata entry) — complements a country registry like the CQC one rather than
  replacing it.
- `autism_europe_members_fetch.py` — Autism-Europe's own 2023 member-directory PDF,
  hand-transcribed (no API exists), covering ~35 European countries' national/regional
  umbrella organizations. Not deep (one or a handful of orgs per country) but a solid,
  official floor for any European country before reaching for anything else.
- `france_rna_fetch.py` — France's RNA (Répertoire National des Associations), the
  Ministry of Interior's official registry of all 2.26M declared associations, queried via
  its Opendatasoft mirror's real search API (the raw data.gouv.fr files are only bulk ZIPs,
  no keyword search). Added 2,328 active associations matching autisme/autiste/autistes in
  one pass — by far the deepest single source this project has used for any country outside
  the US/UK. Comes with pre-computed coordinates, no separate geocoding needed. Known quirk:
  ~37% of description text has an upstream accented-character encoding artifact in older
  records — see the script's docstring, not worth chasing a fix.
- `netherlands_anbi_fetch.py` — Netherlands' ANBI tax-status register (Belastingdienst,
  CC-0, ~55K orgs, weekly-refreshed bulk XML download, not an API). Much narrower than
  France's RNA (ANBI is a specific tax election, not "any declared association") — only
  ~20 real autism-keyword matches — and has no street address or purpose/mission text in the
  schema, just name/alias/city/website, so entries are city-centroid geocoded. Worth checking
  whether other EU countries have an equivalent official charity-tax registry before assuming
  France's RNA scale is typical — it may not be.
- `czech_ares_fetch.py` — Czech Republic's ARES (Administrative Register of Economic
  Subjects), a modern free REST/JSON search API, no key. Added 7 clean organizations,
  including the national "Národní ústav pro autismus." Response includes a pre-formatted
  address string (`sidlo.textovaAdresa`), so no address assembly needed.
- `estonia_ariregister_fetch.py` — Estonia's e-Business Register (Ariregister, run by RIK),
  free JSON autocomplete API. Added 8 organizations including the national federation and
  several regional associations — unusually deep coverage for a country of 1.3M. Needs a
  descriptive User-Agent header or the endpoint 403s (a basic bot filter, not a real block).
  Its address format (county/parish/village hierarchy, e.g. "Harju maakond, Tallinn,
  Kesklinna linnaosa, Jõe tn 5") is too granular for Nominatim as one string — the script
  retries with progressively fewer trailing comma-segments until one resolves. Expanded +4 in
  a follow-up pass: the original term list ("autism"/"autismi"/"autistlik") turned out too
  narrow, missing other Estonian grammatical forms of "autist" (person with autism) —
  "autistide" (genitive/partitive) surfaced **a second national organization entirely missed
  the first time**, "Eesti Autistide Liit" (genuinely distinct from the already-found "Eesti
  Autismiliit" — the former traces back to a self-advocacy group formerly named "Eesti
  Aspergerite Ühing," found via a web search after an ambiguous registry hit, not the registry
  search itself). One ambiguous match ("Autist OÜ," a private company with no corroborating
  evidence of relevance) excluded by name, same discipline as Bulgaria's "АСПЕР" exclusion.
- `latvia_ur_fetch.py` — Latvia's Register of Enterprises (Uzņēmumu reģistrs) open-data bulk
  CSV of every association/foundation (regcode;name;type;area_of_activity). A genuine full
  registry dump, found via data.gov.lv's CKAN dataset catalog rather than a name-search API.
  Added 7 organizations. Same false-positive class as Belgium/Netherlands: Latvian
  "starptautisks" (international) contains "autis" as a coincidental substring
  ("st-ARPT-AUTIS-ka") — excluded explicitly. No street address in the dataset; a few
  entries name a city in their own org name (e.g. "Daugavpils autisma centrs"), geocoded to
  that city, the rest are placeless.
- `slovenia_ajpes_fetch.py` — Slovenia's AJPES ePRS business register. Its real search
  endpoint (`ajax.asp?method=getNaziv`) was found the same way Belgium's KBO param set was —
  driving the live search form once with Playwright and reading the network log. It's a
  *prefix* autocomplete, not substring search, which matters for a heavily-declined language:
  the dictionary form "avtizem" finds nothing, since the one real match is named starting
  with a declined form ("AVTIZMU..."). Only one organization found for the whole country;
  shipped as a hand-authored placeless entry rather than building out full detail-page
  scraping for a single result.
- `wikidata_country_fetch.py` — expanded 2026-09-24 from 5 to 18 target countries (added
  Denmark, Croatia, Greece, Iceland, Luxembourg, Serbia, Slovakia, Bulgaria, Cyprus, Romania,
  Turkey, Ukraine, Andorra) to backfill countries whose own government registry is either
  unreachable from this sandbox or has no free search/bulk-export API. Net new: Denmark
  (+1, with real coordinates), Germany (+1). No new hits for the other 11 added countries —
  a real finding (Wikidata simply has no notability-threshold org tagged to them yet), not a
  bug; don't re-run this exact sweep expecting different results without a genuinely
  different technique.
- `norway_brreg_fetch.py` — Norway's Bronnoysund Register Centre (Enhetsregisteret), the
  official national registry of every business/association/foundation in Norway. Free, no key.
  Deepest single-country win since France's RNA: captured the national autism association
  (Autismeforeningen i Norge) plus all ~19 of its regional chapters (Lokallag/Fylkeslag) as
  separate registered legal entities, with full street addresses. Same fuzzy-search quirk as
  Belgium/Netherlands ("autist" as a query returns hundreds of unrelated "AUGUST ..." names via
  edit-distance matching, not substring) — filtered client-side. Also excludes entities flagged
  bankrupt/winding-up, and a Norwegian-specific dead-entity pattern: sole-proprietorships whose
  owner died ("... Inngår I Dødsbo" — estate in probate). Expanded in a follow-up "Asperger
  sweep" pass (+3: "Aspergerforeningen I Norge," "Aspergerforeldre," and an individual
  practitioner) after adding "asperger" as a search term and checking each entity's
  `historiskeNavn` (historical name) list, not just its current name.
- `finland_ytj_fetch.py` — Finland's PRH Business Information System (YTJ), same tier of
  official registry. Much smaller country, much smaller yield (2 net-new active orgs: the
  Autism Foundation and the national Autism Spectrum Association) — Finland doesn't appear to
  register regional chapters as separate legal entities the way Norway does. Expanded +1 in the
  same follow-up pass: "NeuroMental Oy," a real diagnostic clinic whose *current* name doesn't
  contain "asperger" at all, but whose registered auxiliary/trade name ("Helsingin Asperger
  Center") does -- YTJ tracks these separately per company, so matching now checks every
  registered name, not just the primary one.
- `switzerland_zefix_fetch.py` — Switzerland's Zefix (Zentraler Firmenindex), the federal
  commercial registry, via an unauthenticated JSON endpoint the public `www.zefix.ch` search UI
  itself calls (`POST /ZefixREST/api/v1/firm/search.json`, `GET /ZefixREST/api/v1/firm/<id>.json`)
  — a genuinely new find 2026-09-25, not documented before. HANDOFF previously said Zefix
  "requires authentication (401 without credentials)"; that's true of the separate *documented*
  developer API at `www.zefix.admin.ch`, but the live site's own endpoint, on a different host
  (`www.zefix.ch`), works with a plain request and a descriptive User-Agent — same class of
  discovery as Belgium's KBO PDF export or Greece's GEMI publicity API (the public site's own
  real endpoint, not the gated admin one). `searchType: "exact"` is misleadingly named — it's
  actually a substring match. Querying the German/French/English shared root "autis" plus
  "asperger" separately (Italian "autismo," German "autistisch," French "autistique" all
  returned zero) gave 18 raw hits; excluded 3 real false positives after checking each one's
  registered `purpose` text (a car-trade business named "Autisä," a clothing brand named
  "AUTISM," and an HR-consultancy "asperger gmbh" unrelated to Asperger's) and 2 entities in
  `IN_AUFLOESUNG` (liquidation) status — same exclusion class as Norway's `konkurs`/
  `underAvvikling`. Net: **13 active, genuinely autism/Asperger-related Swiss entities**, full
  street addresses from the detail endpoint, no separate address-assembly gotcha.
- `bulgaria_companybook_fetch.py` — Bulgaria's Commercial Register / Register of Non-Profit
  Legal Entities, via a **third-party API** (CompanyBook.bg), not a direct government source
  — the first and so far only fetcher in this project to use one. Justified because
  CompanyBook's own FAQ states its data "comes from the daily publications of the Registry
  Agency, uploaded to the [Ministry of e-Governance] open data website... under the CC-BY
  license" (i.e. it republishes official government open data), and every direct path to
  Bulgaria's own systems was independently confirmed dead — see HANDOFF's "Ruled out" section
  (`data.egov.bg` 403s even for Googlebot/Bingbot; the Registry Agency's own portal has no
  free entity search). Requires a free API key via `COMPANYBOOK_API_KEY` (sign up at
  companybook.bg; 100 req/day free tier, easily enough for this script). The account used
  for this project was created 2026-09-24 under changcheng875@gmail.com — the credentials
  (email/password) are known to the site owner, not stored in this repo; the API key itself
  is never hardcoded or committed, only ever passed via the `COMPANYBOOK_API_KEY` env var.
  Added 13 organizations, all active (started at 9, then +4 in a follow-up pass -- see below).
  Two real address-geocoding gotchas fixed here, worth knowing about for any future Bulgarian
  source: (1) the registry's precise street-level address routinely fails to resolve in
  Nominatim as one string (same class of issue as Estonia's hierarchical addresses) -- falls
  back to city-level; (2) the API's own `settlement` field carries a "гр."/"с." (town/village)
  type-prefix that *also* breaks Nominatim even at the fallback step (e.g. "гр. Панагюрище"
  resolves to nothing, but plain "Панагюрище" resolves fine) -- stripped explicitly.
  Two more real bugs found and fixed in a follow-up pass: (3) the search API's own status
  filter (`status=true` in the request) doesn't mean "status field equals N" -- a confirmed-
  real, currently-registered foundation ("Фондация Аспергери") came back with an undocumented
  status "E", which the first version of this script's client-side `== "N"` check wrongly
  dropped. Only the one documented dead status ("L", liquidated) is excluded now, not a
  whitelist of "N" alone -- this alone recovered 3 more real organizations. (4) the name
  search is fuzzy/prefix-based, not strict substring, same class of issue as Norway's
  "autist"-matches-"August" -- confirmed by querying "Аспергер" (Asperger) and getting back
  "АСПЕР", an unrelated 5-letter company name; a client-side substring check on the result
  name was added. Also added "Аспергер" itself as a search term (Asperger's, now considered
  part of the autism spectrum, wasn't covered by the original autism-root terms) after finding
  it via a follow-up "is there more here?" pass -- worth remembering for other countries too:
  searching only the literal word "autism" in the local language misses Asperger-named orgs.
- `greece_gemi_fetch.py` — Greece's GEMI (General Commercial Registry), via its public
  "Publicity" search portal (`publicity.businessportal.gr`) — a completely different, working
  domain from every Greek domain previously ruled out (`data.gov.gr`, `opendata-api.
  businessportal.gr`, `businessregistry.gr`, `www.gemi.gr` itself, all unreachable). Two free
  JSON endpoints found via one-time Playwright discovery: `/api/autocomplete/<term>` for name
  search, `/api/company/details` (POST `{"query":{"arGEMI":"<id>"},"token":null}`) for the
  full record including a real street address. The page preloads a reCAPTCHA script, which
  looked like it might gate the details call — it doesn't; `"token":null` works fine and no
  challenge ever triggered. Added 3 organizations.
- `slovakia_rpo_fetch.py` — Slovakia's RPO (Register of Legal Persons, run by the
  Statistical Office), the *current* unified master registry — a different, working system
  from the one HANDOFF previously ruled out (the open-data catalog's "Register neziskových
  organizácií" dataset points to `ives.minv.sk`, a legacy portal that 503s consistently; RPO
  at `rpo.statistics.sk` is separate and current). Needs a session cookie first — a plain
  request 401s until you POST to `/rpo/rest/auth/user`, which mints a `JSESSIONID`, same
  pattern as a browser's own first-load handshake. Its full-text search matches an org's
  stated purpose, not just its name. Added **33 organizations** — a genuinely deep national
  support network (many are regional branches of "Spoločnosť na pomoc osobám s autizmom,"
  one per city), the second-deepest addition of this whole "single-listing countries" effort
  after Ukraine. Expanded +1 in a follow-up pass: "ASPERGER KLUB," found after adding
  "asperger" as a search term.
- `cyprus_registry_fetch.py` — Cyprus's official Register of Associations, Foundations,
  Federations and Unions, published as a CSV on data.gov.cy (found via the portal's own
  Drupal `/search?s=<term>` endpoint, not a CKAN API — this portal isn't CKAN, and
  `/api/3/action/...` paths 404 here). Added 4 organizations across 4 districts, geocoded to
  each district's main city (no street address in the source). One 5th match excluded: still
  "ΥΠΟ ΕΞΕΤΑΣΗ" (under review), not yet an approved registration.
- `ukraine_edr_fetch.py` — Ukraine's Unified State Register of Legal Entities, Individual
  Entrepreneurs, and Public Formations, the full official bulk export on data.gov.ua. By far
  the largest single file this project has ever processed: a ~319MB zip containing one
  ~3.2GB windows-1251-encoded XML covering every legal entity in the country, streamed and
  filtered record-by-record (not loaded into memory, not DOM-parsed). The single deepest
  addition of this whole "single-listing countries" round: **41 active organizations** (2
  more excluded: terminated / being terminated). No address field exists anywhere in this
  dataset at all — a plausible deliberate wartime omission from the public export, not a gap
  specific to this project; entries are placeless except the handful whose own registered
  name states a city/oblast. Caught a real bug while building this (see
  `merge_new_resources.py` below) and a real gotcha: naive `bytes.lower()` does not
  Unicode-case-fold multi-byte UTF-8 Cyrillic, so an early version of the keyword match
  silently found only 1 of 43 raw hits — fixed by decoding to `str` before `.lower()`.
- **Asperger-sweep round 2 (2026-09-25)** — went back through the fetchers the first sweep
  (2026-09-24) hadn't reached yet:
  - `france_rna_fetch.py`: added "asperger" to the OR-combined query (was "autisme OR autiste
    OR autistes", now adds "OR asperger"). "asperger" alone returns 111 raw hits on the RNA's
    Opendatasoft API; 21 are net-new active associations not already matched by the autism-root
    terms (real dedicated orgs: "ASPERGER VOSGES," "ASPERGER ACCUEIL," "APIPA-ASPERGER-TSA," a
    few others whose connection is looser but kept, same tolerance as the root query's own
    false-positive rate). **+21**.
  - `netherlands_anbi_fetch.py`: added "asperger"/"aspergers" to `KEYWORDS`. Confirmed by
    parsing the cached `anbi.xml` directly: **zero** matches of any kind for either term in the
    whole ~55K-org register — a real negative finding (unlike France/Norway/Finland/Belgium/
    Switzerland, no Dutch ANBI-registered charity has "asperger" anywhere in its name or alias),
    not a bug; ANBI already had no separate historical-name field to miss a match through.
  - `belgium_kbo_fetch.py`: **not swept**. The PDF-export param set that made the original
    "autisme" query work (`FIXED_PARAMS` mentioned in the docstring) was never saved to the
    script itself — it was captured once via a live Playwright session and used directly, not
    preserved as reusable code. Several plausible param guesses (`actionLu=Zoeken`,
    `submit=Zoeken`, `nummerType=`) all returned the plain search *form* page, not a PDF, for
    `searchWord=asperger` — meaning a required param is still missing. Needs a fresh Playwright
    session to re-capture the working param set (unavailable in this sandbox this round, no
    `playwright` package installed) before this can be sept.
  - `italy_runts_fetch.py`: **not swept**. Same root cause as Belgium — RUNTS has no JSON API,
    only a ViewState-bound ASP.NET postback form, and needs a live Playwright session to drive
    it. Not attempted without Playwright available.
  - `greece_gemi_fetch.py`: retried plain (no query changes) — still unreachable from this
    sandbox, 3/3 timeouts (`curl` exit 28, connect timeout). Consistent with the prior session's
    "intermittently unreachable" note; not yet confirmed as a real block, just still flaky from
    here. Worth another retry later, still not ruled out.
  - Czech Republic, Latvia, Slovenia, Ukraine, Cyprus, Estonia, Norway, Finland, Slovakia,
    Bulgaria were already swept in the first round (see "Current state" below) — all 15 built
    country fetchers have now had an Asperger-sweep attempt, 4 successfully expanded
    (France, Norway, Finland, Slovakia this round/last), 1 confirmed zero-yield (Netherlands),
    2 still blocked pending Playwright (Belgium, Italy), 1 still network-flaky (Greece).
- New country investigated and added 2026-09-25: **Switzerland** (Zefix, +13 — see fetcher
  entry above). Poland, Portugal, and Austria investigated and ruled out (see "Ruled out" below).
- `tools/scheduled_refresh.sh` — new unattended-refresh script (2026-09-25). Re-runs the 12
  cheapest official-registry fetchers (excludes Italy's flaky Playwright scrape, Ukraine's
  ~3.2GB bulk download, and Bulgaria's API-key-gated one unless `COMPANYBOOK_API_KEY` is set),
  then `merge_new_resources.py` and `node gen_community_data.js`, and logs to
  `tools/logs/refresh_<timestamp>.log`. **Never commits or pushes** — leaves the working-tree
  diff for a human/Claude to review and commit by hand. (Since 2026-10-20 the 14 registries
  in `tools/refresh_sources.json` are refreshed by the "Registry refresh" GitHub Action, the one
  scoped exception to the no-automatic-push rule. This script covers the older name-search
  fetchers; the other id-carrying sources are re-run by hand.) Zero
  LLM/token cost per run (plain HTTP + JSON parsing). Not yet wired to any actual scheduler
  (cron/launchd) — that's a deliberate choice left to the site owner, since it would create
  uncommitted local changes unattended if run on a timer without someone reviewing the diff.
- `merge_new_resources.py` — generic merge step: dedupes any `new_resources_*.json` file in
  the repo root against `community_resources.json` (by normalized name and website domain)
  and appends the rest. Run this after any of the fetchers above, then regenerate
  `community_data.js`. **Bug fixed 2026-09-24**: `norm_name()`'s dedup key used to strip
  every character outside ASCII `[a-z0-9]`, which silently collapsed *any* non-Latin-script
  name (Cyrillic, Greek, CJK, ...) to an empty or near-empty key — meaning distinct
  organizations with different Cyrillic/Greek names were treated as duplicates of each
  other and dropped. Caught because it ate 40 of 41 genuinely distinct Ukrainian orgs and 1
  of 4 Cyprus orgs on first merge. Fixed to use Python's Unicode-aware `str.isalnum()`
  instead — confirmed via a full rerun that this only *adds* previously-lost non-Latin
  entries and doesn't change any existing Latin-script dedup behavior. Any future
  non-Latin-script source should be safe against this now, but past merges that used the old
  function are not retroactively recoverable (their source `new_resources_*.json` scratch
  files are long gone) — if a future Chinese/Japanese/Korean/Arabic sweep seems to be
  under-yielding, this class of bug is worth checking for again.

**Ruled out, don't re-attempt without a new angle:**
- 2026-09-24 "single-listing countries" pass, three rounds. Reachability tested via both plain
  `curl` and a real Playwright browser (the browser's network stack occasionally succeeds
  where curl gets a `000`, as happened for Latvia's `data.gov.lv` and Croatia's/Cyprus's
  `data.gov.hr`/`data.gov.cy` open-data portals — always retry a `000` with a real browser
  before ruling a source out). Also learned: a country ruled out because its *one obvious*
  registry was dead/unreachable can still have a second, completely different official system
  that works (Ukraine, Slovakia) — check for a second domain/agency before giving up.
  - **Cyprus, Ukraine, Greece, and Slovakia are no longer single-listing** — see their fetch
    scripts above (`cyprus_registry_fetch.py`, `ukraine_edr_fetch.py`, `greece_gemi_fetch.py`,
    `slovakia_rpo_fetch.py`). Greece in particular had *every* domain tried in round 2 turn
    out unreachable (`data.gov.gr`, `opendata-api.businessportal.gr`, `businessregistry.gr`,
    `www.gemi.gr`) before `publicity.businessportal.gr` — a differently-named domain for the
    same GEMI registry — worked cleanly in round 3.
  - Genuinely unreachable from this sandbox, confirmed with an explicit WAF block page (not
    just a timeout) where noted: Germany's `vereinsregister.de`, Denmark's
    `distribution.virk.dk`/`datacvr.virk.dk` (explicit 403 from Playwright), Croatia's live
    registry `registri.uprava.hr` (its open-data portal `data.gov.hr` *is* reachable, see
    below), Serbia's `pretraga2.apr.gov.rs` and `www.apr.gov.rs` (explicit "The URL you
    requested has been blocked" page), Turkey's `dernekler.gov.tr`, and **Lithuania's**
    `data.gov.lt`/`get.data.gov.lt` (same explicit block page/message as Serbia — confirmed
    via both curl, which showed a plain 500, and Playwright, which showed the real block-page
    title) and `www.registrucentras.lt` (403). Same class of finding as China's DNS-
    unreachable registry — would need testing from a different network to know if it's
    sandbox-specific or a real geo-restriction.
  - Reachable, real registry dataset found, but missing the field needed to search or geocode
    by name: **Croatia**'s `data.gov.hr` (correct CKAN path is `/ckan/api/3/action/...`, not
    `/api/3/action/...` — worth remembering for other CKAN-based portals) hosts an official
    "Registar udruga Republike Hrvatske" dataset, but its published resources are only
    "Djelatnosti" (activity codes keyed by an internal ID), "Osobe" (representatives' names),
    and "CTS" (classification tree) — the organization *name* field itself isn't in the open
    data, only on the unreachable live portal. Checked FINA (fina.hr, Croatia's financial
    agency, which runs the actual non-profit financial-reporting register) too — no
    name-searchable NPO registry link found on its main site nav.
  - Reachable, explicit block/CAPTCHA (no evasion attempted, ruled out on principle):
    **Romania**'s ONRC (`www.onrc.ro`) returns an explicit WAF rejection page ("The requested
    URL was rejected... support ID: ..." — an F5 BIG-IP-style block; `data.gov.ro` also times
    out). **Luxembourg**'s LBR company search (`lbr.lu/mjrcs-web-front`) is gated behind a
    live CAPTCHA (`global.frcapi.com/api/v2/captcha/...`, Friendly Captcha) as soon as a
    search is submitted; its open-data catalog (`data.public.lu`) has no NGO-registry dataset.
  - Reachable but no usable free API found despite a real attempt (not just untried):
    **Bulgaria**'s registry portal (`portal.registryagency.bg`) has two dead ends: its
    "VerificationPersonOrg" tool sits behind an OAuth login flow, and its one apparently-free
    search box (`sKey` param, reached from several different nav paths, including the
    "Справки"/Reports section) turns out to search the *portal's own content* (news/help
    pages/templates), not the entity registry itself — "Намерени са 0 резултата" for every
    real company-name query, confirmed by reading the actual response categories.
    `data.egov.bg`/`opendata.government.bg` both return a 403 even with a real browser UA
    (Cloudflare-style block, not a naive filter). **Iceland**'s `skatturinn.is` company search
    requires a browser session/cookie (plain `curl` gets redirected) and, once driven live via
    Playwright, the bare dictionary term "einhverfa" (autism) returned zero results anyway —
    low priority given the population (~380K) even if the session-cookie friction were solved.
  - Andorra: reachable (`govern.ad`, HTTP 500/302 on different paths) but no dedicated
    business/association registry open-data source found at all — very small country (~80K
    people), likely minimal digital registry infrastructure to begin with. Lowest remaining
    priority of the 6 still-single-entry countries.
  - **2026-09-24 round 4** — all 6 remaining countries re-checked with a "find a second,
    different official system" lens (the exact technique that worked for Ukraine/Slovakia/
    Greece). No new wins this round, but each got a genuinely different angle tried and ruled
    out, not a repeat of the same dead domain:
    - **Croatia**: tried the *other* national registry — `sudreg.pravosudje.hr`, the Ministry
      of Justice's commercial COURT register (separate system from the udruga/association
      register). It's reachable and has a real working search form (Oracle APEX, field
      `#P1_NAZIV`), but its "Pravni oblik" (legal form) dropdown only lists company types
      (d.o.o., dioničko društvo, zadruga, etc.) — no "udruga" — and a live search for "autiz"
      correctly returns zero results. Associations genuinely aren't in this register at all;
      they only exist in the unreachable `registri.uprava.hr` system. Confirms Croatia needs
      that exact system reachable, not a workaround.
    - **Romania**: tried ANAF (the tax authority, `www.anaf.ro`, reachable) as a possible
      third angle beyond ONRC/data.gov.ro — but ANAF's public tools are CUI/VAT-lookup by
      already-known fiscal code, not a name-search registry; no bulk NGO dataset found.
      `reonge.just.ro` and `www.just.ro/registrul-national-ong/` (guessed URLs for the
      National NGO Registry) are both dead (connection failure / 404).
    - **Bulgaria**: tried the Ministry of Justice's own domains (`mjs.bg`, `www.justice.
      government.bg`) as a system separate from the Registry Agency portal already ruled out
      — both return a genuine HTTP 500. The Registry Agency's own `/CR/services` page (which
      does list "regisтър на юридическите лица с нестопанска цел" / NPO register as part of
      the same system) renders no bulk-export or distinct search link when read directly.
    - **Lithuania**: no new angle found beyond the already-confirmed WAF block.
    - **Luxembourg**: confirmed via `data.public.lu`'s own search API that querying "RCS" or
      "registre commerce societes" returns zero datasets — there's no bulk alternative to the
      CAPTCHA'd live search.
    - **EU-level fallback tried and ruled out for all remaining EU members at once**: the
      European e-Justice Portal's "Find a company" tool (`e-justice.europa.eu`), which proxies
      national business registers via the EU's BRIS interconnection system — would have been a
      single fix for Croatia/Bulgaria/Romania/Luxembourg/Lithuania if it worked, but it returns
      an explicit 403 from this sandbox, confirmed via both curl and Playwright.
  - **2026-09-24 round 5** — used live web search (not just guessing domain names) to find
    each country's *actual current* system, one level deeper than round 4. Landed on a
    specific, confirmed blocker for every remaining country, not just "untried":
    - **Croatia**: web search surfaced the real current domain — the ministry was renamed and
      the register moved to `registri-npo-mpu.gov.hr` (found via `mpudt.gov.hr`, "Ministarstvo
      pravosuđa, uprave i digitalne transformacije"), a different, working URL from
      `registri.uprava.hr`. It's a slow-loading Vaadin app (needs ~9s wait, not just a
      timeout) but does load and has a real "Naziv udruge" (association name) search field.
      Submitting a search shows a genuine distorted-text CAPTCHA ("Prepišite kontrolni broj") —
      confirmed with a screenshot. Ruled out on principle, no evasion attempted. This is the
      closest any of the 6 has come to working — worth revisiting if a CAPTCHA-solving service
      the user explicitly authorizes ever becomes in-scope for this project (it currently
      isn't).
    - **Luxembourg**: confirmed the LBR does operate a real open-data API separate from the
      CAPTCHA'd consumer search UI, but it's distributed through "i-Hub," a B2B platform aimed
      at fiduciaries/banks/public authorities (per LBR's own press materials) — not a public,
      anonymous, sign-up-and-go API. No public developer-portal URL found on lbr.lu itself.
    - **Bulgaria**: found a legitimate *third-party* option — `companybook.bg`, whose FAQ
      states its data comes from "the daily publications of the Registry Agency, uploaded to
      the [Ministry of e-Governance] open data website... under the CC-BY license" (i.e. it
      republishes official government open data, not scraped). Confirmed via its own API docs:
      real endpoint `GET https://api.companybook.bg/api/v2/companies/search`, but **requires a
      free account sign-up** to get an API key (100 req/day free tier) — no anonymous access.
      Separately reconfirmed `data.egov.bg` (Bulgaria's own open-data portal) is blocked even
      for Googlebot/Bingbot per an independent source, not just this sandbox — a genuine
      site-wide restriction, not something worth re-testing later.
      **Resolved in a follow-up round**: the site owner authorized the sign-up, so this is no
      longer a dead end — see `bulgaria_companybook_fetch.py` above (+9). Bulgaria is out of
      this ruled-out list; left the trail above intact since it explains why a third party was
      used at all and documents the actual data provenance.
    - **Romania**: web search turned up a second official NGO-adjacent register — "Registrul
      de evidență a asociațiilor și fundațiilor" at the Ministry of Finance
      (`mfinante.gov.ro`) — but that domain is unreachable from this sandbox (connection
      failure via both curl and Playwright). Also confirmed via multiple independent sources
      that Romania's actual NGO registry (RAF, held at the Ministry of Justice) has **no online
      search or extract at all as a matter of policy** — extracts must be requested by mail, in
      person, or courier with payment. This isn't a technical block to route around; there is
      no online access to route to.
    - **Lithuania**: reconfirmed the WAF block on the official `get.data.gov.lt` gateway
      mentioned in third-party API docs — same exact block-page title as before.
    - **Andorra**: the government's own "Registre d'Associacions" page is a pure navigation
      stub — no embedded list, table, or download link of any kind, confirmed by reading its
      raw HTML directly.
- **Poland, Portugal, Austria** (2026-09-25 investigation, alongside Switzerland's real win
  above — same "confirm with curl, don't assume" discipline):
  - **Poland**: KRS (Krajowy Rejestr Sądowy)'s official free API
    (`api-krs.ms.gov.pl/api/krs/OdpisAktualny/<krsNumber>`) is a lookup-by-known-number API
    only (confirmed: returns HTTP 400 without a valid KRS number, no name-search parameter
    exists) — not usable for keyword search. The consumer search portal
    (`wyszukiwarka-krs.ms.gov.pl`) is behind Incapsula, confirmed via a real 403 block response
    (`X-Iinfo`/`_Incapsula_Resource` markers), same WAF class as other ruled-out registries —
    no evasion attempted. `dane.gov.pl` (Poland's open-data portal) has no bulk KRS/association
    export dataset (searched via its own API, nothing relevant found).
  - **Portugal**: the RNPC name-check tool (`registo.justica.gov.pt/Empresas/
    Pesquisar-nomes-firmas-ou-denominacoes-existentes`) is reachable but is the same class of
    legacy ASP.NET WebForms page as Italy's RUNTS — `__VIEWSTATE`/`__EVENTVALIDATION`-bound
    postback, no JSON API, needs a live browser session to drive (confirmed by reading the raw
    HTML directly: real hidden form fields present, no discoverable REST endpoint). Not pursued
    without Playwright available this round — same blocker as Belgium/Italy above. Also worth
    noting for later: this specific tool is designed for "is this exact name available"
    name-reservation checking, not general full-text keyword search — even once drivable, it
    may not surface orgs the way a real search API would.
  - **Austria**: the ZVR (Zentrales Vereinsregister)'s public search explicitly states, in its
    own documentation, "only individual queries are permitted; bulk queries... are not
    possible" for data-protection reasons — a stated *policy* restriction, not just a technical
    one. Treated the same as Romania's "no online access as a matter of policy" finding: ruled
    out on principle rather than run even a handful of scripted queries against an explicitly
    no-bulk-queries service. No separate open-data/bulk export found on `data.gv.at` either (a
    quick dataset search turned up nothing at the expected path).
- OpenStreetMap Overpass API — theoretically the most "global" option, but the public
  instance can't handle whole-country or bbox-scoped name-regex searches at any reasonable
  timeout (confirmed via 5+ separate timeouts across France/Japan/bbox attempts). Would need
  per-region tiling (like the NPI pipeline does per-state) to ever be viable — untested.
- NDIS (Australia) — public API only exposes aggregate provider *counts*, not a named/
  addressed provider list, without applying for provider-level API access.
- Free-text GPT-Researcher country reports without a verification pass — see below.
- China's official NGO registry, `xxgs.chinanpo.mca.gov.cn` (Ministry of Civil Affairs'
  National Social Organization Credit Information Disclosure Platform) — `curl` can't even
  resolve the hostname, confirmed both from this project's sandbox *and* from the site
  owner's own residential network (`curl: (6) Could not resolve host`). This is the correct
  official source in principle (would beat Wikidata's near-zero China coverage), but it's
  DNS-unreachable, not just JS-rendered — no scraping/API-discovery technique fixes an
  unresolvable hostname. Would need testing from a network inside mainland China, or a VPN
  with a China exit node, neither of which this project has. `cdpf.org.cn` (China Disabled
  Persons' Federation's public-disclosure portal) untested from a real network yet — same
  domain-family risk, check before investing time.
- GPT-Researcher for China/Russia specifically (2026-09-23 run, both verified via
  `verify_report.py`): 0 usable net-new orgs from either query. China: all 4 named orgs
  (ASC/ARTI/ASN/ACF) were fully fabricated — dead URLs, and searching the real names
  surfaces unrelated entities (a US government agency, an Indian dictionary site, etc.).
  Russia: every "match" verdict was a same-name-different-country collision (US ABA
  providers "Advanced Autism Services"/"Kids ClubABA" that happen to have blogged about
  autism in Russia, not Russian orgs), and the two Russia-sounding names were hallucinated
  near-duplicates of orgs already correctly sourced from the Autism-Europe PDF (see below).
  Don't re-run this exact query shape without a different angle (e.g. a more specific
  region/city, or asking for regulatory registries by name instead of "major organizations").

### 2026-09-25 "in-depth API research" pass — new sources, disability-scope layer

A separate research-only session produced ~/Desktop/autism-registry-sources-2026-09-25.md
(verified endpoints, not merged) plus a matching memory note
(`project-autism-registry-research-2026-09`). This section covers what a follow-up build
pass actually merged from that note. The note also documents a scope decision from the
site owner: **general disability is now in scope**, not just autism — autism stays the
core/default layer, with neurodevelopmental (ADHD, dyslexia, Down syndrome,
intellectual/developmental disability, cerebral palsy) and general disability as two
further, filterable layers.

**Schema addition: `disability_scope` field.** Existing ~72,600 entries are left
untouched — no field means "autism" (the implicit scope the whole directory was already
built around). New entries from the neurodevelopmental/general-disability layers get an
explicit `"disability_scope": "neurodevelopmental"` or `"disability_scope": "general"`.
This was a deliberate minimal-schema choice over backfilling the field onto every
existing row, which would have been a large, low-value rewrite. `index.html`'s
`shapeAll()`/`TYPE_META` were NOT touched in this pass — there's no filter UI for this
field yet, which is a separate follow-up decision, not made here.

- `germany_zer_fetch.py` — Germany's BZSt Zuwendungsempfaengerregister (federal
  tax-exempt non-profit register), zer.bzst.de. Not real gzip: each bulk file is zlib
  bytes written out as comma-separated decimal text
  (`zlib.decompress(bytes(int(x) for x in text.split(",")))`), decoding to
  `{"P": [string pool], "_": [one value per row]}` with `"p:<base36>"` pool refs. Verified
  this matches the research note's documented format exactly. 512,206 orgs nationwide,
  **177 autism/asperger name matches** (177 vs. the note's estimated 178 — consistent).
  No street address in source, so city-level geocoded via Nominatim. Confirmed false-
  positive guard works: "Asperger" as the town Asperg (e.g. "... Asperger Weingärtner")
  is excluded via a dedicated regex, not just word-boundary matching. Disability-purpose
  codes (~8,800 raw rows, per the note) were deliberately NOT built this pass — that's a
  much bigger geocoding job, left as a documented follow-up (`INCLUDE_DISABILITY=1` env
  var already wired into the script for a future run).
- `uk_charity_regulators_fetch.py` — England & Wales Charity Commission (CCEW, full
  register bulk TSV) + Northern Ireland CCNI (CSV export). A genuinely different registry
  type from the CQC data already in this repo (charity status, not care-facility
  licensing) — deduped cleanly against it (41 skipped as true dupes out of 526 raw).
  Matches both charity name AND the `charity_activities` free-text field, not just name —
  this is why the yield (507 CCEW matches) is well above the research note's name-only
  estimate of 177: spot-checked several activities-only hits by hand (e.g. "Guideposts
  Trust Limited", "The Society of Clinical Psychiatrists Research Fund") and confirmed
  each activities description genuinely mentions autism/Asperger's, not a false positive —
  same purpose-text-matching precedent already used for Catalonia/Serbia. Geocoded via
  postcodes.io (UK-specific, free, bulk, keyless) rather than Nominatim, specifically to
  avoid adding UK-scale request volume to the shared Nominatim budget every other
  country's fetcher in this pipeline also depends on. **Scotland (OSCR) not completed** —
  its charity-register download moved since the research note was written (the note's URL
  404s now); the current page (`/about-charities/search-the-register/download-the-scottish-
  charity-register/`) loads but a quick Playwright network-request capture didn't surface
  the actual file URL (no direct download link in the static HTML, likely a JS-driven
  fetch) in the time available this pass — needs the same live-driven discovery technique
  already used for Belgium/Slovenia/Ohio DODD, not yet done.
- `irs_bmf_ntee_fetch.py` — IRS Exempt Organizations Business Master File
  (irs.gov/pub/irs-soi/eo1-4.csv, keyless, ~1.96M orgs, confirmed live and matching the
  note's row count). Filters `NTEE_CD` for G84/H84 (autism). The note flagged this as the
  single biggest documented autism gap in the whole pipeline — hundreds of NTEE-tagged
  autism orgs whose name doesn't contain "autism" at all, which the existing
  ProPublica-name-search-based pipeline misses entirely. City-level geocoded (cached by
  unique city/state pair rather than per-org, to keep Nominatim call volume down — ~9,700
  raw disability-code rows exist too but are gated behind `INCLUDE_DISABILITY=1` for the
  same reason as Germany's, deliberately not run this pass).
- `spain_regional_fetch.py` — Spain has no single national registry (interior.gob.es
  403s). Covers 4 of the note's 6 verified regions: Catalonia (Socrata SoQL API),
  Basque Country (flat JSON with lat/lon already in the source), Madrid (CKAN CSV),
  Canarias (CKAN CSV). Matches both name and purpose/activity/category text, tagging
  `disability_scope: "general"` for category-only disability hits (e.g. Catalonia's
  `classificacio_especifica` containing "Discapacitats", Basque `asoGoalType` containing
  "Minusválidos"/"Disminuídos Psíquicos"). **Galicia and Aragón not covered** — Galicia's
  CSV endpoint has a broken TLS intermediate-certificate chain (same class of issue as
  Serbia's `openapi.apr.gov.rs`, documented in the research note), and Aragón's API is a
  custom paginated BRSCGI format needing per-province base codes; both need real fix work
  (supply the missing cert / build the paginator), not disabling TLS verification, so left
  as a follow-up rather than rushed.

**Explicitly skipped, per the no-evasion policy (unchanged from earlier rounds):**
Hungary's NAV list (reCAPTCHA v3 token on the download URL — the note says a one-time
manual browser download is the clean path, not scripted), Denmark (needs a signed data-
access agreement), BACB's certificant registry (Cloudflare Turnstile).

**Continuation queue, in the note's priority order, for whoever picks this back up:**
4. California AG charity API + NY Medicaid Licensed Behavior Analyst list (dedupe the
   latter against existing NPI entries by NPI number, not name).
5. Sweden (SCB/Bolagsverket bulk TSV, Latin-1, `JurForm` 61/72), Serbia (`openapi.apr.gov.rs`
   — same broken-TLS-chain issue as Galicia), Moldova, Montenegro.
6. Remaining US state registries (NY, PA, TX, CO, OR Socrata portals) — dedupe hard
   against ProPublica per the note's explicit warning that these overlap heavily.
7. Disability-layer service directories (NY OPWDD, Ohio DODD) as the third
   `disability_scope: "general"` layer, tagged accordingly rather than mixed into
   autism-tagged results.
8. Galicia (fix the TLS chain properly) and Aragón (build the paginator) to complete
   the Spain regional set.
9. OSCR (Scotland) via live Playwright request-capture, same technique as Belgium/
   Slovenia/Ohio DODD.
10. `INCLUDE_DISABILITY=1` reruns of the Germany and IRS fetchers for their much larger
    disability-code layers (~8,800 and ~9,700 raw rows respectively) once there's a plan
    for the geocoding time budget (each is likely 2+ hours of real, polite Nominatim
    traffic at city-level caching).

### Local AI tooling (outside token budget, free to rerun)

- **Ollama + Aider**, set up in this repo: `.aider.conf.yml` (model: `ollama_chat/qwen2.5-coder:7b`),
  `.aiderignore` (blocks the two huge data files from ever entering chat context —
  **never** add `community_resources.json` or `community_data.js` to an Aider chat, it
  blows the model's context and Aider will ask to proceed anyway; decline). Launch via
  `tools/aider-local.sh`. Works fine on small/medium files; **cannot handle `index.html`**
  (~35k tokens alone vs. the model's 32k context) — that one still needs Claude.
- **GPT-Researcher + Ollama + DuckDuckGo**, set up *outside* this repo at
  `~/gpt-researcher-local/` (not tracked here). Free local web research via
  `python3 research.py "query"`. It's genuinely good at finding real organizations by name,
  but qwen2.5-coder:7b reliably **fabricates plausible-but-wrong citation URLs** in its
  References section, and in at least one observed case, copy-pasted one org's entire
  Services/Impact section onto a second org's name with zero citation. `verify_report.py` in
  that same directory auto-checks every citation URL against a fresh independent search after
  each run and flags mismatches — never merge a GPT-Researcher report's URLs (or any of its
  specific factual claims) without running that check and spot-verifying the flagged ones.
  Full workflow: `~/gpt-researcher-local/WORKFLOW.md`.

## Community submission intake (2026-09-25)

The site now has a "Suggest a Resource" button in the header (`SuggestModal` in
index.html, portaled to `document.body` same as `SuggestDropdown`). Since this is a
static GitHub Pages site with no backend, submitting doesn't POST anywhere -- it
builds a prefilled `github.com/.../issues/new?...` URL (title/body/`resource-suggestion`
label) and opens it in a new tab; the visitor finishes the submission on GitHub
itself (needs a free GitHub account).

`tools/import_github_issues.py` is the intake side: pulls open
`resource-suggestion`-labeled issues via `gh issue list`, parses the `**Field:**
value` markdown lines back into the resource-JSON shape, writes
`new_resources_submissions.json` (gitignored scratch file, same convention as every
other `new_resources_*.json`). It deliberately does **not** geocode, merge, or
close issues -- same manual-review discipline as every other source, since an
anonymous submission is a claim, not a verified official source. Full human
workflow is in the script's own docstring: review the output, geocode or mark
`placeless`, run `merge_new_resources.py`, regenerate `community_data.js`, test,
commit, then close the processed issues by hand.

`tools/scheduled_refresh.sh` (also added this session) reruns the 12 cheapest,
purely-API-based fetchers (excludes Italy's Playwright-driven one and Ukraine's
~3.2GB bulk download) + merge + regenerate, on demand or via cron/launchd --
zero LLM tokens per run since it's just HTTP + JSON/CSV parsing, and it never
commits or pushes on its own. The user wired it into their own crontab
(`0 9 1 * * .../tools/scheduled_refresh.sh`, monthly) -- a manual local launchd
install was attempted first but blocked by Claude Code's own auto-mode
persistence guardrail, so cron was used instead.

**Two local-Ollama data-quality tools, added this session:**
- `tools/classify_categories.py` -- for entries whose `type` field isn't one of
  the site's real 6 taxonomy values (checked against `TYPE_META` in `index.html`,
  not invented), asks local qwen2.5-coder:7b to pick the closest real category
  from a closed list (or "uncertain," left unchanged rather than guessed). Pure
  classification, not fact generation, so it's safe to auto-apply -- every
  change is logged to `tools/logs/category_classification_*.log`. Only 40
  entries in the whole dataset actually needed this (legacy "Nonprofit /
  Advocacy"-style values from an older batch import); all 40 were spot-checked
  by hand and applied directly to `community_resources.json`.
- `tools/find_websites_by_address.py` -- for the 67,594 entries with no
  website, builds a **deterministic** search query (`name + city + country`,
  no LLM involved in query generation -- an earlier draft had qwen propose the
  query, but that step added nothing since the template is just as good and
  removes an unnecessary Ollama dependency) and runs it through a real
  DuckDuckGo search (`ddgs` package). Every candidate URL must pass three
  checks -- reachable/not a parking redirect, not a parking page by content
  (matched on strong signals like "domain is for sale," not bare substrings
  like "sedo"/"godaddy" which collide with real site text), and the org's name
  actually present on the page -- before being accepted.
  **Real-world precision on a 100-entry test sample was ~50%, not safe to
  trust or apply.** The 3rd check (name-token-present) cannot distinguish "this
  page is about the org" from "this page IS the org's own site" -- third-party
  directory/aggregator sites (`npino.com`, `medicarelist.com`,
  `ehealthscores.com`, `findabatherapy.org`, `bizapedia.com`,
  `nonprofitlist.org`, `govserv.org`, and similar) legitimately contain the
  org's name (that's their whole purpose) and pass all three checks while not
  being the actual website. This failure was concentrated almost entirely in
  the NPI/small-provider segment of missing-website entries (roughly 60%+
  false-positive rate there); the named-org/registry segment (Autism Society
  state chapters, hospital autism programs, university centers) was much
  cleaner, closer to 80%+ real precision. **Before this could ever be trusted
  for bulk use, it needs a 4th check: a blocklist of known directory/aggregator
  domains** (the ones named above are a good starting list) **or a preference
  for results whose own domain name lexically matches the org name**, neither
  of which exists yet. Stays sample-only / manual-review-only until that's
  built and re-validated -- this is exactly the same "verify before trusting,
  and verify the verifier" discipline the original ~5,000-URL reachability
  audit already established for this project (see commit `357d817`).
  **Round 2 (2026-09-25):** built both fixes -- an `AGGREGATOR_DOMAINS`
  blocklist (rejects a candidate outright, before even fetching it) seeded
  with the 9 confirmed offenders above, plus a same-category preemptive list
  (healthgrades.com, zocdoc.com, manta.com, yelp.com, etc.) -- and a ranking
  heuristic that prefers, among multiple passing candidates, one whose own
  domain contains a normalized fragment of the org's name. Re-ran the same
  100-entry-class sample: 81 verified / 19 review (previously 91/9). Manually
  classified all 81 by URL/domain pattern rather than trusting the script:
  **real precision only rose to ~54-58%, not the fix this needed.** The
  reason: this specific niche (small local ABA-therapy providers) turns out
  to have its own whole ecosystem of directory sites beyond the original 9 --
  `findaba.net`, `findglocal.com`, `findhealthclinics.org`,
  `providerspark.com`, `spectrumheart.com`, `abacarenetwork.com`,
  `abahub.org`, `mentalhealthus.org`, `autismlifeandliving.org`,
  `raisingbrilliance.org`, `opennpi.com`, `opengovus.com`,
  `inclusiveprogramsguide.com`, `volunteersanantonio.org`, `atlantaparent.com`,
  `alabamafamilycentral.org` all showed up as the next-best DDGS result once
  the first 9 were blocked -- a domain blocklist for this vertical is
  whack-a-mole, not a bounded list. (Also added `linkedin.com`/`facebook.com`
  to the blocklist -- social-platform profile pages aren't a "website" field
  in the sense this project wants, even when they're a real, current presence
  for the org.) All 25 newly-observed offenders from this round are now in
  `AGGREGATOR_DOMAINS` for next time, but the script has **not** been
  re-tested against them yet -- the ~54-58% figure is this round's measured
  result, before this round's own blocklist additions.
  The domain-name-match signal is currently only a *tiebreaker* among
  multiple passing candidates -- it did nothing for the majority of entries,
  which only ever produced one passing candidate after the other checks ran.
  **The actual next fix**, not yet built: make domain-name-match a *hard
  requirement* (not just a tiebreaker) at least for the NPI/small-provider
  segment specifically, where the web is directory-saturated -- accept a
  candidate outright if the domain matches the name, otherwise route to
  manual review instead of accepting on token-presence alone. That will cost
  recall (fewer auto-verified) but should raise precision a lot further; try
  it before growing the blocklist more. Note it would have wrongly rejected
  at least one genuine true positive from this round (`bluesprigautism.com`
  for "Trumpet Behavioral Health" -- a real corporate-acquisition rename with
  no lexical overlap), so it needs a manual-review fallback, not an outright
  drop, for domain-mismatch cases.

## Known site-behavior gotchas (already fixed, but good to know the shape of the bug class)

- `shapeAll()` in `index.html` used to silently drop any entry without `coordinates.lat/lng`,
  *and* never propagated the `placeless` field to the app's working dataset — meaning the
  "reach from anywhere" nationwide-orgs list has never actually shown data, ever, including
  the entries that predate this session. Fixed in `70ed78b`: `placeless` entries now skip the
  coordinate requirement and the field is copied through. If you add a new UI feature keyed
  off a data field, double check `shapeAll()`'s field allowlist actually includes it.
- The location geocoder (`geocode()` in index.html) used to hardcode `countrycodes=us`,
  so searching "London" would silently resolve to a US town. Removed in `ccd840e`. If you
  ever need to scope geocoding again, scope it per-feature, not globally — this site now
  covers many countries.
- Any dropdown/overlay rendered inside `.lively-bg` (the landing hero) gets clipped — that
  section has `overflow:hidden` to contain its confetti background. Render such things via
  `ReactDOM.createPortal(..., document.body)` instead of inline, positioned from the real
  anchor element's `getBoundingClientRect()`. See `SuggestDropdown` in index.html for the
  working pattern.

## Standing operational rules (established by the site owner, still apply)

- **Never push to `main` without an explicit, separate "push" instruction** — "commit" alone
  does not imply push.
  - *Scoped exception (2026-10-20):* the "Registry refresh" GitHub Action
    (`.github/workflows/add-resources.yml`) commits and pushes to `main` as github-actions[bot],
    unattended. It may only commit `data/` (plus the README.md / index.html "N+" count copy when
    the rounded figure changes), only for the sources in `tools/refresh_sources.json`, and only
    after every guard in `tools/refresh_source.py` passes. Everything else still needs an
    explicit instruction. See "Scheduled registry refresh" below.
- **Never commit international/non-US data files without being asked specifically** to
  include them (this has since been done for the batch that's live now, but don't assume
  future harvests should auto-merge). Exception: the Registry refresh Action's `data/` commits
  described above, for the sources in `tools/refresh_sources.json` only.
- Git identity isn't configured in this repo — every commit needs
  `git -c user.name="michaelcraft17" -c user.email="michaelcraft17@gmail.com" commit ...`.
- Test locally before committing: `python3 -m http.server 8765` from the repo root, then
  `http://localhost:8765`. Check port 8765 isn't already in use first (`lsof -i :8765 -t`)
  — it often already is from a prior session.
- After pushing, verify the GitHub Pages build actually finished before declaring done:
  `gh api repos/michaelcraft17/autism-community-resources/pages/builds/latest --jq '.status+" "+(.commit[0:7])'`,
  then spot-check the live file with `curl -sk`. (Claude cloud sessions can't reach the `/pages`
  API path through their proxy; there, check the `pages-build-deployment` run for the commit:
  `gh api "repos/michaelcraft17/autism-community-resources/actions/runs?head_sha=<sha>" --jq '.workflow_runs[]|select(.path=="dynamic/pages/pages-build-deployment")|.status+" "+.conclusion'`.)
- `new_resources_*.json` files in the repo root are gitignored scratch/output from the
  fetch tools — present on disk for reference, safe to regenerate or delete, never committed
  directly (their content goes into `community_resources.json` via `merge_new_resources.py`
  instead).

## Current state

- **Legacy-source audit (2026-09-25), `tools/audit_legacy_sources.py` +
  `tools/recheck_unverified_legacy.py`: no removals, official-source share now ~99.9%.**
  The 521 entries carrying a vague pre-registry-discipline `source` label ("National
  Resources 2026", "State Resources 2025 - <State>", "California Resources 2025",
  "university", etc. — all US-addressed, no overlap with the AU/NZ/CA/IE hand-curated
  entries mentioned elsewhere) were individually re-verified: real HTTP check of the
  entry's own website (reachable, not a parking/aggregator page per the same blocklist
  `find_websites_by_address.py` uses, org name actually present in the page content) with
  a real independent web search as a fallback for anything that failed the direct check
  or had no website on file. **517 of 521 (99.2%) independently confirmed real and
  current; 0 removed.** The first pass left 23 as ambiguous, but most of that turned out
  to be this machine's own tooling noise, not real doubt — no CA bundle configured for
  Python's default SSL context (spurious cert-verify failures on real sites) and 10
  concurrent requests triggering ordinary per-site rate-limiting (429s) that looked like
  dead sites. A second, patient/sequential pass with a proper CA bundle and backoff
  recovered 19 of those 23 (including well-known real orgs like Autism Speaks' national
  HQ and the Golden Steps ABA chain, which any reasonable person would already know are
  real — the first pass's "unverified" tag on them was a false negative, not a finding).
  **Only 4 entries remain genuinely unverified** (Building Bridges Behavior Therapy–NJ,
  National Autism Association, Boston Children's Hospital Autism Spectrum Center, Autism
  Learning Partners–Albuquerque) — left in the dataset untouched per the audit's
  bias-against-removal design; these are very likely also real (two are well-known
  institutions) but just didn't independently confirm against this script's specific
  checks. **Recomputed official-source share under this project's 3-tier standard**
  (first-party government registry, government data via a transparent republisher, or an
  organization's own official/verified records): of 73,238 total, only Wikidata's 39
  entries and these 4 still-unverified legacy entries don't clearly qualify — **73,195 /
  73,238 = 99.94%.** This treats an independently-verified match against an org's own
  live website as satisfying the "organization's own official records" tier, which is a
  judgment call worth knowing about if a stricter standard is ever wanted.
- **Disability-layer expansion, round 1 (2026-09-25): 79,292 -> 119,498 (+40,206).**
  Per the user's "quantity over autism-specificity" scope decision (include general
  disability/neurodevelopmental sources and entries, not just autism-named), extended
  `tools/france_rna_fetch.py` with French disability/neuro terms (handicap, deficience,
  trisomie, sourd/malentendant, aveugle/malvoyant, dyslexie/dyspraxie/dyscalculie,
  "infirmité motrice cérébrale") on top of its existing autism-root query, merged the 4
  Spain regions verified in an earlier pass but held back pending the dedup fix (Madrid,
  Catalonia, Basque, Canarias), and added `tools/florida_sunbiz_fetch.py` (Sunbiz
  non-profit bulk data via the state's own published SFTP credentials — see below).
  New entries carry `disability_scope` = `"neurodevelopmental"` (Down syndrome/dyslexia/
  dyspraxia/dyscalculia matches) or `"general"` (everything else disability-related);
  autism matches stay untagged as before. **France alone added 38,049** — by far the
  largest single-country addition this project has made, and confirms the "cheap big
  win" the disability-master research note predicted (re-running an existing, working
  fetcher with a wider term list, no new source discovery needed).
  **Real gotcha hit and worked around:** the bare term "handicap" alone is 50,108 hits in
  France's RNA, which exceeds the Opendatasoft search API's hard `start+rows <= 10000`
  pagination cap (a 400 error, not a timeout — confirmed directly). A `declaration_date`
  range shard only recovered ~82% (some records have no declaration date). Switched to
  sharding by `com_code_asso` (commune code) in ten 10,000-wide bins instead — every
  record has this field, and each bin's count is verified safely under the cap — which
  recovers the same ~82% (~41,200 of 50,108) via a field with no null-coverage gap.
  The missing ~18% is a documented partial capture, same class as
  `tools/italy_runts_fetch.py`'s AJAX-pagination gap — not chased further this round,
  worth another look if someone wants full coverage (the remaining records likely have a
  commune code outside the 00000-99999 metropolitan+overseas range this sharding covers,
  e.g. foreign-registered addresses).
  Also fixed a real Florida geocoding gap while merging: Nominatim's street-level lookup
  only resolved ~47% of Florida's addresses (a known TIGER/Line coverage gap on US
  residential streets, confirmed by hand — the failing addresses were perfectly
  well-formed, not malformed input). Added a `--geocode-fallback` pass that retries at
  city+state level for anything still placeless; took coverage to ~99%. Worth applying
  the same fallback to any other US-address source that geocodes street-level only.
  **Next in the disability-master build queue** (see `~/Desktop/autism-registry-sources-DISABILITY-MASTER.md`
  section B): the other ~15 country fetchers that could get the same "add disability
  terms to an existing working fetcher" treatment (Italy, Norway, Finland, Belgium,
  Netherlands, Switzerland, Czech Republic, Slovakia, Slovenia, Estonia, Latvia, Cyprus,
  Greece, Ukraine, Bulgaria, CQC UK's disability service-bands, and the NPI pipeline's
  additional DD/therapy taxonomy codes) — none of these were touched this round. Section
  A's biggest new-volume sources (the IRS master file's fuller NTEE disability set, Ohio
  DODD, NY Medicaid's DD and broad rows) are also still queued, tagged "Broad" tier where
  the master list calls for it (a `breadth: "core"|"broad"` field doesn't exist in the
  schema yet — introduce it when the first genuinely Broad-tier source is built, per the
  user's decision to include Broad but keep it filterable).
- **Disability-layer expansion, round 2 (2026-09-26): 119,616 -> 136,138 (+16,522).**
  `breadth` field (introduced in round 1 planning, backfilled `"core"` onto all 119,498
  pre-expansion entries in a separate commit) is now actually populated by new fetcher
  output. Extended 5 more of the Section B fetchers with the same disability-term
  treatment: Finland YTJ (+36, Nordic root "vammais"), Norway Brønnøysund (+70,
  "funksjonshem"/"utviklingshemmet"), Switzerland Zefix (+9, DE/FR/IT
  "behindert"/"handicap"/"disabil"), Netherlands ANBI (+206, "handicap"/"gehandicapt"/
  deaf+blind compounds — bare "beperking" deliberately excluded as too generic, collides
  with ordinary legal/financial "beperking van aansprakelijkheid" phrasing), and CQC UK
  (+16,201 — by far the biggest of this batch: the CQC directory's own
  "Specialisms/services" column is a clean pipe-separated category list, so this now
  keeps every location tagged "Physical disabilities" or "Sensory impairments", not just
  autism/learning-disability matches; deliberately did NOT widen to CQC's "Mental health
  conditions"/"Dementia"/"Eating disorders" bands, which are real categories but outside
  this directory's disability scope). All new entries tagged `breadth: "core"` (the
  match is on the source's own disability category or name field, not a beneficiary
  flag) and `disability_scope: "general"` where the match came from a disability term
  rather than autism. **One false positive caught and removed during review:** a Dutch
  ANBI org named "Stichting Blind Walls Gallery" — a street-art/mural organization
  (blindwalls.gallery); "blind wall" is architecture jargon for a windowless wall used as
  a mural canvas, unrelated to disability. Illustrates that " blind "/" doof " as
  standalone-word disability guards still need a manual false-positive pass, same as any
  other language's term list. Section B's other ~7 fetchers (Italy RUNTS, Belgium KBO,
  Slovenia AJPES, Estonia, Latvia, Ukraine, Bulgaria) and the NPI DD-taxonomy addition are
  still queued next, followed by Section A's big remaining sources (IRS full NTEE set,
  Ohio DODD, NY Medicaid DD-specific vs. broad).
- **Disability-layer expansion, round 3 (2026-09-27), part 1: 136,138 -> 136,186.**
  Continued Section B's remaining fetchers. **Latvia (+35):** extended
  `tools/latvia_ur_fetch.py`'s existing autism-only "autis" keyword with Latvian
  general-disability terms ("invalid"/"invaliditāte" — disability/disabled person,
  "nedzirdīgo" — deaf, "neredzīgo" — blind/visually-impaired), checked directly against
  the already-cached register CSV; no coincidental-substring false positives found this
  time (unlike "autis"/"starptautisks"). **Slovenia (+13):** re-queried AJPES's live
  `ajax.asp` autocomplete endpoint (see `tools/slovenia_ajpes_fetch.py` docstring) with
  "invalid"/"invalidsko" and "down" prefixes — real yield: 5 regional Ilco (ostomy-patient)
  chapters, 2 general physical-disability advocacy societies, 1 national disability
  society, 4 "invalidsko podjetje" sheltered-employment companies (a legally-defined
  Slovenian company category for firms employing a quota of workers with disabilities),
  and the national Down Syndrome Slovenia society. Excluded several real coincidental
  name collisions, documented in the script: a cleaning company ("INVAL Čiščenje"), a
  "blind spot"-themed tech company ("Slepa Pega"), catering/investment firms named
  "Sindrom", a manufacturing company ("Gluhicom", unrelated to "gluh"/deaf), and three
  "gibalno" (movement)-prefixed entries too ambiguous to confirm as disability-specific.
  Both countries' new entries tagged `breadth: "core"`, `disability_scope: "general"`
  (Slovenia's Down Syndrome entry: `"neurodevelopmental"`). **Bulgaria skipped this
  round** — `COMPANYBOOK_API_KEY` not set in this session's environment (the fetcher
  needs it; see its docstring).
- **Disability-layer expansion, round 3 (2026-09-27), part 2: 136,186 -> 136,229.**
  **Estonia (+43):** extended `tools/estonia_ariregister_fetch.py` with Estonian
  general-disability terms (puue/puuetega, invaliid, erivajadus, kurtide, pimeda,
  downi). Real yield: general-disability support groups, deaf and blind
  national/regional associations and sports clubs, special-needs support centers, a
  therapeutic riding club (Rebala), and both Estonian Down Syndrome organizations
  (`disability_scope: "neurodevelopmental"`). **Three genuine linguistic-collision
  false positives found and excluded**, worth remembering for any future Estonian
  term list: "puude" is the genitive of both "puue" (disability) and "puu" (tree) —
  matched tree-care/landscaping companies and a cosmetics company; "pime" means both
  "dark" and "blind" in Estonian — matched a film festival ("Pimedate Ööde
  Filmifestival" = Dark Nights Film Festival) and an entertainment company ("Peitus
  Pimedas" = Hide in the Dark); "Invaliidi tn" (Invalid Street) is a real Tallinn
  street name — matched two unrelated apartment-building housing co-ops. All
  exclusions documented in the script's `EXCLUDE_NAMES`/docstring.
  **Round 3 total so far: 136,138 -> 136,229 (+91)** across Latvia/Slovenia/Estonia.
  Italy RUNTS, Belgium KBO, and Ukraine EDR still queued (Belgium/Italy need a fresh
  Playwright param-capture session; Ukraine needs the ~3.2GB bulk XML re-streamed with
  disability terms added), Bulgaria needs `COMPANYBOOK_API_KEY` set, and the NPI
  DD-taxonomy addition plus Section A's big remaining sources (IRS full NTEE set, Ohio
  DODD, NY Medicaid DD-specific vs. broad) are unchanged from before this pass.
- **Disability-layer expansion, round 4 (2026-09-27): 136,229 -> 136,327 (+98), Belgium.**
  Two prior fork attempts at this specific fetcher stalled (600s watchdog, no progress) —
  root-caused directly rather than retried blindly: `kbopub.economie.fgov.be`
  intermittently hangs on Playwright's default `page.goto()`, which waits for the `load`
  event (a slow subresource this site has) — confirmed by direct testing (sometimes loads
  in 3s, sometimes hangs 20-30s+). **Fix: `wait_until="domcontentloaded"` with a short
  timeout, wrapped in a 3-4 attempt retry loop** — the site works fine once you stop
  waiting for `load`. Worth remembering for any other Playwright-driven fetcher in this
  project that hits unexplained hangs (Italy RUNTS is the next candidate). Used this to
  capture the real working PDF-export param set for `tools/belgium_kbo_fetch.py` and
  **saved it into the script itself this time** (`FIXED_PARAMS`-equivalent
  `PDF_URL_TEMPLATE`, plus reusable `fetch_pdf_bytes()`/`parse_pdf()` functions) — it was
  previously only ever captured live and used once, never preserved (see this file's
  older "not swept" note on this exact fetcher). Searched 15 Dutch/French disability terms
  (handicap, gehandicapt, doof, slechthorend, sourd, malentendant, blind, slechtziend,
  aveugle, malvoyant, downsyndroom, "syndrome de down", dyslexie, dyspraxie, dyscalculie):
  126 raw hits deduped by KBO number, **5 excluded as confirmed false positives** after
  checking each one's legal form/NACE activity code on the KBO detail page rather than
  guessing from the name alone — "BLIND DATE MEETING SYSTEM"/"BLIND SPOT"/"BLIND'ART" are
  natural-person fairground-trader (`kermisuitbater`) registrations, "Blind Drift" is a
  VZW but its NACE code is performing-arts ensembles, "BLIND OPERA" is a commercial BV
  (likely an escape-room brand) — all unrelated to disability despite the name match.
  Conversely, "Running Blind België" and "Sonic & Blind asbl" were kept after confirming
  real signal (NACE 88.109 "social work... for persons with a handicap", and a link to
  the healthcare-providers registry, respectively) — same discipline as every other
  country's false-positive review in this project, just using KBO's own detail-page data
  instead of a web search. One entry (a UK cross-border registration, "YORK BLIND &
  PARTIALLY SIGHTED SOCIETY") kept its garbled OCR'd postcode from the PDF and is marked
  `placeless` rather than force-geocoded. Tagged `breadth: "core"`,
  `disability_scope: "general"` (`"neurodevelopmental"` for the Down Syndrome match).
  Italy RUNTS and Ukraine EDR still queued (Italy may hit the same Playwright load-hang
  class of bug — try the same fix first; Ukraine needs the ~3.2GB bulk XML re-streamed
  with disability terms), Bulgaria still needs `COMPANYBOOK_API_KEY` set, and the NPI
  DD-taxonomy addition plus Section A's remaining sources are unchanged.
- **Disability-layer expansion, round 4 continued (2026-09-27): 136,327 -> 136,653
  (+326), Italy.** Confirmed the guess above — RUNTS's documented pagination flakiness
  ("intermittent full page reloads mid-scrape") is substantially the same bug class as
  Belgium KBO's: Playwright's default `page.goto()`/`expect_navigation()` wait for the
  `load` event, and this portal has slow subresources that intermittently hang that wait.
  `wait_until="domcontentloaded"` plus a one-retry-on-partial-capture policy took
  reliability from the old ~10-30%-per-page baseline to **100% on every small/medium term**
  (sordo, cieco, "sindrome di down", dislessia, discalculia, disprassia — all captured in
  full on the first or second attempt) and to 78-100% on the two largest terms
  (disabilita: 190/244 after 2 attempts, handicap: 103/103 after a retry from an initial
  10/103). autismo itself was retried too (still genuinely partial, 70/220 best-of-2 — the
  extra attempt made it worse, not better, confirming this specific term/volume combo has
  a real remaining flakiness ceiling even with the fix; not chased further, same "don't
  fight it excessively" discipline as before). Searched Italian disability terms
  (disabilita, handicap, sordo, cieco, "sindrome di down", dislessia, discalculia,
  disprassia) plus a fresh pass on the existing autism terms. **5 "scautismo" (scouting)
  false positives excluded** — same known coincidental-substring pattern as the original
  capture ("SCAUTISMO" contains "AUTISMO"). No other false positives found across any
  disability term: RUNTS matches only an org's own registered name (not purpose/activity
  text), which is inherently lower-collision-risk than sources that also match free-text
  fields. One large real federated network surfaced for the first time: **ANFFAS**
  (Associazione Nazionale Famiglie di Persone con Disabilità Intellettiva e/o Relazionale),
  Italy's national intellectual-disability federation, with dozens of regional/local
  chapters captured as distinct entities (same "one federated network, many real chapters"
  shape as Brazil's APAE or Slovakia's autism-support network in earlier rounds — matched
  on "disabilita", not on the federation's own name, so wasn't previously in this dataset
  at all). Saved the working Playwright scraper into the script itself this time
  (`scrape_all_terms()`/`parse_result_rows()`/`scrape_term()` in
  `tools/italy_runts_fetch.py`, plus a working `--scrape` CLI mode) rather than leaving it
  a throwaway, same pattern as Belgium's `FIXED_PARAMS` fix. Tagged `breadth: "core"`,
  `disability_scope: "general"` (`"neurodevelopmental"` for the Down syndrome/dyslexia/
  discalculia/disprassia matches). **Section B's last fetcher, Ukraine EDR, is now also
  done: 136,653 -> 142,774 (+6,121).** Re-streamed the ~3.2GB register (cached zip, no
  re-download needed) with Ukrainian disability terms (invalid/invalidnist, hlukhykh/
  hlukhonim — deaf, slipykh — blind, "syndrom dauna", dyslex/disprax/dyskalkul) added to
  the existing autism-only scan; took ~110s at ~2MB/33ms throughput, with progress printed
  every 100MB so the long single-pass stream was never mistaken for a hang. **Real bug
  found and fixed:** the original (and this pass's first-draft) keyword check matched
  against the *entire* XML `<SUBJECT>` record, not just the org's own `<NAME>` — for a
  broad term like "invalid" this pulled in ~1,084 organizations whose only connection was
  a FOUNDER's personal disabled-veteran legal-status field, unrelated to the org's actual
  purpose (caught by noticing a "Ukraine Forever" patriotic charity fund with an empty
  `<PURPOSE>` field in the general-disability sample — traced to the founder's own status
  string, not the org's name or mission). Restricting the match to `<NAME>` only dropped
  those false positives while keeping the real signal: two massive, genuinely legitimate
  federated networks surfaced for the first time — **Ukrainian Society of the Blind (УТОС)**
  and **Ukrainian Society of the Deaf (УТОГ)**, each with hundreds of regional branches and
  sheltered-workshop production enterprises (a real, decades-old state-recognized
  employment structure for disabled workers, same "one federation, many genuine local
  chapters" shape as Brazil's APAE network or CQC UK's location count), plus the general
  "Spilka/Tovarystvo Invalidiv" (Union/Society of Invalids) network. Final breakdown:
  `інвалід` 5,829, `сліпих` (blind) 200, `глухих` (deaf) 118, `дислекс` 1 — all spot-checked
  clean after the NAME-only fix, no further false positives found. 65 of the raw matches
  were already present from earlier sources (deduped); the autism-only re-scan under the
  same NAME-only restriction found 38 (a subset of the already-merged 41 — the 3 not
  re-found here matched via a non-NAME field under the old behavior and remain safely in
  the dataset from the original run; nothing was removed). Tagged `breadth: "core"`,
  `disability_scope: "general"` (`"neurodevelopmental"` for the one dyslexia match).
  **Section B is now fully complete** (Finland, Norway, Switzerland, Netherlands, CQC UK,
  Latvia, Slovenia, Estonia, Belgium, Italy, Ukraine all widened with disability terms).
  Bulgaria's disability-term pass still needs `COMPANYBOOK_API_KEY` set by the site owner;
  the NPI DD-taxonomy addition and Section A's remaining sources (IRS full NTEE set, Ohio
  DODD, NY Medicaid DD-specific vs. broad) are the next queue items per
  `~/Desktop/autism-registry-sources-DISABILITY-MASTER.md`.
- **73,238 total resources** (was 72,577 before this update). The 2026-09-25 "in-depth API
  research" build pass (see its own section above, under Data harvesting tools) added
  Germany ZER (+176) and UK charity regulators/CCEW+CCNI (+485) = **+661 net new**. IRS
  Business Master File (NTEE autism codes) and Spain's 4 covered regions were built and
  verified live but are still mid-run (geocoding) as of this exact count — see that
  section's "continuation queue" for what's next and what's still pending merge.
- **72,577 total resources** (was 72,537 as of the last handoff). This session's 2026-09-25
  additions: France Asperger-sweep round 2 (+21), Switzerland's new Zefix fetcher (+12, one of
  13 found was already in the dataset), plus 5 incidental adds from `new_resources_uk_cqc.json`/
  `new_resources_canada_national.json`/`new_resources_canada_bc_territories.json` that turned
  out to still have unmerged entries on disk from an earlier session (+1/+1/+5) — found only
  because this session's `merge_new_resources.py` run swept every `new_resources_*.json` file
  in the repo root, not something newly fetched this session. Net this session: **+40**.
  See the France/Netherlands/Switzerland fetcher entries and the "Poland, Portugal, Austria"
  ruled-out entry above for what was actually attempted and found this round.
- 72,537 total resources (was 48,664 at the start of this thread of work; 69,841 two handoffs
  ago; 72,375 as of commit `2d9dffc`). The 2026-09-23/24 European push (Autism-Europe full
  directory + France RNA + Netherlands ANBI + Belgium KBO + Italy RUNTS) added ~2,530 — France's
  RNA registry was the single biggest addition this project has made from any one source. A
  follow-up pass added Norway (Bronnoysund register, 32 net-new after deduping one national-org
  collision against the existing Autism-Europe entry) and Finland (YTJ register, 2 net-new).
  A third pass (2026-09-24, "build out the single-listing countries," now five research rounds
  plus a sixth to actually implement the last one) targeted the 19 countries that had exactly
  one resource — round 1 added Czech Republic (+7), Estonia (+8), Latvia (+7), Slovenia (+1),
  Denmark (+1), Germany (+1); round 2 added Cyprus (+4) and Ukraine (+41) via its full national
  legal-entity register; round 3 added Greece (+3) and, the second-deepest addition of this
  whole pass, **Slovakia (+33)** via its current unified legal-entity registry (RPO); rounds 4
  and 5 found no new data but ruled out the remaining 6 with much more specific evidence each
  (see "Ruled out"); a final round added **Bulgaria (+13, after a follow-up pass found 4 more)** via a third-party API
  (`bulgaria_companybook_fetch.py`) that republishes Bulgaria's own official CC-BY open data —
  the one source in this whole pass that needed a free account sign-up, done with the site
  owner's explicit go-ahead.
  A follow-up "Asperger sweep" (2026-09-24) went back through every already-built fetcher and
  added "asperger" (Asperger's, now considered part of the autism spectrum) as an extra search
  term, since the original autism-root terms never covered it. Real yield across 10 countries
  tested: Estonia +4 (including a second national organization the original terms missed
  entirely, via a different grammatical form of "autist," not "asperger" itself), Norway +3,
  Finland +1, Slovakia +1, Bulgaria +4 (already counted above) — **13 net-new entries**, plus
  two real code bugs fixed along the way (Finland/Norway both track name-change history
  separately from an entity's current name, and weren't being searched). Czech Republic,
  Latvia, Slovenia, Ukraine, Cyprus tested and confirmed zero real matches. Worth re-running
  this same sweep for Greece (a live retest kept timing out, unrelated to this project) and
  worth trying on any future non-English-speaking country's fetcher as a standard extra term,
  not just a one-off for Bulgaria.
  Only 5 of the original 19 (Lithuania, Andorra, Croatia,
  Luxembourg, Romania) remain effectively single-entry — see "Ruled out" below for what was
  tried and why each didn't pan out. Three rounds in this pass each turned up a real, working
  source for a country previously marked as a dead end (Ukraine, Slovakia, Bulgaria) —
  worth re-checking a "ruled out" entry for a genuinely different domain/system, or a
  legitimately-sourced third party, before accepting it as final.
  One dedup gap found and fixed by hand *twice* now: `merge_new_resources.py`'s name-
  normalization strips all non-alphanumeric characters, so "Autismeforeningen I Norge" and
  "Autismeforeningen I Norge (A.I.N.)" don't collapse to the same key (the parenthetical
  acronym gets concatenated onto the name with no separator). Fixed once by removing the
  duplicate from `community_resources.json` directly, then re-introduced a session later
  because the stale `new_resources_norway.json` scratch file on disk still had it and got
  re-merged — **removed that scratch file for good this time**, and as a general rule, any
  entry manually excluded from `community_resources.json` should also be deleted from its
  source `new_resources_*.json` file (or the file deleted outright once merged), not just
  removed from the merged output.
- `tools/belgium_kbo_fetch.py` and `tools/italy_runts_fetch.py` joined this session. Belgium's
  KBO has a PDF-export endpoint that works with plain `requests` once the right (undocumented)
  param set is used — found by driving the HTML form once with Playwright to capture it, then
  confirmed to work via plain curl afterward, no Playwright needed at request time. Italy's
  RUNTS has no API or export at all — a legacy ASP.NET WebForms/UpdatePanel portal, driven live
  with Playwright, and its AJAX pagination turned out to be genuinely flaky (intermittent full
  page reloads mid-scrape). That entry is a documented partial capture (89 of ~244 raw matches
  across 3 search terms) — see the script's docstring before assuming it's exhaustive.
  Spain's equivalent registry search page returned an HTTP 403 (real WAF, not attempted
  further) and Germany's Vereinsregister has no free bulk/open dataset — both are dead ends
  for now, not just untried.
- Location search has Google-Maps-style autocomplete (debounced Nominatim, portal-rendered
  dropdown, keyboard + mouse nav) on both the landing page and header search bars.
- `tools/preview/` (gitignored) is a standalone local debug map — loads whatever's in
  `tools/wikidata_scratch/_added_preview.json` or similar and plots it with Leaflet, useful
  for eyeballing a batch of newly-merged pins before trusting them. Not wired to anything
  automatically; regenerate its data file by hand when needed (diff current vs. a prior git
  commit's `community_resources.json` by normalized name, same approach used this session).

## Natural next steps (not started, no commitment implied)

- More EU national association/charity registries, same pattern as `france_rna_fetch.py`/
  `netherlands_anbi_fetch.py`/`belgium_kbo_fetch.py`/`italy_runts_fetch.py`/
  `norway_brreg_fetch.py`/`finland_ytj_fetch.py`/`switzerland_zefix_fetch.py`. Tried so far,
  best to worst yield: France (real search API, 2,404 hits after the 2026-09-25 Asperger-sweep
  expansion), Italy (no API, Playwright-driven, 89 captured but pagination was flaky — worth a
  clean re-run, needs Playwright installed), Norway (real search API, 36 hits incl. regional
  chapters), Belgium (PDF export works via plain curl once you have the right params, 34 hits —
  the working param set wasn't preserved in the script and needs re-capturing via Playwright),
  Switzerland (undocumented but unauthenticated JSON endpoint on the public site, 13 hits),
  Netherlands (bulk XML, name-only filtering, 21 hits), Finland (real search API, only 3 hits —
  small country, no separate regional-chapter registrations). Ruled out: Spain's Ministry of
  Interior search page (`interior.gob.es`) returned a real HTTP 403 (WAF) — not pursued further
  per the no-evasion policy; Germany's Vereinsregister has no free bulk/open dataset, only
  per-court paid extracts; **Poland** (KRS's free API is lookup-by-known-number only, consumer
  search portal is behind Incapsula/403, no bulk dane.gov.pl dataset), **Austria** (ZVR's own
  documentation states bulk/scripted queries aren't permitted, a stated policy restriction —
  ruled out on principle, not attempted) — see the "Ruled out" entry above for the full
  evidence on both, added 2026-09-25. Checked this round but not pursued: Denmark's official
  CVR data is only distributed via a complex Elasticsearch-based bulk service requiring
  registration (`distribution.virk.dk`) — a free unofficial wrapper (`cvrapi.dk`) works for
  one-off lookups but is rate-limited and not an official source, so building against it wasn't
  a clean win. **Portugal**'s RNPC name-check tool is reachable but needs a live Playwright
  session to drive (ASP.NET WebForms postback, no JSON API) — same blocker as Belgium/Italy,
  worth revisiting once Playwright is available in this environment. Not yet tried: Czech
  Republic (as a *deeper* pass — it's already in the dataset via ARES), other
  Central/Eastern Europe.
- Scotland/Wales/Northern Ireland care registries, same pattern as `cqc_uk_fetch.py`.
- Wider Wikidata org-class coverage, or non-English "autis-root" search terms for
  non-Latin-script countries (Japan, China, Korea, Arabic-speaking countries) — explicitly
  deferred this session in favor of the simpler English-root search.
- Tiled/per-region OpenStreetMap Overpass harvesting, if someone wants to invest the time to
  make it politeness-compliant with the public instance's rate limits.
- Germany/France/Japan/South Africa GPT-Researcher reports exist in
  `~/gpt-researcher-local/reports/` but were low-yield on verification and discarded —
  a from-scratch structured-dataset approach (a national registry, if one exists and is
  findable) would likely beat re-running the LLM narration approach on these.

## Russia (round 5, 2026-10-12)

Added **~7,900 entries** (6,150 core + 1,758 broad) to `data/europe/RU.json` via `tools/russia_build.py`
(fetchers: `russia_frc_fetch.py`, `russia_zhitvmeste_fetch.py`, `russia_misc_fetch.py`;
scratch in gitignored `tools/russia_scratch/`; geocodes cached in `geocode_cache.jsonl`,
Nominatim at 1 req/s, so a full rebuild takes ~1.5 h).

- R1 autism-frc.ru navigator: 1,903 (autism-focused, `disability_scope` absent).
- R2 zhit-vmeste.ru feed: 3,903 -- MSE bureaus (medical), inclusive recreation (social),
  social-protection "core" institutions by `ZV_CORE_RE` (disability homes, rehab centres).
- R3 Justice Ministry NGO register (data.gov.ru CSV): 438 active disability NGOs, deduped by OGRN.
- SONKO 14, VOG regional branches 81, national NGOs 8.
- Non-autism sources are tagged `disability_scope: "general"`.

Decisions: the broad КЦСОН/ЦСОН (general social-service centre) tier is included as 1,758 entries
tagged `breadth: "broad"` (mostly serve elderly people; the app has no breadth filter yet, so they show
like core entries -- add a filter if that is too noisy); entries with only a region are pinned at the region centre; detail pages and VOI pages are
not fetched; geo-blocked sources (nco.minjust.gov.ru, obrnadzor, bus.gov.ru) and sfri.ru
(needs a Russian CA) were deliberately not touched. Two Arctic mis-geocodes (lat > 75) were
removed by hand; if you rebuild, filter `lat > 75` in `russia_build.py`.

Part S: England GIAS, US CCD and France FINESS were built in the 2026-10-15 build session (below); Japan WAM NET was built later in the same session (batch 2).

## Build session 2026-10-15 -- batch 1: cross-cutting changes + GIAS, CCD, FINESS, STIL, Skolverket, California DDS

Total 150,682 -> **173,847** (+23,165). Per source (fetched -> merged; skipped = duplicates by name+city):

| Source | Fetcher | Fetched | Merged | Notes |
|---|---|---|---|---|
| England GIAS special schools + ASD resourced provision (core) | `gias_fetch.py 20261010` | 3,497 | 3,491 | 6 skipped (name+city) |
| England GIAS SEN units without ASD (broad) | same | 1,119 | 1,119 | small, disability-specific, so merged |
| US NCES CCD special-education schools | `us_ccd_fetch.py` | 1,873 | 1,869 | 4 skipped; 2024 data from the Urban Institute API |
| France FINESS disability establishments | `finess_fetch.py` | 14,561 | 14,561 | 4101-4107, 4301-4305, 4609, MDPH, resource centres; 5 without coordinates dropped |
| Denmark STIL special schools / PPR | `stil_fetch.py` | 857 | 857 | 9 without coordinates dropped |
| Sweden Skolverket grund-/gymnasiesarskola, specialskola, special-support | `skolverket_fetch.py` | 1,160 | 1,160 | 1 row dropped: coordinates 500 km from its postcode area |
| California DDS regional / family resource centres | `ca_dds_fetch.py` | 112 | 108 | 4 skipped (already in the dataset) |

Cross-cutting changes (all in this commit):
- `merge_new_resources.py` takes file names (`python3 tools/merge_new_resources.py new_resources_x.json ...`);
  with none it still merges every `new_resources_*.json`, which can resurrect rows deleted by hand, so name your files.
- **Domain rule is skipped for entries with an external_id.** Registry rows legitimately share a website (a
  municipality's site for its schools, an operator's site for its homes). The rule would otherwise have dropped
  374 GIAS, 181 STIL, 697 Skolverket and 52 California DDS rows; the count is printed per file.
- The name+city rule is bypassed only when every existing holder of the key is from the same source and also has an
  external_id. A repeated (name, address, source) triple is skipped as "id collision" because the app derives a
  listing id from that triple and shows one listing per id.
- `split_by_region.py`: `NEW_SOURCE_SHARDS` routes a source (lowercase substring) to a bucket and code; France is split into
  14 regional shards (`europe/FR-<REG>.json`) by postcode, Japan will be split by region the same way (`jp_region_code`).
  `world/all.json` stays small (it is loaded by every search). Manifest `cells` still drive nearby-shard loading
  (checked: Manchester loads GB only, Lyon FR-ARA/FR-CVL/BE, Copenhagen DK/SE, Columbus the OH shard).
- `tools/registry_common.py`: shared helpers (entry builder, Nominatim cache, bounding boxes, finalize/dedupe).
  `pyproj` is now required (`pip install pyproj`) for GIAS (EPSG:27700) and FINESS (EPSG:2154 and overseas grids).

Decisions / notes:
- GIAS: EstablishmentTypeGroup "Special schools" or any "special" type, plus mainstream schools with an SEN unit or
  resourced provision (core only if ASD is a listed need). Pupil referral units excluded. Head teacher fields never read.
  The last two daily snapshots (20261011/12) were partial, so use a date with >= 50,000 rows (enforced).
- FINESS foyers, MAS and FAM are staffed institutions and are pinned at their address. CLIC (elderly), addiction and
  homeless services are not included. Names are title-cased with acronyms kept.
- STIL: principalName never read; PPR offices named just "PPR" get their municipality appended.
- Skolverket: headMaster/e-mail never read; mainstream units (6,298) skipped.
- All of these are `disability_scope: "general"` except California DDS (`neurodevelopmental`).
- Pre-existing stray coordinates (e.g. NPI rows with a wrong state, a few FR-OM/BE rows) are untouched.
- Skipped so far in this session: nothing in the sources above beyond the counts shown.

## Build session 2026-10-15 -- batch 2: Poland RSPO + NIW, Finland PTV, Norway NSR + Brreg, Japan WAM, Estonia, Latvia, Sweden LSS, NY OPWDD, Ohio DODD, Australia ACNC, New Zealand

Total 173,847 -> **227,691** (+53,844). Fetched -> merged (rows removed by the merge are duplicates on name+city unless noted):

| Source | Fetcher | Fetched | Merged | Notes |
|---|---|---|---|---|
| Poland RSPO schools / special-needs institutions | `rspo_fetch.py` | 5,040 | 5,040 | director / leadAuthorities persons never read |
| Poland NIW-CRSO public-benefit organisations (core) | `niw_opp_fetch.py` | 878 | 878 | town-level location (no street in the list); key KRS. Broad 114 (rehabilitation / therapy / "integracyjn" names) not merged |
| Finland PTV service register (core) | `ptv_fetch.py` | 947 | 947 | group homes / supported housing shown at municipality level (regex `HOME_RE`, widened after the first run pinned "ryhmäkoti" / "tukiasunnot"). Broad 1,512 not merged |
| Norway NSR (Udir special-ed units) | `nsr_fetch.py` | 85 | 85 | |
| Norway Brreg Enhetsregisteret bulk | `norway_brreg_bulk_fetch.py` | 2,183 | 2,149 | 34 skipped (name+city). Housing (87.104, 87.202) = one entry per operator and municipality, never a street pin. Dropped: ENK sole traders and their sub-units, c/o and v/ addresses, purpose-text-only hits, rows without a Kartverket geocode (1,818 core rows in total). Broad codes (~11k) not built |
| Japan WAM Net child-welfare / disability services | `wam_fetch.py` | 38,356 | 38,356 | child-related core only; non-child set (~92.5k) deferred. Japan is split into 8 regional shards (`world/JP-*.json`) |
| Estonia e-business register + Maa-amet ADS | `estonia_bulk_fetch.py` | 164 | 164 | FIE / sole traders excluded; commercial legal forms need a service word (the first run matched "Puuekspert OÜ", "Puuenergia"). Re-merge duplicated 55 older rows; 54 old rows removed by hand because old and new address formats defeat the name+city rule. Broad 123 not merged |
| Latvia Ministry of Welfare social-service providers | `latvia_lm_fetch.py` | 490 | 490 | PakalpojumaVaditajs (named person) never read; group apartments at town level; 62% of full addresses failed in Nominatim, so `variants()` falls back to street+town, then town. Non-disability active locations (212) not merged |
| Sweden Socialstyrelsen LSS unit survey 2025 | `lss_fetch.py` | 984 groups from 5,848 units | 952 | 25 groups without a geocode, 7 duplicate ids. One entry per (municipality, operator), municipality centre; no unit names for housing; private operators named only with a company form. The sibling `inloggningsuppgifter` file (logins) is never opened |
| US New York OPWDD provider agencies | `us_dd_fetch.py` | 437 | 428 | Socrata, coordinates in source |
| US Ohio DODD certified providers | `us_dd_fetch.py` | 2,606 | 2,559 | agencies only (`sitedescription='Agency'`): independent providers are individuals; contact names / e-mails never read. ArcGIS paging bug (offset +2,000 with a 1,000 cap) fixed by advancing by the returned count |
| Australia ACNC + AIS24 programs | `acnc_fetch.py` | 1,361 | 1,259 | 102 dropped after the spot check: 61 rows with no address (they sat on the country centroid) and grant-making trusts / ancillary funds. PO-Box charities are placed by town and the box is not shown. Housing-only charities (71) and the People-with-Disabilities flag set (16k) not merged |
| New Zealand Charities Services (sector 5 + name hits) | `nz_charities_fetch.py` | 809 (806 geocoded) | 591 | 215 dropped: no disability wording (older-people groups, "Wheat Mission"), estates run by Perpetual Guardian / Public Trust (c/o addresses, grant-making). PO boxes not shown |

Decisions / notes:
- `registry_common.py` gained `MaaAmet` (Estonian ADS; `viitepunkt_x` = easting, `viitepunkt_y` = northing, EPSG:3301 via pyproj).
- `split_by_region.py` `NEW_SOURCE_SHARDS` routes each new source to its country shard (PL, FI, NO, JP, EE, LV, SE, AU, NZ, US states by address). Largest shard: `europe/GB.json` ~10.6 MB; all well under 45 MB.
- Domain rule was skipped for entries with an external_id (counts printed per merge); the name+city rule's weak spot is old vs new address formats (Estonia).
- Spot-checks (30 random per source) led to the ACNC / NZ / Norway / Estonia / PTV fixes above.
- Browser checks after the split: Stockholm, Oslo, Riga, Sydney, Auckland, Columbus load only their nearby shards (+ `world/all.json`, and `us/national.json` for the US). Earlier: Tokyo, Warsaw, Helsinki, Tallinn.
- Not merged (reasons above): Japan WAM non-child ~92.5k, PTV broad 1,512, Norway Brreg broad ~11k, Estonia broad 123 and the EMTAK code tier, Latvia non-disability locations 212, NIW broad 114, ACNC housing-only and People-with-Disabilities flag, Canada programme-text-only autism mentions (~218; CRA core is batch 3).
- Pre-existing stray coordinates (some NPI rows in us/CA, ID, MI, GU, PW; FR-OM, FR-BFC, BE) are untouched.

### Batch 3 (same day): Canada CRA + duplicate sweep

Total 227,691 -> **228,611**.

| Source | Fetcher | Fetched | Merged | Notes |
|---|---|---|---|---|
| Canada CRA List of charities 2024 | `cra_fetch.py` | 975 -> 973 | 941 | sub-categories 0010/0012, 0110/0014, 0140/0005 plus English and French disability names; "developmental" day-care centres excluded; PO-Box / C.P. charities placed by town and the box is not shown; 4 without a geocode. Programme-text-only autism mentions (~218) not merged |

Duplicate sweep (the domain rule is skipped for entries with an external_id, so registry rows can duplicate older hand-collected rows that share a website): after the CRA, ACNC and NZ merges, `ca-bn` 32, `au-abn` 18 and `nz-cc` 3 rows whose website matches an older id-less entry with a >= 60% name-token overlap were removed. Not applied to GIAS / FINESS / STIL / Skolverket, where a school and its parent charity are different listings sharing a site. Idea for the merge script: apply the same website+name-token check to id-bearing rows against id-less rows.

### Batch 4 (same day): small European registers and federation branches

Total 228,611 -> **229,498** (+887).

| Source | Fetcher | Fetched | Merged | Notes |
|---|---|---|---|---|
| Scotland OSCR charity register (active, disability-named) | `oscr_fetch.py` | 241 | 231 | 2 skipped name+city, 7 removed afterwards by `dedupe_registry_vs_manual.py` (same website + name). Postcode centroids from postcodes.io (Nominatim mislocates PO-box postcodes). Unincorporated associations, c/o and PO-box addresses are shown at outward-code level (trustees' homes). The 5,000 "disabled people" beneficiary-flag charities are not merged |
| Moldova non-commercial organisations (dataset.gov.md) | `md_me_fetch.py` | 71 | 71 | liquidated, trade unions and religious bodies excluded; "Conducator" (a named person) never read; flats / offices at locality level |
| Montenegro active NGOs (data.gov.me) | `md_me_fetch.py` | 106 | 106 | the authorised-person columns are never read; war- and labour-invalid associations excluded |
| Aragon association register (gd.aragon.es) | `spain_more_fetch.py` | 152 | 152 | "027 MINUSVALIDOS" category plus disability / autism names, active only; 2 without a geocode |
| Castilla y Leon patient associations (datosabiertos.jcyl.es) | `spain_more_fetch.py` | 74 | 73 | autism, ADHD, intellectual / physical disability, cerebral palsy, Down, epilepsy; e-mail not published |
| Denmark federation branches (DH 97, Lev 64, Autismeforeningen 12) | `federations_fetch.py` | 170 | 170 | municipality level; board members' names, e-mail addresses and phone numbers are never read (the Lev list page contains them in link text, so only the name before the role word is used) |
| Finland federation member associations (Autismiliitto, Kuuloliitto, Nakovammaisten liitto) | `federations_fetch.py` | 85 | 84 | place guessed from the genitive stem in the name (`fi_places`), regions pinned at their regional centre; nationwide associations (Rett, Suomen ..., HYMY, ...) skipped; 3 unresolved |

Not done / skipped: Valencia (`dadesobertes.gva.es` does not resolve from this network; not worked around; the 2020 snapshot was stale anyway), Galicia (incomplete TLS chain on the server), Andalucía (blocked, per the research notes). `tools/dedupe_registry_vs_manual.py <prefix>...` is the reusable post-merge website+name duplicate check.

### Batch 5 (same day): Israel, Mexico, Colombia, Argentina

Total 229,498 -> **230,220** (+722).

| Source | Fetcher | Fetched | Merged | Notes |
|---|---|---|---|---|
| Israel Registrar of Amutot (data.gov.il datastore API) | `israel_fetch.py` | 311 candidates, 306 geocoded | 306 | registered / active only; "assistance to people with disabilities" domain, plus autism / disability names and purposes. Hebrew names as registered; 5 without a geocode |
| Mexico SAT Donatarias Autorizadas 2026 | `latam_fetch.py` | 238 candidates, 229 geocoded | 229 | active taxpayers, one per RFC; name matches (and autism / Asperger in the purpose text). `REPRESENTANTE LEGAL` and e-mail never read. Fiscal addresses are often private, so entries are placed at the city of the SAT regional office, not at street level. The ~8.5k "mentions disability among many groups" rows are not merged |
| Colombia RUES / Confecámaras (datos.gov.co) | `latam_fetch.py` | 601 entries from 11 name queries | 128 | active non-profits only; the register has no street address, so city of the chamber of commerce. Merged only names for a specific condition (autism, Asperger, Down, cerebral palsy, deaf, blind, special needs); the ~450 generic "discapacidad" names (many tiny municipal groups) are deferred |
| Argentina IGJ entities (datos.jus.gob.ar, 2026 semester 2) | `argentina_fetch.py` | 184 candidates, 59 with a legal address | 59 | asociación civil / fundación only; `autoridades` (named officers) never opened and deleted from scratch. Companies like "AUTISIMA SRL" and a sheep-breeders' "Hampshire Down" association excluded. IGJ covers Buenos Aires city plus national entities only |

Infrastructure notes:
- `registry_common.py` now forces IPv4 for HTTP (`socket.getaddrinfo` filter). urllib tried IPv6 first and each Nominatim call stalled for tens of seconds on this network, which made Israel / Mexico / Argentina runs crawl until fixed.
- Scratch zip of 160 MB for IGJ (`tools/world_small_scratch/igj.zip`) can be deleted; scratch dirs are gitignored.
- New shards: `world/IL`, `world/MX`, `world/CO`, `world/AR` (routes in `NEW_SOURCE_SHARDS`).

Not done in this session (reasons): Japan NTA corporate-number file (needs a token-POST download of ~1 GB, and Nominatim cannot geocode Japanese street addresses well; would need the GSI address-search API), Valencia (host did not resolve), Galicia (incomplete TLS chain), Autismo España / EDA / ADHD Europe federation lists, Germany ZER larger layer, IRS full NTEE set, CCEW Disability class, NY Medicaid behaviour analysts, California AG charity API, other US state charity registries (dedupe trial not run), Mexico / Colombia generic disability layers.

## Scheduled registry refresh (2026-10-20)

The old "Daily Resource Adder" workflow (`add_resources.py`) failed every day: it staged the
gitignored `community_resources.json`, its sources were dead (SAMHSA returned HTML, HRSA 404,
Overpass 406 without a User-Agent), and the app never reads that file anyway. It was deleted and
`.github/workflows/add-resources.yml` was replaced by **"Registry refresh"**: one official registry
per day, refreshed in place, committed only when every guard passes.

### How a run works

1. `refresh_source.py --check` validates `tools/refresh_sources.json` against `data/`. Every row
   with a registered `external_id` prefix must belong to one of that source's groups; otherwise a
   refresh would delete it.
2. `--pick` chooses today's source. A manual `source` input wins; otherwise the **most overdue**
   source runs (its `last_success` plus `every_days` is in the past). Ties go in registry order.
   - A source with no recorded success counts as most overdue. So after a cache loss, or on the
     first days after the merge, every source runs once in registry order. That is harmless
     because refreshes are idempotent.
   - Days with nothing due exit in seconds.
   - In the scheduled rotation, an ACNC or STIL bulk download that still returns HTTP 503
     after retries, or serves its known maintenance page, is marked `unavailable`. The job
     warns, keeps the existing rows and last success, and tries the next due source once per
     candidate. The unavailable source becomes eligible again the next UTC day. If none can
     run, the job fails. The final source is used for the commit and rotation record.
     Named runs, guard overrides, refusals, other errors and guard failures never switch sources.
3. `--source NAME`:
   - **Join:** `join_regions.py --force`. It refuses first if `community_resources.json` holds
     rows that are not in `data/`, since that means unsplit local work.
   - **Fetch:** the raw downloads listed under `raw` are deleted first. Each fetcher runs with:
     - `NOMINATIM_MAX_NEW` (1,200 per run) and `OFFICIAL_GEOCODER_MAX_NEW` (1,500 Kartverket or
       Maa-amet calls per run; added after a cold-cache Norway dry run spent 33 minutes on
       Kartverket and hit the 40-minute limit);
     - `RC_PRIOR_ROWS`, the source's current rows, so `rc.prior_coords()` reuses coordinates
       when the id and address text are unchanged and only new or changed addresses are geocoded;
     - `RC_STATUS_FILE`, where `registry_common` reports new Nominatim lookups, skipped lookups,
       refusals and transient failures.
   - **Pre-merge guards:** see the next section.
   - **Merge:** the source's old rows (by `external_id` prefix) are removed, then
     `merge_new_resources.py <outputs>` runs, plus `dedupe_registry_vs_manual.py <prefixes>` for
     OSCR, ACNC and NZ. An identity check proves no other row changed.
   - **Keep pins:** a row whose address text is unchanged keeps its stored coordinates when the
     fresh point is within `keep_coords_m` (default 2,000 m; 0 turns it off, as for Argentina).
     Geocoders answer the same query a little differently from month to month, and a cold CI cache
     re-asks every query: before this step `autismo_espana` failed the changed-rows guard three
     times (51 of 158 rows, median shift 22 m), and Czech RPSS, Austria and Bosnia committed
     hundreds of coordinate-only changes. It runs before the diff and the guards.
   - **Reorder:** fresh rows go back into their old slots by `external_id`, and new ids go at the
     end. An unchanged source therefore gives a zero diff (verified: 0/0/0 for all 14 sources).
   - **Split:** `split_by_region.py` runs in `tools/refresh_scratch/split/` (as cwd), and the shard
     guards run on that output.
   - **Copy:** changed shards are copied into `data/`, manifest last, with a backup that is
     restored on any error. The README/index.html count copy is updated only when the figure,
     rounded down to 10,000, changes, in either direction. The flat file is rejoined.
   - **Report:** `tools/refresh_scratch/outcome.json` (copied to `tools/logs/refresh_summary.json`),
     a commit message, one line in the job summary, and `status=` in `$GITHUB_OUTPUT`.
4. `tools/refresh_commit.sh` commits only `data/` (plus README.md/index.html when bumped) as
   github-actions[bot] and pushes. If the push is rejected, it fetches the branch, resets, re-runs
   the refresh with `--skip-fetch` (every guard again) and pushes once more.
5. The Pages step waits for a `pages-build-deployment` run for the pushed SHA and requests a build
   through the API if none starts within 3 minutes.
6. `--record` updates the rotation state:
   - success → `last_success`;
   - failure → `fails` plus a cooldown of `min(2^(fails-1), every_days)` days, after which the
     source is retried and the run goes red again;
   - warming → `warm_attempts`; at 8 attempts it counts as a failure.

   The state and the geocode caches live in one Actions cache entry, restored and saved on every
   run so it is never evicted. Losing it only re-bootstraps the rotation.

### Guards (exit 2, or 1 for errors and refusals; nothing is merged or committed)

Guards run per group, i.e. per (`external_id` prefix, `source`, `breadth`); there are 20 groups.
Entry-level guards alone can't see a 14% sub-source such as NY OPWDD vanish.

- **Row counts:**
  - each group keeps at least `min_rows` (about 75% of its count when added);
  - each group keeps at least `old − max(⌈old × max_drop_pct⌉, 3)` (`max_drop_pct` is 10 for GIAS
    and FINESS, 20 for the rest);
  - each group grows by no more than 30%;
  - survivors after the merge pass the same floors;
  - the dataset total drops by no more than 1%.
- **Row validity:**
  - schema valid;
  - no duplicate ids;
  - coordinates on every row and inside the country (`rc.plausible`); placeless rows only where an
    entry sets `allow_placeless`, which none does.
- **Content changes:**
  - the fill rate of address, phone and website doesn't fall by more than 10 points;
  - mojibake (U+FFFD, `Ã`, `â€`) doesn't increase;
  - no more than 25% of a group changes its name, address, location, contact or category.
    Description-only changes (pupil counts, unit counts) don't count;
  - no more than 25% of a group's ids are replaced by new ids (min(gone, new)). That catches a
    whole layer being re-keyed, or a different row set of about the same size; pure drops are the
    row-count floors' job.
- **Shards:**
  - each shard ≤ 45 MB;
  - only shards that hold the source's rows may change;
  - none of the source's rows may newly land in `world/all`, `us/national` or `europe/other`.
- **Fetch status:**
  - any refusal (401/403/451, or Nominatim 403/429) fails the run with "not worked around";
  - transient failures (5xx, timeouts, detail calls that still fail after a second pass) above
    max(3, 0.5% of rows) fail the run, and the source is retried after the cooldown;
  - a used-up Nominatim or Kartverket/Maa-amet budget makes the run "warming": nothing is merged, and the source stays
    due so it continues the next day with the cache kept.

`--allow-drop` relaxes only the row-count floors. `--allow-change` relaxes only the growth,
fill-rate, mojibake, changed-rows and replaced-ids guards. The 1% total and the shard guards have no workflow
switch; locally, `--max-total-drop-pct` and `--max-shard-mb` override them.

### Fetcher fixes made for unattended runs

- **GIAS:** `latest` takes yesterday back 14 days and accepts a snapshot only when it is complete
  (row count close to an older snapshot, last record intact).
- **FINESS:** finds the newest file through the data.gouv.fr API, and fails rather than using a
  stale one.
- **CCD:** falls back a year only on 404 or empty.
- **Ohio ArcGIS:** an error body or a count mismatch fails the run; NY gets `$order=:id`.
- **Brreg:** the bulk files are downloaded and their columns checked; NSR must have run first.
- **OSCR:** a failed outward-code lookup never falls back to the full postcode for trustee homes.
- **Skolverket, RSPO:** 3 threads, a delay, and a second sequential pass for failed detail calls.
- **ACNC, NZ:** filter before geocoding.
- **`registry_common`:**
  - IPv4 is preferred only for unspecified address families, falls back on `gaierror`, and
    `RC_FORCE_IPV4=0` turns it off;
  - `Retry-After` is honoured;
  - the User-Agent names the repo.
- **Shard routing:** Ohio DODD and NY OPWDD got `NEW_SOURCE_SHARDS` rules, with a zero diff.

### Sources left out of the rotation, and why

- **Japan WAM** (38k rows): updated twice a year and Japan-sized.
- **Sweden LSS:** a yearly survey with a per-year URL and source string.
- **Poland NIW OPP:** a yearly list fetched with a browser User-Agent, which is not run in CI.
- **Canada CRA:** fixed 2024 files.
- **Latvia:** about 620 cold Nominatim lookups, so it would fit, but it needs the
  `prior_coords` hook and its own test first.
- **Israel:** small; a candidate for later.
- **Moldova, Aragon/CyL:** their fetchers run two sources in one `main()`; they need a per-source
  switch first, and Moldova needs openpyxl.
- **Montenegro:** a fixed January-2025 snapshot.
- **Mexico:** needs a hand-downloaded xlsx; Colombia could be split out of the same fetcher.
- **Argentina:** a 160 MB zip downloaded by hand.
- **DK/FI federation lists:** HTML pages, not registries.
- **Russia:** a ~1.5 h rebuild, and some hosts are geo-blocked.
- **Brazil, Florida Sunbiz:** Brazil-sized geocoding, and ids not in `prefix:id` form.
- **Every source without `external_id`s** (NPI, France RNA, CQC, Head Start, Ukraine, ...): it
  needs an id backfill before it can be refreshed by prefix.

The Wales schools workbook is republished under a new dated path (`2026-04`, then `2026-12`) and the
old file is taken down, so `wales_schools_fetch.py` reads the link from gov.wales/address-list-schools
each run; the pinned URL is only a fallback.

Known pinned input: ACNC selects charities with the AIS **2024** programs file (`AIS_URL` in
`acnc_fetch.py`). Bump it by hand when data.gov.au publishes a newer statement year.

### Adding a source

1. Write a fetcher in `tools/`:
   - it imports `registry_common` and builds rows with `rc.entry`, each carrying an
     `external_id` of the form `"<prefix>:<registry id>"`;
   - it writes `new_resources_<x>.json` with `rc.finalize`;
   - it calls `rc.prior_coords()` before any Nominatim lookup;
   - it uses `rc.note_failure()` for any per-row error it swallows;
   - raw downloads go in `tools/<x>_scratch/`.
2. Add a `NEW_SOURCE_SHARDS` rule for its `source` string in `split_by_region.py`.
3. Add an entry to `tools/refresh_sources.json` with: `name`, `label`, `country`, `every_days`,
   `commands`, `outputs` (merge order), `groups` (prefix, source, breadth, `min_rows`), `raw`
   globs, `caches` (must match `tools/*_scratch/*cache*.jsonl`), and optionally `post_dedupe`,
   `max_drop_pct`, `timeout_minutes`.
4. Run `python3 tools/refresh_source.py --check`.
5. Merge it once by hand: run the fetcher, then `merge_new_resources.py` and `split_by_region.py`,
   as before, so `data/` holds its rows.
6. Run one `dry_run` dispatch of the workflow with `source=<name>`.

### Running it locally

```
pip install -r tools/requirements-refresh.txt
python3 tools/refresh_source.py --check
python3 tools/refresh_source.py --list                      # rotation + next 28 days
python3 tools/refresh_source.py --source stil --dry-run     # fetch + every guard, data/ untouched
python3 tools/refresh_source.py --source stil               # update data/ (commit it yourself)
python3 tools/refresh_source.py --source stil --skip-fetch  # re-merge the new_resources_*.json on disk
```

Locally, nothing is committed and the rotation state is not touched. `community_resources.json`
is left equal to `join(data/)` after every run. Needs Python 3.11 or newer (pyproj 3.7.2).

### Measured run times (CI dry runs, 2026-10-21 to 2026-10-23)

Refresh-step time on `ubuntu-24.04`, with the result each dry run would have committed. The whole
job adds about 30 s for setup. The job limit is 75 minutes, so the rotation has plenty of room.

| source | refresh step | result |
|---|---|---|
| ca_dds | 33 s | unchanged |
| stil | 42 s | −4 |
| finess | 55 s | unchanged |
| us_dd | 58 s | unchanged |
| gias | about 1 min | +9 ~14 (a real run on 2026-10-23: +19 ~22) |
| nz | 1 min 05 s | +1 ~2 |
| oscr | 1 min 18 s | unchanged |
| acnc | 1 min 24 s | −1 ~210 (206 description updates) |
| nces | 1 min 45 s | unchanged |
| estonia | 2 min 37 s | unchanged |
| norway | 7 min 02 s (geocode cache warm) | +4 −1 ~1 |
| rspo | 16 min 47 s | +5 −3 ~349 (mostly description: pupil counts) |
| skolverket | 17 min 04 s | +1 −1 ~1 |
| ptv | 19 min 44 s | +4 −4 ~40 |

Norway with a cold cache took 33 minutes of Kartverket lookups and hit the fetch limit. That is
why the per-run `OFFICIAL_GEOCODER_MAX_NEW` budget and the Kartverket circuit breaker exist. The
first Norway run on `main` starts with a cold cache, but most addresses reuse coordinates
already in `data/`; if the budget still runs out, the run reports "warming" and finishes on a
later day.

### Operating notes

- **Retry a failed source now:** dispatch the workflow with `source=<name>`; a manual source
  ignores the cooldown. "Re-run jobs" on a failed scheduled run picks again from the saved state,
  so it skips the source that just failed.
- **Start manual runs one at a time:** each branch has one concurrency group, and a newly queued
  run replaces a pending one, including the day's scheduled run on `main`.
- **Branch caches:** caches saved by runs on a feature branch are not visible to `main`. The
  first runs on `main` start with empty geocode caches and an empty rotation state (every source
  due). That is fine, because refreshes reuse the coordinates already in `data/`.
- **Clear a bad geocode cache:** delete the `refresh-cache-*` entries (Actions → Caches, or
  `gh cache delete --all`). HTTP-error misses are never written to the caches; only real "no
  result" answers are.
- **A fetch that can't be merged** (refused, crashed, partial or warming) deletes its
  `new_resources_*.json` outputs, so a later `--skip-fetch` can't merge a partial file by
  mistake. After a guard trip the outputs stay, so you can inspect them and re-run with
  `--skip-fetch --allow-drop` or `--allow-change` if the change is real.


## Build session 2026-10-24 -- Argentina padron, Russia VOI, Scotland Care Inspectorate, NI RQIA, Japan MEXT

Five sources chosen from the round-5 note's remaining candidates after a read-only probe. +3,642 entries, all `core`, no broad tier
(dataset 230,237 -> 233,879). Not committed or pushed when written. Fetchers (all write `new_resources_<x>.json`, scratch in `tools/<x>_scratch/`):

| Source | Fetcher | Entries | id prefix | Shard |
|---|---|---|---|---|
| Argentina Padron Oficial de Establecimientos Educativos, "Especial" modality (CC BY 4.0) | `argentina_padron_fetch.py` | 1,984 | `ar-padron:<Cueanexo>` | world/AR |
| Russia VOI regional organisations (voi.ru) | `voi_fetch.py` | 80 | `voi:<slug>` | europe/RU |
| Scotland Care Inspectorate datastore (OGL) | `scotland_ci_fetch.py` | 220 | `scci:<CSNumber>` | europe/GB |
| Northern Ireland RQIA register, learning-disability categories (OGL) | `rqia_fetch.py` | 159 | `rqia:<reg id>` | europe/GB |
| Japan MEXT school codes, special-support schools (type E1) | `mext_fetch.py` | 1,199 | `mext:<school code>` | world/JP-* |

Split rules added to `NEW_SOURCE_SHARDS` (`russia voi`, `scotland care inspectorate`, `northern ireland rqia`, `argentina padron`, `japan mext`);
`registry_common.BBOX` gained `RU`. The new fetchers were NOT in `tools/refresh_sources.json` when written (added in the 2026-10-26 session below).

Decisions and things to know
- **Argentina:** 2,019 special-education rows; 1,984 after geocoding and name|address|source dedupe. About 1,090 are pinned at locality level
  (Nominatim could not find the street), so many schools share their town's centre point. Improving that needs a better geocoder.
  The Mail column is not read. Names are title-cased when mostly upper case.
- **VOI:** 86 branch pages. Skipped: the Crimea, Sevastopol, Donetsk, Luhansk and Zaporizhzhia branches (Nominatim placed them in the wrong
  region, and they are occupied/annexed territory), plus Kamchatka (page has no address). Chair and audit-committee names are never read. Nominatim
  matched same-named streets in other towns, so the city is geocoded first and a street hit is kept only within ~5 km of it (~30 km for Moscow / St Petersburg).
- **Scotland CI:** Active + `PublicList == Yes` services with a learning-disability or physical/sensory subtype, a matching care-home area of care, or
  autism in the name; nurseries (Day Care of Children) dropped. Manager name and e-mail never read. Full postcode used (premises, not trustee homes).
  3 same-name-same-address services collapse into one listing each (app shows one listing per name|address|source).
- **RQIA:** services with an LD category (`-LD`, `LD(E)`, `LD`). Current Manager never read. Id comes from the "(id)" suffix of the service name.
- **MEXT:** E1 rows with no abolition date from files _2-1, _2-2 and _4 of the index page (links discovered from the page), one per school code.
  Geocoded with GSI address search (keyless); a hit is accepted only if its title starts with the same prefecture + municipality. 1,204 active
  -> 1,199 placed (5 no match; 6 at town/municipality level). Island schools (Amami, Ishigaki) are real outliers, not errors.
- **Gotcha hit during the build:** the flat `community_resources.json` was stale against the shards (the daily refresh Action only pushes `data/`),
  and running `split_by_region.py` from it reverted ~50 refreshed GB/DK/RU rows. Fixed by `git checkout -- data`, `tools/join_regions.py --force`,
  then merge and split. Always run `join_regions.py --force` first after pulling.
- Checks: shard placement counted per prefix; preview searches for Edinburgh, Belfast, Buenos Aires, Moscow, Tokyo return the new entries and
  nearby shard loading works.

Skipped / not built: HIQA disability register (on hold: licence unclear, county-level locations only), Wales CIW, US PSS, dobro.ru, Presidential
Grants portal, Chile, Peru, NDIS, CILs, Germany WfbM, Quebec, DENUE (unmeasured), Japan WAM non-child (~92.5k, broad), sfri.ru, Andalucia.
Germany has 179 entries (166 placeless) and Austria has none; neither has been probed.

## Build session 2026-10-25 -- Wales CIW + schools, Austria, Bosnia (+2,357; total 236,236)

- `tools/ciw_fetch.py` (1,008): Care Inspectorate Wales nightly CSV export. Adult care homes, special-school residential, Shared Lives and autism/LD domiciliary only. **The 263 children's homes are included at the owner's request** (`--children-homes`; CIW publishes no postcode for them, so they are placed by town + local authority via Nominatim, shown as "Town, Local authority"). Pins are outward-code centroids, address = town + outward code; staff-name columns, email and mobile numbers never kept.
- `tools/wales_schools_fetch.py` (39): gov.wales address-list ODS, maintained Special-sector schools (parsed from content.xml, no ODF lib). PRUs (broad) and independent schools (need manual SEN check) not built.
- `tools/austria_fetch.py` (654, new shard europe/AT): Statistik Austria special schools (227; 2 inclusive schools skipped as broad), Vienna hospital developmental clinics (14), Upper Austria ChG services (Wohnen at municipality level; rows with blank ENR keyed on PLZ+name, same-name apartments in one town collapse), Burgenland 2017 list (37). NEBA (421, HTML) and Behindertenrat members (~85) are NOT built yet.
- `tools/bosnia_fetch.py` (656, new shard europe/BA): zbirniregistri.gov.ba associations, no cookie needed. Veterans/work-injury groups (315) skipped as broad; `AuthorizedPersonsList` dropped. FBiH social-protection institutions (22) and Sarajevo special schools (5) not built.
- **Scotland schools (gov.scot contact list and independent register) BLOCKED**: CloudFront WAF challenge (`x-amzn-waf-action: challenge`). Not worked around; owner TODO.
- Added AT and BA to `BBOX`, and Wales/Austria/Bosnia routes to `NEW_SOURCE_SHARDS`. (Wired into `tools/refresh_sources.json` in the 2026-10-26 session below.)

## Build session 2026-10-26 -- Austria NEBA + Behindertenrat, refresh wiring (+431; total 236,667)

- `tools/austria_neba_fetch.py` -> `new_resources_austria_neba.json` (431, shard europe/AT; routes `austria neba`, `austria behindertenrat` in `NEW_SOURCE_SHARDS`).
  - **NEBA (343, id `at-neba:cdoNNN`)**: HTML list pages `neba.at/anbieterinnen/liste/<service>?start=N`. Core 171 (Arbeitsassistenz 94, Jobcoaching 35, Berufsausbildungsassistenz 43); **broad 172, approved by the owner** (Jugendcoaching 82, AusbildungsFit 91). The site lists 352 unique providers, not ~421; 9 would not geocode. Name is "Org - programme" so one organisation's programmes stay separate. Detail pages are never fetched: phone and e-mail exist only in the per-person "Kontaktperson" block, so no NEBA phone is kept. Betriebsservice (employer service) not built.
  - **Behindertenrat (88, id `at-br:<slug>`)**: member page, HQ address (1 member has none and is placeless). E-mails and mobile (06xx) numbers dropped, 61 rows keep an organisation landline. Page headings that are not members (Ehrenmitglieder, Foerdernde Mitglieder, FAQ questions) are filtered.
  - **Gotcha**: neba.at returns the last page again for any out-of-range `start`, so the pager stops on "no new ids" or a short page (the first run looped to start=13120).
  - Address parser (`split_address`) handles "1020, Wien, Am Tabor 21/3", "A-7411 ...", multi-site rows (first site wins).
- **Refresh wiring**: 10 sources added to `tools/refresh_sources.json` (now 24; `refresh_source.py --check` passes, 35 groups): `argentina_padron`, `voi`, `scotland_ci`, `rqia`, `mext`, `ciw` (command carries `--children-homes`, else a refresh deletes the 263 children's homes), `wales_schools`, `austria` (at-skz, at-wien-amb, at-ooe, at-bgld), `austria_neba` (`allow_placeless`), `bosnia`. All every_days 28 except ciw 14; `min_rows` about 75% of today's counts. Bosnia/CIW/Wales reuse their raw download if present, so each has a `raw` glob.
  - **Pinned inputs (notes in the JSON, same as ACNC)**: `scotland_ci_fetch.py` defaults to datastore file `260831`, and `wales_schools_fetch.py` pins the 2026-04 gov.wales ODS; both refresh to "unchanged" until bumped by hand.
  - Timeouts are estimates, not measured. Only `austria_neba --dry-run` was run live (reproduced the merged data exactly: +0 -0 ~0). The others have not been run through `refresh_source.py` yet; do one `--dry-run` each before trusting the rotation.
- Checks: merge 236,236 -> 236,667; dedupe_registry_vs_manual found nothing; preview searches for Graz return NEBA/Behindertenrat rows (only console error is the Google Maps key not authorising localhost).
- Still not done (see the priority list): Bosnia FBiH institutions + Sarajevo special schools, Czechia RPSS, Netherlands DUO, Wales PRUs/independent schools, Argentina street-level geocoding, Scotland school lists (WAF-blocked, owner TODO), HIQA on hold.

- **Dry-run of the other nine refresh sources (same session)**: rqia, scotland_ci, wales_schools, voi, ciw, mext, argentina_padron all `unchanged (+0 -0 ~0)`. bosnia: `+12 -12` (the register re-issued ids for 12 associations; the job reports "12 re-keyed", expected). austria: the guard refused 1 row with no name, a blank last row in the OOe Wohnen CSV (`at-ooe:Wohnen:-`) that the 10-25 build had merged; `austria_fetch.py` now skips blank-name rows and the refresh removed it (total 236,667 -> 236,666). Run times were short with warm caches (ciw ~4 min, austria ~2 min, others about 1 min or less); a cold cache will be slower.

## Build session 2026-10-25 (cont.) -- Bosnia FBiH institutions + Sarajevo special schools (+29; total 236,695)

- `tools/bosnia_inst_fetch.py` -> `new_resources_bosnia_inst.json` (29, shard europe/BA; routes `bosnia and herzegovina fbih`, `... sarajevo canton`). Source is wired into `refresh_sources.json` as `bosnia_inst` (25 sources; `--check` passes; `--dry-run` reproduces the data exactly).
  - **FBiH institutions (21, id `ba-fbih:<slug>-<town>`)** from the one-table page `https://fmrsp.gov.ba/ju-socijalne-zastite` (redirects to the no-trailing-slash URL; the `www.` host times out). Selected by placement type (`invalid*`, "Stanovanje u zajednici", "Skrb izvan vlastite obitelji") or name (posebnim potrebama, teskocama u razvoju, odgoj i obrazovanje). **The 6 women's safe houses ("sigurne kuce") are excluded by type before anything else and are never built.** Elderly homes, children without parental care, addiction communities, street-children centres and reform schools are out of scope. The research notes said 22; the selection finds 21 (rows 1-19, Zavod Sarajevo Humska 81, Sveta obitelj Mostar), so one row in the notes' count is unidentified.
  - **Town level only** for the community-living / out-of-family-care residences (SUMERO, Kuca nade Odzak, Put u zivot Orasje, Emmaus Duje). Others are street level when a street hit is within 15 km of the town centre, else the town centre. Only institutional landlines are kept (mobiles and e-mails dropped; "036 819 051/ 053" trimmed).
  - **Sarajevo Canton (8, id `ba-ks:<slug>-<type>`)** from `https://mo.ks.gov.ba/ustanove/lista` (275 rows): Mjedenica school + kindergarten, Vladimir Nazor centre + "More nade", the blind/low-vision centre and the hearing/speech centre (primary and secondary rows each).
  - One known overlap: "Koraci nade" (Tuzla) is in both the e-register (`ba-ngo`) and the Ministry directory, same pin, names differ by a typo. Left as two listings.
- Preview: Fojnica search returns Drin and Bakovici with the ministry source. A hash deep-link reload logs `IntersectionObserver.observe ... not of type Element` (also on Graz, which has no new data), so it predates this change; the Google Maps key not authorising localhost is also logged.
- Still not done: Czechia RPSS, Netherlands DUO, Wales PRUs/independent schools, Argentina street-level geocoding, FBiH social-work centres (80, broad, listed in BA3 of the round-7 notes), Scotland school lists (WAF-blocked, owner TODO), HIQA on hold.

## 2026-10-26 (cont.): Netherlands DUO special schools + Czechia MPSV RPSS

Dataset total 236,236 -> 240,682 over the session (Austria, Bosnia, DUO, RPSS).

- **Netherlands DUO** (`tools/netherlands_duo_fetch.py`, ids `nl-duo:<VESTIGINGSCODE>`): +885 = 628 core (V)SO/SO + 257 broad SBAO (owner-approved). Located by PDOK (postcode + house number). 13 same-name-same-address sites collapse into one listing each; 2 sites could not be located.
- **Czechia RPSS** (`tools/czech_rpss_fetch.py`, ids `cz-rpss:<identifikator>-<RUIAN code>`): +3,102 core only (no broad tier built). 5,797 active services, 2,028 core, 3,649 service+facility rows; skipped: 2,856 facilities with an end date, 234 with no RUIAN point, 117 secret addresses, 15 with no town centre. Then 65 duplicate ids and 482 duplicate name|address rows were dropped by finalize. Residential forms (`pob`) are shown at town level (address "PSC Town"). Dropped: facility managers, statutory persons, emails, mobile numbers.
- `refresh_sources.json`: `netherlands_duo` (floors 500 core / 200 broad) and `czech_rpss` (floor 2,500, 90 min timeout, 99 MB download) added; 27 sources. `--check` passes and both `--dry-run`s end "unchanged".
- Routes `NL`/`CZ` in `split_by_region.py`, BBOX `NL`/`CZ` in `registry_common.py`.
- Preview: manifest total 240,682, CZ shard loads; console shows only the known Google Maps localhost referer error and the `#near=` IntersectionObserver error (both predate this).
- Not pushed.

## 2026-10-26 (cont. 2): Wales PRUs

- `wales_schools_fetch.py` now also reads the ODS `PRU` sheet: +25 broad rows (`wales-school:<number>`, source "...(pupil referral units)"), total 240,707. The sheet lists 25 units, not 26. Mobile numbers and the literal "NULL" are dropped from phones (this also cleared 2 existing special-school rows).
- `refresh_sources.json`: `wales_schools` gained a broad group (floor 19). `--check` passes; the live refresh applied cleanly (it also bumped the "240,000+" count copy in README.md and index.html).
- **Independent schools NOT built**: the `Independent` sheet has 80 rows (not 78) with no SEN flag, so each needs a manual check. Shortlist of likely SEN/therapeutic schools is in the 2026-10-26 chat; awaiting owner decision.
- Not pushed.

## 2026-10-26 (cont. 3): Wales independent schools (SEN-checked)

- `wales_schools_fetch.py` reads the `Independent` sheet (80 rows) but builds only the 23 schools in its `INDEP` allowlist (school number -> breadth + who the school is for), each hand-checked against Estyn reports or the operator's page on 2026-10-25: 17 core (autism a named main need), 6 broad (other additional learning needs). Total 240,707 -> 240,730. Ids `wales-school:<number>`, source "...(independent schools, SEN-checked)".
- Skipped: 17 SEMH-only / looked-after children's-home schools (Carla House, Teresa House, Grace House, Brynmorgan Villa, Caban Aur, Ysgol Y Rhos, Ysgol Tan y Gaer, Branas, Genus, Landsker, Inspired Learners, Ynys Hywel, Greenfields, Oakmont, Sporting Chance, Catch22 Include Wales, Ysgol Antur Cwm), Amberleigh, and the unverified ACT Schools, Bettws Lifehouse, The Potteries. The remaining names look mainstream/fee-paying but were judged by name only. The full evidence table is in the untracked `output/wales_independent_shortlist.md`.
- Phones: mobiles dropped; numbers missing the leading 0 in the sheet are repaired for this sheet only.
- `refresh_sources.json`: `wales_schools` now has four labelled groups (floors 29 / 19 PRU / 13 / 4). The allowlist is not refreshed from the web: new or closed independent schools need a manual review (the fetcher flags a failure if a listed number leaves the sheet).
- Not pushed.

### 2026-10-25 (cont. 4): Argentina street-level upgrade
- `tools/argentina_padron_fetch.py` now tries the official keyless georef API (`apis.datos.gob.ar/georef/api/direcciones`, cache `georef_cache.jsonl`) when Nominatim cannot find the street, before falling back to the locality centre. A georef match is accepted only if its locality or department equals the padron's own and it lies within 25 km of the locality centre. `prior_coords` is no longer used here (it would have kept the old locality pins).
- Result: 207 rows moved from locality level to street level (locality-level rows 1,090 -> 892), 198 coordinate changes in place (median move 1.4 km, 7 over 10 km, max 22.6 km), same `ar-padron:<Cueanexo>` ids, +8 rows that earlier failed lookups now place. Dataset 240,730 -> 240,738.
- ~892 rows remain at locality level (no street, S/N, or no georef match). Cold-cache runs make about 2,000 Nominatim calls, so the refresh timeout is now 90 min; `min_rows` unchanged.

### 2026-10-25 (cont. 5): Batch 1 of the remaining sources -- NY Medicaid, FBiH social-work centres, Autismo España
Dataset 240,738 -> 244,254 (+3,516). Nothing pushed.

| Source | Fetcher | Rows | Id prefix |
|---|---|---|---|
| NY Medicaid enrolled providers, five disability provider types (health.data.ny.gov `keti-qx5t`) | `ny_medicaid_fetch.py` | 3,278 core | `ny-medicaid:` |
| FBiH social-work centres directory (fmrsp.gov.ba), broad (owner-approved) | `bosnia_inst_fetch.py` (BA3 section) | 80 broad | `ba-csr:` |
| Autismo España member + linked entities (autismo.org.es) | `autismo_espana_fetch.py` | 158 core (181 built, 18 + 5 duplicates dropped) | `autismo-es:` |

- **NY Medicaid.** Types: Community Support (OPWDD), ICF (OPWDD), Residential Treatment Facility, OPWDD State-Operated Clinic, Early Intervention or School Supportive. The 6,404 Licensed Behavior Analysts are never built (individuals under personal names). Every row with an NPI is checked against the NPI registry (cache `npi_type_cache.jsonl`, enumeration type only): 1,125 NPI-1 individuals dropped, 60 already in the dataset by NPI. 534 Community Support rows have no address in the listing and are skipped. ICF and residential-treatment sites are shown at town level (Nominatim town centre, address "City, NY", no phone). **Early Intervention / School Supportive (about 1,780 rows) includes general hospitals and school districts; the owner chose to keep them core.** Nominatim town lookups were slow (~250 towns, ~1 hour cold).
- **FBiH centres.** Contact-person and e-mail columns never read. Broad. Added to the existing Bosnia institutions fetcher; refresh group `ba-csr` (floor 60).
- **Autismo España.** The page has 508 blocks but only 194 distinct entities (one block per province covered; 210 blocks have an empty address). Town is the last address line (an earlier parse put Noblejas in Málaga). E-mails and mobile numbers never read.
- Routing: `NEW_SOURCE_SHARDS` gained `new york medicaid enrolled provider` (us) and `autismo españa member and linked` (europe/ES); without them rows fell into `us/national` and `world/all`.
- Refresh: 29 sources, 46 groups (`--check` OK). `ny_medicaid` (floor 2,450, 120 min), `autismo_espana` (floor 120, `post_dedupe` on `autismo-es`), `bosnia_inst` timeout 30 min. Dry-runs all `+0 -0`.
- Still open: IRS NTEE disability layer, Germany ZER larger layer, Brreg broad (each needs the owner's approval), Ohio DODD ArcGIS was down on 2026-10-25 (not worked around), Scotland school lists WAF-blocked, HIQA on hold.

### 2026-10-25 (cont. 6): IRS NTEE disability layer (core) and Brreg broad
Dataset 244,254 -> 247,045 (+2,791). Nothing pushed. Owner-approved after a live probe (IRS 8,497 active in the six codes + E50; ZER 8,801 disability-purpose; Brreg 87.300/88.101/86.93x/86.95x counted from the 15 Oct bulk files).

| Source | Fetcher | Rows | Id prefix |
|---|---|---|---|
| IRS Exempt Organizations BMF, NTEE P82, B28, R23, P86, P87, G25 | `irs_ntee_disability_fetch.py` (new) | 2,378 core, scope general | `irs-ntee:<EIN>` |
| Brreg NACE 88.101 day care (pinned) and 87.300 care homes (municipality level) | `norway_brreg_bulk_fetch.py` (BROAD_INFO) | 314 + 99 broad | `no-org:`, `no-care:` |

- **IRS.** Active orgs only. Dropped before geocoding: PO box / PMB / c/o streets (875), apartment/unit/no-street-number (272), orgs reporting no assets and no income (2,644: dormant, usually a volunteer's home address -- a privacy call beyond the brief), EINs already in the dataset (34). US Census batch geocoder (`geocoding.geo.census.gov/geocoder/locations/addressbatch`, 2,000 rows per request, cache `census_cache.jsonl`); **Exact matches only**, 566 unmatched rows dropped (never moved to a ZIP centroid). 142 more skipped by the merge (name+city already present). E50 and P80 not built (decision of the owner); the 768 G84/H84 rows stay with `irs_bmf_ntee_fetch.py`. The known-EIN skip ignores `irs-ntee:` rows so refreshes re-fetch their own rows.
- **Brreg.** Broad codes apply only when no core code or disability-name hit does. 87.300 is shown at municipality level (care homes can be small residences). 86.930 / 86.950 (private psychology / physiotherapy practices, many named after the practitioner) are not built. The cached bulk files were from 15 Oct.
- **Germany ZER skipped** (owner): 8,801 disability-purpose orgs but postcode+city only (3,417 places), only 2,512 with a disability word in the name, 296 with person prefixes. The 177 autism-name rows stay.
- Routing: `NEW_SOURCE_SHARDS` gained the IRS disability source (us). Refresh: 30 sources, `irs_ntee_disability` (floor 2,000, 60 min, ~340 MB download per run) and two new broad groups on `norway` (`no-org Brreg broad` 280, `no-care` 70). `--check` OK; dry-runs `+0 -0` (norway drifts by a few upstream changes).
- Preview check on port 8123: shards load, only the known Google Maps referer and `#near=` IntersectionObserver console errors.

### 2026-10-25 (cont. 7): CCEW Disability class and ACNC disability flag (both broad, owner asked for the >10k layers)
Dataset 247,045 -> 250,272 (+3,227). Nothing pushed. Both layers were filtered hard, so they land well under the raw 42,667 (CCEW) and 16,237 (ACNC) counts: the unfiltered layers are mostly mosques, churches, village halls and charities that tick every box.

| Source | Fetcher | Rows | Id prefix |
|---|---|---|---|
| England & Wales Charity Commission, "What: Disability" | `ccew_disability_fetch.py` (new) | 2,592 broad | `ccew:<number>` |
| ACNC "People with Disabilities" beneficiary flag | `acnc_disability_fetch.py` (new) | 635 broad | `au-acnc-dis:<ABN>` |

- **CCEW.** 27,048 registered main charities carry the Disability class. Kept: postcode present, a disability word in the name or the activities text, income >= GBP 25,000 (smaller ones are mostly run from a volunteer's home), not c/o, not grant-making; at most 5 "What" classes unless the name has a disability word. 2,873 built, 34 name+city and 247 website duplicates against existing rows removed (`post_dedupe`, prefix `ccew`). postcodes.io full-postcode pins; phones and e-mails never read; activities text cut to 220 characters. The 473 older autism-matched CCEW rows have no ids.
- **ACNC.** Kept: flag Y and (at most 2 of 26 beneficiary boxes ticked, or a disability word in the name), church/RSL/men's-shed/aged-care names dropped. 8,600 of the 16,237 tick every box. Suburb-level pins only (Nominatim "town, state postcode", cache shared with `acnc_fetch.py`); no street. First attempt (<= 6 boxes) gave 2,920 rows full of churches and sheds and was replaced before commit. 1,015 built, 366 name+city duplicates dropped on merge. Own id prefix because the refresh registry forbids two jobs on `au-abn`.
- Refresh: 32 sources, 51 groups, `--check` OK, dry-runs unchanged. `acnc_disability` has `max_growth_pct` 80 and floor 500 because the merge always drops the 366 name duplicates the fetch returns. `NEW_SOURCE_SHARDS` gained the CCEW source (europe/GB).
- Not built: Ohio DODD independent providers (individuals, and the ArcGIS service was down), Japan WAM non-child (~92k, geocoding), Mexico / Colombia broad.
- Preview on port 8123 loads; only the known console errors.

### 2026-10-25 (cont. 8): Austria / Bosnia gap re-probe; Tirol Sonderschule + Vienna Behindertenhilfe (core, +2)
Dataset 250,272 -> 250,274 (AT 1,084 -> 1,086). Nothing pushed. Probe first, then the owner approved only the two open-data rows below.

| Source | Fetcher | Rows | Id prefix |
|---|---|---|---|
| Land Tirol Daseinsvorsorge WFS, OBJEKT = DPSCH3 (Sonderschule) | `austria_extra_fetch.py` (new) | 1 core | `at-tirol-ds:<OBJECTID>` |
| Vienna open data WFS `BERATUNGSZENTROGD`, Fonds Soziales Wien Beratungszentrum Behindertenhilfe | `austria_extra_fetch.py` | 1 core | `at-wien-bz:<OBJECTID>` |

- **Tirol.** 20 special schools in the layer; 19 lie within 1 km of an `at-skz` Statistik Austria special school and are skipped; the Imst building (Statistik files it as a Volksschule) is added. Generic name "Allgemeine Sonderschule" gets the municipality appended. If Statistik ever reclassifies the Imst school the group falls to 0, hence `min_rows` 0.
- **Vienna.** 1 of 6 centres in the layer is disability-specific (the rest are care, homelessness, residential-home counselling). E-mail and fax dropped.
- Routing: `NEW_SOURCE_SHARDS` gained `austria tirol` (europe/AT). Refresh: 33 sources, 53 groups, `austria_extra` (28 days, groups `at-tirol-ds` floor 0, `at-wien-bz` floor 1). `--check` OK, dry-run unchanged.
- **Not built, owner TODOs (nothing bypassed):**
  - Vienna Sozialinfo: `www.wien.gv.at/robots.txt` disallows `/sozialinfo/` for all agents and `sozialinfo.wien.gv.at` times out at TCP connect from this IP. Ask FSW / Stadt Wien for a licensed export.
  - Carinthia (`ktn.gv.at`, `gis.ktn.gv.at`, `kagis.ktn.gv.at`, `data.ktn.gv.at`) and Brcko (`bdcentral.net`): connect timeouts while other Austrian / Bosnian hosts answer, probably a geo-filter. Re-probe from an AT/EU IP or contact the Land / district.
  - Republika Srpska: no machine-readable register of social-protection institutions found on vladars.rs; ask MZSZ RS for the list.
  - Bosnia open-data portals (`odp.ba`, `opendata.ba`) do not resolve; `zbirniregistri.gov.ba` is a form-only registry.
  - data.gv.at catalogue (Piveau search, keyword sweep over ~20 disability/social terms) holds no further geocoded disability registers beyond those already built; its `catalog=` filter is ignored by the API.
