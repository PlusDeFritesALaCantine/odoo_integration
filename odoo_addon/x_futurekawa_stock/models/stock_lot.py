from odoo import fields, models

# Values written by the sync (app/mapping.py: compute_status).
STATUT_SELECTION = [
    ("ok", "Conforme"),
    ("in_alert", "En alerte"),
    ("expired", "Périmé"),
]


class StockLot(models.Model):
    # stock.lot already inherits mail.thread and mail.activity.mixin in Odoo 16:
    # the sync's message_post and mail.activity creation work as is.
    _inherit = "stock.lot"

    # Technical names kept from the fields first created by hand, so installing
    # the module takes over the existing columns without moving any data.
    x_futurekawa_lot_id = fields.Char(
        string="Id FutureKawa",
        copy=False,
        index=True,
        help="Clé '<id pays>:<id lot>' (ex. 1:7) qui relie ce lot au lot FutureKawa.",
    )
    x_futurekawa_pays = fields.Char(string="Pays", help="Nom du pays, affichage seulement.")
    x_futurekawa_exploitation = fields.Char(string="Exploitation")
    x_futurekawa_entrepot_id = fields.Char(string="Entrepôt (id)")
    x_futurekawa_date_stockage = fields.Datetime(string="Date de stockage")
    x_futurekawa_statut = fields.Selection(STATUT_SELECTION, string="Statut FutureKawa", default="ok")
    x_futurekawa_derniere_temperature = fields.Float(string="Dernière température (°C)")
    x_futurekawa_derniere_humidite = fields.Float(string="Dernière humidité (%)")
    x_futurekawa_derniere_mesure_le = fields.Datetime(string="Dernière mesure le")
    x_futurekawa_derniere_sync_le = fields.Datetime(string="Dernière synchro le")

    _sql_constraints = [
        (
            "x_futurekawa_lot_id_uniq",
            "unique(x_futurekawa_lot_id)",
            "Un lot avec cet identifiant FutureKawa existe déjà.",
        ),
    ]
