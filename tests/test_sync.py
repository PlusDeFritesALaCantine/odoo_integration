import threading
import xmlrpc.client

from app import config
import httpx
import pytest
import respx

from app import sync
from app.odoo_client import OdooClient
from tests.data import BACKEND_URL, EMPTY_ALERTS, batch, expired, measurement_alerts, mock_countries, out_of_range
from tests.fakes import FakeOdooCommon, FakeOdooObject

PRODUCT_CODE = "CAFE-VERT"
LOT_BRESIL = batch(1)
LOT_EQUATEUR = batch(1, warehouse_id=2, farm=(2, "Finca Y"))


@pytest.fixture(autouse=True)
def patch_config(monkeypatch):
    monkeypatch.setattr(config, "BACKEND_FUTUREKAWA_URL", BACKEND_URL)
    monkeypatch.setattr(config, "ODOO_DEFAULT_PRODUCT_DEFAULT_CODE", PRODUCT_CODE)
    monkeypatch.setattr(config, "ODOO_ACTIVITY_USER_LOGIN", "")
    sync._derniere_alerte_notifiee.clear()
    yield
    sync._derniere_alerte_notifiee.clear()


def make_factory(obj: FakeOdooObject, common: FakeOdooCommon | None = None):
    common = common or FakeOdooCommon(uid=1)
    obj.seed("product.product", 100, {"default_code": PRODUCT_CODE})
    obj.seed("discuss.channel", 1, {"name": "Alertes"})

    def factory():
        return OdooClient(
            url="https://odoo.example.test",
            db="futurekawa",
            username="integration@futurekawa.local",
            api_key="fake-key",
            common_proxy=common,
            object_proxy=obj,
        )

    return factory


@respx.mock
def test_premiere_synchro_cree_les_lots():
    obj = FakeOdooObject()
    factory = make_factory(obj)
    mock_countries(["brazil", "ecuador"], {"brazil": [LOT_BRESIL], "ecuador": [LOT_EQUATEUR]})

    report = sync.run_sync(dry_run=False, odoo_client_factory=factory)

    assert report.fatal_error is None
    assert report.product_id == 100
    resultats = {r.pays: r for r in report.per_pays}
    assert resultats["Brazil"].lots_crees == 1
    assert resultats["Ecuador"].lots_crees == 1
    assert len(obj._store["stock.lot"]) == 2


@respx.mock
def test_deuxieme_synchro_met_a_jour_au_lieu_de_creer():
    obj = FakeOdooObject()
    factory = make_factory(obj)
    mock_countries(["brazil"], {"brazil": [LOT_BRESIL]})

    premier = sync.run_sync(dry_run=False, odoo_client_factory=factory)
    second = sync.run_sync(dry_run=False, odoo_client_factory=factory)

    assert premier.per_pays[0].lots_crees == 1
    assert second.per_pays[0].lots_crees == 0
    assert second.per_pays[0].lots_mis_a_jour == 1
    assert len(obj._store["stock.lot"]) == 1


@respx.mock
def test_dry_run_ne_modifie_jamais_odoo():
    obj = FakeOdooObject()
    factory = make_factory(obj)
    mock_countries(["brazil"], {"brazil": [LOT_BRESIL]})

    report = sync.run_sync(dry_run=True, odoo_client_factory=factory)

    assert report.dry_run is True
    assert report.per_pays[0].lots_crees == 1
    assert obj._store.get("stock.lot", {}) == {}
    assert obj.messages == []
    assert obj.activities == []


@respx.mock
def test_pays_indisponible_n_empeche_pas_les_autres():
    obj = FakeOdooObject()
    factory = make_factory(obj)
    mock_countries(["brazil", "ecuador"], {"brazil": [LOT_BRESIL]}, fail=("ecuador",))

    report = sync.run_sync(dry_run=False, odoo_client_factory=factory)

    resultats = {r.pays: r for r in report.per_pays}
    assert resultats["Brazil"].status == "ok"
    assert resultats["Brazil"].lots_crees == 1
    assert resultats["2"].status == "indisponible"  # name unknown when unreachable


@respx.mock
def test_alerte_critique_planifie_une_activite_bas_seulement_une_note():
    obj = FakeOdooObject()
    factory = make_factory(obj)
    lot_critique = batch(2, warehouse_id=2)
    lot_bas = batch(3, warehouse_id=3)
    alertes = measurement_alerts(out_of_range(2, "critical"), out_of_range(3, "low"))
    mock_countries(["brazil"], {"brazil": [lot_critique, lot_bas]}, {"brazil": alertes})

    report = sync.run_sync(dry_run=False, odoo_client_factory=factory)

    assert report.per_pays[0].messages_postes == 2
    assert report.per_pays[0].activites_planifiees == 1
    assert report.per_pays[0].alertes_canal == 2
    assert len(obj.activities) == 1


