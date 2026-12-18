"""Rôles lecteurs du Dashboard (docs/security/rbac_matrix.md), passés à require_role dans les routers."""
ALL_READERS = ("admin", "catalog_manager", "analyst", "logistics")
LOGISTICS_READERS = ("admin", "analyst", "logistics")
