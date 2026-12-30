# Dotahování detailů nabídek ze Sreality a mapování na vstupy modelu.
# Mapování schváleno uživatelem 2026-07-05:
#   stav:  Po rekonstrukci → Generální (+6 %) [jen ≤10 let či rok neuveden, jinak 0 %]
#          Částečně po rekonstrukci → Částečná (+3 %) [stejná logika]
#          Novostavba/Ve výstavbě/Projekt/Velmi dobrý/Dobrý/Špatný/Před rek. → 0 %
#   rok:   object_age → acceptance_year → rok z finish_date;
#          novostavba/ve výstavbě/projekt bez roku → ROK_OCENENI (věk 0)
#   balkon: balcony NEBO terrace NEBO loggia → "Ano"
#   parkování: ≥2 stání/garáže → "Ano 2*"; garáž či stání → "Ano"; jinak "Ne"
# Lokalita se zde NEnastavuje (samostatný budoucí krok).
#
# Vlastnictví a anuita (2026-07-15, na žádost uživatele; ověřeno diagnostikou
# v Actions proti reálným datům, viz PREDAVACI.md bod 5g):
#   vlastnictví: pole `ownership.name` ze Sreality ("Osobní"/"Družstevní"/
#     "Státní/obecní") — stejné jako filtr na samotném Sreality.cz.
#   anuita: pole `annuity` ze Sreality NENÍ spolehlivé (u ověřených vzorků
#     vždy 0/null, i když text popisu jasně mluví o konkrétní nesplacené
#     částce) — proto se stav anuity odvozuje z volného textu
#     `advert_description`. Je to HEURISTIKA na klíčová slova, ne jistota:
#       "nesplacen(á)"/"neuhrazen(á)"/"dluh...anuit"/"zbývá doplatit"/
#         "zbývá splatit" u zmínky o anuitě → "nesplacena" (RED FLAG)
#       "splacen(á)"/"uhrazen(á)"/"vypořádán(á)" u zmínky o anuitě
#         (a NEobsahuje předchozí negaci) → "splacena"
#       anuita zmíněná, ale žádný z výše uvedených vzorů nesedí → "neznamo"
#       anuita v textu vůbec nezmíněná → None (nelze určit / nevztahuje se)
import re
import time

import requests

ANUITA_NESPLACENA_VZORY = (
    r"nesplacen\w*", r"neuhrazen\w*", r"dluh\w*\s*(?:na|za)?\s*anuit\w*",
    r"zbýv\w*\s+(?:doplatit|splatit)", r"k\s+doplacení",
    r"doplatek\s+anuity(?:\s+za\s+byt)?\s*(?::|ve výši)?\s*[1-9](?=\d|\s+\d)",
)
ANUITA_SPLACENA_VZORY = (r"splacen\w*", r"uhrazen\w*", r"vypořádán\w*")


def _anuita_stav(popis: str):
    """Vrátí 'nesplacena' / 'splacena' / 'neznamo' / None (bez zmínky)."""
    if not popis or "anuit" not in popis.lower():
        return None
    for vzor in ANUITA_NESPLACENA_VZORY:
        if re.search(vzor, popis, re.I):
            return "nesplacena"
    for vzor in ANUITA_SPLACENA_VZORY:
        if re.search(vzor, popis, re.I):
            return "splacena"
    return "neznamo"

from . import db, investment_score
from .sreality_kontrola import (
    cena_postoupeni, duvod_vyrazeni, plochy_z_popisu, povinne_splatky, priznaky_nabidky, vlastni_zahrada_m2,
)
from .valuation import ROK_OCENENI
from .validace import dukazy
from . import archiv

API = "https://www.sreality.cz/api/v1/estates/{}"
HEADERS = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/126 Safari/537.36",
           "Accept": "application/json"}

STAV_BEZNA = "Žádná / běžná údržba/Novostavba"
STAV_CASTECNA = "Částečná rekonstrukce (kuchyň/koupelna ≤10 let)"
STAV_GENERALNI = "Generální rekonstrukce (≤10 let)"
NOVOSTAVBY = {"novostavba", "ve výstavbě", "projekt"}


