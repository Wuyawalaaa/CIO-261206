#!/usr/bin/env python3
"""CIO 早报取数脚本：把 box 能直接取的信源统一抽成条目（标题 / 链接 / 时间）。
用法：python3 /workspace/cio-digest/fetch_items.py [--since 2026-11-21T20:34:00Z | --days 3] [--only id1,id2] [--out items.jsonl] [--no-state]
每次运行会更新 state/seen_links.json（见过的链接，没有发布时间的源靠它判断「新」）和 state/last_data.json（上次的数据点，条目里的 prev 字段 = 上次的值）。
输出：每行一个 JSON：{"src","title","link","time","kind"}；末尾打印每个源的条数和状态。
kind=item（新闻 / 帖子 / 活动）或 data（价格、利率等数据点）。time 为 ISO 时间或 null（无时间的源，用观察台账判断新旧）。
WebFetch-only 的源（Reddit、BLS、FRED）和 X 源（内置 X 读取 / X 搜索 / X News 搜索）不在本脚本里，取法见 /workspace/cio-s3-sources.md §14。
周末 arXiv 两个源返回 0 条属正常（周末不发）。"""
import sys, re, json, time, gzip, zlib, html as H, urllib.request, urllib.error, datetime as dt
UA = "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0 Safari/537.36"
try:
    import feedparser
except ImportError:
    feedparser = None
from bs4 import BeautifulSoup

