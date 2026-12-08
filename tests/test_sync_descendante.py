"""Downstream sync: Odoo -> FutureKawa.

Locks the timestamp arbitration and the rule that no useless PATCH is sent.
"""
import json

import httpx
import pytest
import respx

from app import config, sync
from app.mapping import decode_business_key, edited_in_odoo, fields_to_send_back
from tests.data import BACKEND_URL, batch, mock_countries
from tests.fakes import FakeOdooObject
from tests.test_sync import PRODUCT_CODE, make_factory

LOT = batch(1)
FARMS = {"Fazenda X": 1, "Fazenda Corrigee": 3}
PATCH_URL = f"{BACKEND_URL}/countries/1/batches/1"


@pytest.fixture(autouse=True)
def patch_config(monkeypatch):
    monkeypatch.setattr(config, "BACKEND_FUTUREKAWA_URL", BACKEND_URL)
    monkeypatch.setattr(config, "ODOO_DEFAULT_PRODUCT_DEFAULT_CODE", PRODUCT_CODE)
    monkeypatch.setattr(config, "ODOO_ACTIVITY_USER_LOGIN", "")
    sync._derniere_alerte_notifiee.clear()
    yield
    sync._derniere_alerte_notifiee.clear()


def _seed_lot_odoo(obj, *, exploitation="Fazenda X", entrepot="1",
                   date_stockage="2026-05-19 00:00:00", write_date, derniere_sync):
    obj.seed("stock.lot", 500, {
        "name": "brazil:1",
        "x_futurekawa_lot_id": "brazil:1",
        "x_futurekawa_pays": "brazil",
        "x_futurekawa_exploitation": exploitation,
        "x_futurekawa_entrepot_id": entrepot,
        "x_futurekawa_date_stockage": date_stockage,
        "x_futurekawa_derniere_sync_le": derniere_sync,
        "write_date": write_date,
    })


class TestArbitrageHorodatage:
    """edited_in_odoo() décide qui fait foi. C'est le cœur de la règle."""

    def test_notre_propre_ecriture_ne_compte_pas(self):
        record = {
            "write_date": "2026-09-19 10:00:02",
            "x_futurekawa_derniere_sync_le": "2026-09-19 10:00:00",
        }
        # 2 secondes d'écart : c'est notre write qui a bougé write_date.
        assert edited_in_odoo(record) is False

    def test_edition_humaine_posterieure(self):
        record = {
            "write_date": "2026-09-19 11:30:00",
            "x_futurekawa_derniere_sync_le": "2026-09-19 10:00:00",
        }
        assert edited_in_odoo(record) is True

    def test_jamais_synchronise_compte_comme_modifie(self):
        record = {"write_date": "2026-09-19 11:30:00", "x_futurekawa_derniere_sync_le": False}
        assert edited_in_odoo(record) is True

    def test_sans_write_date_on_ne_remonte_rien(self):
        assert edited_in_odoo({"write_date": False}) is False


class TestChampsRemontes:
    SAME = {"x_futurekawa_exploitation": "Fazenda X", "x_futurekawa_entrepot_id": "1",
            "x_futurekawa_date_stockage": "2026-05-19 00:00:00"}

    def test_only_differing_fields_are_sent_back_with_api_names(self):
        record = {**self.SAME, "x_futurekawa_exploitation": "Fazenda Corrigee"}
        assert fields_to_send_back(record, LOT, FARMS) == {"farm_id": 3}
        record = {**self.SAME, "x_futurekawa_entrepot_id": "2",
                  "x_futurekawa_date_stockage": "2026-05-20 00:00:00"}
        assert fields_to_send_back(record, LOT, FARMS) == {
            "warehouse_id": 2, "storage_date": "2026-05-20T00:00:00+00:00"}

    def test_no_difference_no_field(self):
        assert fields_to_send_back(self.SAME, LOT, FARMS) == {}

    def test_empty_or_unknown_values_are_not_propagated(self):
        record = {"x_futurekawa_exploitation": False, "x_futurekawa_entrepot_id": "",
                  "x_futurekawa_date_stockage": False}
        assert fields_to_send_back(record, LOT, FARMS) == {}
        assert fields_to_send_back({"x_futurekawa_exploitation": "Inconnue"}, LOT, FARMS) == {}
        assert fields_to_send_back({"x_futurekawa_entrepot_id": "entrepot-x"}, LOT, FARMS) == {}

    def test_status_and_readings_are_never_sent_back(self):
        record = {**self.SAME, "x_futurekawa_statut": "ok", "x_futurekawa_derniere_temperature": 12.0}
        assert fields_to_send_back(record, LOT, FARMS) == {}

    def test_business_key_decoding(self):
        assert decode_business_key("brazil:1") == ("brazil", 1)
        assert decode_business_key("sans-separateur") is None


