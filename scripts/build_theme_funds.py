#!/usr/bin/env python3
"""Builds docs/theme-funds.json: EVERY open-ended Sectoral / Thematic fund (Regular Growth) on
AMFI's list, each given a home so none is missed (added 11-Dec-2026):

  INDEX-LINKED : the fund's theme has an NSE index (sector-signals.json row). It follows that
                 row's call — High-Conviction BUY for lumpsum, cheap -> SIP — and the fund
                 itself is scored against that index's TRI.
  STRATEGY     : Business Cycle, Quant, Special Opportunities, Innovation and any thematic fund
                 with no matching index. The manager rotates sectors, so we do NOT time them;
                 they are judged like a flexi-cap fund against Nifty 500 TRI.
  INTERNATIONAL: overseas themes -> the International tab.

Fund score (monthly month-end NAVs from AMFI's NAV history report vs the benchmark TRI):
  roll12_hit : % of rolling 12M windows (monthly steps) the fund beat the benchmark
  roll36_hit : same for 36M windows (needs >= 36 months)
  down_cap   : fund's average return in months the benchmark fell / benchmark's (100 = same)
  cagr_edge  : CAGR over the fund's whole history minus the benchmark's, same months
  PASS       : roll12_hit >= 60% AND (roll36_hit >= 60% or < 48 months of history) AND down_cap <= 105
  TOO NEW    : < 24 months of history -> no verdict
Month-end NAVs persist in data/history/_theme_hist.dat; past months are fetched once."""
import os, re, json, time, statistics as st, urllib.request
import concurrent.futures as cf
from datetime import datetime, timedelta, timezone, date

IST = timezone(timedelta(hours=5, minutes=30))
AMFI_ALL = "https://portal.amfiindia.com/spages/NAVAll.txt"
AMFI_HIST = "https://portal.amfiindia.com/DownloadNAVHistoryReport_Po.aspx?frmdt={f}&todt={t}"
FIRST = "2013-01"
MAX_NEW = 200
MON = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]
BAD = re.compile(r"\bdirect\b|idcw|dividend|bonus|payout|reinvest|segregated|unclaimed", re.I)

INTL = re.compile(r"global|international|overseas|world|\bus\b|u\.s\.|nasdaq|s&p|china|japan|asia|emerging|europe|taiwan|hang seng|fang|america", re.I)
# (regex, sector-signals id) — first match wins, so specific themes come before broad ones
THEMES = [
  (r"business cycle", None), (r"\bquant fund\b|quantamental", None), (r"special (opportunit|situation)", None),
  (r"private bank", "pvtbank"), (r"psu bank", "psubank"),
  (r"bank|financial|bfsi|financials", "finserv"), (r"capital market", "capmkt"),
  (r"health", "healthcare"), (r"pharma", "pharma"),
  (r"digital|internet", "digital"), (r"technolog|\bit\b|tech\b|\bteck\b", "it"),
  (r"fmcg", "fmcg"), (r"non.?cyclical", "noncyc"), (r"rural", "rural"), (r"consumer durable", "consdur"),
  (r"consum", "consumption"),
  (r"manufactur", "manuf"), (r"transport|logistic", "translog"), (r"\bev\b|electric vehicle|new age auto", "ev"),
  (r"mobility|automotive|\bauto", "auto"),
  (r"housing|real estate|realty", "housing"), (r"infra|build india|t\.i\.g\.e\.r", "infra"),
  (r"oil|gas", "oilgas"), (r"commodit|natural resource|resources|metal", "commodities"), (r"energy|power", "energy"),
  (r"defen", "defence"), (r"\bmnc\b", "mnc"), (r"\bpsu\b|\bpse\b|public sector", "pse"),
  (r"chemical", "chem"), (r"touris|hospitality|travel", "tourism"), (r"service", "services"),
  (r"media|entertainment", "media"), (r"esg|sustainab", "esg"),
]
STRAT_LABEL = [(r"business cycle", "Business Cycle"), (r"\bquant fund\b|quantamental", "Quant"),
               (r"special (opportunit|situation)", "Special Opportunities"),
               (r"sector rotation", "Business Cycle"),
               (r"innovation|new age|innovative", "Innovation / New Age"),
               (r"momentum|quality|minimum variance|multi.?factor|low vol", "Factor (Momentum / Quality / Low-vol)"),
               (r"conglomerate", "Conglomerate"), (r"ethical|shariah", "Ethical / Shariah"),
               (r".", "Other thematic (no NSE index)")]

