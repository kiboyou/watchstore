"""Livraison de bout en bout et anti-fraude par carte, sur la pile lancée (make up), par les vraies API.

Lancé par : make test-e2e. Entrées : GATEWAY_URL (défaut http://localhost:8080), STOREFRONT_URL (défaut
http://localhost:8090), DEMO_PASSWORD (compte logistics@watchstore.local). Produit WS-000034 (bracelet, stock élevé).
Vérifie : commande boutique avec adresse ; la logistique crée un compte livreur mais pas un admin (403) ; passage
manuel à shipped refusé (409) ; commande confiée (shipped) ; le client voit le code dans son suivi, le livreur ne le
voit pas ; code faux (422), la logistique ne peut pas valider (403), bon code (commande delivered) ; une carte
refusée 3 fois est bloquée au 4e essai même avec un autre e-mail (403 CARD_BLOCKED).
Effets de bord : un client, un livreur (livreur.xxxxx@watchstore.local) et des commandes réelles.
"""
import os
import uuid

import httpx

GW = os.environ.get("GATEWAY_URL", "http://localhost:8080") + "/v1"
SHOP = os.environ.get("STOREFRONT_URL", "http://localhost:8090") + "/api"
PWD = os.environ.get("DEMO_PASSWORD", "changeme-12-caracteres")
ADDRESS = {"address": "8 rue des Lilas", "postal_code": "75020", "city": "Paris"}


def token(email: str, pwd: str = PWD) -> dict:
    r = httpx.post(f"{GW}/auth/login", json={"email": email, "password": pwd})
    r.raise_for_status()
    return {"Authorization": f"Bearer {r.json()['access_token']}"}


def checkout(email: str, last4: str, fingerprint: str) -> httpx.Response:
    return httpx.post(f"{SHOP}/checkout", timeout=30, json={
        "checkout_id": str(uuid.uuid4()), "email": email, "first_name": "Inès", "last_name": "Durand", "shipping": ADDRESS,
        "lines": [{"product_id": "WS-000034", "quantity": 1}],
        "payment": {"method": "card", "card_last4": last4, "card_fingerprint": fingerprint}})


def test_livraison_validee_par_le_livreur_avec_le_code_du_client():
    email = f"e2e-{uuid.uuid4().hex[:6]}@example.com"
    r = checkout(email, "4242", uuid.uuid4().hex * 2)
    assert r.status_code == 201, r.text
    ref, oid = r.json()["order_ref"], r.json()["order_id"]
    logi = token("logistics@watchstore.local")

    cemail, cpwd = f"livreur.{uuid.uuid4().hex[:5]}@watchstore.local", "MotDePasse-Livreur1"
    r = httpx.post(f"{GW}/admin/users", headers=logi, json={"email": cemail, "display_name": "Sam", "password": cpwd, "roles": ["courier"]})
    assert r.status_code == 201, r.text
    cid = r.json()["user_id"]
    assert httpx.post(f"{GW}/admin/users", headers=logi, json={"email": f"x{cid[:6]}@watchstore.local", "display_name": "X",
                                                               "password": cpwd, "roles": ["admin"]}).status_code == 403
    assert httpx.post(f"{GW}/couriers", headers=logi, json={"courier_id": cid, "name": "Sam"}).status_code == 201

    assert httpx.patch(f"{GW}/orders/{oid}/status", headers=logi, json={"to_status": "shipped"}).status_code == 409
    r = httpx.post(f"{GW}/deliveries", headers=logi, json={"order_id": oid, "courier_id": cid})
    assert r.status_code == 201 and r.json().get("code") is None
    did = r.json()["delivery_id"]
    assert httpx.get(f"{GW}/orders/{oid}", headers=logi).json()["status"] == "shipped"

    track = httpx.get(f"{SHOP}/orders/lookup", params={"email": email, "ref": ref}).json()
    code = track["delivery"]["code"]
    assert len(code) == 4 and track["ship_city"] == "Paris"

    courier = token(cemail, cpwd)
    mine = httpx.get(f"{GW}/deliveries/mine", headers=courier).json()
    assert [d["delivery_id"] for d in mine] == [did] and not mine[0].get("code")
    wrong = "0000" if code != "0000" else "1111"
    r = httpx.post(f"{GW}/deliveries/{did}/confirm", headers=courier, json={"code": wrong})
    assert r.status_code == 422 and r.json()["code"] == "WRONG_CODE"
    assert httpx.post(f"{GW}/deliveries/{did}/confirm", headers=logi, json={"code": code}).status_code == 403
    r = httpx.post(f"{GW}/deliveries/{did}/confirm", headers=courier, json={"code": code, "recipient_name": "Inès"})
    assert r.status_code == 200 and r.json()["status"] == "delivered"
    track = httpx.get(f"{SHOP}/orders/lookup", params={"email": email, "ref": ref}).json()
    assert track["status"] == "delivered" and track["delivery"]["code"] is None


def test_carte_refusee_3_fois_bloquee_meme_avec_un_autre_email():
    fp = uuid.uuid4().hex * 2
    codes = [checkout(f"e2e-{uuid.uuid4().hex[:6]}@example.com", "0000", fp).status_code for _ in range(4)]
    assert codes[:3] == [402, 402, 402]
    r = checkout(f"e2e-{uuid.uuid4().hex[:6]}@example.com", "0000", fp)
    assert codes[3] == 403 and r.json()["code"] == "CARD_BLOCKED"
