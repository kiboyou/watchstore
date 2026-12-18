"""Paquet du service Dashboard (data/dashboard-api).

Rôle : lecture seule du schéma PostgreSQL analytics (écrit par les jobs Spark Structured Streaming), flux SSE des
alertes, santé de la plateforme (Prometheus) et instantané de la chaîne de données (Prometheus, Kafka Connect, driver
Spark Streaming, planning Ofelia). Structure : main.py, core/, security/, routers/, services/, repositories/, clients/.
"""
