"""Kontrola ceny, lokality a ploch z detailu nabídky."""
import re

from . import db
from .sreality import _cena, _ctvrt

_PLOCHA = r"(\d+(?:[,.]\d+)?)\s*m(?:²|2)(?!\w)"
_KORUNY = r"(\d{1,3}(?:[ .]\d{3})+|\d{6,})\s*(?=Kč+\b|[.(,;]|$)"
_VEDLEJSI_PLOCHY = r"(?:teras\w*|lodži\w*|balk[oó]n\w*|zahrad\w*|předzahrádk\w*|sklep\w*|sklad\w*|pozemk\w*|půd\w*)"
_ZAHRNUJE_PRISLUSENSTVI = re.compile(
    r"\b(?:celková )?(?:(?:užitná|podlahová|celková) plocha|plocha celkem)"
    r"[^.!?;]{0,60}?\b(?:včetně|z toho|zahrnuje)\s+(?:obytn\w+ plocha\s+[\d,.]+\s*m[²2][, ]+)?"
    + _VEDLEJSI_PLOCHY, re.I,
)

_SPOJENA_PLOCHA = re.compile(
    r"\b(?:celkov\w+ (?:užitn\w+ )?(?:ploch\w+|výměr\w+)|součet ploch)"
    r"[^.!?;]{0,80}?\b(?:s|včetně|zahrnuje|vč\.)\s+(?:(?:vlastn\w+|velk\w+)\s+)?"
    + _VEDLEJSI_PLOCHY
    + r"|\bs\s+(?:vlastn\w+\s+)?" + _VEDLEJSI_PLOCHY
    + r"[^.!?;]{0,45}?\b(?:o celkové|celkem)\s+(?:výměře|ploše)\b",
    re.I,
)

_MIMO_BYTY = re.compile(
    r"^\s*nebytová jednotka\b|"
    r"(?:\b(?:předmětem prodeje je|nabízíme(?: vám)? k prodeji|prodáváme)|(?:^|[.!?]\s+)prodej)\s+"
    r"(?:(?:celý|samostatný|rozpracovaný|komerční)\s+)?"
    r"(?:nebytov\w+ prostor\w*|nebytov\w+ jednotk\w*|půdní prostor\w*|"
    r"činžovní dům|soubor\w* (?:dvou|tří) domů)\b"
    r"|\bpředmětem prodeje jsou (?:dvě|tři) (?:samostatné )?bytové jednotky\b"
    r"|\bzrekonstruovan\w+ prostor o dvou samostatných jednotkách\b"
    r"|\b(?:prostor|jednotka|nemovitost|byt) (?:je |byl[ao]? )?z?kolaudov[áa]n\w*"
    r" (?:na|jako) [\"„“']?(?:jin[ýá]\s+)?(?:provozovn\w*|ateliér\w*|nebytov\w+)",
    re.I,
)
_NEJASNE_UZITI = re.compile(
    r"\b(?:nabízíme(?: vám)? k prodeji|předmětem prodeje je) multifunkční prostor\b"
    r".{0,240}\bkomerční využití\b", re.I,
)


def _jedina_hodnota(popis, vzor):
    hodnoty = {
        float(m.replace(" ", "").replace(",", "."))
        for m in re.findall(vzor, popis, re.I)
    }
    return hodnoty.pop() if len(hodnoty) == 1 else None


def plochy_z_popisu(popis):
    """Výslovně uvedený interiér a příslušenství. Dvojznačné plochy vrací None."""
    interier = _jedina_hodnota(
        popis, r"\b(?:(?:obytná|podlahová) plocha(?: bytu| jednotky)?|obytnou část|vnitřní užitné ploše|"
        r"byt\s*[:–]|byt\s+(?=\d+(?:[,.]\d+)?\s*m[²2])|"
        r"byt\s+má\s+(?:podlahovou\s+)?(?:plochu|výměru)|"
        r"(?:byt(?:ě|u|em)?|bytová jednotka)\b(?:(?!\b(?:sklep|garáž|balk[oó]n|teras|zahrad|lodži|půd|komor|pozem|náleží|patří|pokoj|ložnic|kuchy))[^,.;()]){0,70}?\s+"
        r"(?:o ploše|o výměře|o podlahové ploše|o užitné (?:ploše|velikosti)))"
        r"\s*(?:je\s+|činí\s+)?(?:cca\s+|přibližně\s+)?[:(]?\s*"
        + _PLOCHA + r"(?!\s+včetně\s+" + _VEDLEJSI_PLOCHY + r")",
    )
    # Popis může mezi názvem příslušenství a jeho výměrou uvést jeho vlastnosti.
    # Mezitím se nesmí objevit jiné příslušenství ani nový větný celek.
    uvod_vymery = r"(?:o ploše|o rozloze|o výměře|o velikosti)"
    doplneni = rf"\s+(?:(?!\b{_VEDLEJSI_PLOCHY})[^,.;!?]){{1,75}}?\s+{uvod_vymery}"
    prislusenstvi = {
        pole: _jedina_hodnota(
            popis, rf"\b{oznaceni}\b(?:{doplneni}|\s*{uvod_vymery})?\s*[:(]?\s*" + _PLOCHA,
        )
        for pole, oznaceni in (
            ("terasa_m2", r"teras(?:a|u|y|ou|e)"),
            ("lodzie_m2", r"lodži(?:e|i|í)"),
            ("balkon_m2", r"balk[oó]n(?:u|em)?"),
        )
    }
    return interier, prislusenstvi


