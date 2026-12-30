"""Oddělená kontrola vstupů. Důvod blokuje publikaci, nikdy nemaže inzerát."""
import re
from .sreality import _cena
from .sreality_kontrola import priznaky_nabidky, plochy_z_popisu

# Orientační meze pro kontrolu, nikoli odhad plochy ani korekce ceny.
MEZE = {1:(12,75), 2:(22,105), 3:(33,145), 4:(45,180), 5:(55,220), 6:(65,280)}
METRY = r'(\d+(?:[.,]\d+)?)\s*m[²2]\b'


def neobvykla(dispozice, plocha):
    d = (dispozice or '').lower()
    m = re.match(r'([1-6])(?:\+|\s|$)', d)
    n = int(m[1]) if m else 1 if d == 'garsoniéra' else None
    return n is not None and not MEZE[n][0] <= plocha <= MEZE[n][1]


def dukazy(r, detail):
    """Projde popis i poznámku k ceně. Vrací riziko a podklady pro druhou kontrolu."""
    p = ' '.join(re.sub(r'<[^>]{1,100}>', ' ', detail.get('advert_description') or '').lower().split())
    text = p + ' ' + str(detail.get('price_note') or '').lower()
    a = r.get('plocha_m2') or 0
    cena = _cena(detail)
    jadro, _ = plochy_z_popisu(p)
    ceny = (r.get('cena_czk'), r.get('cena_celkem_czk'))
    if cena and cena not in ceny:
        return 'rozpor_ceny'
    if re.search(r'prodej nejvyšší nabídce|vyvolávací cena|nejnižší podání|dražební vyhlášk|prodej (?:formou|v rámci) (?:aukce|dražby)', text):
        return 'drazba'
    if not r.get('cena_celkem_czk') and re.search(
            r'\b(?:odstupné|akontace|vstupní platba|doplatek (?:kupní ceny|anuity))\s*(?:činí|ve výši|[:+]|\d)|'
            r'(?:cena|částka)[^.]{0,50}(?:nezahrnuje|bez) (?:anuit|doplatk|povinn)|'
            r'(?:nutno|nutné|povinnost) (?:do|při)?koupit|\+\s*(?:anuita|doplatek)', text):
        return 'neuplna_cena'
    if re.search(r'\b(?:kolaudován\w*|veden\w*|zapsán\w*)\s+(?:v (?:kn|katastru nemovitostí) )?jako [„"“]?(?:jiný )?(?:nebytov|ateli[eé]r|ubytovací)|'
                 r'(?:k prodeji|prodej|prodáme|prodáváme|nabízíme|v podobě)\s+(?:\w+\s+){0,3}(?:ateli[eé]r|(?:nebytov|komerční)\w* prostor|ubytovací jednotk)|'
                 r'\b(?:rekolaudovat|rekolaudace) na byt|^ateli[eé]r\b', p):
        return 'nebytove_uziti'
    if re.search(r'\bprostor\b.{0,220}(?:sloužil k podnikání|lze užívat jako byt|využít jako ubytovací zařízení)', p):
        return 'nejasne_uziti'
    if re.search(r'prodej spv|obchodní(?:ho)? podíl|nikoliv samostatná bytová jednotka', text):
        return 'prodej_podilu'
    if re.search(r'(?:k prodeji|prodej|prodáme|nabízíme|předmětem prodeje je)\s+(?:ideální\w* |spoluvlastnick\w+ |\d+/\d+ ){0,3}podíl\w* na (?:byt|jednot|dom|nemovitost)', p):
        return 'prodej_podilu'
    if re.search(r'věcn\w+ břemen\w*.{0,55}doživotní|insolvenční správce.{0,75}nabízí', p):
        return 'omezene_uzivani'
    if re.match(r'(?:\w+\s+){0,2}ateli[eé]r\b', p) and 'byt' in p:
        return 'nejasne_uziti'
    if re.search(r'(?:s |zatížen\w* )věcným břemenem (?:doživotního )?(?:užívání|bydlení)|'
                 r'(?:právo|právem|služebnost) doživotního (?:užívání|bydlení)', p):
        return 'omezene_uzivani'
    if re.search(r'\b(?:byt|jednotk[auy]|ateli[eé]r|prostor)\b'
                 r'(?:(?!sklep|garáž|komora|společn|[.!?]\s).){0,100}?\bve? '
                 r'(?:\d+\.\s*(?:podzemním podlaží|pp\b)|(?:polo)?suterénu)'
                 r'|\b(?:polo)?suterénní\w* (?:propojitelných )?(?:byt|jednotk)', p):
        return 'podzemni_jednotka'
    if re.search(r'(?:stavební\w* povolení\w*|začít stavět|projekt\w* na).{0,350}(?:podkroví|půdní)|'
                 r'v interiéru\s*'+METRY+r'.{0,120}(?:po novém zaměření|výměru)\s*'+METRY, p):
        return 'projekt_nebo_rozpor'
    if priznaky_nabidky(p)[1] or re.search(
            r'\b(?:půda|půdu|půdou|půdní(?:ho|m)? prostor\w*|podkroví)\s*(?:[-+:,()]\s*)?(?:o (?:velikosti|ploše|výměře) )?(?:cca )?'+METRY+
            r'|'+METRY+r'\s*(?:neobytné )?(?:půdy|půdních prostor)'
            r'|\b(?:půd[auěy]|podkroví)\b.{0,110}(?:potenciál|k přestavbě|k dokončení|možnost (?:vybudování|rozšíření|vestavby))'
            r'|(?:rozšířit|rozšíření|vestavb\w*) (?:byt\w* )?(?:do|o|na) (?:půd|podkrov)', p):
        return 'puda_k_overeni'
    # Samotné „m“ je dvojznačné. Použijeme jen jako varování, když součet sedí.
    rozpis = re.search(r'plocha bytu\s*(\d+(?:[.,]\d+)?)\s*m\b.{0,65}?'
                       r'(?:teras|lodži|zahr[aá]d|balk[oó]n)\w*\s*(\d+(?:[.,]\d+)?)\s*m\b',p)
    if rozpis and abs(sum(float(x.replace(',','.')) for x in rozpis.groups())-a)<=1:
        return 'smisena_plocha'
    # Výslovný rozpis celkové výměry může obsahovat i stání a společné garáže.
    # Nepoužíváme jej k dopočtu interiéru (byt může obsahovat i terasu).
    for m in re.finditer(r'(?:do (?:této|uvedené|celkové) (?:výměry|plochy) patří|'
                         r'celková (?:výměra|plocha) zahrnuje)'
                         r'[^.!?]{0,300}', p):
        rozpis = m.group()
        byt = re.search(r'\bbyt(?:u)?(?: s terasou)?\s*'+METRY, rozpis)
        garaz = re.search(r'(?:garážov[ée] stání|garáž)\s*'+METRY, rozpis)
        cisla = [float(x.replace(',','.')) for x in re.findall(METRY, rozpis)]
        if (byt and garaz and len(cisla)>=2 and abs(sum(cisla)-a)<=1.5
                and (not jadro or jadro > float(byt[1].replace(',','.'))+1)):
            return 'smisena_plocha'
    # Titulek může udávat součet interiéru a venkovní plochy.
    for m in re.finditer(r'(?:ploše|plocha|výměře|výměra)(?: bytu)?\s*'+METRY+
                         r'.{0,55}?(?:teras|lodži|balk[oó]n|(?:před)?zahr[aá]d|půd)\w*.{0,35}?'+METRY, p):
        byt, venku = (float(x.replace(',','.')) for x in m.groups())
        if venku>2 and abs(byt+venku-a)<=2 and (not jadro or abs(jadro-byt)>1):
            return 'smisena_plocha'
    if jadro and jadro > a+1:
        return 'rozpor_plochy'
    if re.search(r'včetně (?:sklep|půd|teras|zahr[aá]d|lodži|balk[oó]n)\w*\s*'+METRY,p) and (not jadro or jadro >= a-1):
        return 'smisena_plocha'
    if not jadro and re.search(r'podlaží podzemním.{0,100}celkové ploše|'
                              r'(?:celkové ploše|celková plocha).{0,80}podzemní podlaží',p):
        return 'smisena_plocha'
    if not jadro and re.search(r'(?:spodní|dolní|první) (?:podlaží|patro).{0,90}garáž|'
                              r'(?:včetně|započten\w*|zahrnuje|z toho) (?:i )?(?:dvoj)?garáž\w*\s*'+METRY, p):
        return 'smisena_plocha'
    if len(set(re.findall(r'(?:obytná plocha|podlahová plocha bytu)(?: je| činí)?[: ]+'+METRY,p))) > 1:
        return 'rozpor_plochy'
    if not p or not cena:
        return 'chybi_doklad'
    # U výrazného diskontu chceme souhlas alespoň dvou údajů o výměře.
    f = r.get('plocha_cista_m2')
    extra = sum(r.get(k) or 0 for k in ('terasa_m2','lodzie_m2','balkon_m2'))
    if jadro or (f and (abs(f-a)<=1 or (extra>0 and abs(abs(f-a)-extra)<=2))):
        return 'ok'
    for m in re.finditer(METRY, p):
        kontext = p[max(0,m.start()-85):m.start()]
        if abs(float(m[1].replace(',','.'))-a)<=1 and re.search(
                r'\b(?:byt(?:u|em)?|jednotk[ay]|\d\+(?:kk|1)|(?:užitn|podlahov|obytn)\w+ ploch\w*)\b'
                r'(?:(?!teras|zahr[aá]d|balk[oó]n|sklep|lodži|garáž|pozem|m[²2]).){0,80}$', kontext):
            return 'ok'
    return 'chybi_vymera'


