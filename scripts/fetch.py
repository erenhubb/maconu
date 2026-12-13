# MacSira veri toplayici: her ligin ilk 5 takimi, birikimli istatistik.
# Her calismada en fazla BUDGET istek kullanir, kaldigi yerden devam eder.
import os, json, time, urllib.request, urllib.error
from datetime import datetime, timezone

KEY = os.environ["API_FOOTBALL_KEY"].strip()
SEASON = int(os.environ.get("SEASON", "2024"))
BUDGET = int(os.environ.get("BUDGET", "90"))
LEAGUES = {39: "ING", 140: "ISP", 135: "ITA", 78: "ALM", 61: "FRA",
           203: "TUR", 88: "HOL", 94: "POR", 144: "BEL", 40: "ING2"}
# Avrupa kupalari: ayri siralama, lig siralamalarina karismaz
EURO = {2: "UCL", 3: "UEL", 848: "UECL"}
CACHE, OUT = "data/cache.json", "data/stats.json"
used = 0

class Stop(Exception):
    pass

STOP = None   # neden durdugumuz (status.json'a yazilir)
FATAL = False # gercek hata mi (alarm icin), yoksa normal dur mu (butce/gunluk limit)

def get(path):
    """API'ye istek atar. Gecici hatalarda (internet, sunucu 5xx, dakikalik limit)
    bekleyip tekrar dener; gunluk limit veya butce bitince durur."""
    global used, FATAL
    if used >= BUDGET:
        raise Stop("butce bitti")
    for attempt in range(1, 5):          # en fazla 4 deneme
        used += 1
        time.sleep(6.5)  # ucretsiz plan: dakikada 10 istek
        req = urllib.request.Request("https://v3.football.api-sports.io" + path,
                                     headers={"x-apisports-key": KEY})
        try:
            with urllib.request.urlopen(req, timeout=30) as r:
                d = json.load(r)
        except urllib.error.HTTPError as e:
            if e.code == 429 or e.code >= 500:
                wait = 65 if e.code == 429 else 20 * attempt
                print(f"Gecici hata {e.code}, {wait}s sonra tekrar ({attempt}/4)")
                time.sleep(wait); continue
            FATAL = True
            raise Stop(f"HTTP {e.code}")
        except Exception as e:           # internet kopmasi, zaman asimi vb.
            print(f"Baglanti hatasi: {e}, {20*attempt}s sonra tekrar ({attempt}/4)")
            time.sleep(20 * attempt); continue
        err = d.get("errors")
        if err:
            txt = json.dumps(err, ensure_ascii=False)
            if isinstance(err, dict) and "rateLimit" in err:   # dakikalik limit: bekle
                print("Dakikalik limit, 65s bekleniyor"); time.sleep(65); continue
            if isinstance(err, dict) and "requests" in err:    # gunluk limit: normal dur
                raise Stop("gunluk limit")
            FATAL = True
            raise Stop(f"API hatasi: {txt}")
        return d["response"]
    FATAL = True
    raise Stop("4 denemede de basarisiz")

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
E = c.setdefault("euro", {})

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
    # 3b) Avrupa kupalari: bitmis maclar (lig asamasi ve sonrasi; eleme turlari haric)
    for lid, code in EURO.items():
        if code in E and E[code].get("fx"):
            continue
        fx = get(f"/fixtures?league={lid}&season={SEASON}&status=FT-AET-PEN")
        ls = [x["fixture"]["date"] for x in fx if str(x["league"].get("round", "")).startswith("League Stage")]
        start = min(ls) if ls else ""
        rows = []
        for x in fx:
            if x["fixture"]["date"] < start:
                continue
            rows.append({"id": x["fixture"]["id"], "date": x["fixture"]["date"],
                         "hid": x["teams"]["home"]["id"], "aid": x["teams"]["away"]["id"],
                         "h": x["teams"]["home"]["name"], "a": x["teams"]["away"]["name"],
                         "hg": x["goals"]["home"], "ag": x["goals"]["away"]})
        E[code] = {"lid": lid, "fx": sorted(rows, key=lambda m: m["date"], reverse=True), "ts": {}}
    # 3c) Avrupa: takim sezon toplamlari (kart, penalti) - bir kerelik
    for code, ec in E.items():
        ids = {str(m["hid"]) for m in ec["fx"]} | {str(m["aid"]) for m in ec["fx"]}
        for tid in sorted(ids):
            if tid in ec["ts"]:
                continue
            s2 = get(f"/teams/statistics?league={ec['lid']}&season={SEASON}&team={tid}")
            cards = lambda k: sum(int(v.get("total") or 0) for v in (s2["cards"][k] or {}).values())
            ec["ts"][tid] = {"played": s2["fixtures"]["played"]["total"] or 0,
                             "yellow": cards("yellow"), "red": cards("red"),
                             "pen": s2["penalty"]["total"] or 0}
    # 4) Mac istatistikleri: lig ve Avrupa kuyruklari sirayla (biri digerini bekletmesin)
    lq = []
    mx = max([len(v) for v in F.values()] or [0])
    for depth in range(mx):
        for tid in F:
            if depth < len(F[tid]) and str(F[tid][depth]["id"]) not in S:
                lq.append(F[tid][depth]["id"])
    eq = []
    for code in E:
        eq += [m for m in E[code]["fx"] if str(m["id"]) not in S]
    eq = [m["id"] for m in sorted(eq, key=lambda m: m["date"], reverse=True)]
    queue = []
    for i in range(max(len(lq), len(eq))):
        if i < len(lq): queue.append(lq[i])
        if i < len(eq): queue.append(eq[i])
    for fid in dict.fromkeys(queue):
        if str(fid) in S:
            continue
        st = get(f"/fixtures/statistics?fixture={fid}")
        S[str(fid)] = {str(tm["team"]["id"]): {x["type"]: x["value"] for x in tm["statistics"]} for tm in st}
