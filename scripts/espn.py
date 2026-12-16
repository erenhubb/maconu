# maconu - ESPN'den guncel sezon verisi + gunun maclari (GitHub Actions'ta her gun calisir)
import json, os, time, datetime as dt, urllib.request, difflib, unicodedata, re
from concurrent.futures import ThreadPoolExecutor
from zoneinfo import ZoneInfo

B = 'https://site.api.espn.com/apis/site/v2/sports/soccer/'
LG = {'TUR': 'tur.1', 'ING': 'eng.1', 'ISP': 'esp.1', 'ITA': 'ita.1', 'ALM': 'ger.1', 'FRA': 'fra.1',
      'HOL': 'ned.1', 'POR': 'por.1', 'BEL': 'bel.1', 'ING2': 'eng.2'}
CUPS = {'UCL': 'uefa.champions', 'UEL': 'uefa.europa', 'UECL': 'uefa.europa.conf'}
START = dt.date(2026, 7, 24)
TZ = ZoneInfo('Asia/Famagusta')
CUPFIX = {"Red Star Belgrade": "FK Crvena zvezda", "Ajax Amsterdam": "AFC Ajax", "KuPS Kuopio": "KuPS"}
NAMEFIX = {"Internazionale": "Inter", "FC Cologne": "1. FC Köln", "Hamburg SV": "Hamburger SV", "Bayern Munich": "Bayern München",
           "Mainz": "Mainz 05", "1. FC Union Berlin": "Union Berlin", "Ajax Amsterdam": "Ajax", "Feyenoord Rotterdam": "Feyenoord",
           "PSV Eindhoven": "PSV", "Maritimo": "Marítimo", "C.D. Nacional": "Nacional", "Vitória de Guimaraes": "Vitória de Guimarães",
           "FC Famalicao": "Famalicão", "Braga": "SC Braga", "Standard Liege": "Standard Liège", "Union St.-Gilloise": "Union Saint-Gilloise",
           "Racing Genk": "KRC Genk", "Sint-Truidense": "Sint-Truidense VV"}
# Super Lig: ESPN id -> (Turkce isim, API-Football id)
TUR = {'432': ('Galatasaray', 645), '436': ('Fenerbahçe', 611), '789': ('Göztepe', None), '995': ('Kocaelispor', None),
       '996': ('Gençlerbirliği', None), '997': ('Trabzonspor', 998), '1895': ('Beşiktaş', 549), '6870': ('Kasımpaşa', None),
       '7648': ('Konyaspor', 607), '7656': ('Çaykur Rizespor', None), '7914': ('Başakşehir FK', 564), '9078': ('Alanyaspor', None),
       '11429': ('Samsunspor', 3603), '19267': ('Erzurumspor FK', None), '20070': ('Gaziantep FK', None), '20729': ('Eyüpspor', None),
       '132334': ('Çorum FK', None), '132335': ('Amed SFK', None)}
K = ['wonCorners', 'totalShots', 'shotsOnTarget', 'foulsCommitted', 'offsides', 'yellowCards', 'redCards']
F = ['c', 'sut', 'isut', 'faul', 'ofs', 'y', 'r']
DATA = os.path.join(os.path.dirname(__file__), '..', 'data')
RAW = os.path.join(DATA, 'raw')
os.makedirs(RAW, exist_ok=True)


def get(url):
    for i in range(4):
        try:
            req = urllib.request.Request(url, headers={'User-Agent': 'Mozilla/5.0 (maconu)'})
            with urllib.request.urlopen(req, timeout=30) as r:
                return json.load(r)
        except Exception:
            time.sleep(2 + 4 * i)
    return None


def board(slug, d):
    j = get(f'{B}{slug}/scoreboard?dates={d:%Y%m%d}')
    return None if j is None else j.get('events', [])