def kontrola(r, sleva):
    if r.get('source') != 'sreality':
        return None
    top = (sleva or 0) >= 30
    a = r.get('plocha_m2') or 0
    j = r.get('plocha_bytu_z_popisu_m2')
    f = r.get('plocha_cista_m2')
    stav = r.get('dukaz_detailu')
    if r.get('puda_vymery'):
        return 'puda_k_overeni'
    if stav and stav not in ('ok','chybi_doklad','chybi_vymera'):
        return stav
    if not a or a <= 0 or (j and (j <= 0 or j > a+1)):
        return 'rozpor_plochy'
    if j and j<12:
        return 'rozpor_plochy'
    if neobvykla(r.get('dispozice'), j or a) and not (j and stav == 'ok'):
        return 'neobvykla_vymera'
    if f and not j and abs(a-f)>max(3, .05*a):
        v = sum(r.get(k) or 0 for k in ('terasa_m2','lodzie_m2','balkon_m2'))
        # Větší druhá plocha nemůže nafouknout ocenění, používáme menší z výpisu.
        # U TOP navíc vyžadujeme rozpis nebo výslovné potvrzení výměry v textu.
        dalsi = [0, r.get('sklep_m2') or 0, r.get('zahrada_m2') or 0]
        if f>a and (not top or stav=='ok' or any(abs(f-a-v-x)<=2 for x in dalsi)):
            pass
        elif not (v>0 and f<a and abs(f+v-a)<=2):
            return 'rozpor_plochy'
    if r.get('postoupeni_stav')=='ano' and not r.get('cena_celkem_czk'):
        return 'neuplna_cena'
    if top:
        if (r.get('patro') or 0)<0:
            return 'podzemni_jednotka'
        if r.get('detail_zmenen') or not stav:
            return 'ceka_na_detail'
        if stav != 'ok':
            return stav
        if not (r.get('cena_celkem_czk') or r.get('cena_czk') or 0)>0:
            return 'neuplna_cena'
        if r.get('pater_celkem') and (r.get('patro') or 0)>r['pater_celkem']:
            return 'rozpor_patra'
    return None
