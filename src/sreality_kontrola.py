"""Kontrola ceny, lokality a ploch z detailu nabídky."""
import re

from .sreality import _cena, _ctvrt

_PLOCHA = r"(\d+(?:[,.]\d+)?)\s*m(?:²|2)(?!\w)"
_KORUNY = r"(\d{1,3}(?:[ .]\d{3})+|\d{6,})\s*(?=Kč\b|[.(,;]|$)"

_MIMO_BYTY = re.compile(
    r"(?:\b(?:předmětem prodeje je|nabízíme(?: vám)? k prodeji|prodáváme)|(?:^|[.!?]\s+)prodej)\s+"
    r"(?:(?:celý|samostatný|rozpracovaný|komerční)\s+)?"
    r"(?:nebytov\w+ prostor\w*|nebytov\w+ jednotk\w*|půdní prostor\w*|"
    r"činžovní dům|soubor\w* (?:dvou|tří) domů)\b"
    r"|\bpředmětem prodeje jsou (?:dvě|tři) (?:samostatné )?bytové jednotky\b"
    r"|\bzrekonstruovan\w+ prostor o dvou samostatných jednotkách\b"
    r"|\bprostor je z?kolaudovan\w+ (?:na|jako) (?:provozovn\w*|ateliér\w*|nebytov\w+)",
    re.I,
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
        popis, r"\b(?:podlahová plocha(?: bytu| jednotky)?|"
        r"byt(?:ová jednotka)?[^,.;()]{0,55}? (?:o ploše|o výměře))"
        r"\s*(?:je\s+|činí\s+)?(?:cca\s+|přibližně\s+)?[:(]?\s*" + _PLOCHA,
    )
    prislusenstvi = {
        pole: _jedina_hodnota(popis, r"\b" + oznaceni
                              + r"\s*(?:(?:o ploše|o rozloze|o výměře)\s+)?[:(]?\s*"
                              + _PLOCHA)
        for pole, oznaceni in (
            ("terasa_m2", r"teras[auy]"), ("lodzie_m2", r"lodži[ei]"),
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


def cena_postoupeni(popis, cena):
    """Celková cena, pokud ji text uvádí nebo dokládá oba sčítance."""
    odstupne = _castka(popis, r"\b(?:cena za postoupení bytu|"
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
    return None, odstupne == cena and odstupne is not None


def duvod_vyrazeni(nabidka, detail, popis, cena_celkem, neuplna_cena, jadro=None):
    if _MIMO_BYTY.search(popis):
        return "mimo_bytovy_trh"
    if jadro:
        puda = _jedina_hodnota(popis, r"\bsoučástí prodeje je (?:i )?půdní prostor "
                               r"(?:o ploše|o výměře)\s+" + _PLOCHA)
        if puda and puda >= jadro:
            return "mimo_bytovy_trh"
    if neuplna_cena:
        return "neuplna_cena"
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
