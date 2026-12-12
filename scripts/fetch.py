# MacSira veri toplayici: her ligin ilk 5 takimi, birikimli istatistik.
# Her calismada en fazla BUDGET istek kullanir, kaldigi yerden devam eder.
import os, json, time, urllib.request
from datetime import datetime, timezone

KEY = os.environ["API_FOOTBALL_KEY"].strip()
SEASON = int(os.environ.get("SEASON", "2024"))
BUDGET = int(os.environ.get("BUDGET", "90"))
LEAGUES = {39: "ING", 140: "ISP", 135: "ITA", 78: "ALM", 61: "FRA",
           203: "TUR", 88: "HOL", 94: "POR", 144: "BEL", 40: "ING2"}
CACHE, OUT = "data/cache.json", "data/stats.json"
used = 0

class Stop(Exception):
    pass

def get(path):
    global used
    if used >= BUDGET:
        raise Stop("butce bitti")
    used += 1
    time.sleep(6.5)  # ucretsiz plan: dakikada 10 istek
    req = urllib.request.Request("https://v3.football.api-sports.io" + path,
                                 headers={"x-apisports-key": KEY})
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            d = json.load(r)
    except Exception as e:  # 429 (gunluk limit) vb.: dur, eldekini kaydet
        raise Stop(f"istek hatasi: {e}")
    if d.get("errors"):
        raise Stop(f"API hatasi: {d['errors']}")
    return d["response"]

def num(v):
    if v is None:
        return 0
    if isinstance(v, str):
        v = v.strip("%") or 0
    return float(v)

os.makedirs("data", exist_ok=True)
c = json.load(open(CACHE)) if os.path.exists(CACHE) else {}
if c.get("season") != SEASON:
    c = {"season": SEASON, "teams": {}, "fixtures": {}, "fxstats": {}}
T, F, S = c["teams"], c["fixtures"], c["fxstats"]

try:
    # 1) Her ligin ilk 5 takimi (puan durumu)
    for lid, code in LEAGUES.items():
        if any(t["lid"] == lid for t in T.values()):
            continue
        table = get(f"/standings?league={lid}&season={SEASON}")[0]["league"]["standings"][0]
        for row in table[:5]:
            T[str(row["team"]["id"])] = {"name": row["team"]["name"], "lid": lid, "lc": code}
    # 2) Sezon toplamlari (kart)
    for tid, t in T.items():
        if "ts" in t:
            continue
        s = get(f"/teams/statistics?league={t['lid']}&season={SEASON}&team={tid}")
        cards = lambda k: sum(int(v.get("total") or 0) for v in (s["cards"][k] or {}).values())
        t["ts"] = {"played": s["fixtures"]["played"]["total"] or 0,
                   "yellow": cards("yellow"), "red": cards("red"),
                   "pen": s["penalty"]["total"] or 0}
    # 3) Bitmis lig maclari listesi (ev sahibi/deplasman ve rakip adlariyla)
    for tid, t in T.items():
        if F.get(tid) and "h" in F[tid][0]:
            continue
        fx = get(f"/fixtures?league={t['lid']}&season={SEASON}&team={tid}&status=FT")
        rows = []
        for x in fx:
            home = x["teams"]["home"]["id"] == int(tid)
            hg, ag = x["goals"]["home"], x["goals"]["away"]
            rows.append({"id": x["fixture"]["id"], "date": x["fixture"]["date"],
                         "hid": x["teams"]["home"]["id"], "aid": x["teams"]["away"]["id"],
                         "h": x["teams"]["home"]["name"], "a": x["teams"]["away"]["name"],
                         "hg": hg, "ag": ag,
                         "gf": hg if home else ag, "ga": ag if home else hg})
        F[tid] = sorted(rows, key=lambda m: m["date"], reverse=True)
    # 4) Mac istatistikleri: once her takimin en yeni maclari, sirayla
    depth = 0
    while True:
        todo = [F[tid][depth]["id"] for tid in F if depth < len(F[tid]) and str(F[tid][depth]["id"]) not in S]
        if not todo and all(depth >= len(v) for v in F.values()):
            break
        for fid in dict.fromkeys(todo):
            st = get(f"/fixtures/statistics?fixture={fid}")
            S[str(fid)] = {str(tm["team"]["id"]): {x["type"]: x["value"] for x in tm["statistics"]} for tm in st}
        depth += 1
