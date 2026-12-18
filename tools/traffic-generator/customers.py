"""Clientèle de démonstration : 160 personnes fictives aux noms français courants, toujours les mêmes (graine fixe).

Les e-mails utilisent les domaines réservés aux exemples (example.com/.org/.net, RFC 2606) et les téléphones la plage
réservée à la fiction par l'ARCEP (06 39 98 xx xx) : aucune donnée ne peut correspondre à une vraie personne.

Utilisé par generate.py (customer_pool) : chaque client absent est créé par POST /v1/customers.
Sortie de customers(n) : liste de dicts {email, first_name, last_name, phone, country_code} (FR 85 %, BE 7 %, CH 5 %, LU 3 %),
identique à chaque appel (random.Random(2026)), sans doublon de couple prénom + nom. Aucun accès réseau.
"""
import random
import unicodedata

FIRST = ["Camille", "Léa", "Manon", "Chloé", "Inès", "Jade", "Louise", "Emma", "Alice", "Sarah", "Juliette", "Lina", "Anna", "Zoé",
         "Clara", "Margaux", "Pauline", "Mathilde", "Élise", "Nora", "Yasmine", "Amélie", "Sophie", "Claire", "Aurélie", "Hélène",
         "Lucas", "Hugo", "Louis", "Gabriel", "Arthur", "Jules", "Adam", "Raphaël", "Nathan", "Thomas", "Théo", "Maxime", "Antoine",
         "Alexandre", "Paul", "Victor", "Mehdi", "Yanis", "Karim", "Julien", "Nicolas", "Romain", "Guillaume", "Mathieu", "Olivier",
         "Pierre", "Benoît", "Sébastien", "Kevin", "Samuel", "Bastien", "Florian", "Quentin", "Ibrahima", "Moussa", "Mamadou"]
LAST = ["Martin", "Bernard", "Thomas", "Petit", "Robert", "Richard", "Durand", "Dubois", "Moreau", "Laurent", "Simon", "Michel",
        "Lefèvre", "Leroy", "Roux", "David", "Bertrand", "Morel", "Fournier", "Girard", "Bonnet", "Dupont", "Lambert", "Fontaine",
        "Rousseau", "Vincent", "Muller", "Lefebvre", "Faure", "André", "Mercier", "Blanc", "Guérin", "Boyer", "Garnier", "Chevalier",
        "François", "Legrand", "Gauthier", "Garcia", "Perrin", "Robin", "Clément", "Morin", "Nicolas", "Henry", "Roussel", "Mathieu",
        "Gautier", "Masson", "Marchand", "Duval", "Denis", "Dumont", "Marie", "Lemaire", "Noël", "Meyer", "Dufour", "Meunier",
        "Brun", "Blanchard", "Giraud", "Joly", "Rivière", "Lucas", "Brunet", "Gaillard", "Barbier", "Arnaud", "Martinez", "Gérard",
        "Diallo", "Benali", "Nguyen", "Traoré", "Haddad", "Rossi", "Fernandes", "Da Silva", "Kone", "Belkacem"]
COUNTRIES = ["FR"] * 85 + ["BE"] * 7 + ["CH"] * 5 + ["LU"] * 3


def _ascii(s: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFD", s) if unicodedata.category(c) != "Mn").lower().replace(" ", "").replace("'", "")


def customers(n: int = 160) -> list[dict]:
    rng = random.Random(2026)
    seen, out = set(), []
    while len(out) < n:
        first, last = rng.choice(FIRST), rng.choice(LAST)
        if (first, last) in seen:
            continue
        seen.add((first, last))
        f, s = _ascii(first), _ascii(last)
        local = rng.choice([f"{f}.{s}", f"{f[0]}.{s}", f"{f}{s}", f"{f}.{s}{rng.randint(1, 99)}"])
        out.append({"email": f"{local}@{rng.choice(['example.com', 'example.org', 'example.net'])}", "first_name": first, "last_name": last,
                    "phone": f"+33 6 39 98 {rng.randint(0, 99):02d} {rng.randint(0, 99):02d}", "country_code": rng.choice(COUNTRIES)})
    return out