def _nazev(pole):
    return (pole or {}).get("name", "") if isinstance(pole, dict) else str(pole or "")


def _stav(d):
    bc = _nazev(d.get("building_condition")).strip().lower()
    rek = d.get("reconstruction_year")
    stary = bool(rek) and (ROK_OCENENI - int(rek)) > 10
    if bc == "po rekonstrukci":
        return STAV_BEZNA if stary else STAV_GENERALNI
    if "částečně po rekonstrukci" in bc:
        return STAV_BEZNA if stary else STAV_CASTECNA
    return STAV_BEZNA


def _stav_sreality(d):
    """Surová hodnota building_condition ze Sreality (Novostavba/Projekt/
    Ve výstavbě/Velmi dobrý/Dobrý/Špatný/Před rekonstrukcí/Po rekonstrukci/
    Částečně po rekonstrukci...) — na žádost uživatele 2026-07-28, čistě
    informační/filtrovací pole (jako filtr na Sreality.cz), NEVSTUPUJE do
    oceňovacího vzorce. Ten dál používá jen zjednodušené 3 kategorie z
    _stav() výše (cornerstone, beze změny)."""
    nazev = _nazev(d.get("building_condition")).strip()
    return nazev or None


def _rok(d):
    for k in ("object_age", "acceptance_year"):
        v = d.get(k)
        if v and str(v).isdigit() and 1800 <= int(v) <= ROK_OCENENI + 10:
            return int(v)
    fd = str(d.get("finish_date") or "")
    if len(fd) >= 4 and fd[:4].isdigit():
        return int(fd[:4])
    if _nazev(d.get("building_condition")).strip().lower() in NOVOSTAVBY:
        return ROK_OCENENI
    return None


def _balkon(d):
    return "Ano" if (d.get("balcony") or d.get("terrace") or d.get("loggia")) else "Ne"


def _parkovani(d):
    stani = 0
    for k in ("parking", "garage_count"):
        v = d.get(k)
        if isinstance(v, (int, float)):
            stani = max(stani, int(v))
    if stani >= 2:
        return "Ano 2*"
    if stani >= 1 or d.get("garage") or d.get("parking_lots"):
        return "Ano"
    return "Ne"


# Typ parkování — Garáž / Stání / Venkovní (2026-08-04, na žádost uživatele,
# JEN PRAHA — viz valuation.py a PREDAVACI.md). Zjištěno reálným trhem
# Sreality (2026-08-04, prodej garáží/garážových stání v Praze): samostatná
# garáž medián ~990k Kč, garážové stání medián ~710k Kč — výrazně jiná
# hodnota, dosavadní jediné PARKOVANI_KC to nerozlišovalo.
# Priorita rozlišení:
#   1. Garáž — spolehlivé strukturované pole Sreality (`garage`/`garage_count`).
#   2. Venkovní — Sreality to jako vlastní pole NEMÁ, jen textová heuristika
#      v popisu inzerátu (klíčová slova "venkovní stání/parkování",
#      "nekryté stání", "otevřené (parkovací) stání") — MÉNĚ jistá než
#      Garáž, ale bez ní bychom venkovní stání nedokázali rozlišit vůbec.
#   3. Stání (výchozí) — je nějaké parkovací místo (`parking`/`parking_lots`),
#      ale není to garáž a text nepotvrzuje venkovní — "garážové stání" je
#      v inzerátech běžnější formulace než venkovní, proto výchozí.
#   4. None — žádné parkování.
VENKOVNI_STANI_VZORY = (
    r"venkovní\s*(?:parkovací\s*)?stání", r"venkovní\s*parkování",
    r"nekryté\s*stání", r"otevřené\s*(?:parkovací\s*)?stání",
)


