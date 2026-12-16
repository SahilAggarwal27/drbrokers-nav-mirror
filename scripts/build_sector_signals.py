#!/usr/bin/env python3
"""Builds docs/sector-signals.json: which SEGMENT or SECTOR to favour now (size segments +
sectoral NSE indices), using only NSE index data (TRI + P/E) from niftyindices.com.
Tested rule (monthly signals 2016-25, next-12M return vs Nifty 50):
  DRY     : 24M return trails Nifty 50 by > 10%
  CHEAP   : P/E z-score vs trailing 10-yr monthly history < -0.5
  TURNING : 3M return ahead of Nifty 50
  ENTER      = DRY + CHEAP + TURNING
  WAIT FOR TURN = DRY + CHEAP but not yet turning (tested: no edge until it turns)
  AVOID/TRIM = HOT (24M ahead of Nifty > 20% and P/E z > 0.5);  EXPENSIVE = P/E z > 2
  WATCH      = CHEAP only;  NEUTRAL = everything else
Recent winners are never a buy signal (sector momentum showed no edge in the test).
HIGH-CONVICTION BUY (added 11-Dec-2026; 20-yr test 2007-26, 12M vs Nifty 50: ~80% beat, median ~+16%):
  cyclical sector (CYCLICAL set) AND DRY AND cheap (own P/E z < -0.5 OR P/E-relative-to-Nifty z < -0.5)
  AND earnings (TRI / P/E proxy) down >= 5% over 12M.  Hold 12 months.  Rare: ~1 episode a year.
  16-Dec-2026: for banks / fin services / metals / commodities, P/B z < -0.5 (vs own 10 yrs) also counts as
  cheap (P/E misleads when their earnings collapse). Test 2007-26: 82% beat, median +18.2%, 104 signals vs 80.
The evidence table is recomputed on every run from the stored history.
Monthly history persists in data/history/_sector_hist.dat; only the current year is re-fetched."""
import os, sys, json, time, statistics as st, urllib.request
from datetime import datetime, timedelta, timezone

