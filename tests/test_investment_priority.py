import json
import sqlite3
import unittest
from src import db, investment_score as score, semantika, sreality_detail


class Prioritizace(unittest.TestCase):
    def setUp(self):
        self.c = sqlite3.connect(':memory:')
        self.addCleanup(self.c.close)
        self.c.row_factory = sqlite3.Row
        self.c.executescript(db.SCHEMA)
        db.migruj(self.c)

    def nabidka(self, id_, discount, irr, coverage, new=False, **kwargs):
        row = dict(id=id_, source='sreality', external_id=str(id_), kraj='Praha',
                   cena_czk=5000000, plocha_m2=65, dispozice='2+kk', ctvrt='Karlín',
                   detail_at=None if new else '2000-01-01', dukaz_detailu='ok',
                   puda_vymery=0, prizemi_text=0, patro=2)
        row.update(kwargs)
        self.c.execute(f"INSERT INTO listings({','.join(row)}) VALUES ({','.join('?'*len(row))})",
                       tuple(row.values()))
        self.c.execute("UPDATE listings SET last_seen=datetime('now') WHERE id=?", (id_,))
        self.c.execute("INSERT INTO valuations(listing_id,sleva_pct,hypotecni_scenare) VALUES (?,?,?)",
                       (id_, discount, json.dumps({'20':dict(irr_vlastniho_kapitalu_pct=irr,
                                                           pokryti_splatky_pct=coverage)})))

    def test_fronty(self):
        self.nabidka(1,27.75,18,90)
        self.nabidka(2,35,3,20)
        self.nabidka(3,10,5,40)
        self.nabidka(4,99,99,99,skryto=1)
        self.nabidka(5,3,1,15,new=True)
        self.assertEqual(score.top_id(self.c)[0],1)
        self.assertNotIn(4,score.top_id(self.c))
        self.assertEqual([r['id'] for r in sreality_detail._fronta_detailu(self.c,1)],[5])
        self.assertEqual([r['id'] for r in sreality_detail._fronta_detailu(self.c,3)],[5,1,2])
        cache={str(i):{'vstup':[5000000,65,'2+kk','Karlín'],
                       'advert_description':'Byt má výměru 65 m².'} for i in range(1,6)}
        self.assertEqual([r['id'] for r,_,_ in semantika.kandidati(self.c,cache)][:2],[1,2])
        self.c.execute("UPDATE listings SET detail_pokus_at=datetime('now') WHERE id=1")
        self.assertNotIn(1,[r['id'] for r in sreality_detail._fronta_detailu(self.c,500)])

    def test_stridani(self):
        a,b = [{'id':1},{'id':2}],[{'id':1},{'id':3},{'id':4}]
        self.assertEqual([r['id'] for r in score.stridat(a,b)],[1,3,2,4])