def sh(m, k):
    y, mo = map(int, m.split("-")); t = y * 12 + mo - 1 - k
    return "%d-%02d" % (t // 12, t % 12 + 1)

def _get(url, timeout=180, tries=4):
    for k in range(tries):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
            return urllib.request.urlopen(req, timeout=timeout).read().decode("utf-8", "replace")
        except Exception:
            if k == tries - 1: raise
            time.sleep(3 + 5 * k)

def universe():
    """{code: name} for every open-ended Sectoral/Thematic Regular Growth scheme on AMFI today."""
    cat, out = "", {}
    for line in _get(AMFI_ALL, 60).splitlines():
        line = line.strip()
        if line.startswith(("Open Ended Schemes", "Close Ended", "Interval Fund")):
            cat = line.lower(); continue
        p = line.split(";")
        if len(p) >= 6 and p[0].strip().isdigit() and "open ended" in cat and "equity" in cat \
                and ("sectoral" in cat or "thematic" in cat) and "index" not in cat and "etf" not in cat:
            # NAVAll rows: Code;ISIN;ISIN;Name;Plan;Option;NAV;Date (older rows: Code;ISIN;ISIN;Name;NAV;Date)
            n = p[3].strip(); po = " ".join(x.strip() for x in p[4:6]) if len(p) >= 8 else n
            if BAD.search(po) or BAD.search(n) or "growth" not in po.lower(): continue
            out[p[0].strip()] = n
    return out

def classify(name):
    # judge the scheme name only: drop AMC prefixes that contain theme words and "(formerly ...)" notes
    n = re.sub(r"\(.*?\)", " ", name.lower())
    n = re.sub(r"^(bank of india|baroda bnp paribas|bajaj finserv|quant)\b", " ", n)
    if INTL.search(n): return "international", None
    for rx, iid in THEMES:
        if re.search(rx, n):
            return ("index", iid) if iid else ("strategy", None)
    return "strategy", None

def strat_label(name):
    for rx, lab in STRAT_LABEL:
        if re.search(rx, name.lower()): return lab

def fetch_month(m, today, codes):
    y, mo = map(int, m.split("-"))
    last = date(y, mo, 28)
    while (last + timedelta(days=1)).month == mo: last += timedelta(days=1)
    if last > today: last = today
    first = last - timedelta(days=6)
    fmt = lambda d: "%02d-%s-%d" % (d.day, MON[d.month - 1], d.year)
    txt = _get(AMFI_HIST.format(f=fmt(first), t=fmt(last)))
    navs = {}
    for line in txt.splitlines():
        p = line.split(";")
        if len(p) < 8 or not p[0].strip().isdigit(): continue
        c = p[0].strip()
        if c not in codes: continue
        try:
            v = float(p[-2]); d = datetime.strptime(p[-1].strip(), "%d-%b-%Y")
        except ValueError:
            continue
        if v > 0 and (c not in navs or d >= navs[c][0]): navs[c] = (d, v)
    return {c: v for c, (d, v) in navs.items()}

def refresh(hist, codes, max_new=MAX_NEW):
    today = datetime.now(IST).date(); cur = today.strftime("%Y-%m")
    M = hist.setdefault("m", {})
    seeded = hist.get("seeded", False)       # first complete pass done? later launches have no past to fetch
    todo, m = [], FIRST
    while m < cur:
        if m not in M or not seeded: todo.append(m)
        m = sh(m, -1)
    todo = sorted(set(todo), reverse=True)[:max_new] + [cur]
    def one(m):
        try: return m, fetch_month(m, today, codes), None
        except Exception as e: return m, None, e
    ok = True
    with cf.ThreadPoolExecutor(4) as ex:
        for m, res, err in ex.map(one, todo):
            if err: print(f"  theme-funds: AMFI {m} failed ({err})"); ok = False; continue
            if res or m == cur: M.setdefault(m, {}).update(res)
    if ok and len(todo) <= max_new: hist["seeded"] = True
    return hist

def score(F, B):
    """F, B: {month: level}. Returns fund-vs-benchmark stats over common months."""
    ms = sorted(k for k in F if k in B)
    # keep the longest unbroken monthly run ending at the latest month
    run = [ms[-1]] if ms else []
    for k in reversed(ms[:-1]):
        if sh(run[0], 1) == k: run.insert(0, k)
        else: break
    n = len(run)
    if n < 2: return {"months": n, "verdict": "TOO NEW"}
    rel = lambda a, b: (F[b] / F[a]) / (B[b] / B[a]) - 1
    r12 = [rel(run[i], run[i + 12]) for i in range(n - 12)]
    r36 = [rel(run[i], run[i + 36]) for i in range(n - 36)]
    fm = [F[run[i + 1]] / F[run[i]] - 1 for i in range(n - 1)]
    bm = [B[run[i + 1]] / B[run[i]] - 1 for i in range(n - 1)]
    dn = [(f, b) for f, b in zip(fm, bm) if b < 0]
    yrs = (n - 1) / 12
    out = {"months": n, "since": run[0],
           "roll12_hit": round(100 * sum(x > 0 for x in r12) / len(r12)) if r12 else None,
           "roll36_hit": round(100 * sum(x > 0 for x in r36) / len(r36)) if r36 else None,
           "down_cap": round(100 * st.mean(f for f, _ in dn) / st.mean(b for _, b in dn)) if len(dn) >= 3 else None,
           "cagr": round(100 * ((F[run[-1]] / F[run[0]]) ** (1 / yrs) - 1), 1),
           "bench_cagr": round(100 * ((B[run[-1]] / B[run[0]]) ** (1 / yrs) - 1), 1),
           "ret12": round(100 * (F[run[-1]] / F[run[-13]] - 1), 1) if n > 12 else None,
           "bench12": round(100 * (B[run[-1]] / B[run[-13]] - 1), 1) if n > 12 else None}
    out["cagr_edge"] = round(out["cagr"] - out["bench_cagr"], 1)
    if n < 24: out["verdict"] = "TOO NEW"
    else:
        ok = (out["roll12_hit"] or 0) >= 60 and ((out["roll36_hit"] or 0) >= 60 or n < 48) \
             and (out["down_cap"] is None or out["down_cap"] <= 105)
        out["verdict"] = "PASS" if ok else "FAIL"
    return out

def run(root, max_new=MAX_NEW):
    hp = os.path.join(root, "data", "history", "_theme_hist.dat")
    try: hist = json.load(open(hp))
    except Exception: hist = {}
    try:
        uni = universe(); hist["names"] = {**hist.get("names", {}), **uni}
    except Exception as e:
        print(f"  theme-funds: AMFI list failed ({e}) — using stored names"); uni = hist.get("names", {})
    try: hist = refresh(hist, set(uni), max_new)
    except Exception as e: print(f"  theme-funds refresh failed ({e})")
    os.makedirs(os.path.dirname(hp), exist_ok=True)
    with open(hp, "w") as fh: json.dump(hist, fh, separators=(",", ":"))

    sec = json.load(open(os.path.join(root, "data", "history", "_sector_hist.dat")))
    sig = json.load(open(os.path.join(root, "docs", "sector-signals.json")))
    items = {i["id"]: i for i in sig.get("items", [])}
    n500 = sec.get("n500", {}).get("tri", {})
    M = hist.get("m", {})
    nav = lambda c: {m: M[m][c] for m in M if c in M[m]}
    out = {"v": 1, "generated_ist": datetime.now(IST).isoformat(), "as_of": max(M) if M else None,
           "rules": {"pass": "beats benchmark in >=60% of rolling 12M windows, and of 36M windows once >=4 yrs old, with downside capture <= 105",
                     "index": "theme follows its NSE index call: lumpsum only on HIGH-CONVICTION BUY; SIP when the index is cheap",
                     "strategy": "manager rotates sectors -> not timed; judged vs Nifty 500 TRI like a flexi-cap; PASS -> SIP OK, lumpsum only per the overall market view"},
           "index": {}, "strategy": {}, "international": [], "counts": {}}
    for c, name in sorted(uni.items(), key=lambda x: x[1]):
        kind, iid = classify(name)
        if kind == "international":
            out["international"].append({"code": c, "name": name}); continue
        bid = iid if kind == "index" and iid in sec and sec[iid].get("tri") else "n500"
        B = sec[bid]["tri"] if bid != "n500" else n500
        s = score(nav(c), B) if B else {"months": 0, "verdict": "TOO NEW"}
        f = {"code": c, "name": name, "bench": "NIFTY 500 TRI" if bid == "n500" else (items.get(bid, {}).get("label", bid) + " TRI"), **s}
        if kind == "index":
            it = items.get(iid, {})
            g = out["index"].setdefault(iid, {"label": it.get("label", iid), "call": it.get("call", "—"), "hc": bool(it.get("hc")),
                                              "cheap": bool(it.get("cheap")) or (it.get("rpe_z") is not None and it["rpe_z"] < -0.5), "sip_tier": it.get("sip_tier", "none"),
                                              "eps12": it.get("eps12"), "pe_z": it.get("pe_z"), "rel24": it.get("rel24"), "funds": []})
            g["funds"].append(f)
        else:
            out["strategy"].setdefault(strat_label(name), []).append(f)
    out["counts"] = {"total": len(uni), "index": sum(len(g["funds"]) for g in out["index"].values()),
                     "strategy": sum(len(v) for v in out["strategy"].values()), "international": len(out["international"])}
    with open(os.path.join(root, "docs", "theme-funds.json"), "w") as fh:
        json.dump(out, fh, separators=(",", ":"))
    print(f"  theme-funds: {out['counts']}")
    return True

if __name__ == "__main__":
    run(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