@respx.mock
def test_alerte_publiee_sur_canal_discuss():
    obj = FakeOdooObject()
    factory = make_factory(obj)
    alertes = expired(LOT_BRESIL)
    mock_countries(["brazil"], {"brazil": [LOT_BRESIL]}, {"brazil": alertes})

    report = sync.run_sync(dry_run=False, odoo_client_factory=factory)

    assert report.per_pays[0].alertes_canal == 1
    canal_messages = [m for m in obj.messages if m[0] == "discuss.channel"]
    assert len(canal_messages) == 1
    assert "Alerte Qualité FutureKawa" in canal_messages[0][2]


@respx.mock
def test_dry_run_ne_publie_pas_sur_canal():
    obj = FakeOdooObject()
    factory = make_factory(obj)
    alertes = expired(LOT_BRESIL)
    mock_countries(["brazil"], {"brazil": [LOT_BRESIL]}, {"brazil": alertes})

    report = sync.run_sync(dry_run=True, odoo_client_factory=factory)

    assert report.per_pays[0].alertes_canal == 0
    assert obj.messages == []


@respx.mock
def test_erreur_canal_n_empeche_pas_la_synchro_du_lot():
    obj = FakeOdooObject()
    common = FakeOdooCommon(uid=1)
    obj.seed("product.product", 100, {"default_code": PRODUCT_CODE})

    def factory():
        return OdooClient(
            url="https://odoo.example.test",
            db="futurekawa",
            username="integration@futurekawa.local",
            api_key="fake-key",
            common_proxy=common,
            object_proxy=obj,
        )

    alertes = expired(LOT_BRESIL)
    mock_countries(["brazil"], {"brazil": [LOT_BRESIL]}, {"brazil": alertes})

    report = sync.run_sync(dry_run=False, odoo_client_factory=factory)

    assert report.per_pays[0].lots_crees == 1
    assert report.per_pays[0].messages_postes == 1
    assert report.per_pays[0].alertes_canal == 0
    assert report.per_pays[0].erreurs == []


@respx.mock
def test_meme_alerte_non_repostee_au_cycle_suivant():
    obj = FakeOdooObject()
    factory = make_factory(obj)
    alertes = expired(LOT_BRESIL)
    mock_countries(["brazil"], {"brazil": [LOT_BRESIL]}, {"brazil": alertes})

    premier = sync.run_sync(dry_run=False, odoo_client_factory=factory)
    second = sync.run_sync(dry_run=False, odoo_client_factory=factory)

    assert premier.per_pays[0].messages_postes == 1
    assert premier.per_pays[0].alertes_canal == 1
    assert second.per_pays[0].messages_postes == 0
    assert second.per_pays[0].alertes_canal == 0


@respx.mock
def test_echec_sur_un_lot_n_arrete_pas_les_autres():
    obj = FakeOdooObject()
    factory = make_factory(obj)
    obj.fail_next("stock.lot", "create", xmlrpc.client.Fault(1, "contrainte violée"))
    lot_ok = batch(2, warehouse_id=2)
    mock_countries(["brazil"], {"brazil": [LOT_BRESIL, lot_ok]})

    report = sync.run_sync(dry_run=False, odoo_client_factory=factory)

    resultat = report.per_pays[0]
    assert len(resultat.erreurs) == 1
    assert resultat.lots_crees == 1


@respx.mock
def test_produit_absent_est_une_erreur_fatale():
    obj = FakeOdooObject()
    common = FakeOdooCommon(uid=1)

    def factory():
        return OdooClient(
            url="https://odoo.example.test",
            db="futurekawa",
            username="u",
            api_key="k",
            common_proxy=common,
            object_proxy=obj,
        )

    mock_countries(["brazil"], {"brazil": [LOT_BRESIL]})

    report = sync.run_sync(dry_run=False, odoo_client_factory=factory)

    assert report.fatal_error is not None
    assert report.per_pays == []


def test_synchro_deja_en_cours_ne_bloque_pas():
    acquired = sync._sync_lock.acquire(blocking=False)
    assert acquired
    try:
        report = sync.run_sync(dry_run=False, odoo_client_factory=lambda: None)
        assert report.fatal_error == "Une synchronisation est déjà en cours"
    finally:
        sync._sync_lock.release()

@respx.mock
def test_renaming_a_country_does_not_duplicate_its_lots():
    obj = FakeOdooObject()
    factory = make_factory(obj)
    obj.seed("stock.lot", 900, {"name": "1:1", "x_futurekawa_lot_id": "1:1", "x_futurekawa_pays": "Old name"})
    mock_countries(["brazil"], {"brazil": [LOT_BRESIL]})

    report = sync.run_sync(dry_run=False, odoo_client_factory=factory)

    assert report.per_pays[0].lots_crees == 0
    assert report.per_pays[0].lots_mis_a_jour == 1
    assert obj._store["stock.lot"][900]["x_futurekawa_pays"] == "Brazil"