def _typ_parkovani(d, popis: str):
    if d.get("garage") or (isinstance(d.get("garage_count"), (int, float)) and d.get("garage_count")):
        return "Garáž"
    ma_stani = d.get("parking_lots") or (isinstance(d.get("parking"), (int, float)) and d.get("parking"))
    if not ma_stani:
        return None
    if popis and any(re.search(v, popis, re.I) for v in VENKOVNI_STANI_VZORY):
        return "Venkovní"
    return "Stání"


def _vlastnictvi(d, popis):
    nazev = _nazev(d.get("ownership")).strip()
    if re.search(r"\bpostoupen\w* (?:nového )?družstevního (?:bytu|podílu)\b"
                 r"|\bbyt je v družstevním vlastnictví\b", popis, re.I):
        return "Družstevní"
    return nazev or None


# Doplňkové informační pole (2026-07-15, na žádost uživatele) — čistě pro
# zobrazení/filtr v appce, NEVSTUPUJÍ do oceňovacího vzorce (valuation.py
# je cornerstone a mění se jen s výslovným souhlasem). Ověřeno diagnostikou
# proti reálným datům ze Sreality, viz PREDAVACI.md.

def _energeticky_stitek(d):
    nazev = _nazev(d.get("energy_efficiency_rating_cb")).strip()
    return nazev or None


def _patro(d):
    v = d.get("floor_number")
    return int(v) if isinstance(v, (int, float)) else None


def _pater_celkem(d):
    v = d.get("floors")
    return int(v) if isinstance(v, (int, float)) else None


def _vytah(d):
    nazev = _nazev(d.get("elevator")).strip()
    if not nazev or nazev.lower().startswith("- nezad"):
        return None
    return nazev


def _sklep(d):
    return 1 if d.get("cellar") else 0


def _sklep_m2(d):
    v = d.get("cellar_area")
    return float(v) if isinstance(v, (int, float)) else None


# Započitatelnou plochu odvodíme, jen když popis spojuje konkrétní podíl
# se samostatnou výměrou zahrady. Výměra společného pozemku může zahrnovat
# i parkoviště a příjezd.
_PODIL_ZAHRADY = re.compile(
    r"\b(?:k\s+bytu\s+náleží|součástí\s+prodeje\s+je)\s+"
    r"(?:spoluvlastnický\s+)?podíl(?:\s+ve\s+výši)?\s+"
    r"(?:(\d+)\s*/\s*(\d+)|(\d+(?:[,.]\d+)?)\s*%)\s+"
    r"na\s+(?:společné\s+)?zahradě\s+(?:o\s+výměře|o\s+ploše)\s+"
    r"((?:\d{1,3}(?:[ .]\d{3})+|\d+)(?:,\d+)?)\s*m(?:²|2)(?!\w)",
    re.I,
)
_ZMINKA_O_PODILU = re.compile(
    r"\bpodíl(?:u|em)?\b[^.!?;]{0,100}\b(?:zahrad\w*|pozemk\w*|vnitroblok\w*)",
    re.I,
)


def _zahrada_m2(d, popis: str) -> tuple[float | None, bool]:
    """Vrátí výměru připadající na byt a příznak neověřeného podílu."""
    popis = " ".join((popis or "").split())
    podily = list(_PODIL_ZAHRADY.finditer(popis))
    if len(podily) == 1:
        citatel, jmenovatel, procenta, vymera = podily[0].groups()
        if procenta is not None:
            podil = float(procenta.replace(",", ".")) / 100
        else:
            podil = int(citatel) / int(jmenovatel) if int(jmenovatel) else 0
        plocha = float(vymera.replace(" ", "").replace(".", "").replace(",", "."))
        if 0 < podil <= 1 and plocha > 0:
            return plocha * podil, False
    if podily or _ZMINKA_O_PODILU.search(popis):
        return None, True
    vlastni = vlastni_zahrada_m2(popis)
    if vlastni:
        return vlastni, False
    v = d.get("garden_area")
    # Strukturovaná výměra bez souvislosti v popisu sama nedokládá
    # výměru ani existenci podílu konkrétního bytu.
    return None, bool(isinstance(v, (int, float)) and v > 0 and re.search(r"\bpodíl\b", popis, re.I))