SEC_UA = "LunaOS-CIO-research/1.0 (personal research; read-only)"
def get(url, tries=3, timeout=20):
    last = None
    for i in range(tries):
        try:
            r = urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": SEC_UA if "sec.gov" in url else UA, "Accept": "*/*", "Accept-Language": "en-US,en;q=0.9", "Accept-Encoding": "gzip"}), timeout=timeout)
            b = r.read(); enc = (r.headers.get("Content-Encoding") or "").lower()
            if enc == "gzip" or b[:2] == b"\x1f\x8b": b = gzip.decompress(b)
            elif enc == "deflate": b = zlib.decompress(b)
            elif enc == "br":
                import brotli; b = brotli.decompress(b)
            return b.decode("utf-8", "ignore")
        except urllib.error.HTTPError as e:
            last = f"HTTP {e.code}"
            if e.code in (429, 500, 502, 503): time.sleep(3 * (i + 1)); continue
            break
        except Exception as e:
            last = type(e).__name__; time.sleep(2)
    raise RuntimeError(last)

def clean(s): return " ".join(H.unescape(re.sub(r"<[^>]+>", " ", s or "")).split())
def absu(base, h): return h if h.startswith("http") else base.rstrip("/") + "/" + h.lstrip("/")

def rss(url):
    t = get(url)
    if feedparser:
        f = feedparser.parse(t)
        out = []
        for e in f.entries:
            tm = None
            for k in ("published_parsed", "updated_parsed"):
                if e.get(k): tm = dt.datetime(*e[k][:6], tzinfo=dt.timezone.utc).isoformat(); break
            out.append(dict(title=clean(e.get("title")), link=e.get("link"), time=tm))
        return out
    raise RuntimeError("feedparser missing")

def j(url): return json.loads(get(url))
def soup(url): return BeautifulSoup(get(url), "html.parser")

# ---------- 定制抽取 ----------
def anthropic():
    t = get("https://www.anthropic.com/news").replace('\\"', '"')
    out, seen = [], set()
    for m in re.finditer(r'"publishedOn":"(\d{4}-\d\d-\d\d)".{0,1500}?"slug":\{"_type":"slug","current":"([^"]+)"\},"title":"([^"]+)"', t):
        d, slug, title = m.groups()
        if slug in seen: continue
        seen.add(slug); out.append(dict(title=title.strip(), link="https://www.anthropic.com/news/" + slug, time=d))
    if not out:  # 兜底：只拿链接和标题
        for m in re.finditer(r'"slug":\{"_type":"slug","current":"([^"]+)"\},"title":"([^"]+)"', t):
            if m.group(1) not in seen: seen.add(m.group(1)); out.append(dict(title=m.group(2), link="https://www.anthropic.com/news/" + m.group(1), time=None))
    return out

def ghtrend():
    s = soup("https://github.com/trending?since=daily")
    out = []
    for art in s.select("article.Box-row"):
        a = art.select_one("h2 a"); p = art.select_one("p"); st = art.find(string=re.compile(r"stars today"))
        name = clean(a.get_text()).replace(" ", "")
        out.append(dict(title=f"{name} — {clean(p.get_text()) if p else ''} ({clean(st) if st else ''})", link="https://github.com" + a["href"], time=None))
    return out

MON = r"(Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)[a-z]* \d{1,2}, 20\d\d"
def datefrom(txt):
    m = re.search(MON, txt)
    if not m: return None
    for f in ("%b %d, %Y", "%B %d, %Y"):
        try: return dt.datetime.strptime(m.group(0), f).date().isoformat()
        except ValueError: pass
    return None

def links(url, pat, base, need_text=True, limit=30):
    s = soup(url); out, seen = [], set()
    for a in s.find_all("a", href=True):
        h = a["href"]
        if not re.search(pat, h): continue
        u = absu(base, h.split("?")[0])
        txt = clean(a.get_text(" "))
        if u in seen or (need_text and len(txt) < 8): continue
        seen.add(u); out.append(dict(title=txt[:200], link=u, time=datefrom(txt)))
        if len(out) >= limit: break
    return out

def cards(url, pat, base):
    s = soup(url); out, seen = [], set()
    for a in s.find_all("a", href=True):
        if not re.search(pat, a["href"]): continue
        u = absu(base, a["href"].split("?")[0])
        hd = a.find(["h1", "h2", "h3", "h4"]) or a.find("p")  # Base / BNB 的卡片标题是第一个 <p>
        if u in seen or not hd or len(clean(hd.get_text())) < 8: continue
        seen.add(u); out.append(dict(title=clean(hd.get_text(" ")), link=u, time=datefrom(clean(a.get_text(" ")))))
    return out
def baseblog(): return cards("https://blog.base.org", r"^/blog/(?!rss)[a-z0-9-]+$", "https://blog.base.org")

def bnbblog(): return cards("https://www.bnbchain.org/en/blog", r"^/en/blog/(?!category|tag)[a-z0-9-]{12,}$", "https://www.bnbchain.org")

def nextdata(t): return json.loads(re.search(r'<script id="__NEXT_DATA__"[^>]*>(.*?)</script>', t, re.S).group(1))

def walk(o):
    if isinstance(o, dict):
        yield o
        for v in o.values(): yield from walk(v)
    elif isinstance(o, list):
        for v in o: yield from walk(v)

SF_PLACE = "discplace-BDj7GNbGlsF7Cka"  # luma.com/sf 的 place id；box 出口 IP 在纽约，不带 place 会拿到纽约活动
KW = {"ai": r"\b(AI|LLM|GPT|agent|agents|agentic|machine learning|ML|model|models|Claude|Gemini|OpenAI|Anthropic|vibe ?cod)", 
      "crypto": r"(crypto|web3|blockchain|onchain|on-chain|DeFi|ETH|Ethereum|Solana|Bitcoin|BTC|stablecoin|token|Base|NFT|DAO|zk)"}
def luma(slug):
    if slug in KW:
        out, seen, cur = [], set(), None
        for _ in range(3):
            u = f"https://api.lu.ma/discover/get-paginated-events?discover_place_api_id={SF_PLACE}&pagination_limit=50" + (f"&pagination_cursor={cur}" if cur else "")
            d = j(u)
            for e in d.get("entries", []):
                ev = e.get("event") or {}
                if ev.get("url") in seen or not re.search(KW[slug], ev.get("name", ""), re.I): continue
                seen.add(ev.get("url")); city = (ev.get("geo_address_info") or {}).get("city") or ""
                out.append(dict(title=ev["name"] + (f" · {city}" if city else ""), link="https://luma.com/" + ev["url"], time=ev.get("start_at")))
            cur = d.get("next_cursor")
            if not d.get("has_more") or not cur: break
        return out
    d = nextdata(get(f"https://luma.com/{slug}"))
    out, seen = [], set()
    for o in walk(d):
        ev = o.get("event") if isinstance(o.get("event"), dict) else None
        if ev and ev.get("name") and ev.get("url") and ev.get("start_at"):
            if ev["url"] in seen: continue
            seen.add(ev["url"]); loc = (ev.get("geo_address_info") or {}).get("city") or ""
            out.append(dict(title=f'{ev["name"]}' + (f" · {loc}" if loc else ""), link="https://luma.com/" + ev["url"], time=ev["start_at"]))
    return out

def ldevents(url):
    t = get(url); out = []
    for b in re.findall(r'<script[^>]*application/ld\+json[^>]*>(.*?)</script>', t, re.S):
        try: x = json.loads(b)
        except Exception: continue
        for o in walk(x):
            ty = o.get("@type"); ty = ty if isinstance(ty, list) else [ty]
            if "Event" in ty and o.get("name"):
                loc = o.get("location") or {}
                city = ((loc.get("address") or {}).get("addressLocality") if isinstance(loc, dict) and isinstance(loc.get("address"), dict) else "") or ""
                out.append(dict(title=o["name"] + (f" · {city}" if city else ""), link=o.get("url"), time=o.get("startDate")))
    return out

def ethglobal():
    out = links("https://ethglobal.com/events", r"^/events/[a-z0-9-]+$", "https://ethglobal.com")
    return out

def rhnews():
    t = get("https://robinhood.com/newsroom/").replace('\\"', '"')
    out, seen = [], set()
    for m in re.finditer(r'"title":"([^"]{10,200})","slug":"([a-z0-9-]+)"', t):
        title, slug = m.groups()
        if slug in seen: continue
        win = t[max(0, m.start() - 4000): m.end() + 4000]
        ds = [(abs(x.start() - 4000), x.group(1)) for x in re.finditer(r'"publishDate":"([^"]+)"', win)]
        d = min(ds)[1] if ds else None
        seen.add(slug); out.append(dict(title=title, link=f"https://robinhood.com/us/en/newsroom/{slug}/", time=d))
    return out

def instacart():
    t = get("https://www.instacart.com/company/updates").replace('\\"', '"')
    out, seen = [], set()
    for m in re.finditer(r'"url":"/blog/([a-z0-9-]+)","primaryCategory":"[^"]*","title":"([^"]{10,200})","postPublishDate":"([^"]+)"', t):
        slug, title, d = m.groups()
        if slug in seen: continue
        seen.add(slug); out.append(dict(title=title, link="https://company.instacart.com/updates/" + slug, time=d))
    return out

def gemini():
    t = get("https://ai.google.dev/gemini-api/docs/changelog")
    out = []
    parts = re.split(r"## ((?:January|February|March|April|May|June|July|August|September|October|November|December) \d{1,2}, 20\d\d)", t)
    for i in range(1, len(parts) - 1, 2):
        d = dt.datetime.strptime(parts[i], "%B %d, %Y").date().isoformat()
        for b in re.findall(r"\*\s+\*\*(.+?)\*\*", parts[i + 1])[:6]:
            out.append(dict(title=clean(b), link="https://ai.google.dev/gemini-api/docs/changelog#" + d[5:7] + "-" + d[8:10] + "-" + d[:4], time=d))
        if len(out) > 25: break
    return out

def hf():
    out = []
    for p in j("https://huggingface.co/api/daily_papers?limit=30"):
        pp = p.get("paper", {})
        out.append(dict(title=f'{pp.get("title")} (▲{pp.get("upvotes")})', link="https://huggingface.co/papers/" + pp.get("id", ""), time=p.get("publishedAt")))
    return out

SPORTS_RE = r"Champions League|UEFA|Premier League|La Liga|Serie A|Bundesliga|World Cup|NBA|NFL|NHL|MLB|Super Bowl|Stanley Cup|Heisman|college football|CFB|Dota|LoL|Counter-Strike|F1|Grand Prix|UFC|boxing|tennis|Open Championship|Masters"
def polymarket():
    # 去掉体育盘（sportsMarketType / gameStartTime 有值的），按 24h 成交额取前 15；另把 24h 概率变动 ≥10 个百分点的单独标出
    out = []
    ms = j("https://gamma-api.polymarket.com/markets?limit=200&active=true&closed=false&order=volume24hr&ascending=false")
    for m in ms:
        if m.get("sportsMarketType") or m.get("gameStartTime") or re.search(SPORTS_RE, m.get("question") or "", re.I): continue
        try: pr = json.loads(m.get("outcomePrices") or "[]"); oc = json.loads(m.get("outcomes") or "[]")
        except Exception: pr, oc = [], []
        odds = ", ".join(f"{a} {float(b)*100:.0f}%" for a, b in zip(oc, pr))
        ch = m.get("oneDayPriceChange")
        move = f"；24h 变动 {float(ch)*100:+.0f} 个百分点" if ch not in (None, "") else ""
        big = ch not in (None, "") and abs(float(ch)) >= 0.10
        out.append(dict(title=("【大变动】" if big else "") + f'{m.get("question")} — {odds}{move}；24h 成交 ${float(m.get("volume24hr") or 0):,.0f}', link="https://polymarket.com/event/" + (m.get("events") or [{}])[0].get("slug", m.get("slug", "")), time=m.get("updatedAt"), kind="data"))
        if len(out) >= 15: break
    return out

KALSHI_WATCH = ["KXFEDDECISION", "KXRATECUTCOUNT"]  # 美联储决议、年内降息次数；关注问题里的宏观盘口固定取
def kalshi():
    out = []
    for ser in KALSHI_WATCH:
        try:
            for e in j(f"https://api.elections.kalshi.com/trade-api/v2/events?series_ticker={ser}&status=open&with_nested_markets=true&limit=2").get("events", []):
                ms = sorted(e.get("markets") or [], key=lambda m: -float(m.get("last_price_dollars") or 0))[:3]
                odds = "，".join(f'{m.get("yes_sub_title") or m.get("subtitle") or m.get("ticker")} {float(m.get("last_price_dollars") or 0)*100:.0f}%' for m in ms)
                out.append(dict(title=f'【固定盯】{e.get("title")} — {odds}', link="https://kalshi.com/markets/" + ser.lower(), time=(ms[0].get("close_time") if ms else None), kind="data", _vol=10**12))
        except RuntimeError:
            pass
        time.sleep(1)
    d = j("https://api.elections.kalshi.com/trade-api/v2/events?limit=200&status=open&with_nested_markets=true")
    for e in d.get("events", []):
        ms = e.get("markets") or []
        fv = lambda m, k: float(m.get(k) or m.get(k.replace("_fp", "")) or 0)
        vol = sum(fv(m, "volume_24h_fp") for m in ms)
        top = max(ms, key=lambda m: fv(m, "volume_24h_fp")) if ms else {}
        px = top.get("last_price_dollars")
        out.append(dict(title=f'{e.get("title")} — {top.get("yes_sub_title") or top.get("title") or ""} {float(px)*100:.0f}%；24h 量 {vol:,.0f}' if px else f'{e.get("title")}；24h 量 {vol:,.0f}', link="https://kalshi.com/markets/" + (e.get("series_ticker") or "").lower(), time=top.get("close_time"), kind="data", _vol=vol))
    out.sort(key=lambda o: -o.pop("_vol"))
    return out[:15]

def manifold():
    out = []
    for m in j("https://api.manifold.markets/v0/search-markets?sort=24-hour-vol&filter=open&limit=15"):
        p = m.get("probability"); 
        out.append(dict(title=m.get("question") + (f" — {p*100:.0f}%" if isinstance(p, (int, float)) else ""), link=m.get("url"), time=dt.datetime.fromtimestamp(m.get("lastUpdatedTime", 0) / 1000, dt.timezone.utc).isoformat(), kind="data"))
    return out

def ghsearch():
    d = j("https://api.github.com/search/repositories?q=uniswap+v4+hook&sort=updated&per_page=10")
    return [dict(title=f'{r["full_name"]} — {r.get("description") or ""} (★{r["stargazers_count"]})', link=r["html_url"], time=r.get("pushed_at")) for r in d.get("items", [])]

def llama_chains():
    d = sorted(j("https://api.llama.fi/v2/chains"), key=lambda c: -(c.get("tvl") or 0))
    pick = [c for c in d if c.get("name") in ("Ethereum", "Solana", "BSC", "Base", "Arbitrum", "Tron")]
    now = dt.datetime.now(dt.timezone.utc).isoformat()
    return [dict(title=f'{c["name"]} TVL ${c["tvl"]/1e9:.2f}B', link="https://defillama.com/chain/" + c["name"], time=now, kind="data") for c in pick]

def llama_dex():
    d = j("https://api.llama.fi/overview/dexs?excludeTotalDataChart=true&excludeTotalDataChartBreakdown=true")
    ps = [p for p in d.get("protocols", []) if (p.get("total24h") or 0) >= 2e7 and (p.get("change_7d") or 0) >= 50]  # 起量：日成交 ≥2000 万美元且周环比 ≥50%
    ps = sorted(ps, key=lambda p: -(p.get("total24h") or 0))[:8]
    now = dt.datetime.now(dt.timezone.utc).isoformat()
    return [dict(title=f'{p["name"]} 24h 成交 ${p.get("total24h",0)/1e6:.1f}M，7 日 {p.get("change_7d") or 0:+.0f}%', link="https://defillama.com/dexs/" + (p.get("slug") or p["name"].lower()), time=now, kind="data") for p in ps]

def coingecko():
    d = j("https://api.coingecko.com/api/v3/simple/price?ids=bitcoin,ethereum,binancecoin,solana&vs_currencies=usd&include_24hr_change=true&include_last_updated_at=true")
    return [dict(title=f'{k} ${v["usd"]:,.2f}（24h {v.get("usd_24h_change",0):+.1f}%）', link=f"https://www.coingecko.com/en/coins/{k}", time=dt.datetime.fromtimestamp(v.get("last_updated_at", 0), dt.timezone.utc).isoformat(), kind="data") for k, v in d.items()]

def frankfurter():
    d = j("https://api.frankfurter.dev/v1/latest?base=USD&symbols=CNY,EUR,JPY")
    return [dict(title=f'USD/{k} {v}', link="https://www.frankfurter.app/", time=d.get("date"), kind="data") for k, v in d.get("rates", {}).items()]

def treasury():
    ym = dt.date.today().strftime("%Y%m")
    s = soup(f"https://home.treasury.gov/resource-center/data-chart-center/interest-rates/TextView?type=daily_treasury_yield_curve&field_tdr_date_value_month={ym}")
    tb = s.find("table"); rows = tb.find_all("tr"); hd = [clean(x.get_text()) for x in rows[0].find_all(["th", "td"])]
    last = [clean(x.get_text()) for x in rows[-1].find_all("td")]
    r = dict(zip(hd, last)); pick = {k: r.get(k) for k in ("2 Yr", "10 Yr", "30 Yr")}
    return [dict(title="美债收益率 " + "，".join(f"{k} {v}%" for k, v in pick.items()), link="https://home.treasury.gov/resource-center/data-chart-center/interest-rates/TextView?type=daily_treasury_yield_curve", time=r.get("Date"), kind="data")]

def stockan():
    # 成交最活跃榜（大盘股为主）+ 涨跌榜；只留市值 ≥10 亿美元、涨跌 ≥3% 的，去掉微盘股噪音
    out, seen = [], set()
    for page in ("active", "gainers", "losers"):
        s = soup(f"https://stockanalysis.com/markets/{page}/")
        hd = [clean(th.get_text()) for th in s.select("table thead th")]
        for tr in s.select("table tbody tr"):
            r = dict(zip(hd, [clean(x.get_text()) for x in tr.find_all("td")]))
            cap = r.get("Market Cap", ""); mult = {"B": 1e9, "T": 1e12}.get(cap[-1:], 0)
            try: capv = float(cap[:-1].replace(",", "")) * mult; chg = float(r.get("% Change", "0").rstrip("%").replace(",", ""))
            except ValueError: continue
            sym = r.get("Symbol")
            if capv < 1e9 or abs(chg) < 3 or sym in seen: continue
            seen.add(sym); a = tr.find("a", href=True)
            out.append(dict(title=f'{sym} {r.get("Company Name")} {chg:+.2f}%（市值 {cap}，收盘价 {r.get("Stock Price")}）', link="https://stockanalysis.com" + a["href"] if a else f"https://stockanalysis.com/stocks/{sym.lower()}/", time=None, kind="data"))
    return out

def fomc():
    s = soup("https://www.federalreserve.gov/monetarypolicy/fomccalendars.htm"); out = []
    y = dt.date.today().year
    for panel in s.select("div.panel"):
        h = panel.find(["h4", "h5"]); 
        if not h or str(y) not in h.get_text(): continue
        for row in panel.select("div.fomc-meeting"):
            mo = clean(row.select_one(".fomc-meeting__month").get_text()) if row.select_one(".fomc-meeting__month") else ""
            da = clean(row.select_one(".fomc-meeting__date").get_text()) if row.select_one(".fomc-meeting__date") else ""
            out.append(dict(title=f"FOMC {y} {mo} {da}", link="https://www.federalreserve.gov/monetarypolicy/fomccalendars.htm", time=None, kind="data"))
    return out

def bea():
    s = soup("https://www.bea.gov/news/schedule"); out = []
    for tr in s.select("table tr"):
        td = [clean(x.get_text(" ")) for x in tr.find_all("td")]
        if len(td) >= 2: out.append(dict(title=" · ".join(td[:3])[:200], link="https://www.bea.gov/news/schedule", time=None, kind="data"))
    return out

def rhagent():
    t = get("https://robinhood.com/us/en/support/articles/trading-with-your-agent/")
    m = re.search(r'"(?:updatedAt|dateModified|lastUpdated)"\s*:\s*"([^"]+)"', t.replace('\\"', '"'))
    ti = re.search(r"<title>(.*?)</title>", t, re.S)
    return [dict(title=clean(ti.group(1)) if ti else "Trading with your agent", link="https://robinhood.com/us/en/support/articles/trading-with-your-agent/", time=m.group(1) if m else None, kind="page")]

R = lambda u: (lambda: rss(u))
# 8-K 只留关注名单里的公司（原来 40 条全是微盘股）；名单随关注问题调整
EDGAR_WATCH = r"NVIDIA|Anthropic|OpenAI|Coinbase|Robinhood|Circle Internet|Kalshi|Microsoft|Alphabet|Apple Inc|Amazon|Meta Platforms|Tesla|Instacart|Maplebear|Kroger|Albertsons|Walmart|Target Corp|Strategy Inc|MicroStrategy|Galaxy Digital|Block, Inc|Intel|Advanced Micro|Broadcom|SoftBank|Arm Holdings|Oracle|Uniswap"
SOURCES = {
 # AI
 "openai": R("https://openai.com/news/rss.xml"), "anthropic": anthropic, "deepmind": R("https://deepmind.google/blog/rss.xml"),
 "hf_papers": hf, "arxiv_ai": R("https://rss.arxiv.org/rss/cs.CL+cs.AI"), "gh_trending": ghtrend,
 "hn200": R("https://hnrss.org/frontpage?points=200"), "simonw": R("https://simonwillison.net/atom/everything/"),
 # Crypto
 "coindesk": R("https://www.coindesk.com/arc/outboundfeeds/rss/"), "theblock": R("https://www.theblock.co/rss.xml"),
 "llama_chains": llama_chains, "coingecko": coingecko, "sec_press": R("https://www.sec.gov/news/pressreleases.rss"),
 "base_blog": baseblog, "bnb_blog": bnbblog,
 # 宏观
 "fed_press": R("https://www.federalreserve.gov/feeds/press_all.xml"), "fomc": fomc, "bea": bea, "treasury": treasury,
 "fx": frankfurter, "edgar_8k": lambda: [i for i in rss("https://www.sec.gov/cgi-bin/browse-edgar?action=getcurrent&type=8-K&output=atom&count=100") if re.search(EDGAR_WATCH, i["title"], re.I)], "gainers": stockan,
 # 预测市场
 "polymarket": polymarket, "kalshi": kalshi, "manifold": manifold,
 # 硅谷 / 健康
 "producthunt": R("https://www.producthunt.com/feed"), "techcrunch": R("https://techcrunch.com/feed/"), "verge": R("https://www.theverge.com/rss/index.xml"),
 "stat": R("https://www.statnews.com/feed/"), "oura_blog": R("https://ouraring.com/blog/feed/"),
 # 活动
 "luma_sf": lambda: luma("sf"), "luma_ai": lambda: luma("ai"), "luma_crypto": lambda: luma("crypto"),
 "eventbrite_sf_ai": lambda: ldevents("https://www.eventbrite.com/d/ca--san-francisco/ai/"),
 "cerebral_valley": lambda: ldevents("https://cerebralvalley.ai/events/san-francisco"), "ethglobal": ethglobal,
 # 个人 IP / 社媒
 "smt": R("https://www.socialmediatoday.com/feeds/news/"), "creatoreconomy": R("https://creatoreconomy.so/feed"), "platformer": R("https://www.platformer.news/rss/"),
 # 自己的项目
 "gh_v4hooks": ghsearch, "llama_dex": llama_dex, "grocerydive": R("https://www.grocerydive.com/feeds/news/"), "supermarketnews": R("https://www.supermarketnews.com/rss.xml"),
 "instacart": instacart, "gemini_changelog": gemini,
 # Vibe trading
 "vibe_trading_rel": R("https://github.com/HKUDS/Vibe-Trading/releases.atom"), "tradingagents_rel": R("https://github.com/TauricResearch/TradingAgents/releases.atom"),
 "alpaca_mcp_rel": R("https://github.com/alpacahq/alpaca-mcp-server/releases.atom"), "alpaca_blog": R("https://alpaca.markets/blog/rss/"),
 "rh_newsroom": rhnews, "rh_agent_page": rhagent, "arxiv_qfin_tr": R("https://rss.arxiv.org/rss/q-fin.TR"),
}

def main():
    a = sys.argv[1:]; only = None; outp = "/workspace/cio-digest/items.jsonl"
    if "--only" in a:
        only = set(a[a.index("--only") + 1].split(","))
        outp = "/workspace/cio-digest/items-partial.jsonl"  # 部分运行默认不覆盖全量 items.jsonl
        if "--no-state" not in a: a.append("--no-state")  # 部分运行也不动 state
    if "--out" in a: outp = a[a.index("--out") + 1]
    days = int(a[a.index("--days") + 1]) if "--days" in a else 3
    since = a[a.index("--since") + 1] if "--since" in a else None  # 精确起点，ISO（例 2026-11-21T20:34:00Z）；给了就按它过滤，不按天
    now = dt.datetime.now(dt.timezone.utc)
    import os
    st_dir = "/workspace/cio-digest/state"; os.makedirs(st_dir, exist_ok=True)
    seen_p = f"{st_dir}/seen_links.json"
    seen = json.load(open(seen_p)) if os.path.exists(seen_p) else {}
    snap_p = f"{st_dir}/last_data.json"
    last = json.load(open(snap_p)) if os.path.exists(snap_p) else {}
    cur_data = {}
    def ptime(x):
        if not x: return None
        x = str(x).replace("Z", "+00:00")
        for cand in (x, x[:10]):
            try:
                d = dt.datetime.fromisoformat(cand)
                return d if d.tzinfo else d.replace(tzinfo=dt.timezone.utc)
            except ValueError:
                continue
        try: return dt.datetime.strptime(x[:10], "%m/%d/%Y").replace(tzinfo=dt.timezone.utc)
        except ValueError: return None  # 只留最近 N 天的条目（无时间的保留，靠台账去重）
    rep = []; n = 0
    with open(outp, "w") as f:
        for k, fn in SOURCES.items():
            if only and k not in only: continue
            try:
                items = fn()
                good = [i for i in items if i.get("title") and i.get("link")]
                for i in good:
                    t = ptime(i.get("time")) if i.get("kind") not in ("data",) and not k.startswith(("luma", "eventbrite", "cerebral")) else None
                    if t and t > now + dt.timedelta(hours=1):  # 发布时间在未来（例如 Supermarket News 预排期的文章）：不信它的时间
                        i["time_note"] = "future_pubdate:" + str(i["time"]); i["time"] = None
                    i["first_seen"] = seen.get(i["link"]) or now.isoformat(timespec="seconds")
                    i["new"] = i["link"] not in seen  # 第一次见到这个链接 = 新（给没有发布时间的源用）
                    if i.get("kind") == "data":
                        key = k + "|" + i["title"].split(" — ")[0].split("（")[0][:80]
                        cur_data[key] = i["title"]
                        if key in last and last[key] != i["title"]: i["prev"] = last[key]
                parsed = len(good)
                cut = (now - dt.timedelta(days=days)).isoformat()[:10]
                def keep(i):
                    if i.get("kind") in ("data", "page") or k.startswith(("luma", "eventbrite", "cerebral")): return True
                    if not i.get("time"): return i["new"] or not since  # 没有时间的：给了 --since 时只留第一次见到的
                    if since: t = ptime(i["time"]); return bool(t and t >= ptime(since))
                    return str(i["time"])[:10] >= cut
                good = [i for i in good if keep(i)][:40]
                for i in good:
                    i.setdefault("kind", "item"); i["src"] = k; f.write(json.dumps(i, ensure_ascii=False) + "\n")
                wt = sum(1 for i in good if i.get("time"))
                st = "ok" if good else ("QUIET（arXiv 周末不发，属正常）" if k.startswith("arxiv") and dt.date.today().weekday() >= 5 else None) or ("QUIET（解析到 %d 条，但都不在时间窗内 = 无新内容）" % parsed if parsed else "EMPTY（一条都没解析出来 = 疑似坏了）")
                rep.append((k, st, len(good), wt)); n += len(good)
            except Exception as e:
                rep.append((k, "FAIL " + str(e)[:60], 0, 0))
    if "--no-state" not in a:
        with open(f"{st_dir}/health.jsonl", "a") as hf:  # 信源健康历史：S2 §3.4「连续 2 天失败在顶部提示」靠它
            for r in rep: hf.write(json.dumps({"run": now.isoformat(timespec="seconds"), "src": r[0], "status": r[1].split("（")[0]}, ensure_ascii=False) + "\n")
        for l in open(outp):
            i = json.loads(l); seen.setdefault(i["link"], i["first_seen"])
        json.dump(seen, open(seen_p, "w"), ensure_ascii=False)
        last.update(cur_data); json.dump(last, open(snap_p, "w"), ensure_ascii=False)
    for r in rep: print(f"{r[0]:18s} {r[1]:40s} items={r[2]:3d} with_time={r[3]:3d}")
    print(f"TOTAL {n} items from {sum(1 for r in rep if r[1]=='ok' or r[1].startswith('QUIET'))}/{len(rep)} sources -> {outp}")

if __name__ == "__main__": main()
