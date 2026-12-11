# Job sources — ADR 0008 §1 research finding

> The [WP1 revalidation](#wp1-revalidation-2026-11-30) contains the current activation verdicts for the redesign. The original study below is historical.

> Dated research. See [ADR 0030](../DECISIONS/0030-job-search-redesign.md) for the active redesign requirements.

**Status:** Research complete; **the source list was approved by the owner on
2026-11-05 and is implemented** — see [ADR 0018](../DECISIONS/0018-job-discovery.md).
This document remains the evidence behind those choices and behind the refusals.
**Date researched:** 2026-10-31
**Related:** [0008](../DECISIONS/0008-job-sources.md) (the decision this discharges),
[0018](../DECISIONS/0018-job-discovery.md) (what was built from it),
[ROADMAP.md](../ROADMAP.md) Phase 4

This document discharges **ADR 0008 §1** (*"Research and document ToS-compliant access
first, before writing any connector"*). It put a proposed source list in front of the
owner, who approved it on 2026-11-05 per **ADR 0008 §5**.

**Method.** Every endpoint below was called for real on 2026-10-31 from the original development machine with
an honest `User-Agent`; the status code and payload shape were recorded. Both positive
*and negative* results are reported, because the negatives drove the recommendation. The original probe is retained for historical reference. See the [WP1 revalidation](#wp1-revalidation-2026-11-30) for the current method. Anything not called live is
marked **documented, not called**.

Throughout, the governing question is **what the operator's own terms permit**, not merely
what responds. A `200` is not permission.

---

## 1. Headline findings

Six facts decided the recommendation. **Three are negative**, and one **contradicts an
assumption in the task brief**, so it is stated plainly.

1. **The German federal employment agency's public job API refused the well-known
   community key with `403`.** Both the `rest.arbeitsagentur.de` token endpoint and the
   job search returned `403`. `www.arbeitsagentur.de/jobsuche/` returned `200`, so the host
   is up — **the key is what is refused.** The canonical German source is *not* available
   by the route most write-ups describe.
2. **`JobPosting` JSON-LD is not a universal ATS pattern, and the brief's premise does not
   hold for the largest platforms.** Greenhouse-hosted job pages contain **zero**
   `ld+json` blocks (verified on `job-boards.greenhouse.io` and `boards.greenhouse.io`);
   SmartRecruiters uses **microdata**, not JSON-LD. A JSON-LD-first strategy would return
   nothing for two major platforms. JSON-LD is reliable on **Lever** (verified: 1 block),
   Ashby, Workday and Personio.
3. **softgarden publishes an official, crawler-friendly schema.org `DataFeed`.** Verified:
   `@type: DataFeed`, 6 `DataFeedItem`s each wrapping a full **`JobPosting`** with
   `title, url, datePosted, identifier, description, employmentType, hiringOrganization,
   jobLocation`. Its `robots.txt` says *"All robots allowed"* and names `GPTBot` and
   `PerplexityBot` as allowed. **This is the single best-fitting source in the set**, and
   it was not on the original shortlist.
4. **The major boards are excluded on their own terms.** StepStone's `robots.txt`
   disallows `/5/ergebnisliste.html`, `/search-results`, `/listing`, `/jobs/*?*` and
   `/public-api/`. Indeed's disallows **`/jobs/DE/`** explicitly. LinkedIn's disallows
   `/jobs?runSearch*` and `/api/jobPostings/jobs*`.
5. **SmartRecruiters' API host disallows all crawlers.** Verified:
   `api.smartrecruiters.com/robots.txt` → `User-agent: * / Disallow: /` (only `LinkedInBot`
   is allowed). The endpoint works perfectly — `200`, `totalFound` — and that is precisely
   the trap. **A `200` is not permission**, and ADR 0008 §3 requires `robots.txt` to be
   respected.
6. **Four ATS endpoints are public, unauthenticated and documented** — Lever, Greenhouse,
   Ashby, SmartRecruiters — plus **Personio's** official XML feed and **softgarden's**
   DataFeed. These are the "ATS-hosted public endpoints" ADR 0008 §2 ranks above scraping.

---

## 2. Per-source record (ADR 0008 §1 fields)

**Class:** **A** official public API, unauthenticated · **B** official API/programme
needing a key or agreement · **C** official structured feed (XML/JSON/RSS) ·
**D** undocumented but stable public JSON · **X** prohibited / do not build.

### 2.1 The recommended sources

#### softgarden — **A/C**, recommended first

| Field | Finding |
|---|---|
| Access method | `GET https://{tenant}.career.softgarden.de/jobs.feed.json` (aliases `/jobs.json`, `/.well-known/jobs.json`) |
| Authentication | **None** |
| **Verified 2026-10-31** | **`200`**, `@type: DataFeed`, 6 items, each a full `JobPosting` |
| ToS / robots | `robots.txt`: *"All robots allowed"*; explicitly permits GPTBot, PerplexityBot; advertises a sitemap |
| Scraping restrictions | None stated; actively crawler-friendly |
| Rate limits | None published |
| Search capability | Whole-tenant enumeration; no server-side keyword search |
| Freshness | `datePosted` per item |
| DACH coverage | **Germany-first** (German ATS vendor); Austria/Switzerland per tenant |
| Cost | **Free** |
| Maintenance | **Lowest in the set** — an officially published feed whose payload *is* schema.org |

**Why it is first:** it is the only source that is simultaneously official, unauthenticated,
Germany-focused, whole-corpus enumerable, and deliberately published for machine
consumption. Because the payload is schema.org `JobPosting`, **the same parser serves the
feed and any embedded JSON-LD** — which is exactly the proven shape the repo already
handles.

#### Personio — **C**, recommended

| Field | Finding |
|---|---|
| Access method | `GET https://{company}.jobs.personio.de/xml?language=de` |
| Authentication | **None** (optional partner headers) |
| **Verified 2026-10-31** | **`200`**, `<workzag-jobs><position>` XML |
| ToS / robots | `Allow: /` |
| Rate limits | None published |
| Search capability | Whole-tenant enumeration |
| Freshness | `createdAt` |
| DACH coverage | **Germany/Austria/Switzerland — the SME market nothing else reaches** (saw `Werkstudent`, `Initiativbewerbung`) |
| Cost | **Free** |
| Maintenance | Medium-low. **Caveat:** `<jobDescriptions>` was **empty** for the tenant tested — description text needs the HTML page or the `/job/{id}` JSON-LD (2 blocks verified, but `?language=de` *suppresses* it) |

#### Lever, Greenhouse, Ashby — **A/D**, recommended as one connector family

| Field | Lever | Greenhouse | Ashby |
|---|---|---|---|
| Endpoint | `api.lever.co/v0/postings/{co}?mode=json` | `boards-api.greenhouse.io/v1/boards/{co}/jobs` | `api.ashbyhq.com/posting-api/job-board/{co}` |
| Auth | None | None (*"authentication is not required for any GET endpoints"*) | None |
| **Verified** | **`200`**, 10 postings | **`200`**, 19 jobs | **`200`**, 74 jobs |
| Lists all | Yes, paged | Yes, one call | Yes, one call |
| Key fields | `text`, `categories{location,commitment}`, **`country`**, `createdAt`, `hostedUrl`, `workplaceType` | `title`, `location{name}`, `updated_at`, `first_published`, `absolute_url` | `title`, `location`, `isRemote`, `publishedAt`, `employmentType`, `jobUrl` |
| JSON-LD | **Yes** (1 block) | **No** (0 blocks) | Yes |
| DACH usable | **Yes** — `country` filters cleanly | Via `location.name` text | **Yes** — saw "…- DACH @ Germany" |
| Maintenance | Low | Low | Low |

**One configured employer slug per employer.** No per-site parser.

### 2.2 Considered and rejected

| Source | Class | Evidence | Why rejected |
|---|---|---|---|
| **Bundesagentur für Arbeit** | X as called; B as partner | **`403`** on token endpoint *and* search | Undocumented route, key refused. Not written off — the natural **partner application** candidate |
| **StepStone** | **X** | `robots.txt` disallows result list, `/search-results`, `/listing`, `/jobs/*?*`, `/public-api/` | Prohibited by the operator's own terms |
| **Indeed (DE)** | **X** | `robots.txt` disallows **`/jobs/DE/`** | Same |
| **LinkedIn** | **X** | `robots.txt` disallows `/jobs?runSearch*`, `/api/jobPostings/jobs*`; ToS prohibits automation | Same |
| **SmartRecruiters** | **X** | `200` **but** `api.smartrecruiters.com/robots.txt` → `Disallow: /` | **Works, and is still refused** — §3 requires respecting `robots.txt`. Needs an explicit owner decision if wanted |
| **Workday** | **D** | `POST /wday/cxs/{tenant}/{site}/jobs` verified `200`, but no official API, **2,000-result cap**, Akamai throttling, per-tenant discovery | High maintenance; the most brittle in the set |
| **JOIN** | **D + B** | Two-step HTML→id scrape verified; official `api.join.com/v2/jobs` is Advanced/Enterprise only; `sitemap-jobs-index.xml` → `403` | Two-step scrape plus redirect quirk |
| **Jooble** | **X** | `403` with a Cloudflare interstitial ("Just a moment…") | Defeats non-browser clients; needs a key anyway |
| **Adzuna** | **B** | `401` without credentials → endpoint real; developer portal live | **Genuinely good**, but needs a **free registration** the owner must make. Recommend only if Q1 approves |
| **Remotive / Jobicy / Himalayas** | A/C | All `200` | **Not DACH sources** (Remotive reported `candidate_required_location: "Worldwide"`). Himalayas' `expiryDate` is a useful *shape* precedent only |
| **d.vinci, onlyfy/Prescreen, Umantis, Recruitee, SuccessFactors** | B/C | **documented, not called** — no live tenant found; Recruitee becomes token-gated 2027-02-10; Umantis is per-customer SQL+XSLT | Unverifiable today and/or too bespoke to justify |

ADR 0008 §4 governs the rejections: *"Do not build unreliable scraping workarounds that
break silently or violate terms."* A `robots.txt` `Disallow` on the exact path a connector
needs is not a grey area.

---

## 3. Recommendation

**Build three connectors plus one optional, and no HTML scraper.**

| # | Source | Why it earns its place | Owner must supply |
|---|---|---|---|
| 1 | **softgarden** | Official schema.org DataFeed, crawler-friendly, Germany-first, whole corpus, $0 | nothing |
| 2 | **Personio** | Official XML, Germany/Austria/Switzerland SME coverage nothing else reaches | nothing (per-employer subdomain) |
| 3 | **ATS family: Lever + Greenhouse + Ashby** | Public + documented, carry `country`/location + dates, per-employer precision | employer slugs (Q3) |
| 4 | **Adzuna** *(optional)* | Adds real **keyword search** + salary data | **free `app_id`/`app_key` registration** |
| 5 | **Arbeitnow** *(optional)* | Verified `200`, no auth, ~5,700 postings enumerable | nothing |

**Explicitly not built:** Bundesagentur für Arbeit (key refused), StepStone, Indeed,
LinkedIn, **SmartRecruiters** (robots refusal), Workday, JOIN, Jooble, and **any HTML
scraper**. ADR 0008 §3's scraping allowance is therefore **not exercised** — the
structured sources above suffice for a DACH-first Phase 4, which is what §2 and §4 prefer.

**Decisions only the owner can make:**

- **Q1.** The ATS family: is **SmartRecruiters excluded** (my recommendation, on its
  `robots.txt`) or included deliberately? And is a **free Adzuna registration** acceptable?
- **Q2.** Is a **BA partner application** worth pursuing, or is softgarden + Personio + ATS
  coverage sufficient for DACH? This is the largest coverage question.
- **Q3.** For the ATS family, does the owner have **target employers** to configure now, or
  should the connector ship with a sample list and no committed slugs?

**Cost: $0.00.** Nothing here requires payment; no `--live` authorisation is sought.

---

## 4. What this means for the `Job` model

The verified payloads disagree more than one might hope, and **the disagreements are the
design input**:

- **Location is the hard part.** Lever gives a clean `country`; Ashby gives `location` +
  `isRemote`; Personio gives `office`; Greenhouse gives a display string; **Arbeitnow gives
  free text** (`"Munich HQ"`). One `country` field cannot be populated honestly from all of
  them — so the model must separate **what the source asserted** from **what we inferred**,
  exactly as ADR 0008's consequence requires: *"Every record preserves its source and
  distinguishes verified fields from inferred ones."*
- **Dates differ in kind**: epoch seconds (Arbeitnow), epoch milliseconds (Lever), ISO
  strings (Ashby, softgarden `datePosted`), and `createdAt` only (Personio).
- **Remote is sometimes explicit** (Ashby `isRemote`, Arbeitnow `remote`) and sometimes
  only implied by text.
- **Only Himalayas publishes an `expiryDate`.** No DACH source does. Expiry detection must
  therefore be **observed** — a posting vanishing from a re-enumerated source — not assumed
  from a field.
- **Descriptions are HTML** (softgarden, Ashby, Arbeitnow) or **absent from the feed**
  (Personio). The pipeline's existing `job_description.txt` contract needs an HTML→text step.

---

## 5. Historical probe output (2026-10-31)

The legacy probe contains an embedded credential and predates the redesign's per-endpoint policy checks. R26 tracks removal. Use the policy-first method in the [WP1 revalidation](#wp1-revalidation-2026-11-30) after the owner authorizes live verification.

Output recorded 2026-10-31:

```
source                           status      bytes  keys / note
BA Jobsuche token endpoint          403          1
BA Jobsuche jobs search             403          1
Adzuna DE search (no creds)         400       1996  <!DOCTYPE html> ...
Jooble (no key)                     403       5631  <title>Just a moment...</title>
Arbeitnow job board                 200    2423809  data, links, meta
Lever postings                      200      83523  list[10] of {id, text, categories, ...}
Greenhouse board                    200      11946  jobs, meta
SmartRecruiters postings            200       3558  offset, limit, totalFound, content
Ashby posting API                   200    2222687  jobs, apiVersion
Personio tenant XML                 200       7890  <workzag-jobs><position>
softgarden DataFeed                 200      31435  @context, @type, numberOfItems, dataFeedElement
Jobicy                              200      17859  apiVersion, jobCount, ...
Himalayas                           200      20277  totalCount, nextCursor, jobs
SmartRecruiters robots.txt          200         72  User-agent: * Disallow: /
softgarden robots.txt               200        193  # All robots allowed

JSON-LD availability on ATS job pages
Lever job page (control, expect >=1)      200  ld+json=1   JobPosting=1
Greenhouse job-boards page                200  ld+json=0   JobPosting=0
Greenhouse boards page                    200  ld+json=0   JobPosting=0
```

**The Lever row is a positive control.** It proves the extractor works, so the two
Greenhouse zeros mean JSON-LD is genuinely **absent** there — not that the probe is broken.
Without that control, "0 blocks" would be worthless evidence.

## WP1 revalidation (2026-11-30)

These verdicts are scoped to the documented product and exact endpoint checked. They guide the [proposed design](../DECISIONS/0033-job-search-design.md) and must be rechecked before activating any connector. Availability samples establish that a specific board returned the expected shape. Indexed examples and historical probe output establish a weaker kind of evidence. A regional gap in this small sample does not establish that the platform has no coverage.

Use an identified CV Tailor User-Agent with the project URL. Read the provider's integration documentation and terms, and fetch robots.txt on the exact request origin before calling each documented public path. Validate redirect destinations separately. Do not fetch a listing when policy, robots or required authorization is unresolved. Use short timeouts, small response and request budgets, serial pacing per host, and no retry on access refusals. Record the date, exact endpoint, status, schema, rate-limit headers where present and aggregate coverage observations. Keep credentials, advert bodies, candidate data and tracking links out of Git. These were manual research probes outside the automated suite. The legacy tool was not used.

### Direct employer sources and Arbeitnow (R2/R3)

**Verified 2026-11-30, Europe/Berlin.** Public, credential-free HTTPS GETs used `CVTailor/0.1 (public job-feed research; https://github.com/srdpsrknth/cv-tailor)`. Reviewed the official publication interfaces and terms, then checked `/robots.txt` on each exact request host before requesting payloads. Redirects were disabled and the documented Workable redirect destination was checked separately before fetching. Samples are public employer boards selected for the redesign's domains. Counts are feed entries at probe time and may include the same opening in multiple locations. DE and IE are sampled markets. The observations do not measure market-wide coverage.

#### R2 capabilities and recommendation

| Family | Official listing route, filter and data | Cost and published request limit | Terms and robots decision |
|---|---|---|---|
| **softgarden** | Keyless `https://{tenant}.career.softgarden.de/jobs.feed.json`, genuine schema.org DataFeed with JobPosting titles, descriptions, URLs and `datePosted`. Per-board snapshot, keyword, market, language and relevance local. Normalize country names such as Deutschland/Österreich/Schweiz to ISO. | No read charge or numeric request limit found. | **Retain.** The vendor-operated career page directly publishes the machine feed. The [softgarden commercial terms](https://softgarden.com/en/terms/) describe applicant access and employer responsibility for ad content. No broader reuse license inferred. [Merz robots](https://merz-aesthetics.career.softgarden.de/robots.txt), [EOS robots](https://bewerbungsprozess-deeos-solutions.career.softgarden.de/robots.txt) and [Labor 28 robots](https://labor28.career.softgarden.de/robots.txt) all returned 200 with wildcard `Allow: /`. |
| **Personio** | Employer-enabled keyless `https://{tenant}.jobs.personio.{de,com}/xml?language=en`. `language` chooses the representation where available and does not guarantee each posting's language. Other matching local. All three live samples had populated `jobDescriptions/jobDescription/value`, though the prior spike found a tenant without descriptions. Construct same-board `/job/{id}` for links and require compliant detail access only when a description is missing. `office` and `additionalOffices` are labels. | No read charge or numeric feed limit found. | **Retain.** [Documented employer-published XML](https://developer.personio.de/docs/retrieving-open-job-positions), [activation and language options](https://support.personio.de/hc/en-us/articles/207576365-Integrate-jobs-from-Personio-into-your-website-via-XML). [Terms](https://www.personio.com/terms/) are directed to customers. The [legal notice](https://www.personio.com/legal-notice/) retains website copyright, so retain employer attribution and avoid redistribution. [Staburo robots](https://staburo.jobs.personio.de/robots.txt), [Elgin Energy robots](https://elgin-energy.jobs.personio.com/robots.txt) and [Screen Ireland robots](https://screen-ireland.jobs.personio.com/robots.txt) all returned 200 and wildcard `Allow: /`. |
| **Lever** | Keyless `https://api.lever.co/v0/postings/{site}?mode=json` and the separate `api.eu.lever.co` instance. Published jobs only. `skip`/`limit` plus exact category filters such as location, team and commitment are documented. Do country and full text locally. `country`, `workplaceType`, hosted URL and description returned. Configured employer label is needed when feed omits company name. | No read charge or numeric GET request cap found. Robots requires a one-second crawl delay on both origins. Published 2 requests/s applies to application POSTs. | **Retain.** [Official postings docs](https://github.com/lever/postings-api) expressly permit third-party scraping of published postings and document the distinct publisher API. [Lever customer terms](https://www.lever.co/legal/terms-of-service). [Global robots](https://api.lever.co/robots.txt) and [EU robots](https://api.eu.lever.co/robots.txt) both returned 200 with wildcard allow and `Crawl-delay: 1`. |
| **Greenhouse** | Keyless `https://boards-api.greenhouse.io/v1/boards/{board}/jobs?content=true`. Single board list, no documented listed-jobs search filters. `content=true` supplies the HTML description, departments and offices. Live samples included `company_name`, `first_published`, `language` and `application_deadline`. Display locations can be city-only or multiple countries. | No read charge. Job Board docs mention throttling without a numeric GET cap. Harvest API limits concern a different API. | **Retain.** [Public GET documentation](https://docs.greenhouse.io/job-board.html) and [legal hub](https://www.greenhouse.com/legal). [API robots](https://boards-api.greenhouse.io/robots.txt) returned 200 with wildcard `Disallow: /embed/`. The jobs route is outside that prefix. |
| **Ashby** | Keyless documented `https://api.ashbyhq.com/posting-api/job-board/{board}`. Board snapshot, local matching, optional `includeCompensation=true` is projection. If re-enabled, exclude `isListed=false` and keep region/country and secondary locations. | No read charge or numeric listing GET cap found. | **Hold automatic fetching.** [Official public API docs](https://developers.ashbyhq.com/docs/public-job-posting-api) and [customer terms](https://www.ashbyhq.com/resources/terms) establish the context. [Exact API origin robots](https://api.ashbyhq.com/robots.txt) returned HTTP 401 on a GET and a confirming HEAD. This gives no usable policy under the fail-closed protocol. No posting GET attempted. Preserve existing config for recovery and distinguish robots unavailable from explicit robots refusal. |
| **Arbeitnow** | Keyless `https://www.arbeitnow.com/api/job-board-api?page=1`. Pagination and provider-documented `visa_sponsorship=true/false`. Remote is a payload field. Do keyword/country/workplace locally and keep ambiguous cities unknown. One page is 300 entries. The API response says hourly updates and `created_at` order. | Free for personal non-commercial use. Negotiate commercial use separately. `X-RateLimit-Limit: 50` observed on the listing GET, window unverified. No numeric public limit verified in [provider documentation](https://documenter.getpostman.com/view/18545278/UVJbJdKh). | **Retain for transient local personal use.** [Operator invites side-project API use and documents free access](https://www.arbeitnow.com/blog/job-board-api). The response requests a link back and incorporates site [terms §2](https://www.arbeitnow.com/terms), which specify personal non-commercial transitory viewing and restrict copying, publication, transfer and server mirroring. Avoid persisted source snapshots/republishing for this family pending clarification, and confirm terms cover any durable hand-off that copies a description. [Exact robots](https://www.arbeitnow.com/robots.txt) returned 200 and disallows `/*?__hstc`, which does not match the sampled path. |
| **Recruitee** | Keyless formatted XML `https://{tenant}.recruitee.com/api/feeds/offers.xml` with `<offers><offer>`. Full description and requirements, `country_code`, nested locations, remote/hybrid/on-site, `careers_url`, published and close timestamps. No documented filters/pagination on this public XML. Discard `mailbox_email`. Alternative raw XML `/api/offers.xml` is larger and shaped as `<hash><offers><offer>`. This employer feed differs from the partner XML schema. | No read charge or numeric XML request cap found. | **Add formatted XML.** [Official FAQ documents both URLs](https://support.recruitee.com/en/articles/8213076-faq-api). [Authentication notice](https://docs.recruitee.com/reference/authentication-1) explicitly exempts XML and the widget from the 2027-02-10 Careers JSON token deadline. [Tellent subscriber terms](https://tellent.com/terms) §2.9 describe Careers Site listings as public. Wildcard `Disallow: /v/` on [Arsipa robots](https://arsipa.recruitee.com/robots.txt) and [Distilled robots](https://distilled.recruitee.com/robots.txt), exact feed routes allowed. |
| **Teamtailor** | Keyless career-host `/jobs.rss`. Default 100 entries. Documented `offset` and `per_page` pagination only for this feed. Full description, ID, URL, publication date, `remoteStatus` and namespaced multiple locations with country names. Match locally. Employer `/v1/jobs` is a distinct token API and partner XML is a different integration. | No read charge or numeric RSS request cap found. Default 100 is a page size. | **Add RSS.** [Official RSS guide](https://support.teamtailor.com/en/articles/11171756-rss-feed-how-to-guide) explicitly describes sharing public listings with other systems. [Customer terms](https://www.teamtailor.com/en/terms-and-conditions/), [authenticated API docs](https://docs.teamtailor.com/), [partner channel docs](https://support.teamtailor.com/en/articles/7883983-integrate-your-job-board-with-teamtailor). [EIT RawMaterials robots](https://eitrawmaterialsgmbh.teamtailor.com/robots.txt) and [Direct Medics robots](https://directmedics.teamtailor.com/robots.txt) each return 200. Wildcard exclusions `/app/`, `/messages/`, `/messenger/`, `/facebook/tab/`, `/jobs/internal/` leave the RSS path open. |
| **Workable** | Keyless documented `https://www.workable.com/api/accounts/{subdomain}?details=true`. Both sampled boards returned a 302 to `https://apply.workable.com/api/v1/widget/accounts/{subdomain}?details=true`, which returned full public JSON `{name, description, jobs}`. `details` is projection, filter locally. The returned fields include `shortcode`, `published_on`, `telecommuting`, `locations[].countryCode`, and description. Group same shortcode across location duplicates. | No read charge or numeric public widget GET cap found. Employer private API requires token and is distinct. | **Add public widget via documented entry point.** [Official support names the public endpoints](https://help.workable.com/hc/en-us/articles/115012771647-Using-the-Workable-API-to-create-a-careers-page). [Customer terms](https://www.workable.com/terms) and [jobs.workable.com job-board terms](https://jobs.workable.com/terms) describe different surfaces. The supported public widget GET is the access basis. [Workable robots](https://www.workable.com/robots.txt) excludes `/user_password_resets`, `/admin`, `/auth/google`, `/j/`, leaving `/api/accounts/…` open. [Apply robots](https://apply.workable.com/robots.txt) has no disallowed path. Strictly validate both origins and the redirect template with the original tenant slug. |
| **JOIN** | Official `https://api.join.com/v3/jobs` uses Advanced/Enterprise employer admin token. Cursor, status and language filters documented for those accounts. No durable, provider-documented keyless employer listing interface found. | Customer plan rather than a free independent developer key. 600 requests/60 s and 100 requests/10 s per v3 token. | **Defer direct connector.** [Plan and access](https://join.com/en/features/integrations), [list API](https://docs.join.com/reference/listjobs), [limits](https://docs.join.com/reference/rate-limits), [candidate terms](https://join.com/en/candidate-terms), [company terms](https://join.com/en/terms). [API robots](https://api.join.com/robots.txt) returned 404. [Public site robots](https://join.com/robots.txt) returned 200 and wildcard `Disallow: /*/lp/`, but the public site is a separate host and its sitemap is not an employer listing API. No API payload call. The provider has direct public job links and Arbeitnow lists JOIN among its sources. |
| **SmartRecruiters** | Documented keyless `https://api.smartrecruiters.com/v1/companies/{companyIdentifier}/postings`. Docs specify offset/limit, keyword, country/region/city, department and language filtering. | No read charge stated. Generic SmartAPIs guidance says most credentialed endpoints allow up to 10 requests/s per credential. A cap specific to the keyless Posting API was unverified. | **Exclude direct connector.** [Posting docs](https://developers.smartrecruiters.com/docs/posting-api), [filtering](https://developers.smartrecruiters.com/docs/endpoints), [limits](https://developers.smartrecruiters.com/docs/rate-limiting) and [candidate terms](https://www.smartrecruiters.com/legal/terms-of-use/). [Exact API robots](https://api.smartrecruiters.com/robots.txt) returned 200, with wildcard `Disallow: /` and only LinkedInBot permitted under `/v1/companies/`. No listing payload probe. Arbeitnow explicitly lists SmartRecruiters as an upstream source. |
| **d.vinci** | Keyless supported `https://{tenant}.dvinci-hr.com/jobPublication/list.json?maxCacheAge=3600` on an admin-enabled public default portal. Official docs state the API has been publicly readable since ATS 2022.11. Filters include publication type, org unit, category, target group and location ID. `lang` translates metadata and does not filter posting language. Use the full feed for descriptions, ISO country under `jobOpening.locations`, and dates where provided. `fields=small` omits description sections. Ignore `responsibleUser`, form data, and application API URLs. | No read charge or numeric request limit found. Officially supports server-side cache age. | **Add for DACH.** [Job Publication API docs](https://static.dvinci-easy.com/files/d.vinci%20job-publication-api.html), [vendor integration description](https://www.dvinci.de/en/standard-schnittstelle/), [customer terms index](https://www.dvinci.de/infomaterialien/). [Prodinger robots](https://prodinger.dvinci-hr.com/robots.txt), [MVZ Uhlenbrock robots](https://mvz-uhlenbrock.dvinci-hr.com/robots.txt), [GMG robots](https://gmg.dvinci-hr.com/robots.txt) returned 200 with wildcard `Allow: /`. [Intermed robots](https://intermed-karriere.dvinci-hr.com/robots.txt) adds `Disallow: /p/Pathologen/`, outside the default list route. Restrict initial connector to explicitly configured public default portals. Some robots files list `intranet` paths, which the app must not enumerate. |

#### R3 sample coverage

List GETs below all returned HTTP 200 on sampled allowed hosts. Rows distinguished as job-page evidence were observed through the official operator-hosted career pages and are separate from connector coverage.

| Source | Germany / DACH | Ireland | Interpretation |
|---|---|---|---|
| softgarden | Merz Aesthetics 22, including Medical / Scientific Expert, Clinical Development and Biomedical Engineer in DE, Marketing Excellence Manager in AT and Trade Marketing Manager in CH. Labor 28 14 including Clinical Chemistry and Laboratory Medicine. EOS 42 including Junior HR Data Analyst. [Merz](https://merz-aesthetics.career.softgarden.de/jobs.feed.json), [Labor 28](https://labor28.career.softgarden.de/jobs.feed.json), [EOS](https://bewerbungsprozess-deeos-solutions.career.softgarden.de/jobs.feed.json). | No IE employer board verified. | Strong DACH health/life sciences and analytics starter coverage. Stable original and custom Merz origins each returned 22 entries, so use one board identity. |
| Personio | Staburo 3, including Clinical Statistics Data Scientist and Clinical Data Manager in Munich, both with full text. [Feed](https://staburo.jobs.personio.de/xml?language=en). | Screen Ireland 2, including Policy and Statistics Executive and Marketing and Communications Coordinator in Dublin. Elgin Energy 9, including Head of IT & Data in Dublin. [Feed](https://screen-ireland.jobs.personio.com/xml?language=en), [Elgin feed](https://elgin-energy.jobs.personio.com/xml?language=en). | Supports mixed regional boards with offices and descriptions. Rights/locality must not come from the `.de` or `.com` domain. |
| Lever | EU Lovehoney Group 28 including Sales Data Analyst and Director Performance Marketing in Berlin with DE country and hybrid. EU Sport Alliance 5 including Marketing Technology & Automation in Germany. [Lovehoney](https://api.eu.lever.co/v0/postings/lovehoneygroup?mode=json&limit=100), [Sport Alliance](https://api.eu.lever.co/v0/postings/sportalliance?mode=json&limit=100). | Global WEP Clinical 22 with Clinical Packaging Lead in Dublin and Medical Director remote from IE. [Feed](https://api.lever.co/v0/postings/wepclinical?mode=json&limit=100). | Distinguish hosting region from job country in source selection. |
| Greenhouse | AutoScout24 33 including Senior Analytics Engineer in Berlin/Munich and Principal Data Scientist in Munich. NLC Ventures 6 including Medical Robotics in Maastricht, supporting the wider EU. [AutoScout24](https://boards-api.greenhouse.io/v1/boards/autoscout24/jobs?content=true), [NLC](https://boards-api.greenhouse.io/v1/boards/nlcventures/jobs?content=true). | BearingPoint Ireland 11 including Head of Data Analytics and AI in Dublin. Verve 39 including Dublin Data Engineering Manager, Senior/Staff Data Scientist, and Dublin/London Data Insights and Analytics. [BearingPoint](https://boards-api.greenhouse.io/v1/boards/bearingpoint/jobs?content=true), [Verve](https://boards-api.greenhouse.io/v1/boards/verve/jobs?content=true). | Good analytics breadth across both markets. Use structured offices as supporting evidence when consistent with explicit posting locations. |
| Ashby | The official n8n Sales Data Analyst posting lists Germany and Ireland for one regional role. [Job page](https://jobs.ashbyhq.com/n8n/62309aac-598b-4cb0-bc1b-e0dad9cda130). | Same n8n example, plus Dublin among locations in an emagine Compensation and Data Analytics Specialist posting. [Job page](https://jobs.ashbyhq.com/emagine/5e291262-e14a-4986-b102-cdb97708f96f/). | Job-page evidence only. No listing probe due to API robots HTTP 401. |
| Arbeitnow | Page 1 returned 300 jobs with 38 Berlin and 5 Munich labels. Examples include Principal Data & AI Engineer in Munich, Senior Data Scientist and Performance Marketing Manager in Berlin. Separate public site examples include DocCheck Medical Data Analyst (Cologne) and Limebit Healthcare & Life Science Data Scientist (Berlin). [Feed](https://www.arbeitnow.com/api/job-board-api?page=1), [DocCheck](https://www.arbeitnow.com/jobs/companies/doccheck-ag/medical-data-analyst-koln-317829), [Limebit](https://www.arbeitnow.com/jobs/companies/limebit-gmbh/data-scientist-machine-learning-engineer-healthcare-life-science-berlin-309913/). | No Dublin or Ireland location string on page 1. UK, French and other roles were present, so the feed cannot imply DE. | Discovery supplement, with no demonstrated Irish reach. |
| Recruitee | Arsipa 132 including Senior Data Engineer in Berlin, with `country_code=DE` and full description. [Formatted feed](https://arsipa.recruitee.com/api/feeds/offers.xml). | Distilled 9, seven with IE country, including a Dublin Senior Product Manager and Head of Automotive Content and Communications. A [public AdOps and Programmatic Strategy posting](https://distilled.recruitee.com/o/advertising-operations-adops-programmatic-strategy-manager) appeared in search results but was absent from the live feed. [Formatted feed](https://distilled.recruitee.com/api/feeds/offers.xml). | Strong direct structure. Irish coverage verified for this employer but no close analytics-title match in the sampled live snapshot. Prefer current feed results for catalog decisions. |
| Teamtailor | EIT RawMaterials 4, including Senior Data Analyst across Belgium, Berlin and Düsseldorf with structured country. [RSS](https://eitrawmaterialsgmbh.teamtailor.com/jobs.rss). | Direct Medics 100 items on each of offsets 0 and 100. Included Dublin/Cork/Galway doctor listings and Neurology Registrar in Cork, with Ireland country field. [Page 1](https://directmedics.teamtailor.com/jobs.rss?offset=0&per_page=100), [page 2](https://directmedics.teamtailor.com/jobs.rss?offset=100&per_page=100). | Strong coverage in DE analytics and IE healthcare. Track complete pagination for expiry, and discard defensive duplicate items. |
| Workable | Seeq 30 incl. Senior Analytics Engineer EMEA with DE and IE copies. Digital health Hilo by Aktiia 6 variants of Performance Marketing Manager, including DE and IE besides CH. [Seeq public job](https://apply.workable.com/seeq/j/F4EA21F6D3), [Hilo public board](https://apply.workable.com/hilobyaktiia/). | Both examples explicitly included IE structured location codes alongside DE. | Strong incremental marketing/analytics overlap across DE and IE, with health industry evidence. Preserve the union of eligible countries when deduplicating. |
| JOIN | Limebit Data Scientist/Machine Learning Engineer in Healthcare & Life Science and Diamontech Data Scientist in MedTech, both Berlin. [Limebit](https://join.com/companies/limebit/16988715-data-scientist-machine-learning-engineer-m-w-d-oder-healthcare-und-life-science), [Diamontech](https://join.com/companies/diamontechde/16972206-data-scientist-m-f-x). | Angelcare Careworker in Dublin. [Job page](https://join.com/companies/angelcareglobalsite/16969657-careworker). | Public job-page evidence only. No sanctioned keyless connector confirmed. |
| SmartRecruiters | LGC Clinical Diagnostics publishes a Berlin operation on its career site. [LGC board](https://careers.smartrecruiters.com/LGCGroup/lgc_clinical-diagnostics_en). | Same official board lists Ballina, Ireland. | Career-board locations only, no current matching listing or automated feed evidence. |
| d.vinci | Prodinger 26 included Business Intelligence / Finance Data Analyst and Finance Analytics in Coburg. Intermed 22, MVZ Uhlenbrock 29 and GMG 14 gave diagnostics and healthcare board coverage. [Prodinger](https://prodinger.dvinci-hr.com/jobPublication/list.json?maxCacheAge=3600), [Intermed](https://intermed-karriere.dvinci-hr.com/jobPublication/list.json?maxCacheAge=3600), [MVZ](https://mvz-uhlenbrock.dvinci-hr.com/de/jobs), [GMG](https://gmg.dvinci-hr.com/de/jobs). | No IE portal verified. | Both full probes returned description fields. This is a DACH addition, with structured ISO codes when supplied. |

#### Source behavior for the ADR

Carry over ADR 0008's preference for official listings and feeds. Implement Recruitee formatted XML, Teamtailor RSS, Workable public widget, and d.vinci public default portal as opt-in tenant families. URLs come from typed templates and validated tenant/board values, with runtime robots checks per actual HTTPS origin including the Workable redirect. Preserve each configured source's identity and rate/pacing state even when filtering or deduplicating. Fetch whole authorized snapshots only as far as the global budget allows and never expire unseen postings from truncated, denied or failed fetches. Treat a full snapshot as a stronger signal than a filtered/paginated partial one. Do not copy numeric limits from authenticated APIs to public feeds. Apply conservative per-host pacing, response caps, backoff honoring Retry-After, and bounded cache policy. Public documentation supports access to the named interfaces. It does not establish permission to republish job descriptions or redistribute downloaded data.

The samples confirm country normalization is field- and job-specific. Translate explicit country names and standard codes, preserve all explicitly advertised locations, infer only from corroborated city/location evidence where allowed by R9, and avoid using hosting domains or headquarters as a country decision. Do not infer the contents' language purely from the site locale, particularly for Personio. Decode and sanitize source descriptions locally, retain established board links and provenance, and do not ingest unrelated contact/application fields.

Other candidates considered: [onlyfy/XING employer REST API](https://help.xing.com/hc/de/articles/31499284314653-R-W-REST-API-einrichten) requires a customer key and [XING job import](https://help.xing.com/hc/de/articles/31499332702877-Wie-werden-Stellenanzeigen-auf-dem-XING-Stellenmarkt-importiert) is a publication integration. [BambooHR job summaries](https://documentation.bamboohr.com/reference/get-job-summaries) are an authenticated ATS surface. No official durable public feed was verified for these families, so neither merits an adapter on this evidence.

The live probes were one-off research commands. No paid calls, credentials, private candidate records, or network tests were used. The existing probe tool was not executed.

#### Deterministic reference for the discovery pilot

Baseline is the allowed public ATS/feed snapshots above, screened locally against the synthetic queries before the paid pilot. These are counts of distinct on-target openings by title and advertised market, deduplicating the same URL or Workable shortcode across location variants. Adjacent results are recorded so the pilot comparison can distinguish novel openings from a broader reading of the query.

| Synthetic query | Direct matches | Closest adjacent results in the sampled feeds |
|---|---|---|
| Clinical data manager, Germany | **1**. Staburo, Clinical Data Manager, Munich. [Posting](https://staburo.jobs.personio.de/job/980377). | Staburo, Clinical Statistics Data Scientist, Munich. [Posting](https://staburo.jobs.personio.de/job/765770). |
| Medtech quality, Ireland | **0** title/industry matches. | WEP Clinical, Senior Quality Assurance Associate & DRP, Dublin. Clinical services and pharmaceutical distribution QA is adjacent to medical-device quality. [Posting](https://jobs.lever.co/wepclinical/86ffc608-468b-43c5-aa5e-64d15d3e3d88). |
| Analytics engineer, Germany | **2**. AutoScout24, Senior Analytics Engineer, Berlin/Munich. Seeq, Senior Analytics Engineer EMEA, advertised in Germany among other markets. [AutoScout24](https://job-boards.greenhouse.io/autoscout24/jobs/8202620003), [Seeq](https://apply.workable.com/seeq/j/F4EA21F6D3). | Prodinger, Business Intelligence / Finance Data Analyst, Coburg. [Posting](https://prodinger.dvinci-hr.com/de/jobs/20460/business-intelligence-finance-data-analyst-mwd). |
| Marketing data analyst, Ireland | **0** title/domain matches. | Hilo by Aktiia, Performance Marketing Manager – Paid Social, advertised in Ireland among other countries. Verve, Senior/Staff Data Scientist in Dublin at an advertising technology company. [Hilo](https://apply.workable.com/j/B6545077F1), [Verve](https://job-boards.greenhouse.io/verve/jobs/8622149002). |

These counts describe the selected snapshots and the inspected Arbeitnow/Teamtailor pages only. A pilot URL absent from the sample is incremental to this reference set. Verify it is live, directly links to the opening, fulfills the target role and market, and is distinct by employer/title/location before treating it as incremental discovery.

### R2 Workday spike (2026-11-30)

**Verdict.** Ship employer career-site link cards and use approved aggregators for searchable coverage. Keep the optional direct listing connector disabled with an empty allowlist. No checked site has documented authorization covering CXS automation and reuse. The ADR exception can admit a reviewed, explicitly authorized employer site in the future. A profile opt-in is a separate choice and does not confer permission.

#### Exact host and path checks

At 20:23 UTC a single HTTPS GET of each listed robots file returned HTTP 200 `text/plain` with `Server: cloudflare`. The requests used the honest UA `CVTailorResearch/1.0 (public job-source compliance research)`, no supplied credentials, no cookie jar and no followed redirects. The table records the complete wildcard allow/disallow paths from each response. The sites in the Allow column also had a published sitemap at each corresponding `/<site>/siteMap.xml`. These declarations describe paths and do not determine whether a named site is intended for external applicants.

| Tenant robots | Explicit site allows | Explicit disallows | Exact CXS list path assessed |
| --- | --- | --- | --- |
| [IQVIA](https://iqvia.wd1.myworkdayjobs.com/robots.txt) | `/IQVIA/` | `/refreshFacet/` | `/wday/cxs/iqvia/IQVIA/jobs` |
| [Abbott](https://abbott.wd5.myworkdayjobs.com/robots.txt) | `/abbottcareers/`, `/eQuest/`, `/Agency/`, `/abbottcareers2/` | `/nonpublic/`, `/refreshFacet/` | `/wday/cxs/abbott/abbottcareers/jobs` |
| [Novartis](https://novartis.wd3.myworkdayjobs.com/robots.txt) | `/Novartis_Careers/`, `/SwissRAVSwitzerlandCareerSite/`, `/Internal_Careers_for_Acquired_Entities/` | `/refreshFacet/` | `/wday/cxs/novartis/Novartis_Careers/jobs` |
| [Roche](https://roche.wd3.myworkdayjobs.com/robots.txt) | `/roche-ext/`, `/ROG-A2O-GENE/`, `/mysugr-ext/` | `/rog_conf/`, `/refreshFacet/` | `/wday/cxs/roche/mysugr-ext/jobs` and `/wday/cxs/roche/roche-ext/jobs` |
| [Medtronic](https://medtronic.wd1.myworkdayjobs.com/robots.txt) | `/MedtronicCareers/` | `/RedeploymentMedtronicCareers/`, `/refreshFacet/` | `/wday/cxs/medtronic/MedtronicCareers/jobs` |
| [Workday](https://workday.wd5.myworkdayjobs.com/robots.txt) | `/Workday/`, `/Workday_Early_Career/`, `/Workday_Executive_Site/`, `/Workday_Jobs/` | `/refreshFacet/` | `/wday/cxs/workday/Workday/jobs` |

All six wildcard groups leave the CXS listing path unmatched. RFC 9309 §2.2.2 allows an unmatched path under the robots protocol, and its introduction distinguishes crawler preferences from access authorization. The explicit UI allows do not cover CXS. The terms gate stopped the probe before a CXS request or sitemap crawl. [RFC 9309](https://www.rfc-editor.org/rfc/rfc9309.html#section-2.2.2)

#### Terms and permission

- Workday Online Terms, last updated 2026-08-13, cover its defined Sites, including associated or directly referencing pages and defined Workday APIs. Main §2 prohibits automated extraction and apps interacting with the Sites without prior written consent. Supplemental §4 requires a separate authorization agreement for Workday APIs in scope. Workday's contract AUP prohibits unauthorized scraping on products covered by an agreement or order form referencing it. The exact applicability to each customer tenant and the classification of CXS under the API terms are unverified. These policies provide no public authorization for CV Tailor. [Workday Online Terms](https://www.workday.com/en-us/legal/site-terms.html), [Workday Acceptable Use Policy](https://www.workday.com/content/dam/web/en-us/documents/legal/acceptable-use-policy.pdf)
- **IQVIA.** Corporate Terms of Use describe personal/noncommercial site use and restrict copying and reuse beyond their stated license. The IQVIA careers sitemap advertises a terms link. No applicable authorization was found for CXS at the IQVIA tenant. [IQVIA terms](https://www.iqvia.com/about-us/terms-of-use), [IQVIA career sitemap](https://jobs.iqvia.com/en/sitemap)
- **Abbott.** Abbott's global candidate privacy statement governs recruitment data, and the corporate online terms are separate. Abbott's careers page links the Workday candidate portal. No applicable authorization was found for CXS at the Abbott tenant. [Candidate privacy statement](https://www.abbott.com/en-us/privacy-policy/candidates/global), [Abbott online terms](https://www.abbott.com/en-us/online-terms-and-conditions), [Abbott Careers](https://www.jobs.abbott/us/en)
- **Novartis.** Its corporate site terms restrict reuse and link scope for the site they cover. Its candidate privacy notice describes recruitment processing. Neither establishes CXS authorization at the Novartis tenant. [Novartis site terms](https://www.novartis.com/terms-use), [candidate privacy notice](https://www.novartis.com/sites/novartis_com/files/novartis-candidate-data-privacy-policy.pdf)
- **Roche/mySugr.** Roche's career privacy notice names Workday and Phenom as recruiting systems. The corporate legal statement relates to the particular corporate website. No applicable authorization was found for CXS at the Roche tenant. [Roche career privacy notice](https://careers.roche.com/global/en/privacy-notice), [Roche legal statement](https://www.roche.com/legal-statement)
- **Medtronic.** Its Irish website terms explicitly apply to that website and direct visitors to review terms of its other sites. Its applicant privacy notice describes recruiting data use, and its Irish careers page links the CXS-backed candidate portal. No applicable authorization was found for CXS at the Medtronic tenant. [Medtronic Ireland terms](https://www.medtronic.com/en-ie/terms-of-use.html), [applicant privacy notice](https://www.medtronic.com/content/dam/medtronic-wide/public/united-states/employee-support-services/careers/medtronic-job-applicant-privacy-notice.pdf), [Irish careers page](https://www.medtronic.com/en-ie/our-company/careers/engineering.html)

#### Link cards and market evidence

Store the exact published external career homepage, selected by an employer link or sourced from verified tenant metadata. The observed Workday-style card pattern is `https://<tenant>.wd<N>.myworkdayjobs.com/<site>`, optionally with a locale before the site. Public postings can appear as `/<site>/job/<slug>` or `/<locale>/<site>/job/<place>/<slug>`. Preserve the configured host and site case. A location segment and language prefix can be absent, and a locale is not evidence of job country or language. Official employer fronts can be used as link-card destinations too. Treat a card as a plain user-opened external link with no fetch, preview/prefetch, index, expiry or implied result counts. The Workday training material distinguishes internal and external sites. Use only a verified external career homepage for catalogue entries. [Workday Recruiting Source Tracking](https://doc.workday.com/admin-guide/en-us/human-capital-management/recruiting/candidates/prospect-and-candidate-management/hrr1563791964541.html), [Workday career sites](https://doc.workday.com/workday-education/en-us/course-manuals/recruiting-for-administrators/career-sites.html), [Medtronic official external board](https://medtronic.wd1.myworkdayjobs.com/MedtronicCareers)

- **DE:** Public search samples for IQVIA Frankfurt healthcare analytics, Abbott Germany data analyst and Medtronic Germany data integration surfaced employer-hosted postings for all three. The IQVIA result was recently indexed. The Abbott and Medtronic examples are older evidence of advertised role and geography, with live availability unverified. [IQVIA Frankfurt analytics and consulting](https://iqvia.wd1.myworkdayjobs.com/iqvia/job/Frankfurt-Hesse-Germany/Engagement-Manager---Analytics---Consulting--Healthcare---Life-Sciences_R1570206-3), [Abbott Wiesbaden process analytics](https://abbott.wd5.myworkdayjobs.com/en-US/abbottcareers/job/Data-Analyst--m-f-d--Process-Excellence_31155196), [Medtronic Munich data integration](https://medtronic.wd1.myworkdayjobs.com/en-US/MedtronicCareers/job/Senior-Data-Integration-Lead--m-f-d-_R61466-1)
- **IE:** Public search samples for Dublin CRO analytics, Dublin life-science data roles and Galway medtech engineering surfaced recently indexed IQVIA, Novartis and Medtronic postings. An Abbott Donegal data-engineering posting is older coverage evidence. Locations are from the posting text, including examples without a location URL segment. [IQVIA Dublin real-world evidence analytics](https://iqvia.wd1.myworkdayjobs.com/en-US/iqvia/job/Dublin-Ireland/Senior-Data-Scientist--Epidemiology---RWE-Analytics---FSP_R1573054), [Novartis Dublin applied AI](https://novartis.wd3.myworkdayjobs.com/en-US/Novartis_Careers/job/Dublin-NOCC/Associate-Director--Applied-AI--FDE-_REQ-10092902-1), [Medtronic Galway MLOps](https://medtronic.wd1.myworkdayjobs.com/en-US/MedtronicCareers/job/Senior-Platform-Engineer---ML-Ops_R76077-2), [Abbott Donegal data engineering](https://abbott.wd5.myworkdayjobs.com/abbottcareers/job/Ireland---Donegal-Town/Senior-Data-Engineer_31160241-1)

These are indexed examples of relevant postings, without live connector counts, completeness, availability or aggregator-specific verification. Workday documents employer-configured third-party board/aggregator integrations that send postings to the vendor and can link candidates back to Workday. That is a supported coverage route; actual coverage still depends on each approved aggregator and its own terms. Official employer-administered Get Job Posting, Core Connector and RaaS are distinct from CXS. [Workday career sites](https://doc.workday.com/workday-education/en-us/course-manuals/recruiting-for-administrators/career-sites.html), [Workday job-posting setup](https://doc.workday.com/admin-guide/en-us/human-capital-management/recruiting/job-postings/ayo1575554886570.html)

#### CXS interface, cap and throttle evidence

The earlier repository research records a successful 200 for `POST /wday/cxs/{tenant}/{site}/jobs`. An independent investigator directly measured the same route on Workday's own board on 2026-10-23, with JSON `appliedFacets`, `limit`, `offset` and `searchText`, list fields `total`, `jobPostings` and `facets`, and no login in the illustrated request. The list carries IDs/URLs or relative paths, short location text and relative dates. Country, absolute dates and descriptions may require a separately permitted detail GET under the CXS site prefix. Workday's official career-guide description corroborates the difference between listing and detail fields. A current CXS status, response contract, authentication requirement and endpoint pricing were not verified for these tenants. There was no spend in this spike. [Earlier repository research](#22-considered-and-rejected), [Firsthand request measurements, Adderley Data](https://dev.to/adderleydata/the-workday-job-board-api-measured-20-a-page-a-2000-cap-and-an-offset-that-loops-24hb), [Workday career sites](https://doc.workday.com/workday-education/en-us/course-manuals/recruiting-for-administrators/career-sites.html)

- **Reported cap.** The 2026-10-23 independent observations report 20 per page and first-page totals that may become zero on later pages, with repeated results past the end on one board. An earlier 2026-09-24 measurement reports a first-page total of 2,000 and facet counts summing to 2,616 on an unnamed board. The report also shows some facet counts can overlap, so the sum alone cannot establish 2,616 unique listings. Treat 2,000 as a truncation signal from historical evidence, with no universal limit or current tenant cap established. Keep a client stop budget and detect repeated pages, incomplete coverage and uncertain totals. Do not treat capped, filtered, throttled or incomplete runs as expiry evidence. [Firsthand paging and cap observations](https://dev.to/adderleydata/the-workday-job-board-api-measured-20-a-page-a-2000-cap-and-an-offset-that-loops-24hb#the-2000-cap-and-reading-past-it)
- **Unknown throttle.** The 2026-11-30 robots responses identify Cloudflare. They do not measure CXS policy or rule out another intermediary. The earlier repository's Akamai-throttling characterization is unverified for the sampled hosts and should not be carried forward as a current fact. The independent researcher reports one 2026-10-01 Workday run of 381 successful requests with no retries, which cannot establish a permissible or universal cadence. Workday publishes throttling for WWS SOAP, RaaS and Workday REST, with no CXS-specific limit in the guide. No load or throttling probe was performed. [Workday Web Service limits](https://doc.workday.com/admin-guide/en-us/manage-workday/tenant-configuration/it-administrator-resources/limitations-and-availability/dan1370797408285.html), [Firsthand run measurements](https://dev.to/adderleydata/the-workday-job-board-api-measured-20-a-page-a-2000-cap-and-an-offset-that-loops-24hb#what-a-whole-board-costs)

#### Future opt-in activation

Require a dated reviewed record for exact origin, tenant, external site, methods and paths, covering both platform and employer authorization plus retention/reuse. Keep the registry empty by default, add a global disable and a per-source disable, and require opt-in independent of the reviewed record. Recheck robots for the exact target and after redirect decisions. Any missing, changed or conflicting permission, robots refusal, auth/challenge response, or unsupported redirect keeps the site at link-card mode. Review any separately requested posting-detail fetch under its own applicable terms and path. When authorized, stay below recorded service limits with a single in-flight request per origin, caching where permitted, a finite request budget, and Retry-After/cooldown for throttling. Stop on persistent failures and publish partial coverage; never infer expiry from an incomplete result. A future low-volume probe can check list fields, one scoped DE/IE search, bounded paging and any allowed response headers. Fixing an undocumented cap by materializing the entire board is outside this spike.

### Aggregators and public employment services (R2)

Checked 2026-11-30. An official API's authentication documentation and its exact request host's crawler policy are separate checks. Public search index examples below show breadth of the consumer listings only. They do not measure API recall, freshness, employer-link quality, or incremental coverage over ATS feeds.

| Family | Terms, access, filters and quota | Exact robots and WP4 verdict |
|---|---|---|
| Adzuna | Its [API terms](https://developer.adzuna.com/docs/terms_of_service) expressly allow personal job search. The key is free for evaluation, with exact limits shown in the account. Published ads require linked Adzuna attribution of at least 116 × 23 px per listing. The [OpenAPI document](https://developer.adzuna.com/swagger/spec/test2.json) lists DE, AT and CH, and omits IE. Search uses country, location, keywords/phrases, freshness, category, employment and salary filters, with paging. The API returns a description snippet and a provider redirect URL. | [API robots](https://api.adzuna.com/robots.txt) returned 200 with a wildcard disallow for the entire host to the CV Tailor research user-agent. The German public-site robots request returned 403. **Hold.** No search endpoint request, account registration, or consumer-site probe. Recheck if the API host rules change. |
| Jooble | The [DE portal](https://de.jooble.org/api/about) and [IE portal](https://ie.jooble.org/api/about) offer the API to website operators and ask for registration contact details and a website. [API help](https://help.jooble.org/en/support/solutions/articles/60000922689-how-to-connect-to-the-jooble-rest-api) refers to API Terms of Use. The [DE](https://de.jooble.org/info/terms) and [IE](https://ie.jooble.org/info/terms) site terms do not establish the terms for retaining API results in a private desktop app. [REST documentation](https://help.jooble.org/en/support/solutions/articles/60001448238) specifies one key per country, 100 requests per UTC day per key on the free tier, and 429 at quota. POST sends keyword and location plus optional radius, salary, company-only mode and pagination. Results include a Jooble URL, snippet and last update. | [DE robots](https://de.jooble.org/robots.txt) and [IE robots](https://ie.jooble.org/robots.txt) returned 200. The wildcard group blocks the separate employer API path and leaves the documented search API path open. **Defer implementation.** The owner chose to wait for the applicable API terms and regional keys. Verify personal use, attribution, snippet caching and shortlist storage under those terms. Credentials must come from the owner through local configuration. Redact the entire credential-bearing path from diagnostics and decline redirects on API requests. No authenticated call was made. |
| Careerjet | The [publisher API](https://www.careerjet.ie/partners/api/) has DE and IE locales, a publisher-site key, filtering by keyword, location, contract and work hours, and a documented maximum of 10 pages. It requires the triggering user's IP and user agent. The [API terms](https://www.careerjet.si/partners/api/terms-and-conditions) require registered static egress and describe a referral integration. | [API robots](https://search.api.careerjet.net/robots.txt) returned 200 with a wildcard disallow for the entire host. **Exclude.** No API call was made. |
| Bundesagentur für Arbeit and EURES | Bundesagentur's partner application is outside scope. The [EU's EURES overview](https://eures.europa.eu/index_en) provides jobseeker access. This review found no generally available integration terms for a jobseeker listing API that fit CV Tailor's use. | Keep these as manual destinations. The application uses no consumer-site or undocumented endpoints for automated discovery. |

Indexed public Jooble samples showed clinical sample and data operations in [Germany](https://de.jooble.org/stellenangebote-clinical/Deutschland) and clinical informatics in [Dublin](https://ie.jooble.org/jobs-clinical-informatics/Dublin). German [analytics engineering](https://de.jooble.org/jdp/-1173916287412376025/Analytics-Engineer-%2B-All-Genders-Berlin) and [marketing analytics](https://de.jooble.org/stellenangebote-call-center-data-analyst/Berlin) also appeared. Irish [analytics engineering](https://ie.jooble.org/jobs-data-analytics-engineer/Ireland) and [marketing analytics](https://ie.jooble.org/jobs-marketing-data-analyst/Ireland) also surfaced, alongside unrelated matches. No authenticated Adzuna or Jooble search coverage was measured. Use the same synthetic queries (clinical data manager, medtech quality, analytics engineer, marketing data analyst) in each permitted region for a future credentialed check. Record provider page depth, unique relevant jobs, direct employer links and overlap with ATS results. Do not retain response bodies from a live probe in Git.

### OpenRouter discovery economics (R2, R24)

Checked 2026-11-30 from official documentation. The former web plugin and model suffix are [deprecated](https://openrouter.ai/docs/guides/features/plugins/overview). The beta [web-search server tool](https://openrouter.ai/docs/guides/features/server-tools/web-search) exposes titles, URLs and snippets to the model. The model may skip the search and may synthesize a mistaken citation. A returned URL is a lead. Treat a job as verified only after the importer can confirm it from the posting under that destination's terms and robots policy. The search provider receives the query. Use generic role and market terms in any pilot.

[Published tool prices](https://openrouter.ai/tool/web-search/) are USD 0.001 per Parallel fast request, USD 0.005 per Parallel basic or Perplexity request, and USD 0.007 per Exa fast or auto request for up to ten results, plus standard model tokens. An illustrative [Gemini 2.5 Flash Lite](https://openrouter.ai/google/gemini-2.5-flash-lite) request billed at 3,000 input and 500 output tokens adds USD 0.00050 at the listed standard rates. One Parallel fast search with that usage costs about USD 0.00150, one Exa fast search about USD 0.00750. These estimates depend on billed context and routing. A four-request Parallel fast pilot is about USD 0.006 at those assumptions, before any taxes or credit purchase fees. The owner subsequently authorized a one-time live check on the workload.

#### Live discovery pilot (2026-11-30)

The pilot ran four serial Chat Completions requests using Gemini 2.5 Flash Lite on Google AI Studio and the Parallel fast engine. Each request allowed one tool call, five results, 400 characters per result and 500 output tokens, with provider fallback disabled and token rates limited to the prices above. We checked current model pricing and the [key's spending status](https://openrouter.ai/docs/api/api-reference/api-keys/get-current-api-key) before the pilot. Only generic role and market terms were sent. Parallel fast has [no published language list](https://openrouter.ai/docs/guides/features/server-tools/web-search#parallel), and OpenRouter search is currently unavailable through its EU endpoint. The pilot used the global endpoint.

| Query | Model input tokens | Model output tokens | Citations | OpenRouter-reported USD |
|---|---:|---:|---:|---:|
| Clinical data manager, Germany | 7,852 | 267 | 5 | 0.0018920 |
| Medtech quality engineer, Ireland | 7,321 | 233 | 5 | 0.0018253 |
| Analytics engineer, Germany | 7,511 | 256 | 5 | 0.0018535 |
| Marketing data analyst, Ireland | 6,036 | 229 | 5 | 0.0016952 |
| **Total** | **28,720** | **985** | **20** | **0.0072660** |

Median cost was about USD 0.00184 per query. Search accounted for about 55% of the bill at the published USD 0.001 per call. The USD 0.006 example underestimated input because model usage includes provider context and the tool loop. The approved USD 0.02 limit covered all four requests. These are pilot charges, not authorization for future calls. Raw responses remain outside Git. Optional shortlist enrichment in R24 uses no web search.

#### Posting verification

Compare the three synthesized links per request with their citation annotations and with the deterministic reference above. An individual posting counts only when the employer or recruiting firm shows an open listing and the role and location match the query. Deduplicate by requisition. Any gain is relative to the sampled ATS boards and does not estimate gain over all deterministic sources.

- **Clinical data manager, Germany.** Staburo matched and was already in the baseline. Oxford’s matching listing returned 404 during verification. AbbVie’s open SDTM programming role was adjacent. [Staburo](https://staburo.jobs.personio.de/job/980377), [Oxford](https://www.oxfordcorp.com/en/jobs/a1XVO00000ijBsP2AU), [AbbVie](https://careers.abbvie.com/de/job/manager-clinical-data-and-reporting-standards-sdtm-programming-all-genders-fulltime-regular-in-ludwigshafen-rp-jid-35988)
- **Medtech quality engineer, Ireland.** BD in Limerick and Stryker in Cork were open matches beyond the baseline. The original response linked directly to BD and used a mirror for Stryker. The third citation was a search page listing an adjacent pharmaceutical laboratory quality role. [BD](https://jobs.bd.com/en/job/limerick/senior-design-quality-engineer/159/103388898896), [Stryker](https://careers.stryker.com/senior-engineer-quality-assurance/job/7F572D247AEE94EF91B465E9CE117DE2), [J&J](https://www.careers.jnj.com/th-th/jobs/r-113508/quality-control-specialist/)
- **Analytics engineer, Germany.** Eraneos and Ostrom had open employer listings and were absent from the sample. Seeq was already in the baseline. All three original links needed an employer-site lookup. [Eraneos](https://eraneos.jobs.personio.com/job/2738537), [Ostrom](https://jobs.ashbyhq.com/ostrom/0e1820f2-157a-41d4-a168-131f0388e088), [Seeq](https://apply.workable.com/seeq/j/F4EA21F6D3)
- **Marketing data analyst, Ireland.** Two citations led to one Bentley requisition. Its indexed employer page showed an application action, but current availability could not be verified and it was excluded from the new-open count. The other lead was an adjacent Colgate MarTech platform role with unconfirmed availability. [Bentley](https://bentleysystems.wd5.myworkdayjobs.com/en-US/bentley/job/Marketing-Analytics-Specialist_R110)

All 12 synthesized URLs matched a citation annotation. Ten were posting-specific, two went directly to an employer or recruiting firm, and only one of those two direct links was an open match. Six distinct postings were confirmed open and matched the query. Two were already in the sampled ATS baseline and four were additional. Three of the four additional matches required a separate employer-site lookup. Verification used official boards and indexed employer evidence where direct access was blocked or uncertain. WP1 counted indexed-only availability separately.

The charge was small and the leads exposed gaps in this board sample. Defer a product discovery adapter under R2 until it can reliably return current, canonical posting links under the existing source policy. Keep the optional R24 shortlist enrichment, which operates on a selected posting and does not use web search.

## WP10: the first keyed aggregator for Ireland (2026-12-10)

Owner decision Q2 (2026-12-10) allows one official keyed API at a time, within its published terms, starting with the one that covers Ireland. Checked 2026-12-10 from the providers' own pages. No account was registered and no authenticated call was made.

| Provider | Ireland | Access and request | Terms for a personal desktop tool | Verdict |
|---|---|---|---|---|
| Adzuna | **No.** The country enum of the [OpenAPI document](https://developer.adzuna.com/swagger/spec/test2.json) is gb, us, at, au, be, br, ca, ch, de, es, fr, in, it, mx, nl, nz, pl, sg, za. `ie` is absent from every endpoint. | GET `api.adzuna.com/v1/api/jobs/{country}/search/{page}` with `app_id` and `app_key`. Description truncated to 500 characters. | The [terms](https://developer.adzuna.com/docs/terms_of_service) list "personal job search" as a permitted use. Displayed ads need a linked "Adzuna" label. No caching clause. Limits are shown in the account. | Best terms, but it does not cover Ireland. **Second**, for DE/AT/CH/NL, after Jooble. The API host's robots.txt disallow no longer blocks it under Q2. |
| Jooble | **Yes.** [ie.jooble.org/api/about](https://ie.jooble.org/api/about) issues an Ireland key. [REST documentation](https://help.jooble.org/en/support/solutions/articles/60001448238-rest-api-documentation) (modified 2026-11-11): "Each Jooble domain (country) requires its own unique REST API key." | POST `https://jooble.org/api/{key}`, JSON body `keywords`, `location`, optional `radius`, `salary`, `page`, `ResultOnPage`, `companysearch`. Response `totalCount`, `jobs[]` with `id`, `title`, `location`, `snippet`, `salary`, `source`, `type`, `link`, `company`, `updated`. 403 invalid key, 429 at quota. Free plan: 100 requests per key per UTC day. | The help pages say API use must follow the "Jooble API Terms of Use", but no separate API terms are linked. The only published terms are the [site terms](https://jooble.org/info/terms) (effective 2026-12-07): personal-use viewing is allowed, republication needs permission, and clause 4(m) bars bots and crawlers on the *Site*. The API page addresses webmasters, and its form asks for a website. Nothing clearly forbids one person reading results in a private desktop app; nothing grants it either. No attribution or storage rule is published for the API. | **Build, behind the owner's key.** It is the only official keyed API found that covers Ireland, and its terms don't clearly forbid this use. The adapter stays inactive with no key. Results are memory-only (no disk cache), carry Jooble attribution, link to Jooble's own posting URL and are snippets. Ask Jooble to confirm personal desktop use when requesting the key (open question in the handoff). |
| Careerjet | Not verified (the [API page](https://www.careerjet.ie/partners/api/) lists no locales). | GET `search.api.careerjet.net/v4/query`, Basic auth, requires the end user's `user_ip` and `user_agent`. | [Terms](https://www.careerjet.ie/partners/api/terms-and-conditions): "intended for partners who integrate Careerjet job search into their websites"; keys per publisher website; a declared fixed IP; dynamic IPs are not supported. | **Exclude.** A desktop tool on a home connection is outside the stated purpose and can't meet the fixed-IP rule. |
| Reed | The [developer page](https://www.reed.co.uk/developers) is UK-oriented and names no Irish coverage. | — | — | Not pursued. |
| Bundesagentur, EURES | Out of scope (no partner application) and no public jobseeker API terms, as recorded on 2026-11-30. | — | — | Unchanged. |

Jooble's robots.txt (checked 2026-11-30) leaves the documented search API path open on the regional hosts, so the robots exemption of Q2 is not needed for it. The fetcher still checks robots before every request.

## WP10: starter catalogue verification (2026-12-11)

`tools/verify_catalogue.py --live` checked the 1,395 candidate lines in `tools/catalogue_candidates.txt` (1,561 board guesses, since a line may name alternative families). Each board was requested once through the engine's own policy: the request allowlist, a robots.txt check per host, 1 s per-host pacing, an honest User-Agent and no paid service. The run made 1,957 requests in total, robots files included.

| Outcome | Boards | Cause |
|---|---|---|
| Answered | 216 | 163 named at least one European market and are in `backend/jobsearch/catalogues/boards.yaml`; the rest posted only outside Europe |
| HTTP 404 | 559 | Mostly guessed Greenhouse and Lever tokens that do not exist |
| robots.txt unavailable or not checkable | 411 | Mostly guessed Teamtailor, softgarden, d.vinci and Recruitee subdomains that do not resolve |
| robots.txt disallows | 275 | Almost all Personio guesses for tenants that do not exist |
| HTTP 429 | 92 | Workable rate-limited the run. A slower retry (one request per 6 s) was refused again and stopped after three boards; these boards are left out |
| Over the 5 MiB response cap | 8 | Large boards (for example Stripe); a real search would fail the same way |

By family: Greenhouse 79, Personio 45, Lever 15, Teamtailor 8, Recruitee 6, d.vinci 4, softgarden 3, Workable 3. Together the 163 boards showed 9,272 open postings.

Markets come from the postings' own countries, or from city and country names in the location text when a family gives no country, so a board's markets are where it was hiring on the check date. Domains combine the candidate line's domain with the role domains seen in posting titles (data and analytics, marketing analytics).

| Domain | DE | AT | CH | IE | NL | Rest of EU | Remote EU |
|---|---|---|---|---|---|---|---|
| Medtech | 11 | 2 | 2 | 1 | 4 | 3 | 11 |
| Healthcare and hospitals | 9 | 1 | 0 | 1 | 1 | 0 | 2 |
| CRO, pharma and life sciences | 12 | 1 | 2 | 2 | 4 | 6 | 8 |
| Data and analytics roles | 58 | 10 | 8 | 27 | 25 | 57 | 53 |
| Marketing analytics roles | 27 | 3 | 4 | 14 | 11 | 26 | 26 |
| Software and engineering | 44 | 4 | 5 | 26 | 20 | 38 | 45 |
| Finance and insurance | 17 | 3 | 0 | 2 | 5 | 13 | 13 |
| Consulting and services | 6 | 2 | 0 | 0 | 1 | 3 | 3 |
| Energy and climate | 7 | 0 | 0 | 1 | 1 | 3 | 3 |
| Consumer and retail | 9 | 1 | 1 | 3 | 3 | 7 | 4 |
| Mobility and industry | 6 | 1 | 0 | 1 | 3 | 4 | 3 |
| Public sector, education and research | 1 | 0 | 0 | 1 | 0 | 1 | 2 |

Thin cells: hospitals outside Germany, CRO and medtech in Ireland and Switzerland, and the public sector. Most Irish medtech and pharma employers (for example BD, Stryker, Medtronic) run Workday, which is link-only, or their own careers sites, so they wait for the careers-page connector (WP10, after WP6) or Jooble. The catalogue is far short of "several hundred": guessed tokens hit about 14% of the time, so growing it needs tokens taken from employers' actual careers links rather than guesses.