def _typ_stavby(d):
    nazev = _nazev(d.get("building_type")).strip()
    return nazev or None


def _datum_vlozeni(d):
    """Skutečné datum zveřejnění inzerátu na Sreality (pole `since`),
    přesnější než first_seen (což je jen okamžik prvního zachycení
    naším importem — u zpětně dotahovaných nabídek může být pozdější)."""
    v = d.get("since")
    return str(v) if v else None


# Strukturované výměry z API. Výslovný rozpis z popisu doplní _uloz_detail.
def _cislo(v):
    return float(v) if isinstance(v, (int, float)) else None


def _plocha_cista(d):
    return _cislo(d.get("floor_area"))


def _terasa_m2(d):
    return _cislo(d.get("terrace_area"))


def _lodzie_m2(d):
    return _cislo(d.get("loggia_area"))


def _balkon_m2(d):
    return _cislo(d.get("balcony_area"))


# Postoupení smlouvy s developerem na splátky (2026-07-27, na žádost
# uživatele, viz PREDAVACI.md) — u rozestavěných/předprodejních bytů bývá
# inzerovaná cena_czk jen PRVNÍ SPLÁTKA, ne celková cena (zbytek je v
# "rozpisu plateb" v popisu). To dělá slevu vs. tržní hodnotě uměle
# obrovskou. Heuristika na klíčové slovo "postoupen*" v popisu inzerátu —
# čistě informační red-flag pole, cena_czk se NEMĚNÍ (bez jistoty o přesné
# celkové ceně bychom jen nahrazovali jeden odhad jiným).
def _postoupeni_stav(popis: str):
    if not popis:
        return None
    return "ano" if re.search(r"postoupen", popis, re.I) else None


