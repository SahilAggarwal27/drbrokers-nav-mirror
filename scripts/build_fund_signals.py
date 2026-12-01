#!/usr/bin/env python3
"""Builds docs/fund-signals.json: the SAME dry / cheap / turning call for sectors that have NO
NSE index (Business Cycle, Gold, Quant), using a "fund index" built from AMFI NAVs.

Fund index : each month, the MEDIAN month-on-month NAV return of every Growth (non-Direct)
             scheme whose name matches the theme, chain-linked (manager bias averages out;
             scheme-code changes only drop that fund for one month).
DRY        : 24M return trails Nifty 50 TRI by > 10%                      (same as NSE rows)
TURNING    : 3M return ahead of Nifty 50 TRI                              (same as NSE rows)
CHEAP      : no P/E for a fund basket, so the price stretch is used instead (same proxy as the
             International tab): z-score of price / own 60M average vs its trailing 10-yr
             history < -0.5
ENTER / WAIT FOR TURN / WATCH / NEUTRAL / AVOID / EXPENSIVE: identical thresholds.

Honesty gate: the price-based "cheap" is back-tested on the 20 NSE indices (where P/E is
known). Only if its ENTER calls beat Nifty clearly more often than the baseline is the file
marked validated=true; otherwise the page caps FUND-BASED ENTER / WAIT at WATCH.

Data: AMFI's own NAV history report, one ~6-day month-end window per month (all schemes),
persisted in data/history/_fund_sig_hist.dat. Past months are fetched once (MAX_NEW per run,
so the first seed spreads over a few runs); the current month is refreshed every run.
Nifty 50 TRI comes from data/history/_sector_hist.dat (build_sector_signals.py)."""
import os, re, json, math, time, statistics as st, urllib.request
import concurrent.futures as cf
from datetime import datetime, timedelta, timezone, date

IST = timezone(timedelta(hours=5, minutes=30))
AMFI_HIST = "https://portal.amfiindia.com/DownloadNAVHistoryReport_Po.aspx?frmdt={f}&todt={t}"
FIRST = "2013-01"
MAX_NEW = 60            # past months fetched per run (each window is ~5 MB, 4 in parallel)

# id -> (label, include regex, exclude regex)
GROUPS = {
  "bizcycle": ("Business Cycle", r"business cycle", None),
  "gold":     ("Gold", r"\bgold\b", r"world|mining|miners|silver|multi|asset alloc|international|global|overseas|income|hybrid|balanced"),
  "quant":    ("Quant / Factor", r"\bquant fund\b|nippon india quant|reliance quant", None),
}
BAD = re.compile(r"\bdirect\b|idcw|dividend|bonus|payout|reinvest|segregated|unclaimed", re.I)
MON = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]


