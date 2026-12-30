import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from src import db, archiv, sreality_detail as sd, validace as v
from src.sreality_kontrola import plochy_z_popisu


class Vstupy(unittest.TestCase):
    def setUp(self):
        self.r = dict(source='sreality', external_id='1', cena_czk=5000000,
                      plocha_m2=61, dispozice='2+kk', ctvrt='Karlín')

    def stav(self, text):
        return v.dukazy(self.r, dict(advert_description=text, price_czk=5000000))

    def test_puda(self):
        for p in ['Byt 88 m² + podkroví 94 m²', 'Součástí je půda k vestavbě.',
                  'Prodej 61 m², z toho 30 m² půdy.']:
            self.assertEqual(self.stav(p), 'puda_k_overeni')
        self.assertEqual(self.stav('Dokončený podkrovní byt o výměře 61 m².'), 'ok')

    def test_vymera(self):
        self.assertIsNone(plochy_z_popisu('K bytu náleží sklep o výměře 6 m².')[0])
        self.assertEqual(plochy_z_popisu('Celková výměra zahrnuje obytnou část 113 m² a balkon 17 m².')[0],113)
        for i in range(1,7):
            self.assertTrue(v.neobvykla(str(i)+'+kk',400))
            self.assertFalse(v.neobvykla(str(i)+'+1',i*25))
        self.assertEqual(v.kontrola(dict(self.r,plocha_cista_m2=40),20),'rozpor_plochy')
        self.assertIsNone(v.kontrola(dict(self.r,plocha_cista_m2=69,balkon_m2=8),20))

    def test_uziti(self):
        for text,reason in [
            ('Prostor je v současné době kolaudován jako nebytový.', 'nebytove_uziti'),
            ('Nabízíme k prodeji ateliér o dispozici 2+kk.', 'nebytove_uziti'),
            ('Byt 2+kk o výměře 61 m² v 1. podzemním podlaží.', 'podzemni_jednotka'),
            ('Nabízíme k prodeji spoluvlastnický podíl na nemovitosti.', 'prodej_podilu'),
            ('Prodej s věcným břemenem doživotního užívání.', 'omezene_uzivani'),
            ('Byt o výměře 61 m². V suterénu je společný sklep.', 'ok'),
            ('Byt o výměře 61 m² se sklepem v suterénu.', 'ok'),
            ('Spodní podlaží zahrnuje garáž a sklad.', 'smisena_plocha'),
            ('Akontace 500 000 Kč, doplatek dohodou.', 'neuplna_cena')]:
            with self.subTest(text=text):
                self.assertEqual(self.stav(text),reason)

    def test_rozpis_a_omezeni(self):
        for text in ('Plocha bytu 41 m je doplněna o terasu 20 m.',
                     'Byt o celkové ploše 41 m² s vlastní předzahrádkou o velikosti 20 m².'):
            self.assertEqual(self.stav(text),'smisena_plocha')
        self.assertEqual(self.stav('Vázne věcné břemeno - doživotní a bezplatné užívání.'),'omezene_uzivani')
        self.assertEqual(v.kontrola(dict(self.r,patro=-1,dukaz_detailu='ok'),31),'podzemni_jednotka')
        self.assertEqual(self.stav('Byt má výměru 61 m². V domě je výtvarný ateliér.'),'ok')

    def test_garaz_v_celkove_vymere(self):
        self.r['plocha_m2'] = 65
        self.assertEqual(self.stav('Do této výměry patří byt s terasou 41,5 m2, garážové stání 12,5 m2 a podíl na vjezdu a komunikaci v podzemní garáži 11,5 m2.'), 'smisena_plocha')
        self.assertEqual(self.stav('Byt o výměře 65 m². K bytu náleží garážové stání 12,5 m².'), 'ok')

    def test_publikace(self):
        self.assertIsNone(v.kontrola(self.r,29.99))
        self.assertEqual(v.kontrola(self.r,30),'ceka_na_detail')
        self.assertIsNone(v.kontrola(dict(self.r,dukaz_detailu='ok'),53))
        self.assertEqual(v.kontrola(dict(self.r,dukaz_detailu='ok',detail_zmenen=1),53),'ceka_na_detail')
        self.assertEqual(v.kontrola(dict(self.r,puda_vymery=1),10),'puda_k_overeni')

    def test_archiv(self):
        c=sqlite3.connect(':memory:')
        self.addCleanup(c.close)
        c.row_factory=sqlite3.Row
        c.executescript(db.SCHEMA)
        db.migruj(c)
        db.upsert_listing(c,self.r)
        d=dict(price_czk=5000000,advert_description='Byt o výměře 61 m². Kontakt 777 123 456.')
        cache={}
        archiv.pridej(cache,self.r,d)
        with tempfile.TemporaryDirectory() as tmp, patch.object(archiv,'SOUBOR',Path(tmp)/'test.json'):
            archiv.uloz(cache)
            self.assertNotIn('777 123 456',archiv.SOUBOR.read_text())
            c.execute("UPDATE listings SET detail_at='2026-01-01',kontrola='ceka_na_detail'")
            self.assertFalse(c.execute('SELECT * FROM listings l WHERE '+db.PUBLIKOVATELNA_NABIDKA).fetchone())
            archiv.nacti(c,sd._uloz_detail)
            r=c.execute('SELECT * FROM listings').fetchone()
            self.assertEqual((r['dukaz_detailu'],r['detail_at']),('ok','2026-01-01'))
            db.upsert_listing(c,dict(self.r,cena_czk=6000000))
            self.assertFalse(archiv.nacti(c,sd._uloz_detail))
