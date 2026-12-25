"""Podklady pro lokální opakování kontroly bez nového požadavku na Sreality."""
import json
import re
from . import db
from .sreality import _cena

SOUBOR = db.ROOT / '.cache-reality' / 'popisy.json'


def _text(s):
    s = re.sub(r'\S+@\S+', '[kontakt]', str(s or ''))
    return re.sub(r'(?<!\d)(?:\+42[01]\s*)?[67]\d{2}[ -]?\d{3}[ -]?\d{3}(?!\d)', '[telefon]', s)


def pridej(cache, r, d):
    pole = ("ownership energy_efficiency_rating_cb floor_number floors elevator cellar "
            "cellar_area garden_area building_type since floor_area terrace_area loggia_area "
            "balcony_area building_condition garage garage_count parking parking_lots").split()
    lokalita = d.get("locality")
    cache[r['external_id']] = dict(
        **{k:d.get(k) for k in pole},
        locality={k:lokalita.get(k) for k in ("city","citypart","district")} if isinstance(lokalita,dict) else None,
        advert_description=_text(d.get('advert_description')),
        price_note=_text(d.get('price_note')), price_czk=_cena(d),
        vstup=[r[k] for k in ('cena_czk','plocha_m2','dispozice','ctvrt')])


def nacti(con, precti):
    try:
        data = json.loads(SOUBOR.read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return {}
    cache = {}
    for row in con.execute("SELECT * FROM listings WHERE active=1 AND source='sreality' AND detail_zmenen=0"):
        r = dict(row)
        d = data.get(r['external_id'])
        if not d or d['vstup'] != [r[k] for k in ('cena_czk','plocha_m2','dispozice','ctvrt')]:
            continue
        cache[r['external_id']] = d
        precti(con, r, d, z_archivu=True)
    return cache


def uloz(cache):
    SOUBOR.parent.mkdir(parents=True, exist_ok=True)
    tmp = SOUBOR.with_suffix('.tmp')
    tmp.write_text(json.dumps(cache, ensure_ascii=False), encoding='utf-8')
    tmp.replace(SOUBOR)