def _fronta_detailu(con, limit):
    zaklad = """
        SELECT l.* FROM listings l LEFT JOIN valuations v ON v.listing_id=l.id
        WHERE l.source='sreality' AND l.active=1
          AND (l.detail_pokus_at IS NULL OR datetime(l.detail_pokus_at)<datetime('now','-12 hours'))
    """
    nove = con.execute(zaklad + """
        AND l.detail_at IS NULL AND (l.duvod_vyrazeni IS NULL OR l.detail_zmenen=1)
        ORDER BY CASE WHEN v.listing_id IS NULL THEN 999999
                      ELSE COALESCE(v.sleva_pct,-1000) END DESC
        LIMIT ?
    """, (limit,)).fetchall()
    limit_obnovy = limit - len(nove)
    if not limit_obnovy:
        return nove

    starsi = con.execute(zaklad + """
        AND l.detail_at IS NOT NULL AND COALESCE(l.skryto,0)=0
        AND l.duvod_vyrazeni IS NULL AND v.sleva_pct>=30
        AND datetime(l.last_seen)<datetime('now','-3 days')
        AND (l.detail_pokus_at IS NULL OR datetime(l.detail_pokus_at)<datetime('now','-7 days'))
        ORDER BY l.detail_pokus_at ASC, v.sleva_pct DESC, l.id
        LIMIT ?
    """, (limit_obnovy,)).fetchall()
    obnovit = con.execute(zaklad + f"""
        AND l.detail_at IS NOT NULL AND COALESCE(l.skryto,0)=0
        AND datetime(l.last_seen)>=datetime('now','-3 days')
        AND ((l.detail_zmenen=1 AND (l.duvod_vyrazeni IS NOT NULL
              OR l.cena_celkem_czk IS NOT NULL))
          OR (l.duvod_vyrazeni IS NULL AND COALESCE(l.vlastnictvi,'')<>'Družstevní'
              AND COALESCE(l.anuita_stav,'') NOT IN ('nesplacena','neznamo')
              AND COALESCE(l.dispozice,'')<>'Atypický'
              AND ({db.CENA_NABIDKY_SQL}<=v.trzni_hodnota*0.7 OR v.sleva_pct>=30
                   OR (l.postoupeni_stav='ano' AND l.cena_celkem_czk IS NULL)
                   OR l.kontrola IS NOT NULL OR ({db.ROZPOR_PLOCHY_NABIDKY}))
              AND (l.detail_zmenen=1 OR l.dukaz_detailu IS NULL OR l.kontrola='ceka_na_detail' OR l.puda_vymery IS NULL OR l.prizemi_text IS NULL
                   OR datetime(l.detail_at)<=datetime('now','-7 days')
                   OR (l.pater_celkem IS NOT NULL AND l.patro > l.pater_celkem))))
        ORDER BY (l.dukaz_detailu IS NULL AND v.sleva_pct>=30) DESC,
                 l.detail_pokus_at ASC, l.detail_zmenen DESC,
                 (l.postoupeni_stav='ano' AND l.cena_celkem_czk IS NULL) DESC,
                 l.detail_at, v.sleva_pct DESC, l.id
        LIMIT ?
    """, (limit_obnovy,)).fetchall()
    # První místa rozdělíme mezi obě skupiny, zbytek přednostně dostanou
    # dlouho neviděné nabídky. Uvnitř skupin platí pořadí podle čekání.
    starsi_zaklad = min(len(starsi), 5)
    obnovit_zaklad = min(len(obnovit), 30 - starsi_zaklad)
    revize = (starsi[:starsi_zaklad] + obnovit[:obnovit_zaklad]
              + starsi[starsi_zaklad:] + obnovit[obnovit_zaklad:])
    # Samostatná fronta top Investment Score: stejná pravidla obnovy,
    # ale i pro slevu pod 30 %. Střídáme ji s původní frontou revizí.
    top = investment_score.top_id(con)
    score_due = []
    if top:
        ids = ','.join(map(str, top))
        rows = con.execute(zaklad + f"""
            AND l.id IN ({ids}) AND l.detail_at IS NOT NULL
            AND ((datetime(l.last_seen)<datetime('now','-3 days')
                  AND (l.detail_pokus_at IS NULL OR datetime(l.detail_pokus_at)<datetime('now','-7 days')))
                 OR (datetime(l.last_seen)>=datetime('now','-3 days')
                     AND (l.detail_zmenen=1 OR l.dukaz_detailu IS NULL
                          OR l.puda_vymery IS NULL OR l.prizemi_text IS NULL
                          OR datetime(l.detail_at)<=datetime('now','-7 days')
                          OR (l.pater_celkem IS NOT NULL AND l.patro>l.pater_celkem))))
        """)
        by_id = {r['id']: r for r in rows}
        score_due = [by_id[i] for i in top if i in by_id]
    vyber = nove + list(investment_score.stridat(score_due, revize))[:limit_obnovy]
    # Zbytek kapacity využijeme k postupnému doplnění archivu.
    if len(vyber) < limit:
        ids = {x["id"] for x in vyber}
        doplnit = con.execute(zaklad + """
            AND l.detail_at IS NOT NULL AND COALESCE(l.skryto,0)=0
            AND (l.dukaz_detailu IS NULL OR l.detail_zmenen=1
                 OR (l.typ_parkovani IS NULL AND l.parkovani IN ('Ano','Ano 2*')))
            AND (l.detail_pokus_at IS NULL OR datetime(l.detail_pokus_at)<datetime('now','-7 days'))
            AND datetime(l.detail_at)<datetime('now','-7 days')
            ORDER BY (l.duvod_vyrazeni IS NULL) DESC, l.detail_zmenen DESC,
                     v.sleva_pct DESC, l.detail_at, l.id LIMIT ?
        """, (limit,)).fetchall()
        vyber.extend(x for x in doplnit if x["id"] not in ids)
    return vyber[:limit]