def sh(m, k):
    y, mo = map(int, m.split("-")); t = y * 12 + mo - 1 - k
    return "%d-%02d" % (t // 12, t % 12 + 1)


def group_of(name):
    n = name.lower()
    if BAD.search(n) or "growth" not in n: return None
    for gid, (_, inc, exc) in GROUPS.items():
        if re.search(inc, n) and not (exc and re.search(exc, n)):
            return gid
    return None


def fetch_month(m, today):
    y, mo = map(int, m.split("-"))
    last = date(y, mo, 28)
    while (last + timedelta(days=1)).month == mo: last += timedelta(days=1)
    if last > today: last = today
    first = last - timedelta(days=6)
    fmt = lambda d: "%02d-%s-%d" % (d.day, MON[d.month - 1], d.year)
    url = AMFI_HIST.format(f=fmt(first), t=fmt(last))
    for k in range(4):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
            txt = urllib.request.urlopen(req, timeout=180).read().decode("utf-8", "replace")
            break
        except Exception:
            if k == 3: raise
            time.sleep(3 + 5 * k)
    navs, names = {}, {}
    for line in txt.splitlines():
        p = line.split(";")
        if len(p) < 8 or not p[0].strip().isdigit(): continue
        g = group_of(p[1])
        if not g: continue
        try:
            v = float(p[-2]); d = datetime.strptime(p[-1].strip(), "%d-%b-%Y")
        except ValueError:
            continue
        if v <= 0: continue
        c = p[0].strip()
        if c not in navs or d >= navs[c][0]: navs[c] = (d, v)
        names[c] = (p[1].strip(), g)
    return {c: v for c, (d, v) in navs.items()}, names


def refresh(hist, max_new=MAX_NEW):
    today = datetime.now(IST).date()
    cur = today.strftime("%Y-%m")
    M = hist.setdefault("m", {}); N = hist.setdefault("names", {})
    todo, m = [], FIRST
    while m < cur:
        if m not in M: todo.append(m)
        m = sh(m, -1)
    todo = sorted(todo, reverse=True)[:max_new] + [cur]   # newest gaps first
    def one(m):
        try: return m, fetch_month(m, today), None
        except Exception as e: return m, None, e
    with cf.ThreadPoolExecutor(4) as ex:          # AMFI windows take ~25 s each
        for m, res, err in ex.map(one, todo):
            if err:
                print(f"  fund-signals: AMFI {m} failed ({err})"); continue
            navs, names = res
            if not navs and m != cur:
                print(f"  fund-signals: AMFI {m} returned no matching schemes"); continue
            M[m] = navs; N.update({c: list(v) for c, v in names.items()})
    return hist


def fund_index(hist, gid):
    """Chain-linked median monthly return of all funds in the group -> {month: level}."""
    M, N = hist["m"], hist["names"]
    ing = lambda m: [c for c in M[m] if N.get(c, [None, None])[1] == gid]
    out, lvl, prev = {}, None, None
    for m in sorted(M):
        if lvl is not None and prev is not None:      # a missing month is bridged (2-month return)
            rs = [M[m][c] / M[prev][c] - 1 for c in ing(m) if M[prev].get(c)]
            rs = [r for r in rs if -0.6 < r < 0.6]
            if rs:
                lvl *= 1 + st.median(rs); out[m] = lvl
            else:
                out, lvl = {}, None            # break in the chain -> restart
        if lvl is None and ing(m):
            out, lvl = {m: 100.0}, 100.0
        prev = m
    return out


def count_funds(hist, gid, m):
    return sum(1 for c in hist["m"].get(m, {}) if hist["names"].get(c, [None, None])[1] == gid)


def signals_at(T, N, t):
    need = [t, sh(t, 3), sh(t, 6), sh(t, 24)]
    if not all(k in T and k in N for k in need): return None
    dev = {}
    for k in T:
        if sh(t, 120) <= k <= t:
            w = [T[sh(k, i)] for i in range(60) if sh(k, i) in T]
            if len(w) >= 54: dev[k] = math.log(T[k] / st.mean(w))
    if t not in dev or len(dev) < 48: return None
    d = list(dev.values()); sd = st.pstdev(d) or 1e-9
    rel = lambda a: (T[t] / T[a]) / (N[t] / N[a]) - 1
    return {"z": (dev[t] - st.mean(d)) / sd, "vs_avg": math.exp(dev[t]) - 1,
            "rel3": rel(sh(t, 3)), "rel6": rel(sh(t, 6)), "rel24": rel(sh(t, 24))}


def classify(s):
    dry, cheap, turn = s["rel24"] < -0.10, s["z"] < -0.5, s["rel3"] > 0
    hot = s["rel24"] > 0.20 and s["z"] > 0.5
    if s["z"] > 2: return "EXPENSIVE — NO NEW MONEY", dry, cheap, turn
    if hot: return "AVOID / TRIM", dry, cheap, turn
    if dry and cheap and turn: return "ENTER", dry, cheap, turn
    if dry and cheap: return "WAIT FOR TURN", dry, cheap, turn
    if cheap: return "WATCH (cheap)", dry, cheap, turn
    return "NEUTRAL", dry, cheap, turn


def evidence(series, N, start="2016-01"):
    buckets = {}
    for t in sorted(k for k in N if k >= start):
        f = sh(t, -12)
        if f not in N: continue
        for T in series.values():
            s = signals_at(T, N, t)
            if not s or f not in T: continue
            x = (T[f] / T[t]) / (N[f] / N[t]) - 1
            buckets.setdefault(classify(s)[0], []).append(x)
            buckets.setdefault("ALL", []).append(x)
    return {k: {"n": len(v), "avg": round(100 * st.mean(v), 1), "median": round(100 * st.median(v), 1),
                "beat_pct": round(100 * sum(x > 0 for x in v) / len(v))} for k, v in buckets.items() if len(v) >= 5}


def run(root, max_new=MAX_NEW):
    hp = os.path.join(root, "data", "history", "_fund_sig_hist.dat")
    try: hist = json.load(open(hp))
    except Exception: hist = {}
    try:
        hist = refresh(hist, max_new)
    except Exception as e:
        print(f"  fund-signals refresh failed ({e}) — using stored history")
    os.makedirs(os.path.dirname(hp), exist_ok=True)
    with open(hp, "w") as fh: json.dump(hist, fh, separators=(",", ":"))

    sec = json.load(open(os.path.join(root, "data", "history", "_sector_hist.dat")))
    N = sec["nifty50"]["tri"]
    # Price-based "cheap" tested on the NSE indices (P/E-free) — the honesty gate.
    nse = {k: v["tri"] for k, v in sec.items() if k != "nifty50" and v.get("tri")}
    ev_nse = evidence(nse, N)
    base, ent = ev_nse.get("ALL"), ev_nse.get("ENTER")
    validated = bool(base and ent and ent["n"] >= 20 and ent["beat_pct"] >= base["beat_pct"] + 5 and ent["median"] > 0)

    series = {g: fund_index(hist, g) for g in GROUPS}
    months = [m for m in (series[g] for g in GROUPS) if m]
    t = min(max(N), *(max(s) for s in months)) if months else max(N)
    out = {"v": 1, "generated_ist": datetime.now(IST).isoformat(), "as_of": t,
           "basis": "FUND-BASED: median NAV of all Growth (non-Direct) schemes in the theme, AMFI data",
           "rules": {"dry": "24M return trails Nifty 50 TRI by >10%",
                     "cheap": "price / own 60M average, z vs 10-yr history < -0.5 (no P/E for fund baskets)",
                     "turning": "3M return ahead of Nifty 50 TRI",
                     "hot": "24M ahead >20% and z > 0.5", "exit": "z > 2"},
           "validated": validated,
           "validation_rule": "price-based ENTER on the NSE indices: >=20 cases, beat rate >= baseline +5 pts, median > 0",
           "evidence": {"price_on_nse": ev_nse, "fund_rows": evidence(series, N)},
           "items": []}
    for gid, (label, _, _) in GROUPS.items():
        T = series[gid]
        s = signals_at(T, N, t) if T else None
        base_it = {"id": gid, "label": label, "group": "sector", "basis": "FUND",
                   "funds_n": count_funds(hist, gid, t), "since": min(T) if T else None}
        if not s:
            base_it["call"] = "INSUFFICIENT HISTORY"; out["items"].append(base_it); continue
        call, dry, cheap, turn = classify(s)
        base_it.update({"call": call, "dry": dry, "cheap": cheap, "turning": turn, "z": round(s["z"], 2),
                        "vs_avg": round(100 * s["vs_avg"], 1), "rel3": round(100 * s["rel3"], 1),
                        "rel6": round(100 * s["rel6"], 1), "rel24": round(100 * s["rel24"], 1)})
        out["items"].append(base_it)
    with open(os.path.join(root, "docs", "fund-signals.json"), "w") as fh:
        json.dump(out, fh, separators=(",", ":"))
    print(f"  fund-signals (validated={validated}): " + ", ".join(f"{i['label']}={i['call']}" for i in out["items"]))
    return True


if __name__ == "__main__":
    run(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
