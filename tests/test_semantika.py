import sqlite3
import unittest
from unittest.mock import Mock
from src import db, semantika as ai


class KontrolaAI(unittest.TestCase):
    def setUp(self):
        self.data = {'sentences':{'1':'Byt má půdu k přestavbě.'}}

    def test_potvrzeni(self):
        zeptej=Mock(side_effect=[{'code':'projekt','evidence':1},{'confirmed':True}])
        self.assertEqual(ai.posud(self.data,zeptej),('projekt',1))
        self.assertEqual(zeptej.call_count,2)

    def test_nedolozene_riziko(self):
        self.assertEqual(ai.posud(self.data,Mock(return_value={'code':'plocha','evidence':7})),('nejasne',0))
        zeptej=Mock(side_effect=[{'code':'cena','evidence':1},{'confirmed':False}])
        self.assertEqual(ai.posud(self.data,zeptej),('nejasne',1))
        with self.assertRaises(ValueError):
            ai.posud(self.data,Mock(return_value={'code':'externi','evidence':1}))

    def test_zmeny(self):
        self.assertNotEqual(ai.otisk(self.data),ai.otisk(dict(self.data,price_czk=1)))
        self.assertNotEqual(ai.otisk(self.data),ai.otisk({'sentences':{'1':'Nový text.'}}))

    def test_pojistka(self):
        c=sqlite3.connect(':memory:')
        self.addCleanup(c.close)
        c.executescript(db.SCHEMA)
        db.migruj(c)
        c.execute("INSERT INTO listings(source,ai_kod) VALUES ('sreality','ok')")
        def pocet():
            return c.execute('SELECT count(*) FROM listings l WHERE '+db.PUBLIKOVATELNA_NABIDKA).fetchone()[0]
        self.assertEqual(pocet(),1)
        c.execute("UPDATE listings SET kontrola='rozpor_plochy'")
        self.assertEqual(pocet(),0)
        c.execute("UPDATE listings SET kontrola=NULL,ai_kod='nejasne'")
        self.assertEqual(pocet(),1)
        c.execute("UPDATE listings SET ai_kod='podil'")
        self.assertEqual(pocet(),1)

    def test_samostatna_terasa(self):
        data = dict(interior_m2=190.2, interier_z_popisu=190.2,
                    sentences={'1':'Podlahová plocha 190,2 m², terasa 17,2 m².'})
        zeptej=Mock(return_value={'code':'plocha','evidence':1})
        self.assertEqual(ai.posud(data,zeptej),('ok',0))
        self.assertEqual(zeptej.call_count,1)

    def test_puda(self):
        data = dict(interior_m2=182, sentences={'1':'Byt 88 m² + podkroví 94 m² k vestavbě.'})
        self.assertEqual(ai.porovnej_plochu(data,1),('plocha',1))

    def test_terasa_v_zahrade(self):
        from src.sreality_kontrola import prekryv_terasy
        from src.valuation import rozpis_ploch
        byt = dict(plocha_m2=66,plocha_bytu_z_popisu_m2=66,terasa_m2=36,zahrada_m2=302)
        for popis,stav,plocha in [
            ('Zahrada 302 m² se zpevněnou terasou o ploše 36 m²','mozny',120.3),
            ('Zahrada 302 m² včetně terasy 36 m²','potvrzeny',114.9),
            ('Zahrada 302 m² a terasa 36 m²',None,120.3),
            ('Zahrada 302 m² včetně terasy 18 m²',None,120.3)]:
            byt['prekryv_terasy']=prekryv_terasy(popis,302,36)
            self.assertEqual(byt['prekryv_terasy'],stav)
            self.assertAlmostEqual(rozpis_ploch(byt)[3],plocha)
        byt.update(prekryv_terasy='potvrzeny',zahrada_podil_neoveren=True)
        self.assertEqual(rozpis_ploch(byt)[2],0)

    def test_soucasne_uziti(self):
        for text, kod in [
            ('Prostor má plochu 151 m² a v současné době je kolaudován jako nebytový.', 'uziti'),
            ('Jednotka byla dříve vedena jako nebytová. Dnes je zkolaudována jako byt.', 'ok'),
            ('Byt není veden jako nebytová jednotka.', 'ok'),
        ]:
            dotaz = Mock(return_value={'code':'ok','evidence':0})
            self.assertEqual(ai.posud({'sentences':{'1':text}}, dotaz)[0], kod)