def vlastni_zahrada_m2(popis):
    return _jedina_hodnota(
        popis, r"\bvlastn\w+ (?:předzahrádk\w*|zahrad\w*)\s*"
        r"(?:(?:o ploše|o rozloze|o výměře)\s+)?[:(]?\s*" + _PLOCHA,
    )


def _castka(popis, vzor):
    castky = {int(re.sub(r"[ .]", "", m)) for m in re.findall(vzor + _KORUNY, popis, re.I)}
    return castky.pop() if len(castky) == 1 else None


def povinne_splatky(popis):
    """Výslovně neuhrazený zbytek kupní ceny splácený po vstupní platbě."""
    return bool(re.search(
        r"\b(?:zbývající část|zbytek) (?:(?:kupní|pořizovací) )?ceny\s+"
        r"(?:je|bude|se)?\s*(?:hrazen\w*|splác\w*|plat\w*)"
        r"[^.!?;]{0,65}\bsplátk\w*", popis, re.I,
    ))


def cena_postoupeni(popis, cena):
    """Celková cena, pokud ji text uvádí nebo dokládá oba sčítance."""
    odstupne = _castka(popis, r"\b(?:cena za postoupení (?:bytu|smlouvy)(?:\s+činí)?|"
                     r"při vstupu hradíte|vstupní (?:investice|platba)(?:\s+pouze)?|"
                     r"odstupné(?:\s+ve výši)?|nyní (?:u)?hradíte pouze(?:\s+odstupné)?"
                     r"(?:\s+ve výši)?)\s*:?\s*")
    doplatek = _castka(popis, r"\b(?:doplatek anuity(?: za byt)?|"
                     r"zbývající (?:část kupní ceny|doplatek))\s*(?:ve výši)?\s*:?\s*")
    celkem = _castka(popis, r"\bcelková (?:kupní )?cena(?: bytu)?\s*(?:je|činí)?\s*:?\s*")
    if odstupne and doplatek and cena in (odstupne, odstupne + doplatek):
        if celkem and celkem != odstupne + doplatek:
            return None, True
        return odstupne + doplatek, True
    if celkem and (cena is None or celkem >= cena) and not (celkem == odstupne and cena == odstupne):
        return celkem, True
    cizi_castka = odstupne is not None and (cena is None or cena == odstupne
                                           or (doplatek is not None and cena != odstupne + doplatek))
    return None, cizi_castka or povinne_splatky(popis)


def duvod_vyrazeni(nabidka, detail, popis, cena_celkem, neuplna_cena, jadro=None):
    if _MIMO_BYTY.search(popis):
        return "mimo_bytovy_trh"
    plocha = nabidka.get("plocha_m2") or 0
    # Nabídka s přípravou na další byt nebo otevřeným prostorem pro budoucí
    # kuchyň či koupelnu nemá celou uváděnou plochu ve standardu hotového bytu.
    # Bez samostatného ocenění ji nezařazujeme mezi běžné investiční nabídky.
    if re.search(r"\bpříprav\w+ na (?:další|druh\w+) byt\b"
                 r"|\botevřen\w+ prostor[^.!?;]{0,160}\bpříprav\w+ na "
                 r"(?:kuchyň|koupeln)", popis, re.I):
        return "nejasne_uziti"
    # Velkometrážní podkrovní byt je samostatný segment trhu. Cenová mapa pro
    # standardní byty ho neumí srovnat se srovnatelnou přesností.
    if plocha >= 200 and re.search(r"\bpodkrovní byt\b", popis, re.I):
        return "nestandardni_dispozice"
    if re.search(r"\bsuterén\w*\s*[:–-]?\s*(?:jednotka\s+[\d/]+,?\s+)?"
                 + _PLOCHA + r"\s*[,–-]\s*nebytov\w+\s+(?:prostor|jednotk\w*|ateliér)\b"
                 r"|\bzměn\w+ užívání (?:na|v) byt", popis, re.I):
        return "nejasne_uziti"
    if _NEJASNE_UZITI.search(popis):
        return "nejasne_uziti"
    if jadro:
        puda = _jedina_hodnota(popis, r"\bsoučástí prodeje je (?:i )?půdní prostor "
                               r"(?:o ploše|o výměře)\s+" + _PLOCHA)
        if puda and puda >= jadro:
            return "mimo_bytovy_trh"
    if neuplna_cena:
        return "neuplna_cena"
    if ((nabidka.get("dispozice") or "").lower() in db.MALE_DISPOZICE
            and plocha >= db.LIMIT_PLOCHY_MALE_DISPOZICE
            and (jadro or plocha) >= db.LIMIT_PLOCHY_MALE_DISPOZICE):
        return "rozpor_plochy"
    if not jadro and (_ZAHRNUJE_PRISLUSENSTVI.search(popis) or _SPOJENA_PLOCHA.search(popis)):
        cista = detail.get("floor_area")
        plochy = ("terrace_area", "loggia_area", "balcony_area")
        prislusenstvi = sum(detail[k] for k in plochy
                            if isinstance(detail.get(k), (int, float)) and detail[k] > 0)
        if not (isinstance(cista, (int, float)) and 0 < cista < plocha and prislusenstvi
                and cista + prislusenstvi <= plocha + 1):
            return "nerozlisena_plocha"
    cena = cena_celkem or nabidka["cena_czk"]
    cena_detailu = _cena(detail)
    if (cena and cena_detailu and cena_detailu != nabidka["cena_czk"]
            and max(cena, cena_detailu) >= 2 * min(cena, cena_detailu)):
        return "rozpor_ceny"
    lokalita = detail.get("locality")
    if isinstance(lokalita, dict) and isinstance(lokalita.get("city"), str) and nabidka["ctvrt"]:
        mesto = lokalita["city"].strip()
        cast = lokalita.get("citypart")
        if mesto and (not mesto.startswith("Praha") or (mesto == "Praha" and isinstance(cast, str) and cast)):
            ctvrt = _ctvrt(lokalita)
            if ctvrt and ctvrt.casefold() != nabidka["ctvrt"].casefold():
                return "rozpor_lokality"
    return None