IST = timezone(timedelta(hours=5, minutes=30))
FIRST = 2003
# id -> (label, group, TRI name, P/E name)
IDX = {
  "nifty50":     ("Nifty 50 (benchmark)", "bench",  "NIFTY 50", "NIFTY 50"),
  "large":       ("Large Cap (Nifty 100)", "size",  "NIFTY 100", "NIFTY 100"),
  "mid":         ("Mid Cap (Midcap 150)", "size",   "NIFTY MIDCAP 150", "NIFTY MIDCAP 150"),
  "small":       ("Small Cap (Smallcap 250)", "size","NIFTY SMALLCAP 250", "NIFTY SMLCAP 250"),
  "n500":        ("Flexi / Multi / ELSS (Nifty 500)", "size", "NIFTY 500", "NIFTY 500"),
  "it":          ("IT", "sector",                  "NIFTY IT", "NIFTY IT"),
  "pharma":      ("Pharma", "sector",              "NIFTY PHARMA", "NIFTY PHARMA"),
  "finserv":     ("Financial Services", "sector",  "NIFTY FINANCIAL SERVICES", "NIFTY FIN SERVICE"),
  "bank":        ("Banks", "sector",               "NIFTY BANK", "NIFTY BANK"),
  "psubank":     ("PSU Banks", "sector",           "NIFTY PSU BANK", "NIFTY PSU BANK"),
  "fmcg":        ("FMCG", "sector",                "NIFTY FMCG", "NIFTY FMCG"),
  "consumption": ("Consumption", "sector",         "NIFTY INDIA CONSUMPTION", "NIFTY CONSUMPTION"),
  "auto":        ("Auto", "sector",                "NIFTY AUTO", "NIFTY AUTO"),
  "infra":       ("Infrastructure", "sector",      "NIFTY INFRASTRUCTURE", "NIFTY INFRA"),
  "energy":      ("Energy", "sector",              "NIFTY ENERGY", "NIFTY ENERGY"),
  "metal":       ("Metal", "sector",               "NIFTY METAL", "NIFTY METAL"),
  "realty":      ("Realty", "sector",              "NIFTY REALTY", "NIFTY REALTY"),
  "media":       ("Media", "sector",               "NIFTY MEDIA", "NIFTY MEDIA"),
  "mnc":         ("MNC", "sector",                 "NIFTY MNC", "NIFTY MNC"),
  "cpse":        ("CPSE / PSU", "sector",          "NIFTY CPSE", "NIFTY CPSE"),
  "commodities": ("Commodities", "sector",         "NIFTY COMMODITIES", "NIFTY COMMODITIES"),
  "defence":     ("Defence", "sector",             "NIFTY INDIA DEFENCE", "NIFTY IND DEFENCE"),
  # Thematic indices (added 11-Dec-2026) so every thematic fund maps to an NSE index. Names verified on
  # niftyindices.com. Most have TRI back to 2008 but P/E only from ~2020-22, so their calls show
  # INSUFFICIENT HISTORY until 48 months of P/E exist — they switch on automatically.
  "pse":         ("PSE (PSU stocks)", "theme",     "NIFTY PSE", "NIFTY PSE"),
  "services":    ("Services Sector", "theme",      "NIFTY SERVICES SECTOR", "NIFTY SERV SECTOR"),
  "healthcare":  ("Healthcare", "theme",           "NIFTY HEALTHCARE", "NIFTY HEALTHCARE"),
  "oilgas":      ("Oil & Gas", "theme",            "NIFTY OIL & GAS", "NIFTY OIL AND GAS"),
  "consdur":     ("Consumer Durables", "theme",    "NIFTY CONSUMER DURABLES", "NIFTY CONSR DURBL"),
  "pvtbank":     ("Private Banks", "theme",        "NIFTY PRIVATE BANK", "NIFTY PVT BANK"),
  "manuf":       ("Manufacturing", "theme",        "NIFTY INDIA MANUFACTURING", "NIFTY INDIA MFG"),
  "translog":    ("Transportation & Logistics", "theme", "NIFTY TRANSPORTATION & LOGISTICS", "NIFTY TRANS LOGIS"),
  "housing":     ("Housing", "theme",              "NIFTY HOUSING", "NIFTY HOUSING"),
  "digital":     ("India Digital", "theme",        "NIFTY INDIA DIGITAL", "NIFTY IND DIGITAL"),
  "mobility":    ("Mobility", "theme",             "NIFTY MOBILITY", "NIFTY MOBILITY"),
  "tourism":     ("Tourism", "theme",              "NIFTY INDIA TOURISM", "NIFTY IND TOURISM"),
  "capmkt":      ("Capital Markets", "theme",      "NIFTY CAPITAL MARKETS", "NIFTY CAPITAL MKT"),
  "chem":        ("Chemicals", "theme",            "NIFTY CHEMICALS", "NIFTY CHEMICALS"),
  "ev":          ("EV & New-Age Auto", "theme",    "NIFTY EV & NEW AGE AUTOMOTIVE", "NIFTY EV"),
  "rural":       ("Rural", "theme",                "NIFTY RURAL", "NIFTY RURAL"),
  "noncyc":      ("Non-Cyclical Consumer", "theme","NIFTY NON-CYCLICAL CONSUMER", "NIFTY NONCYC CONS"),
  "esg":         ("ESG (Nifty100 ESG)", "theme",   "NIFTY100 ESG", "NIFTY100 ESG"),
}

# Cyclical sectors for the HIGH-CONVICTION BUY (defensives like FMCG / Media failed the test)
CYCLICAL = {"metal", "commodities", "energy", "auto", "it", "bank", "psubank", "pharma", "infra", "cpse", "finserv",
            # thematic cyclicals (added 11-Dec-2026; not in the original 2007-26 test — tracked live)
            "pse", "healthcare", "oilgas", "consdur", "pvtbank", "manuf", "translog", "housing", "digital",
            "mobility", "tourism", "capmkt", "chem", "ev"}
HC_TESTED = {"metal", "commodities", "energy", "auto", "it", "bank", "psubank", "pharma", "infra", "cpse", "finserv"}
HC_FROM = "2007-01"
BOOK = {"bank", "psubank", "finserv", "metal", "commodities"}   # P/B also counts as "cheap" for these

