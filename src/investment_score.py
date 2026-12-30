"""Stejné referenční skóre jako docs/investment-score.js (Praha, 20 let)."""
import json
import math
from . import db

TOP_REVIZE = 25
VAHY = (0.50, 0.25, 0.25)


def metriky(r):
    try:
        scenare = r['hypotecni_scenare']
        if isinstance(scenare, str):
            scenare = json.loads(scenare)
        s = (scenare or {}).get('20') or {}
        x = (r['sleva_pct'], s.get('irr_vlastniho_kapitalu_pct'), s.get('pokryti_splatky_pct'))
        if all(type(v) in (float, int) and math.isfinite(v) for v in x):
            return x
    except (ValueError, TypeError, AttributeError):
        pass
    return None


def relevantni(r):
    x = metriky(r)
    return (r['kraj'] == 'Praha' and r['active'] == 1
            and not any(r[k] for k in ('skryto', 'kontrola', 'duvod_vyrazeni',
                                       'prizemi_text', 'puda_vymery'))
            and r['vlastnictvi'] != 'Družstevní'
            and r['anuita_stav'] not in ('nesplacena', 'neznamo')
            and r['dispozice'] != 'Atypický' and r['postoupeni_stav'] != 'ano'
            and (r['patro'] is None or r['patro'] > 0)
            and x is not None and -50 <= x[0] <= 50)


def vypocet(rows):
    vzorek = [(r['id'], metriky(r)) for r in rows if relevantni(r)]
    n = len(vzorek)
    if n < 2:
        return n, {}
    mean = [sum(x[i] for _, x in vzorek)/n for i in range(3)]
    sd = [math.sqrt(sum((x[i]-mean[i])**2 for _, x in vzorek)/n) for i in range(3)]
    return n, {id_: sum(w*(x[i]-mean[i])/sd[i] if sd[i]>1e-12 else 0
                        for i,w in enumerate(VAHY)) for id_,x in vzorek}


def top_id(con, limit=TOP_REVIZE):
    rows = con.execute(f"""SELECT l.*,v.sleva_pct,v.hypotecni_scenare
        FROM listings l JOIN valuations v ON v.listing_id=l.id
        WHERE {db.PUBLIKOVATELNA_NABIDKA} AND l.kraj='Praha' ORDER BY l.id""")
    _, scores = vypocet(rows)
    return sorted(scores, key=lambda id_: (-scores[id_], id_))[:limit]


def stridat(a, b):
    """Střídej dvě fronty, společný kandidát jen jednou."""
    seen = set()
    a, b = iter(a), iter(b)
    while True:
        found = False
        for seq in (a, b):
            for r in seq:
                if r['id'] not in seen:
                    seen.add(r['id'])
                    found = True
                    yield r
                    break
        if not found:
            return