def priznaky_nabidky(popis):
    """Rozpozná polohu jednotky a případné zahrnutí nehotové půdy do nabídky."""
    prizemi = re.search(
        r"\b(?:byt|jednotk\w*)[^.!?;]{0,80}?\b(?:v|ve|do)\s+"
        r"(?:(?:zvýšeném|vyvýšeném|sníženém)\s+)?(?:přízemí|polo[s-]?suterénu|suterénu|"
        r"1\.\s*(?:podzemním podlaží|PP))\b"
        r"|\b(?:přízemí|snížené přízemí|polosuterén|suterén)\s+(?:i|a)\s+(?:patro|suterén\w*|1\.\s*patro|(?:první|1\.)\s+podzemní podlaží)\b",
        popis, re.I,
    )
    puda = re.search(
        r"\b(?:celková\s+)?(?:podlahová|užitná|celková) plocha[^.!?;]{0,85}"
        r"\b(?:včetně|zahrnuje|z toho)\s+(?:neobytn\w+\s+)?(?:půd\w+|nedokončen\w+ podkrov\w+)"
        r"|\b(?:předmětem|součástí) prodeje (?:je|jsou)\s+(?:i\s+|také\s+)?půdní prostor"
        r"|\b(?:nedokončen\w+|neobytn\w+|nezastavěn\w+)\s+(?:půd\w+|podkrov\w+)"
        r"|\b(?:podkrovní\s+(?:byt|mezonet)|mezonetový\s+byt)[^.!?;]{0,70}\bk dokončení\b"
        r"|\b(?:půd\w+|podkrov\w+)[^.!?;]{0,90}\b(?:k (?:vestavbě|vybudování)|možnost propojení s bytem|"
        r"možnost (?:vestavby|vybudování)|příprav\w+ na další byt)\b",
        popis, re.I,
    )
    return bool(prizemi), bool(puda)


def prekryv_terasy(popis, zahrada, terasa):
    """Pro odečet požadujeme oba odpovídající rozměry a přímý vztah."""
    if not zahrada or not terasa or not 0 < terasa <= zahrada:
        return None
    vzor = (r"\b(?:před)?zahr[aá]d\w*\s*(?:o (?:výměře|ploše|velikosti) )?"
            + _PLOCHA + r"\s*[,(:–-]?\s*"
            r"(včetně|z toho|z níž|z ní|z čehož|zahrnuje|se?)\s+"
            r"(?:je |tvoří )?(?:zpevněn\w+ |dlážděn\w+ )?"
            r"teras\w*\s*(?:o (?:výměře|ploše|velikosti) )?" + _PLOCHA)
    vztahy = set()
    for z, vztah, t in re.findall(vzor, popis.lower()):
        if abs(float(z.replace(',', '.'))-zahrada) <= 0.1 and abs(float(t.replace(',', '.'))-terasa) <= 0.1:
            vztahy.add(vztah)
    if not vztahy:
        return None
    if re.search(r'(?:mimo|nad rámec|bez) (?:plochy )?teras|teras\w* (?:není|nebyla) zahrnut', popis, re.I):
        return None
    return 'potvrzeny' if vztahy - {'s','se'} else 'mozny'
