-- =====================================================================
-- Données de référence minimales (les volumes de démo sont produits par le générateur Python)
-- Exécuté une fois par init/00_roles_and_schemas.sh (après 01 à 05 ; il n'y a pas de fichier 06),
-- sous le rôle svc_inventory.
-- Produit : 3 entrepôts (WH-REI Reims, WH-PAR Paris, WH-LYO Lyon) et le stock initial des 34 montres
-- du catalogue d'exemple (WS-000001 à WS-000034, mêmes identifiants que data/databases/mongo/seed).
-- Ajouter une montre au seed MongoDB = ajouter ses lignes de stock ici (base neuve) ou par l'API Stock.
-- =====================================================================
SET ROLE svc_inventory; SET search_path = inventory;
INSERT INTO warehouses (warehouse_id, name, city, kind, capacity_units) VALUES
 ('WH-REI', 'Entrepôt principal Reims',  'Reims', 'main',         5000),
 ('WH-PAR', 'Boutique Paris Opéra',      'Paris', 'boutique',      400),
 ('WH-LYO', 'Coffre sécurisé Lyon',      'Lyon',  'secure_vault',  300);
RESET ROLE;
-- Capacités = valeurs de démonstration à ajuster, pas des données réelles.

-- Stock initial du catalogue (data/databases/mongo/seed/02_exemples_produits.json) : Reims ≈ 73 %, Paris ≈ 55 %, Lyon ≈ 28 % de leur capacité.
-- Lyon (coffre) ne garde que les pièces à plus de 1 500 €.
SET ROLE svc_inventory; SET search_path = inventory;
INSERT INTO stock_levels (product_id, warehouse_id, on_hand, reorder_threshold) VALUES
 ('WS-000001', 'WH-REI', 130, 20),
 ('WS-000001', 'WH-PAR', 8, 2),
 ('WS-000002', 'WH-REI', 130, 20),
 ('WS-000002', 'WH-PAR', 8, 2),
 ('WS-000003', 'WH-REI', 60, 10),
 ('WS-000003', 'WH-PAR', 5, 2),
 ('WS-000004', 'WH-REI', 60, 10),
 ('WS-000004', 'WH-PAR', 5, 2),
 ('WS-000005', 'WH-REI', 60, 10),
 ('WS-000005', 'WH-PAR', 5, 2),
 ('WS-000006', 'WH-REI', 25, 5),
 ('WS-000006', 'WH-PAR', 3, 1),
 ('WS-000006', 'WH-LYO', 14, 3),
 ('WS-000007', 'WH-REI', 25, 5),
 ('WS-000007', 'WH-PAR', 3, 1),
 ('WS-000007', 'WH-LYO', 14, 3),
 ('WS-000008', 'WH-REI', 25, 5),
 ('WS-000008', 'WH-PAR', 3, 1),
 ('WS-000008', 'WH-LYO', 14, 3),
 ('WS-000009', 'WH-REI', 25, 5),
 ('WS-000009', 'WH-PAR', 3, 1),
 ('WS-000009', 'WH-LYO', 14, 3),
 ('WS-000010', 'WH-REI', 60, 10),
 ('WS-000010', 'WH-PAR', 5, 2),
 ('WS-000011', 'WH-REI', 60, 10),
 ('WS-000011', 'WH-PAR', 5, 2),
 ('WS-000012', 'WH-REI', 25, 5),
 ('WS-000012', 'WH-PAR', 3, 1),
 ('WS-000012', 'WH-LYO', 14, 3),
 ('WS-000013', 'WH-REI', 130, 20),
 ('WS-000013', 'WH-PAR', 8, 2),
 ('WS-000014', 'WH-REI', 25, 5),
 ('WS-000014', 'WH-PAR', 3, 1),
 ('WS-000014', 'WH-LYO', 14, 3),
 ('WS-000015', 'WH-REI', 130, 20),
 ('WS-000015', 'WH-PAR', 8, 2),
 ('WS-000016', 'WH-REI', 130, 20),
 ('WS-000016', 'WH-PAR', 8, 2),
 ('WS-000017', 'WH-REI', 130, 20),
 ('WS-000017', 'WH-PAR', 8, 2),
 ('WS-000018', 'WH-REI', 130, 20),
 ('WS-000018', 'WH-PAR', 8, 2),
 ('WS-000019', 'WH-REI', 130, 20),
 ('WS-000019', 'WH-PAR', 8, 2),
 ('WS-000020', 'WH-REI', 130, 20),
 ('WS-000020', 'WH-PAR', 8, 2),
 ('WS-000021', 'WH-REI', 130, 20),
 ('WS-000021', 'WH-PAR', 8, 2),
 ('WS-000022', 'WH-REI', 130, 20),
 ('WS-000022', 'WH-PAR', 8, 2),
 ('WS-000023', 'WH-REI', 130, 20),
 ('WS-000023', 'WH-PAR', 8, 2),
 ('WS-000024', 'WH-REI', 60, 10),
 ('WS-000024', 'WH-PAR', 5, 2),
 ('WS-000025', 'WH-REI', 60, 10),
 ('WS-000025', 'WH-PAR', 5, 2),
 ('WS-000026', 'WH-REI', 130, 20),
 ('WS-000026', 'WH-PAR', 8, 2),
 ('WS-000027', 'WH-REI', 130, 20),
 ('WS-000027', 'WH-PAR', 8, 2),
 ('WS-000028', 'WH-REI', 130, 20),
 ('WS-000028', 'WH-PAR', 8, 2),
 ('WS-000029', 'WH-REI', 130, 20),
 ('WS-000029', 'WH-PAR', 8, 2),
 ('WS-000030', 'WH-REI', 130, 20),
 ('WS-000030', 'WH-PAR', 8, 2),
 ('WS-000031', 'WH-REI', 220, 40),
 ('WS-000031', 'WH-PAR', 8, 2),
 ('WS-000032', 'WH-REI', 220, 40),
 ('WS-000032', 'WH-PAR', 8, 2),
 ('WS-000033', 'WH-REI', 220, 40),
 ('WS-000033', 'WH-PAR', 8, 2),
 ('WS-000034', 'WH-REI', 220, 40),
 ('WS-000034', 'WH-PAR', 8, 2);
RESET ROLE;