def parse(e, s):
    c = e['competitions'][0]
    H = next(x for x in c['competitors'] if x['homeAway'] == 'home')
    A = next(x for x in c['competitors'] if x['homeAway'] == 'away')
    bt = (s or {}).get('boxscore', {}).get('teams', [])
    ke = (s or {}).get('keyEvents', []) or []

    def st(tid):
        t = next((x for x in bt if str(x['team']['id']) == str(tid)), None)
        out = []
        for n in K + ['possessionPct']:
            v = None
            if t:
                z = next((q for q in t.get('statistics', []) if q['name'] == n), None)
                if z and z.get('displayValue') not in (None, ''):
                    try:
                        v = round(float(z['displayValue']))
                    except ValueError:
                        v = None
            out.append(v)
        return out
    sh, sa = st(H['team']['id']), st(A['team']['id'])
    pk = lambda tid: sum(1 for k in ke if (k.get('type', {}).get('text') or '').startswith('Penalty') and str(k.get('team', {}).get('id')) == str(tid))
    m = {'d': e['date'][:10], 'h': str(H['team']['id']), 'a': str(A['team']['id']),
         'hn': H['team']['displayName'], 'an': A['team']['displayName'],
         'hg': int(H.get('score') or 0), 'ag': int(A.get('score') or 0),
         'top': [sh[7], None if sh[7] is None else 100 - sh[7]], 'pen': [pk(H['team']['id']), pk(A['team']['id'])]}
    for i, f in enumerate(F):
        m[f] = [sh[i], sa[i]]
    return m


def crawl(code, slug, today):
    path = os.path.join(RAW, slug + '.json')
    cache = json.load(open(path)) if os.path.exists(path) else {}
    first = not cache
    d0 = START if first else today - dt.timedelta(days=4)
    days = [d0 + dt.timedelta(days=i) for i in range((today - d0).days + 1)]
    with ThreadPoolExecutor(8) as ex:
        res = list(ex.map(lambda d: board(slug, d), days))
    if first and sum(r is None for r in res) > 5:
        raise RuntimeError(f'{slug}: cok fazla basarisiz istek')
    evs = {}
    for r in res:
        for e in r or []:
            evs[e['id']] = e
    todo = [e for e in evs.values() if e['status']['type'].get('completed') and (e['id'] not in cache or not first)]
    sums = {}
    with ThreadPoolExecutor(8) as ex:
        for e, s in zip(todo, ex.map(lambda e: get(f'{B}{slug}/summary?event={e["id"]}'), todo)):
            if s is not None:
                sums[e['id']] = s
    for e in todo:
        if e['id'] in sums:
            cache[e['id']] = parse(e, sums[e['id']])
    json.dump(cache, open(path, 'w'), ensure_ascii=False, separators=(',', ':'))
    return cache


def name_of(code, tid, raw):
    if code == 'TUR' and tid in TUR:
        return TUR[tid][0]
    return NAMEFIX.get(raw, raw)


def build(code, cache):
    M = list(cache.values())
    names = {}
    for m in M:
        names[m['h']] = name_of(code, m['h'], m['hn'])
        names[m['a']] = name_of(code, m['a'], m['an'])
    r2 = lambda v, k=2: round(v, k)
    teams = []
    for tid, nm in names.items():
        L = [m for m in M if tid in (m['h'], m['a'])]
        n = len(L)
        if not n:
            continue
        side = lambda m: 0 if m['h'] == tid else 1
        gf = [(m['hg'], m['ag'])[side(m)] for m in L]
        ga = [(m['ag'], m['hg'])[side(m)] for m in L]
        tot = [a + b for a, b in zip(gf, ga)]
        pc = lambda c: {'v': r2(100 * sum(c) / n, 1), 'n': n}

        def avg(k, dd=2):
            v = [m[k][side(m)] for m in L if m[k][side(m)] is not None]
            return {'v': r2(sum(v) / len(v), dd) if v else None, 'n': len(v)}
        kv = [m['y'][side(m)] + m['r'][side(m)] for m in L if m['y'][side(m)] is not None and m['r'][side(m)] is not None]
        st = {'gol': {'v': r2(sum(gf) / n), 'n': n}, 'yenen': {'v': r2(sum(ga) / n), 'n': n},
              'kg': pc([a > 0 and b > 0 for a, b in zip(gf, ga)]), 'ust25': pc([t > 2.5 for t in tot]), 'alt25': pc([t < 2.5 for t in tot]),
              'ust15': pc([t > 1.5 for t in tot]), 'ust35': pc([t > 3.5 for t in tot]),
              'cs': pc([b == 0 for b in ga]), 'fts': pc([a == 0 for a in gf]),
              'korner': avg('c'), 'ofsayt': avg('ofs'), 'kart': {'v': r2(sum(kv) / len(kv)) if kv else None, 'n': len(kv)},
              'penalti': avg('pen'), 'sut': avg('sut'), 'isut': avg('isut'), 'faul': avg('faul'), 'top': avg('top', 1)}
        son = [{'d': m['d'], 'h': names[m['h']], 'a': names[m['a']], 'hg': m['hg'], 'ag': m['ag'], 'hc': m['c'][0], 'ac': m['c'][1]}
               for m in sorted(L, key=lambda m: m['d'], reverse=True)]
        api = TUR.get(tid, (None, None))[1] if code == 'TUR' else None
        T = {'id': api, 'name': nm, 'lc': code, 'played': n, 'stats': st, 'son10': son, 'all': 1, 'eid': tid}
        if api is None:
            T['logo'] = f'https://a.espncdn.com/i/teamlogos/soccer/500/{tid}.png'
        teams.append(T)
    mx = max(t['played'] for t in teams)
    return {'label': f'2026-27 · {mx}. hafta', 'season': '2026-27', 'progress': {'mac_istatistik': len(M), 'toplam': len(M)}, 'teams': teams}