def sh(m, k):
    y, mo = map(int, m.split("-")); t = y * 12 + mo - 1 - k
    return "%d-%02d" % (t // 12, t % 12 + 1)

def fetch_pe(b, name, s, e):
    return [(d, pe) for d, pe, _ in fetch_pepb(b, name, s, e)]

def fetch_pepb(b, name, s, e):
    body = json.dumps({"cinfo": "{'name':'%s','startDate':'%s','endDate':'%s','indexName':'%s'}" % (
        name, s.strftime("%d-%b-%Y"), e.strftime("%d-%b-%Y"), name)}).encode()
    for k in range(3):
        try:
            req = urllib.request.Request(b.BASE + "/BackPage/getpepbHistoricaldataDBtoString", data=body, headers={
                "User-Agent": b.UA, "Content-Type": "application/json; charset=utf-8",
                "X-Requested-With": "XMLHttpRequest", "Referer": b.BASE + "/reports/historical-data"})
            j = json.loads(b._op.open(req, timeout=60).read().decode())
            out = []
            for r in j or []:
                try: d = datetime.strptime(r["DATE"].strip(), "%d %b %Y"); pe = float(r["pe"])
                except (ValueError, KeyError, TypeError): continue
                try: pb = float(r.get("pb"))
                except (ValueError, TypeError): pb = None
                out.append((d, pe, pb))
            return out
        except Exception:
            time.sleep(2 + 3 * k)
            try: b._session()
            except Exception: pass
    return []

def month_last(rows):
    m = {}
    for d, v in sorted(rows):
        m[d.strftime("%Y-%m")] = v
    return m

def refresh(root, hist):
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    import build_index_tri as b
    b._session()
    now = datetime.now(IST)
    for iid in BOOK:
        h = hist.get(iid)
        if not h or h.get("pb_done"): continue
        try:
            for y in range(FIRST, now.year):
                rows = fetch_pepb(b, IDX[iid][3], datetime(y, 1, 1), datetime(y, 12, 31)); time.sleep(0.2)
                h.setdefault("pb", {}).update(month_last([(d, v) for d, _, v in rows if v]))
            h["pb_done"] = True
        except Exception as ex:
            print(f"  sector-signals: P/B backfill {iid} failed ({ex})")
    for iid, (_, _, tri_n, pe_n) in IDX.items():
        h = hist.setdefault(iid, {"tri": {}, "pe": {}, "done": []})
        for y in range(FIRST, now.year + 1):
            if y in h["done"]: continue
            e = datetime(y, 12, 31) if y < now.year else now
            try:
                t = month_last(b.fetch_tri(tri_n, datetime(y, 1, 1), e)); time.sleep(0.2)
                rows = fetch_pepb(b, pe_n, datetime(y, 1, 1), e); time.sleep(0.2)
                p = month_last([(d, v) for d, v, _ in rows])
                pbm = month_last([(d, v) for d, _, v in rows if v])
            except Exception as ex:
                print(f"  sector-signals: {tri_n} {y} failed ({ex})"); continue
            h["tri"].update(t); h["pe"].update(p)
            if iid in BOOK: h.setdefault("pb", {}).update(pbm)
            if y < now.year:
                if t or p: h["done"].append(y)
                else:
                    em = h.setdefault("empty", {}); em[str(y)] = em.get(str(y), 0) + 1
                    if em[str(y)] >= 3: h["done"].append(y)
    return hist

def signals_at(hist, iid, t):
    T, P, N = hist[iid]["tri"], hist[iid]["pe"], hist["nifty50"]["tri"]
    need = [t, sh(t, 3), sh(t, 6), sh(t, 24)]
    if not all(k in T and k in N for k in need) or t not in P: return None
    ph = [P[k] for k in P if sh(t, 120) <= k <= t]
    if len(ph) < 48: return None
    sd = st.pstdev(ph) or 1e-9
    rel = lambda a: (T[t] / T[a]) / (N[t] / N[a]) - 1
    out = {"z": (P[t] - st.mean(ph)) / sd, "pe": P[t], "pe_median": st.median(ph),
           "rel3": rel(sh(t, 3)), "rel6": rel(sh(t, 6)), "rel24": rel(sh(t, 24)), "rz": None, "eps12": None,
           "rel12": rel(sh(t, 12)) if sh(t, 12) in T and sh(t, 12) in N else None}
    NP = hist["nifty50"]["pe"]
    rw = [P[k] / NP[k] for k in P if sh(t, 120) <= k <= t and k in NP and NP[k]]
    if t in NP and NP[t] and len(rw) >= 48:
        out["rz"] = (P[t] / NP[t] - st.mean(rw)) / (st.pstdev(rw) or 1e-9)
    B = hist[iid].get("pb", {}); out["bz"] = None
    bw = [B[k] for k in B if sh(t, 120) <= k <= t]
    if t in B and len(bw) >= 48:
        out["bz"] = (B[t] - st.mean(bw)) / (st.pstdev(bw) or 1e-9)
    a = sh(t, 12)
    if a in T and a in P and P[a] and P[t]:
        out["eps12"] = (T[t] / P[t]) / (T[a] / P[a]) - 1   # earnings proxy: index level / P/E
    return out

def is_hc(iid, s):
    """HIGH-CONVICTION BUY: cyclical + dry + cheap (own or vs Nifty) + earnings down >= 5% in 12M."""
    if iid not in CYCLICAL or s.get("eps12") is None: return False
    cheap = s["z"] < -0.5 or (s.get("rz") is not None and s["rz"] < -0.5) \
        or (iid in BOOK and s.get("bz") is not None and s["bz"] < -0.5)
    return s["rel24"] < -0.10 and cheap and s["eps12"] <= -0.05

def hc_evidence(hist):
    """Backtest of the HIGH-CONVICTION BUY since 2007: next-12M return vs Nifty 50, by period."""
    N = hist["nifty50"]["tri"]; v = {"2007-16": [], "2017-now": []}; ep = set()
    for t in sorted(k for k in N if k >= HC_FROM):
        f = sh(t, -12)
        if f not in N: continue
        for iid in HC_TESTED:
            if iid not in hist: continue
            s = signals_at(hist, iid, t); T = hist[iid]["tri"]
            if not s or f not in T or not is_hc(iid, s): continue
            v["2007-16" if t < "2017-01" else "2017-now"].append((T[f] / T[t]) / (N[f] / N[t]) - 1); ep.add((iid, t[:4]))
    allv = v["2007-16"] + v["2017-now"]
    st_ = lambda x: {"n": len(x), "median": round(100 * st.median(x), 1), "avg": round(100 * st.mean(x), 1),
                     "beat_pct": round(100 * sum(r > 0 for r in x) / len(x))} if x else None
    return {"since": HC_FROM, "sector_years": len(ep), "all": st_(allv), "periods": {k: st_(x) for k, x in v.items()}}

def classify(s):
    dry, cheap, turn = s["rel24"] < -0.10, s["z"] < -0.5, s["rel3"] > 0
    hot = s["rel24"] > 0.20 and s["z"] > 0.5
    if s["z"] > 2: return "EXPENSIVE — NO NEW MONEY", dry, cheap, turn
    if hot: return "AVOID / TRIM", dry, cheap, turn
    if dry and cheap and turn: return "ENTER", dry, cheap, turn
    if dry and cheap: return "WAIT FOR TURN", dry, cheap, turn
    if cheap: return "WATCH (cheap)", dry, cheap, turn
    return "NEUTRAL", dry, cheap, turn

def evidence(hist):
    """Backtest of each call bucket: forward 12M return vs Nifty 50, monthly signals."""
    N = hist["nifty50"]["tri"]; buckets = {}
    months = sorted(k for k in N if k >= "2016-01")
    for t in months:
        f = sh(t, -12)
        if f not in N: continue
        for iid in IDX:
            if iid == "nifty50": continue
            s = signals_at(hist, iid, t); T = hist[iid]["tri"]
            if not s or f not in T: continue
            call = classify(s)[0]
            buckets.setdefault(call, []).append((T[f] / T[t]) / (N[f] / N[t]) - 1)
            buckets.setdefault("ALL", []).append((T[f] / T[t]) / (N[f] / N[t]) - 1)
    return {k: {"n": len(v), "avg": round(100 * st.mean(v), 1), "median": round(100 * st.median(v), 1),
                "beat_pct": round(100 * sum(x > 0 for x in v) / len(v))} for k, v in buckets.items() if len(v) >= 5}

def live_log(root, hist, items, t):
    """Forward (live) record, started Dec-2026: once per month, snapshot each sector's call with its TRI and
    Nifty 50 TRI; 12 months later score it (beat Nifty or not). Never rewritten, so it is an honest track record."""
    p = os.path.join(root, "data", "history", "_hc_log.json")
    try: log = json.load(open(p))
    except Exception: log = {"started": t, "calls": []}
    N = hist["nifty50"]["tri"]
    have = {(c["month"], c["id"]) for c in log["calls"]}
    for i in items:
        if i.get("call") == "INSUFFICIENT HISTORY" or (t, i["id"]) in have: continue
        T = hist.get(i["id"], {}).get("tri", {})
        if t not in T or t not in N: continue
        log["calls"].append({"month": t, "id": i["id"], "label": i["label"], "call": i["call"], "hc": bool(i.get("hc")),
                             "sip_cheap": bool(i.get("cheap")) or (i.get("rpe_z") is not None and i["rpe_z"] < -0.5),
                             "sip_tier": i.get("sip_tier"), "tri": T[t], "nifty": N[t]})
    for c in log["calls"]:
        f = sh(c["month"], -12); T = hist.get(c["id"], {}).get("tri", {})
        if "rel12" not in c and f in T and f in N:
            c["rel12"] = round(100 * ((T[f] / c["tri"]) / (N[f] / c["nifty"]) - 1), 2)
    with open(p, "w") as fh: json.dump(log, fh, separators=(",", ":"))
    def summ(sel):
        v = [c for c in log["calls"] if sel(c)]; r = [c["rel12"] for c in v if "rel12" in c]
        return {"signals": len(v), "resolved": len(r), "beat_pct": round(100 * sum(x > 0 for x in r) / len(r)) if r else None,
                "median": round(st.median(r), 1) if r else None,
                "open": sorted({c["label"] for c in v if "rel12" not in c and c["month"] == t})}
    return {"started": log["started"], "high_conviction": summ(lambda c: c["hc"]),
            "sip_pick": summ(lambda c: c.get("sip_tier") in ("strong", "top")),
            "sip_cheap": summ(lambda c: c["sip_cheap"]), "enter_old": summ(lambda c: c["call"] == "ENTER")}

def run(root):
    p = os.path.join(root, "data", "history", "_sector_hist.dat")
    try: hist = json.load(open(p))
    except Exception: hist = {}
    try:
        hist = refresh(root, hist)
    except Exception as e:
        print(f"  sector-signals refresh failed ({e}) — using stored history")
    os.makedirs(os.path.dirname(p), exist_ok=True)
    with open(p, "w") as fh: json.dump(hist, fh, separators=(",", ":"))
    N = hist["nifty50"]["tri"]; t = max(N)
    out = {"v": 1, "generated_ist": datetime.now(IST).isoformat(), "as_of": t,
           "rules": {"dry": "24M return trails Nifty 50 by >10%", "cheap": "P/E z < -0.5 vs 10-yr history",
                     "turning": "3M return ahead of Nifty 50", "hot": "24M ahead >20% and P/E z > 0.5",
                     "exit": "P/E z > 2"},
           "evidence": evidence(hist), "hc_evidence": hc_evidence(hist),
           "hc_rule": "Cyclical sector + 24M trails Nifty 50 by >10% + cheap (P/E z < -0.5 vs own 10y, or vs Nifty; for banks/fin services/metals/commodities P/B z < -0.5 also counts) + earnings down >=5% in 12M. Hold 12 months.",
           "items": []}
    for iid, (label, group, _, _) in IDX.items():
        if iid == "nifty50": continue
        s = signals_at(hist, iid, t)
        if not s:
            out["items"].append({"id": iid, "label": label, "group": group, "call": "INSUFFICIENT HISTORY"}); continue
        call, dry, cheap, turn = classify(s)
        out["items"].append({"id": iid, "label": label, "group": group, "call": call,
                             "dry": dry, "cheap": cheap, "turning": turn,
                             "hc": is_hc(iid, s), "cyclical": iid in CYCLICAL,
                             "rpe_z": None if s.get("rz") is None else round(s["rz"], 2),
                             "pb_z": None if s.get("bz") is None else round(s["bz"], 2),
                             "eps12": None if s.get("eps12") is None else round(100 * s["eps12"], 1),
                             "pe": round(s["pe"], 1), "pe_median": round(s["pe_median"], 1), "pe_z": round(s["z"], 2),
                             "rel3": round(100 * s["rel3"], 1), "rel6": round(100 * s["rel6"], 1), "rel24": round(100 * s["rel24"], 1),
                             "rel12": None if s.get("rel12") is None else round(100 * s["rel12"], 1)})
    # SIP tiers (final, 16-Dec-2026; 24M SIP valued at 36M vs the same SIP in Nifty 50 TRI, SIP starts 2007-23):
    #   strong : CONTRA SIP — cyclical + cheap (P/E, rel P/E, or P/B for book sectors) + still lagging Nifty
    #            (avg of 12M & 24M rel return < 0) + earnings down >=5%                  -> 80% beat (2007-15 65% / 2016-23 85%)
    #   top    : VALUE + TREND — one of the 2 sectors cheapest vs Nifty's P/E AND already beating Nifty
    #            (avg of 12M & 24M rel return >= 0)                                       -> 87% beat (83% / 91%)
    #            OR BLED & TURNING — cheap + >20% behind Nifty over 24M + ahead of Nifty over the last 6M
    #            -> 85% beat 2007-23 (71% / 100%), 100% of 19 signals 2015-23 (only ~18 sector-years — small sample)
    #   none   : everything else -> continue existing SIPs, no new (random sector 58%; cheap-but-lagging 62%)
    #   Never a new SIP when a sector is >20% ahead of Nifty over 24M (56% beat — no better than random).
    #   core   : size segments (Large / Mid / Small / Flexi) — SIP at the allocation weights
    secs = [i for i in out["items"] if i.get("group") == "sector" and i.get("rpe_z") is not None]
    top2 = {i["id"] for i in sorted(secs, key=lambda x: x["rpe_z"])[:2]}
    for i in out["items"]:
        if i.get("group") in ("size", "bench"): i["sip_tier"] = "core"; continue
        if i.get("call") in ("INSUFFICIENT HISTORY",) or i.get("call", "").startswith(("AVOID", "EXPENSIVE")): i["sip_tier"] = "none"; continue
        cheap = (i.get("pe_z") is not None and i["pe_z"] < -0.5) or (i.get("rpe_z") is not None and i["rpe_z"] < -0.5) \
            or (i["id"] in BOOK and i.get("pb_z") is not None and i["pb_z"] < -0.5)
        trend = None if i.get("rel12") is None or i.get("rel24") is None else (i["rel12"] + i["rel24"]) / 2
        i["trend"] = None if trend is None else round(trend, 1)
        if i.get("rel24") is not None and i["rel24"] > 20: i["sip_tier"] = "none"; i["run_up"] = True
        elif i["id"] in CYCLICAL and cheap and trend is not None and trend < 0 and i.get("eps12") is not None and i["eps12"] <= -5:
            i["sip_tier"] = "strong"; i["contra"] = "earnings bottom"
        elif cheap and i.get("rel24") is not None and i["rel24"] < -20 and i.get("rel6") is not None and i["rel6"] >= 0:
            i["sip_tier"] = "strong"; i["contra"] = "bled & turning"
        elif i["id"] in top2 and trend is not None and trend >= 0: i["sip_tier"] = "top"
        else: i["sip_tier"] = "none"
    out["sip_rule"] = {"strong": "Contra SIP: cyclical + cheap + still lagging Nifty + earnings down >=5% (80% beat a Nifty SIP), "
                                 "or cheap + >20% behind Nifty (24M) + ahead of Nifty over 6M (85%)",
                       "top": "Value + trend: 2 cheapest vs Nifty P/E that are already beating Nifty (87% beat a Nifty SIP)",
                       "core": "size segment: SIP at allocation weights",
                       "none": "continue existing SIPs, no new (incl. any sector >20% ahead of Nifty over 24M)"}
    order = {"ENTER": 0, "WAIT FOR TURN": 1, "WATCH (cheap)": 2, "NEUTRAL": 3, "AVOID / TRIM": 4, "EXPENSIVE — NO NEW MONEY": 5, "INSUFFICIENT HISTORY": 6}
    out["items"].sort(key=lambda x: (order.get(x["call"], 9), x.get("pe_z", 0)))
    try: out["live"] = live_log(root, hist, out["items"], t)
    except Exception as e: print(f"  sector-signals live log skipped: {e}")
    with open(os.path.join(root, "docs", "sector-signals.json"), "w") as fh:
        json.dump(out, fh, separators=(",", ":"))
    print("  sector-signals: " + ", ".join(f"{i['label']}={i['call']}" for i in out["items"][:6]))
    # Same rules for sectors with NO NSE index (Business Cycle, Gold, Quant) — fund-based. Isolated.
    try:
        sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
        import build_fund_signals
        build_fund_signals.run(root)
    except Exception as e:
        print(f"  build_fund_signals skipped: {e}")
    # Every Sectoral / Thematic fund mapped to an NSE index or scored as a strategy fund. Isolated.
    try:
        import build_theme_funds
        build_theme_funds.run(root)
    except Exception as e:
        print(f"  build_theme_funds skipped: {e}")
    return True

if __name__ == "__main__":
    run(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