except Stop as e:
    STOP = str(e)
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

def team_out(tid, name, lc, ms, ts):
    sc = [m for m in ms if m["gf"] is not None and m["ga"] is not None]
    st = [S[str(m["id"])][tid] for m in ms if str(m["id"]) in S and tid in S[str(m["id"])]]
    p = ts.get("played") or 0
    n = len(sc)
    return {"id": int(tid), "name": name, "lc": lc, "played": n, "stats": {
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
        "son10": [son(m) for m in sc[:10] if "h" in m]}

out = [team_out(tid, t["name"], t["lc"], F.get(tid, []), t.get("ts", {})) for tid, t in T.items()]

comps = {}
for code, ec in E.items():
    names, per = {}, {}
    for m in ec["fx"]:
        for side, oth in (("h", "a"), ("a", "h")):
            tid = str(m[side + "id"])
            names[tid] = m[side]
            g1, g2 = m[side + "g"], m[oth + "g"]
            per.setdefault(tid, []).append(dict(m, gf=g1, ga=g2))
    teams = [team_out(tid, names[tid], code, per[tid], ec["ts"].get(tid, {})) for tid in per]
    done_e = sum(1 for m in ec["fx"] if str(m["id"]) in S)
    comps[code] = {"progress": {"mac_istatistik": done_e, "toplam": len(ec["fx"])}, "teams": teams}

total = sum(len(v) for v in F.values())
done = sum(1 for v in F.values() for m in v if str(m["id"]) in S)
json.dump({"season": SEASON, "updated": datetime.now(timezone.utc).isoformat(timespec="minutes"),
           "progress": {"mac_istatistik": done, "toplam": total}, "teams": out, "comps": comps},
          open(OUT, "w"), ensure_ascii=False, indent=1)
print(f"Istek: {used} | takim: {len(T)} | mac istatistigi: {done}/{total} | avrupa: " +
      ", ".join(f"{k} {v['progress']['mac_istatistik']}/{v['progress']['toplam']} ({len(v['teams'])} takim)" for k, v in comps.items()))

# 6) Saglik dosyasi: zamanlayici ve alarm sistemi bunu okur
json.dump({"updated": datetime.now(timezone.utc).isoformat(timespec="minutes"),
           "ok": not FATAL, "stop": STOP, "requests": used,
           "teams": len(out), "euro_teams": {k: len(v["teams"]) for k, v in comps.items()},
           "progress": {"mac_istatistik": done, "toplam": total}},
          open("data/status.json", "w"), ensure_ascii=False, indent=1)
if FATAL or not out:
    raise SystemExit("HATA: veri cekme basarisiz -> " + str(STOP))