def norm(s):
    s = unicodedata.normalize('NFKD', s).encode('ascii', 'ignore').decode().lower()
    return re.sub(r'[^a-z0-9 ]', '', s)


def fixtures(D, now):
    today = now.date()
    want = {today + dt.timedelta(days=k) for k in range(-2, 3)}
    eid2 = {}
    for code, L in D.get('leagues', {}).items():
        for T in L['teams']:
            if T.get('eid'):
                eid2[(code, T['eid'])] = T['name']
    cupnames = {c: [T['name'] for T in v.get('teams', [])] for c, v in D.get('comps', {}).items()}

    def cupname(c, raw):
        L = cupnames.get(c) or []
        if not L:
            return raw
        if raw in CUPFIX:
            return CUPFIX[raw]
        if raw in L:
            return raw
        b = max(L, key=lambda x: difflib.SequenceMatcher(None, norm(x), norm(raw)).ratio())
        if difflib.SequenceMatcher(None, norm(b), norm(raw)).ratio() > 0.55:
            return b
        rw = set(norm(raw).split())
        cands = [x for x in L if any(w in rw for w in norm(x).split() if len(w) >= 4)]
        if len(cands) == 1:
            return cands[0]
        print('ESLESMEYEN KUPA TAKIMI:', c, raw)
        return raw
    out = []
    for code, slug in {**LG, **CUPS}.items():
        seen = set()
        for d in [today + dt.timedelta(days=k) for k in range(-3, 4)]:
            for e in board(slug, d) or []:
                if e['id'] in seen:
                    continue
                seen.add(e['id'])
                t = dt.datetime.fromisoformat(e['date'].replace('Z', '+00:00')).astimezone(TZ)
                if t.date() not in want:
                    continue
                c = e['competitions'][0]
                H = next(x for x in c['competitors'] if x['homeAway'] == 'home')
                A = next(x for x in c['competitors'] if x['homeAway'] == 'away')
                if code in CUPS:
                    hn, an = cupname(code, H['team']['displayName']), cupname(code, A['team']['displayName'])
                else:
                    hn = eid2.get((code, str(H['team']['id'])), name_of(code, str(H['team']['id']), H['team']['displayName']))
                    an = eid2.get((code, str(A['team']['id'])), name_of(code, str(A['team']['id']), A['team']['displayName']))
                state = e['status']['type'].get('state')
                m = {'lc': code, 't': e['date'], 'h': hn, 'a': an, 'st': state}
                if state != 'pre':
                    m['hg'] = int(H.get('score') or 0)
                    m['ag'] = int(A.get('score') or 0)
                if e['status']['type'].get('name') in ('STATUS_POSTPONED', 'STATUS_CANCELED'):
                    m['st'] = 'ert'
                    m.pop('hg', None); m.pop('ag', None)
                out.append(m)
    return out


def main():
    now = dt.datetime.now(TZ)
    today_utc = dt.datetime.utcnow().date()
    P = os.path.join(DATA, 'manual.json')
    D = json.load(open(P))
    D.setdefault('leagues', {})
    ok = []
    for code, slug in LG.items():
        try:
            cache = crawl(code, slug, today_utc)
            if cache:
                D['leagues'][code] = build(code, cache)
                ok.append(f'{code}:{len(cache)}')
        except Exception as e:
            print('HATA', code, e)
    D['updated'] = now.date().isoformat()
    json.dump(D, open(P, 'w'), ensure_ascii=False, separators=(',', ':'))
    fx = fixtures(D, now)
    json.dump({'updated': now.isoformat(), 'matches': fx}, open(os.path.join(DATA, 'fixtures.json'), 'w'), ensure_ascii=False, separators=(',', ':'))
    print('ligler', ' '.join(ok), '| fikstur', len(fx))


if __name__ == '__main__':
    main()
