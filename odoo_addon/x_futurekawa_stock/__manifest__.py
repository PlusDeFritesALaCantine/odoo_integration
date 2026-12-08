{
    "name": "FutureKawa - Suivi IoT sur les lots",
    "version": "16.0.2.0.0",
    "category": "Inventory",
    "summary": "Champs de suivi FutureKawa (pays, statut qualité, dernières mesures IoT) sur les lots de stock",
    "description": """
Champs FutureKawa sur stock.lot, remplis par le service de synchronisation
odoo_integration : clé <id pays>:<id lot>, pays, exploitation, entrepôt,
date de stockage, statut qualité (ok / in_alert / expired) et dernières mesures.
""",
    "author": "FutureKawa",
    "license": "LGPL-3",
    "depends": ["stock", "mail"],
    "data": [
        "views/stock_lot_views.xml",
    ],
    "installable": True,
    "application": False,
}