except Stop as e:
    print("Durdu:", e)

json.dump(c, open(CACHE, "w"), ensure_ascii=False)

# 5) Uygulamanin okuyacagi ozet dosya (sezon basindan itibaren birikimli)
def avg(vals):
    return round(sum(vals) / len(vals), 2) if vals else None

def pct(flags):
    return round(100 * sum(flags) / len(flags), 1) if flags else None

def son(m):
    x = S.get(str(m["id"]), {})
    hc, ac = x.get(str(m["hid"]), {}).get("Corner Kicks"), x.get(str(m["aid"]), {}).get("Corner Kicks")
    return {"d": m["date"][:10], "h": m["h"], "a": m["a"], "hg": m["hg"], "ag": m["ag"],
            "hc": None if not x else int(num(hc)), "ac": None if not x else int(num(ac))}

out = []
for tid, t in T.items():
    ms = F.get(tid, [])
    sc = [m for m in ms if m["gf"] is not None and m["ga"] is not None]
    st = [S[str(m["id"])][tid] for m in ms if str(m["id"]) in S and tid in S[str(m["id"])]]
    ts = t.get("ts", {})
    p = ts.get("played") or 0
    n = len(sc)
    out.append({"id": int(tid), "name": t["name"], "lc": t["lc"], "played": n, "stats": {
        "gol":    {"v": avg([m["gf"] for m in sc]), "n": n},
        "yenen":  {"v": avg([m["ga"] for m in sc]), "n": n},
        "korner": {"v": avg([num(x.get("Corner Kicks")) for x in st]), "n": len(st)},
        "ofsayt": {"v": avg([num(x.get("Offsides")) for x in st]), "n": len(st)},
        "kart":   {"v": round((ts["yellow"] + ts["red"]) / p, 2) if p else None, "n": p},
        "penalti": {"v": round(ts["pen"] / p, 2) if p else None, "n": p},
        "kg":     {"v": pct([m["gf"] > 0 and m["ga"] > 0 for m in sc]), "n": n},
        "ust25":  {"v": pct([m["gf"] + m["ga"] > 2.5 for m in sc]), "n": n},
        "alt25":  {"v": pct([m["gf"] + m["ga"] < 2.5 for m in sc]), "n": n},
        "ust15":  {"v": pct([m["gf"] + m["ga"] > 1.5 for m in sc]), "n": n},
        "ust35":  {"v": pct([m["gf"] + m["ga"] > 3.5 for m in sc]), "n": n},
        "cs":     {"v": pct([m["ga"] == 0 for m in sc]), "n": n},
        "fts":    {"v": pct([m["gf"] == 0 for m in sc]), "n": n},
        "sut":    {"v": avg([num(x.get("Total Shots")) for x in st]), "n": len(st)},
        "isut":   {"v": avg([num(x.get("Shots on Goal")) for x in st]), "n": len(st)},
        "faul":   {"v": avg([num(x.get("Fouls")) for x in st]), "n": len(st)},
        "top":    {"v": avg([num(x.get("Ball Possession")) for x in st]), "n": len(st)}},
        "son10": [son(m) for m in sc[:10] if "h" in m]})

total = sum(len(v) for v in F.values())
done = sum(1 for v in F.values() for m in v if str(m["id"]) in S)
json.dump({"season": SEASON, "updated": datetime.now(timezone.utc).isoformat(timespec="minutes"),
           "progress": {"mac_istatistik": done, "toplam": total}, "teams": out},
          open(OUT, "w"), ensure_ascii=False, indent=1)
print(f"Istek: {used} | takim: {len(T)} | mac istatistigi: {done}/{total}")
