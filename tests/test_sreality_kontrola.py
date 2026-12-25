import sqlite3
import unittest
from unittest.mock import patch

from src import db, sreality_detail, sreality_kontrola, valuation


class KontrolaNabidekTest(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch.object(sreality_detail.archiv, 'nacti', return_value={}))
        self.enterContext(patch.object(sreality_detail.archiv, 'uloz'))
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

    def test_nestandardni_podkrovi_a_priprava_dalsiho_bytu(self):
        self.assertEqual(sreality_kontrola.duvod_vyrazeni(
            {"cena_czk": 8_100_000, "plocha_m2": 247}, {},
            "Nabízíme podkrovní byt o celkové ploše 247 m².", None, False),
            "nestandardni_dispozice")
        self.assertEqual(sreality_kontrola.duvod_vyrazeni(
            {"cena_czk": 6_500_000, "plocha_m2": 143}, {},
            "V patře je otevřený prostor s přípravou na kuchyňskou linku a koupelnu. "
            "Byt má přípravu na další byt v patře.", None, False),
            "nejasne_uziti")

    def test_pred_rekonstrukci_snizuje_trzni_hodnotu(self):
        nabidka = self.radek() | {
            "ctvrt": "Vysočany", "dispozice": "3+kk", "plocha_m2": 80,
            "cena_czk": 6_000_000, "stav": "Žádná / běžná údržba/Novostavba",
            "stav_sreality": "Před rekonstrukcí",
        }
        vysledek = valuation.ocenit_nabidku(nabidka, {"vysočany": 100_000})
        self.assertEqual(vysledek["v_koef_stav_pct"], -15.0)

    def test_fronta_po_zmene_a_po_tydnu(self):
        self.con.execute("INSERT INTO valuations (listing_id, trzni_hodnota, sleva_pct) "
                         "VALUES (1, 23e6, 59)")
        self.con.execute("UPDATE listings SET dukaz_detailu='ok', prizemi_text=0, puda_vymery=0, detail_at=datetime('now', '-1 day')")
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
        self.assertTrue(all(r["detail_at"] is None for r in fronta))

    def test_revize_vyuziji_cely_zbytek_limitu_po_novych_detailech(self):
        for i in range(2, 551):
            db.upsert_listing(self.con, {**self.nabidka, "external_id": str(i)})
        self.con.execute("UPDATE listings SET detail_at=datetime('now','-30 days'), "
                         "last_seen=datetime('now','-10 days') WHERE id<=300")
        self.con.execute("INSERT INTO valuations (listing_id, trzni_hodnota, sleva_pct) "
                         "SELECT id, 23e6, 50 FROM listings WHERE id<=300")
        fronta = sreality_detail._fronta_detailu(self.con, 500)
        self.assertEqual(len(fronta), 500)
        self.assertTrue(all(r["detail_at"] is None for r in fronta[:250]))
        self.assertEqual([r["id"] for r in fronta[250:]], list(range(1, 251)))

    def test_jednoznacny_rozpis_ploch(self):
        for popis, plocha, terasa in (
            ("Celková užitná plocha včetně terasy a sklepa činí přibližně 200 m². "
             "Byt: 69,4 m² Terasa: 131 m² Sklep: 4 m²", 69.4, 131),
            ("Byt 3+kk o celkové ploše 166 m² (z toho obytná plocha 94 m², terasa 68 m²).", 94, 68),
            ("Netradiční byt 58 m2 s terasou a zahradou 43 m2. Terasa: 18 m².", 58, 18),
        ):
            with self.subTest(popis=popis):
                jadro, prislusenstvi = sreality_kontrola.plochy_z_popisu(popis)
                self.assertEqual((jadro, prislusenstvi["terasa_m2"]), (plocha, terasa))
        sreality_detail._uloz_detail(self.con, self.radek(), {
            "advert_description": "Celková užitná plocha včetně terasy a sklepa činí 148 m². "
                                  "Terasa: 80 m²."
        })
        self.assertEqual(self.radek()["duvod_vyrazeni"], "nerozlisena_plocha")

    def test_neobvykla_vymera_bez_overeneho_interieru(self):
        db.upsert_listing(self.con, {**self.nabidka, "dispozice": "1+kk", "plocha_m2": 338})
        dotaz = f"SELECT l.id FROM listings l WHERE {db.PUBLIKOVATELNA_NABIDKA}"
        self.assertIsNone(self.con.execute(dotaz).fetchone())
        self.assertEqual(len(sreality_detail._fronta_detailu(self.con, 500)), 1)
        sreality_detail._uloz_detail(self.con, self.radek(), {"balcony_area": 56})
        self.assertEqual(self.radek()["duvod_vyrazeni"], "rozpor_plochy")
        sreality_detail._uloz_detail(self.con, self.radek(), {
            "advert_description": "Podlahová plocha: 33,8 m², balkon: 5,6 m²."
        })
        self.assertEqual(valuation.jadro_a_vedlejsi_plocha(self.radek()), (33.8, 5.6))
        self.assertIsNotNone(self.con.execute(dotaz).fetchone())

    def test_povinne_splatky_mimo_postoupeni(self):
        db.upsert_listing(self.con, {**self.nabidka, "cena_czk": 2_990_000})
        sreality_detail._uloz_detail(self.con, self.radek(), {
            "advert_description": "Při vstupu hradíte 2 490 000 Kč. Zbývající část pořizovací "
                                  "ceny je hrazena měsíční splátkou ve výši 25 750 Kč."
        })
        self.assertEqual(self.radek()["duvod_vyrazeni"], "neuplna_cena")
        sreality_detail._uloz_detail(self.con, self.radek(), {
            "advert_description": "Kupní cena 2 990 000 Kč. Lze financovat hypotékou. "
                                  "Orientační měsíční splátka 17 200 Kč."
        })
        self.assertIsNone(self.radek()["duvod_vyrazeni"])

    def test_doplatek_a_kolaudace(self):
        self.assertEqual(sreality_kontrola.cena_postoupeni(
            "Cena za postoupení smlouvy činí 1 695 000 Kč. Zbývající část kupní ceny "
            "ve výši 2 612 778 Kčč je splatná po dokončení domu.", 1_695_000),
            (4_307_778, True))
        sreality_detail._uloz_detail(self.con, self.radek(), {
            "advert_description": 'Jednotka je kolaudována jako "jiný nebytový prostor".'
        })
        self.assertEqual(self.radek()["duvod_vyrazeni"], "mimo_bytovy_trh")
        sreality_detail._uloz_detail(self.con, self.radek(), {
            "advert_description": "Nabízíme k prodeji multifunkční prostor o rozloze 58 m². "
                                  "Objekt pro bydlení a zároveň i komerční využití."
        })
        self.assertEqual(self.radek()["duvod_vyrazeni"], "nejasne_uziti")

    def test_opakovani_kontroly_pod_50_procenty(self):
        self.con.execute("INSERT INTO valuations (listing_id, trzni_hodnota, sleva_pct) "
                         "VALUES (1, 18e6, 47.5)")
        self.con.execute("UPDATE listings SET detail_at=datetime('now', '-8 days')")
        self.assertEqual(len(sreality_detail._fronta_detailu(self.con, 500)), 1)

    def test_priznaky_podle_popisu(self):
        for popis, vysledek in (
            ("Byt se nachází ve zvýšeném přízemí.", (True, False)),
            ("Jednotka je částečně v polosuterénu.", (True, False)),
            ("Byt je ve 2. patře. Sklep je v suterénu.", (False, False)),
            ("Hotový podkrovní byt po rekonstrukci.", (False, False)),
            ("Celková užitná plocha zahrnuje půdu.", (False, True)),
            ("Podkroví o velikosti 94 m², možnost propojení s bytem.", (False, True)),
        ):
            with self.subTest(popis=popis):
                self.assertEqual(sreality_kontrola.priznaky_nabidky(popis), vysledek)

    def test_plochy_z_kontrolovanych_inzeratu(self):
        for titulek, popis, jadro, terasa in (
            (343, "Byt o dispozici 4kk o užitné velikosti 127 m2 s velkorysou terasou "
                  "s výhledem o velikosti 126 m2, skladem na kola o velikosti 14 m2 "
                  "a vlastním pozemkem o velikosti 77 m2.", 127, 126),
            (266, "Byt o dispozici 4kk o užitné velikosti 127 m2 "
                  "s předzahrádkou o velikosti 27 m2 a vlastním pozemkem 111 m2.", 127, 0),
            (126, "Byt s předzahrádkou o celkové výměře 126 m2. Samotný byt má "
                  "výměru 63 m2, předzahrádka má také výměru 63 m2.", 63, 0),
            (196, "Bydlení s terasou a zahradou(105m²)v prostorném "
                  "bytě 3+kk o podlahové ploše(91,5m²)v novostavbě.", 91.5, 0),
        ):
            with self.subTest(titulek=titulek):
                db.upsert_listing(self.con, {**self.nabidka, "plocha_m2": titulek})
                sreality_detail._uloz_detail(self.con, self.radek(), {
                    "floor_area": titulek, "advert_description": popis,
                })
                r = self.radek()
                self.assertIsNone(r["duvod_vyrazeni"])
                self.assertEqual(valuation.jadro_a_vedlejsi_plocha(r), (jadro, terasa))

    def test_nerozlisena_plocha_a_nebytove_prostory(self):
        for popis, duvod in (
            ("Byt s předzahrádkou o celkové výměře 148 m².", "nerozlisena_plocha"),
            ("Nebytová jednotka 2+kk - 80 m², v suterénu domu.", "mimo_bytovy_trh"),
            ("Suterén – jednotka 1784/101, 61,6 m², nebytový prostor.", "nejasne_uziti"),
            ("Pro přízemí je vydáno povolení za účelem změny užívání na byt.", "nejasne_uziti"),
        ):
            with self.subTest(popis=popis):
                sreality_detail._uloz_detail(self.con, self.radek(), {
                    "floor_area": 148, "advert_description": popis,
                })
                self.assertEqual(self.radek()["duvod_vyrazeni"], duvod)
        self.assertEqual(sreality_kontrola.priznaky_nabidky(
            "Mezonetový byt 232,4 m² k dokončení. Byt je v podkroví."
        ), (False, True))
        self.assertEqual(sreality_kontrola.priznaky_nabidky(
            "Celková plocha zahrnuje přízemí i první podzemní podlaží."
        ), (True, False))

    def test_starsi_podezrele_nabidky_ve_stejnem_limitu(self):
        for i in range(2, 8):
            db.upsert_listing(self.con, {**self.nabidka, "external_id": str(i)})
        self.con.execute("UPDATE listings SET detail_at=datetime('now','-30 days'), "
                         "last_seen=datetime('now','-10 days')")
        self.con.execute("INSERT INTO valuations (listing_id, trzni_hodnota, sleva_pct) "
                         "SELECT id, 23e6, 40+id FROM listings")
        self.assertEqual([r["id"] for r in sreality_detail._fronta_detailu(self.con, 5)],
                         [7, 6, 5, 4, 3])
        self.assertEqual([r["id"] for r in sreality_detail._fronta_detailu(self.con, 1)], [7])
        self.con.execute("UPDATE listings SET detail_pokus_at=datetime('now','-2 days') WHERE id=7")
        self.assertNotIn(7, [r["id"] for r in sreality_detail._fronta_detailu(self.con, 500)])
        self.con.execute("UPDATE listings SET detail_pokus_at=datetime('now','-8 days') WHERE id>=3")
        self.assertEqual([r["id"] for r in sreality_detail._fronta_detailu(self.con, 5)],
                         [2, 1, 7, 6, 5])

    def test_fronta_obnovy_dava_prednost_nabidkam_bez_pokusu(self):
        db.upsert_listing(self.con, {**self.nabidka, "external_id": "2"})
        self.con.execute("UPDATE listings SET detail_at=datetime('now','-30 days')")
        self.con.execute("UPDATE listings SET detail_zmenen=1, "
                         "detail_pokus_at=datetime('now','-13 hours') WHERE id=1")
        self.con.execute("INSERT INTO valuations (listing_id, trzni_hodnota, sleva_pct) "
                         "SELECT id, 23e6, 60-id FROM listings")
        self.assertEqual([r["id"] for r in sreality_detail._fronta_detailu(self.con, 1)], [2])

    def test_chybejici_detail_deaktivuje_jen_naposledy_nevidenou_nabidku(self):
        for id in (2, 3):
            db.upsert_listing(self.con, {**self.nabidka, "external_id": str(id)})
        self.con.execute("UPDATE listings SET detail_at=datetime('now','-15 days')")
        self.con.execute("UPDATE listings SET last_seen=datetime('now','-10 days') WHERE id=1")
        self.con.execute(
            "INSERT INTO valuations (listing_id, trzni_hodnota, sleva_pct) "
            "SELECT id, 23e6, 52 FROM listings"
        )

        def odpoved(url, **kwargs):
            odp = sreality_detail.requests.Response()
            odp.url = url
            odp.status_code = 429 if url.endswith("/3") else 404
            return odp

        with patch.object(db, "connect", return_value=PripojeniProImport(self.con)), \
                patch.object(sreality_detail.requests, "get", side_effect=odpoved), \
                patch.object(sreality_detail.time, "sleep"):
            sreality_detail.import_detaily(30)
        stavy = self.con.execute("SELECT active FROM listings ORDER BY id").fetchall()
        self.assertEqual([r["active"] for r in stavy], [0, 1, 1])

    def test_deaktivovane_nabidky_nevycerpaji_limit_chyb(self):
        for i in range(2, 26):
            db.upsert_listing(self.con, {**self.nabidka, "external_id": str(i)})
        self.con.execute("UPDATE listings SET detail_at=datetime('now','-30 days'), "
                         "last_seen=datetime('now','-10 days')")
        self.con.execute("INSERT INTO valuations (listing_id, trzni_hodnota, sleva_pct) "
                         "SELECT id, 23e6, 50 FROM listings")
        odpoved = sreality_detail.requests.Response()
        odpoved.status_code = 404
        with patch.object(db, "connect", return_value=PripojeniProImport(self.con)), \
                patch.object(sreality_detail.requests, "get", return_value=odpoved), \
                patch.object(sreality_detail.time, "sleep"):
            sreality_detail.import_detaily(500)
        self.assertEqual(self.con.execute("SELECT SUM(active) FROM listings").fetchone()[0], 0)


class PripojeniProImport:
    def __init__(self, con):
        self.con = con

    def close(self):
        pass

    def __getattr__(self, name):
        return getattr(self.con, name)