class TestPasseDescendante:
    @respx.mock
    def test_une_correction_odoo_remonte_dans_futurekawa(self):
        obj = FakeOdooObject()
        _seed_lot_odoo(obj, exploitation="Fazenda Corrigee",
                       write_date="2026-09-19 11:30:00",
                       derniere_sync="2026-09-19 10:00:00")
        mock_countries(["brazil"], {"brazil": [dict(LOT)]})
        patch_route = respx.patch(PATCH_URL).mock(
            return_value=httpx.Response(200, json=batch(1, farm=(3, "Fazenda Corrigee")))
        )

        rapport = sync.run_sync(dry_run=False, odoo_client_factory=make_factory(obj))

        assert rapport.per_pays[0].lots_remontes == 1
        assert patch_route.called
        assert json.loads(patch_route.calls[0].request.content) == {"farm_id": 3}

    @respx.mock
    def test_aucun_patch_si_rien_n_a_change(self):
        obj = FakeOdooObject()
        _seed_lot_odoo(obj, write_date="2026-09-19 11:30:00",
                       derniere_sync="2026-09-19 10:00:00")
        mock_countries(["brazil"], {"brazil": [dict(LOT)]})
        patch_route = respx.patch(PATCH_URL)

        rapport = sync.run_sync(dry_run=False, odoo_client_factory=make_factory(obj))

        assert rapport.per_pays[0].lots_remontes == 0
        assert not patch_route.called

    @respx.mock
    def test_aucun_patch_si_seule_notre_ecriture_a_bouge(self):
        obj = FakeOdooObject()
        _seed_lot_odoo(obj, exploitation="Fazenda Corrigee",
                       write_date="2026-09-19 10:00:02",
                       derniere_sync="2026-09-19 10:00:00")
        mock_countries(["brazil"], {"brazil": [dict(LOT)]})
        patch_route = respx.patch(PATCH_URL)

        rapport = sync.run_sync(dry_run=False, odoo_client_factory=make_factory(obj))

        assert rapport.per_pays[0].lots_remontes == 0
        assert not patch_route.called

    @respx.mock
    def test_dry_run_compte_sans_ecrire(self):
        obj = FakeOdooObject()
        _seed_lot_odoo(obj, entrepot="2",
                       write_date="2026-09-19 11:30:00",
                       derniere_sync="2026-09-19 10:00:00")
        mock_countries(["brazil"], {"brazil": [dict(LOT)]})
        patch_route = respx.patch(PATCH_URL)

        rapport = sync.run_sync(dry_run=True, odoo_client_factory=make_factory(obj))

        assert rapport.per_pays[0].lots_remontes == 1
        assert not patch_route.called

    @respx.mock
    def test_lot_present_dans_odoo_mais_inconnu_de_futurekawa_est_ignore(self):
        obj = FakeOdooObject()
        obj.seed("stock.lot", 501, {
            "name": "brazil:99",
            "x_futurekawa_lot_id": "brazil:99",
            "x_futurekawa_pays": "brazil",
            "x_futurekawa_exploitation": "Inventee",
            "write_date": "2026-09-19 11:30:00",
            "x_futurekawa_derniere_sync_le": "2026-09-19 10:00:00",
        })
        mock_countries(["brazil"], {"brazil": [dict(LOT)]})

        rapport = sync.run_sync(dry_run=False, odoo_client_factory=make_factory(obj))

        # La création de lot reste du ressort de FutureKawa : on n'invente rien.
        assert rapport.per_pays[0].lots_remontes == 0
        assert rapport.per_pays[0].erreurs == []

    @respx.mock
    def test_echec_du_patch_est_rapporte_sans_interrompre_le_cycle(self):
        obj = FakeOdooObject()
        _seed_lot_odoo(obj, exploitation="Fazenda Corrigee",
                       write_date="2026-09-19 11:30:00",
                       derniere_sync="2026-09-19 10:00:00")
        mock_countries(["brazil"], {"brazil": [dict(LOT)]})
        respx.patch(PATCH_URL).mock(
            return_value=httpx.Response(404, json={"detail": "Lot introuvable"})
        )

        rapport = sync.run_sync(dry_run=False, odoo_client_factory=make_factory(obj))

        assert rapport.per_pays[0].erreurs
        assert "Remontée Odoo" in rapport.per_pays[0].erreurs[0]
        assert rapport.fatal_error is None   # le cycle va jusqu'au bout

    @respx.mock
    def test_la_passe_montante_repart_des_valeurs_remontees(self):
        """Sans mise à jour locale du lot, la passe montante réécrirait aussitôt
        l'ancienne valeur dans Odoo — la correction humaine ferait un aller-retour
        pour revenir à son point de départ."""
        obj = FakeOdooObject()
        _seed_lot_odoo(obj, exploitation="Fazenda Corrigee",
                       write_date="2026-09-19 11:30:00",
                       derniere_sync="2026-09-19 10:00:00")
        mock_countries(["brazil"], {"brazil": [dict(LOT)]})
        respx.patch(PATCH_URL).mock(
            return_value=httpx.Response(200, json=batch(1, farm=(3, "Fazenda Corrigee")))
        )

        sync.run_sync(dry_run=False, odoo_client_factory=make_factory(obj))

        ecritures = [c for c in obj.calls if c[1] == "write" and c[0] == "stock.lot"]
        assert ecritures, "la passe montante doit avoir écrit dans Odoo"
        valeurs = ecritures[-1][2][1]
        assert valeurs["x_futurekawa_exploitation"] == "Fazenda Corrigee"
