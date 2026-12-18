"""Corps des requêtes des comptes clients : POST /api/account/register (Register) et POST /api/account/login (Login).

Règles de validation (422 sinon) : e-mail valide, mot de passe de 10 à 200 caractères à l'inscription, prénom et nom
de 1 à 80 caractères.
"""
from typing import Annotated

from pydantic import BaseModel, EmailStr, Field


class Register(BaseModel):
    email: EmailStr
    password: Annotated[str, Field(min_length=10, max_length=200)]
    first_name: Annotated[str, Field(min_length=1, max_length=80)]
    last_name: Annotated[str, Field(min_length=1, max_length=80)]


class Login(BaseModel):
    email: EmailStr
    password: Annotated[str, Field(max_length=200)]
