import sqlite3
import unittest

from src import db, sreality_detail, sreality_kontrola, valuation


class KontrolaNabidekTest(unittest.TestCase):
    def setUp(self):
        self.con = sqlite3.connect(":memory:")
        self.addCleanup(self.con.close)
        self.con.row_factory = sqlite3.Row
        self.con.executescript(db.SCHEMA)
        db.migruj(self.con)
        self.nabidka = dict(source="sreality", external_id="1", ctvrt="Vysočany",
                            plocha_m2=148, cena_czk=9_450_000)
        db.upsert_listing(self.con, self.nabidka)

    def radek(self):
        return dict(self.con.execute("SELECT * FROM listings").fetchone())

    def test_sousedikova(self):
        sreality_detail._uloz_detail(self.con, self.radek(), {
            "floor_area": 148, "balcony_area": 9,
            "advert_description": "Byt 2+kk (podlahová plocha 44,9 m², celková užitná plocha "
                                  "56,8 m²), balkon (9,1 m²) a vlastní předzahrádka (90 m²).",
        })
        r = self.radek()
        self.assertEqual(valuation.jadro_a_vedlejsi_plocha(r), (44.9, 9.1))
        self.assertEqual((r["zahrada_m2"], r["zahrada_podil_neoveren"]), (90, 0))

    def test_stodulky_a_developerske_postoupeni(self):
        db.upsert_listing(self.con, {**self.nabidka, "cena_czk": 3_080_000})
        sreality_detail._uloz_detail(self.con, self.radek(), {
            "advert_description": "Nabízíme postoupení nového družstevního bytu. "
                                  "Cena za postoupení bytu: 3 080 000 Kč. "
                                  "Doplatek anuity za byt: 9 861 358 (v měsíčních splátkách).",
        })
        r = self.radek()
        self.assertEqual(r["vlastnictvi"], "Družstevní")
        self.assertEqual(r["anuita_stav"], "nesplacena")
        self.assertEqual(r["cena_celkem_czk"], 12_941_358)
        self.assertEqual(sreality_kontrola.cena_postoupeni(
            "Nyní hradíte pouze odstupné ve výši 1 895 000 Kč. "
            "Zbývající část kupní ceny ve výši 4 501 540 Kč.", 1_895_000),
            (6_396_540, True))
        self.assertEqual(sreality_kontrola.cena_postoupeni(
            "Odstupné ve výši 1 895 000 Kč. Doplatek zatím neupřesněn.", 1_895_000),
            (None, True))

    def test_vyrazeni(self):
        for popis in ("Nabízíme k prodeji nebytový prostor o ploše 48 m².",
                      "Předmětem prodeje je půdní prostor s projektem na tři byty.",
                      "Prostor je kolaudovaný na provozovnu masérských služeb."):
            sreality_detail._uloz_detail(self.con, self.radek(), {"advert_description": popis})
            self.assertEqual(self.radek()["duvod_vyrazeni"], "mimo_bytovy_trh")
            self.assertIsNone(self.con.execute(
                f"SELECT l.id FROM listings l WHERE {db.PUBLIKOVATELNA_NABIDKA}"
            ).fetchone())
        sreality_detail._uloz_detail(self.con, self.radek(), {
            "advert_description": "Nabízíme k prodeji byt. V suterénu je společný nebytový prostor.",
            "locality": {"city": "Praha", "citypart": "Vysočany"},
        })
        self.assertIsNone(self.radek()["duvod_vyrazeni"])
        self.assertEqual(sreality_kontrola.duvod_vyrazeni(
            {"cena_czk": 125_000, "ctvrt": "Nové Město"}, {"price_czk": 17_931_000},
            "", None, False), "rozpor_ceny")

    def test_fronta_po_zmene_a_po_tydnu(self):
        self.con.execute("INSERT INTO valuations (listing_id, trzni_hodnota, sleva_pct) "
                         "VALUES (1, 23e6, 59)")
        self.con.execute("UPDATE listings SET detail_at=datetime('now', '-1 day')")
        self.assertFalse(sreality_detail._fronta_detailu(self.con, 500))
        db.upsert_listing(self.con, {**self.nabidka, "cena_czk": 9_000_000})
        self.assertEqual(len(sreality_detail._fronta_detailu(self.con, 500)), 1)
        self.con.execute("UPDATE listings SET detail_zmenen=0, detail_at=datetime('now', '-8 days')")
        self.assertEqual(len(sreality_detail._fronta_detailu(self.con, 500)), 1)
        self.con.execute("UPDATE listings SET detail_pokus_at=datetime('now')")
        self.assertFalse(sreality_detail._fronta_detailu(self.con, 500))

    def test_limit_opakovane_kontroly_je_soucasti_limitu_detailu(self):
        for i in range(2, 541):
            db.upsert_listing(self.con, {**self.nabidka, "external_id": str(i)})
        self.con.execute("UPDATE listings SET detail_at=datetime('now','-8 days') WHERE id<=40")
        self.con.execute("INSERT INTO valuations (listing_id, trzni_hodnota, sleva_pct) "
                         "SELECT id, 23e6, 59 FROM listings WHERE id<=40")
        fronta = sreality_detail._fronta_detailu(self.con, 500)
        self.assertEqual(len(fronta), 500)
        self.assertEqual(sum(bool(r["detail_at"]) for r in fronta), 30)