def _uloz_detail(con, r, d, z_archivu=False):
    popis = " ".join((d.get("advert_description") or "").split())
    vlastnictvi = _vlastnictvi(d, popis)
    postoupeni = _postoupeni_stav(popis)
    if postoupeni or povinne_splatky(popis):
        celkem, je_odstupne = cena_postoupeni(popis, r["cena_czk"])
    else:
        celkem, je_odstupne = None, False
    jadro, prislusenstvi = plochy_z_popisu(popis)
    if not jadro or not r["plocha_m2"] or jadro > r["plocha_m2"] + 1:
        jadro = None
    zahrada, podil_neoveren = _zahrada_m2(d, popis)
    prizemi, puda = priznaky_nabidky(popis)
    hodnoty = {
        "prizemi_text": prizemi, "puda_vymery": puda,
        "vlastnictvi": vlastnictvi, "anuita_stav": _anuita_stav(popis),
        "energeticky_stitek": _energeticky_stitek(d), "patro": _patro(d),
        "pater_celkem": _pater_celkem(d), "vytah": _vytah(d),
        "sklep": _sklep(d), "sklep_m2": _sklep_m2(d),
        "zahrada_m2": zahrada, "zahrada_podil_neoveren": podil_neoveren,
        "typ_stavby": _typ_stavby(d), "datum_vlozeni": _datum_vlozeni(d),
        "plocha_cista_m2": _plocha_cista(d), "plocha_bytu_z_popisu_m2": jadro,
        "terasa_m2": _terasa_m2(d), "lodzie_m2": _lodzie_m2(d), "balkon_m2": _balkon_m2(d),
        "postoupeni_stav": postoupeni, "stav_sreality": _stav_sreality(d),
        "cena_celkem_czk": celkem if celkem != r["cena_czk"] else None,
        "duvod_vyrazeni": duvod_vyrazeni(dict(r), d, popis, celkem, je_odstupne and not celkem, jadro),
    }
    if jadro:
        hodnoty.update({pole: plocha for pole, plocha in prislusenstvi.items() if plocha})
    # První detail doplní modelové vstupy. Při obnově mohou obsahovat ruční úpravy.
    if not r["detail_at"]:
        hodnoty.update(stav=_stav(d), rok_vystavby=_rok(d), balkon=_balkon(d),
                       parkovani=_parkovani(d))
    if not r["typ_parkovani"]:
        hodnoty["typ_parkovani"] = _typ_parkovani(d, popis)
    from .sreality_kontrola import prekryv_terasy
    hodnoty["prekryv_terasy"] = prekryv_terasy(popis, zahrada, hodnoty["terasa_m2"])
    if r["ai_otisk"]:
        from .semantika import podklady, otisk
        from .valuation import jadro_a_vedlejsi_plocha
        vstup = {**dict(r), **hodnoty}
        vstup["v_plocha_jadro"] = round(jadro_a_vedlejsi_plocha(vstup)[0] or 0, 2)
        ulozene = {}
        archiv.pridej(ulozene, r, d)
        if otisk(podklady(vstup, ulozene[r["external_id"]])) != r["ai_otisk"]:
            hodnoty.update(ai_otisk=None,ai_kod=None,ai_veta=None)
    hodnoty["dukaz_detailu"] = dukazy({**dict(r), **hodnoty}, d)
    sada = ", ".join(f"{pole}=?" for pole in hodnoty)
    if not z_archivu:
        sada += ", detail_at=datetime('now'), detail_zmenen=0"
    con.execute(f"UPDATE listings SET {sada} WHERE id=?",
                (*hodnoty.values(), r["id"]))


def import_detaily(limit: int = 500) -> int:
    con = db.connect()
    db.migruj(con)
    con.commit()
    cache = archiv.nacti(con, _uloz_detail)
    dnes = con.execute("SELECT COUNT(*) FROM listings WHERE date(detail_pokus_at)=date('now')").fetchone()[0]
    # Ruční spotřeba mimo hlavní frontu (kontrola při nasazení a starý běh parkování).
    import json
    evidence = db.ROOT / 'data' / 'rucni_kontroly.json'
    den = con.execute("SELECT date('now')").fetchone()[0]
    mimo = sum(json.loads(evidence.read_text(encoding='utf-8')).get(den, {}).values()) if evidence.exists() else 0
    radky = _fronta_detailu(con, max(0, min(limit, 500-dnes-mimo)))
    n, obnoveno, deaktivovano, chyby = 0, 0, 0, 0
    for r in radky:
        con.execute("UPDATE listings SET detail_pokus_at=datetime('now') WHERE id=?", (r["id"],))
        try:
            resp = requests.get(API.format(r["external_id"]), headers=HEADERS, timeout=30)
            if resp.status_code in (403, 429):
                chyby += 1
                print(f"Sreality vrátilo HTTP {resp.status_code}, končím načítání detailů.")
                break
            if resp.status_code in (404, 410):
                deaktivace = con.execute(
                    "UPDATE listings SET active=0, detail_zmenen=1 "
                    "WHERE id=? AND datetime(last_seen)<datetime('now','-3 days')",
                    (r["id"],),
                )
                if not deaktivace.rowcount:
                    resp.raise_for_status()
                deaktivovano += deaktivace.rowcount
            else:
                resp.raise_for_status()
                d = resp.json().get("result")
                if not isinstance(d, dict) or not d:
                    raise ValueError("Chybí detail nabídky.")
                _uloz_detail(con, r, d)
                archiv.pridej(cache, r, d)
                n += 1
                obnoveno += bool(r["detail_at"])
        except Exception as e:
            chyby += 1
            if chyby <= 3:
                print(f"chyba u {r['external_id']}: {e}")
            if chyby > 20:
                print("příliš mnoho chyb, končím")
                break
        time.sleep(0.25)
    con.commit()
    archiv.uloz(cache)
    con.close()
    print(f"Detaily dotaženy: {n} nabídek "
          f"(znovu načteno: {obnoveno}, deaktivováno: {deaktivovano}, chyb: {chyby}).")
    return n


def doplnit_typ_parkovani(limit: int = 2000) -> int:
    """Jednorázový/dobíhací backfill `typ_parkovani` (2026-08-04) u nabídek,
    které měly detail stažený PŘED zavedením tohoto pole — běžný
    import_detaily() se řídí `detail_at IS NULL`, takže by je normálně
    nikdy znovu nenavštívil. Praha i Střední Čechy (viz valuation.py,
    PARKOVANI_ZAKLAD_KRAJ) — u ostatních krajů se pole nepoužívá, ale
    nevadí je mít vyplněné. Aktualizuje VÝHRADNĚ typ_parkovani, nic
    jiného nepřepisuje.
    Prvotní backfill (2026-08-04: 1742 Praha, 341 Střední Čechy) proveden
    jednorázově manuálně mimo tuto funkci — viz PREDAVACI.md; tahle funkce
    je pro budoucí dohnání (např. nové nabídky importované mezitím)."""
    con = db.connect()
    db.migruj(con)
    radky = con.execute(
        "SELECT id, external_id FROM listings WHERE source='sreality' "
        "AND active=1 AND duvod_vyrazeni IS NULL AND parkovani IN ('Ano', 'Ano 2*') "
        "AND typ_parkovani IS NULL AND detail_at IS NOT NULL LIMIT ?", (limit,)).fetchall()
    n, chyby = 0, 0
    for r in radky:
        try:
            resp = requests.get(API.format(r["external_id"]), headers=HEADERS, timeout=30)
            resp.raise_for_status()
            d = resp.json().get("result", {})
            con.execute("UPDATE listings SET typ_parkovani=? WHERE id=?",
                        (_typ_parkovani(d, d.get("advert_description")), r["id"]))
            n += 1
        except Exception as e:
            chyby += 1
            if chyby <= 3:
                print(f"chyba u {r['external_id']}: {e}")
            if chyby > 20:
                print("příliš mnoho chyb, končím")
                break
        time.sleep(0.25)
    con.commit()
    con.close()
    print(f"Doplněn typ_parkovani: {n} nabídek (chyb: {chyby}).")
    return n
