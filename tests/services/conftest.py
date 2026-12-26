# Fixture usate solo dai test dei service (tests/services/).
#
# pytest unisce questo file con tests/conftest.py: qui sono disponibili anche
# db_session e le altre fixture generali, ma le fixture definite qui non sono
# visibili ai test di tests/api/ e tests/unit/.
#
# Qui non c'è nessun client HTTP: gli utenti si creano chiamando direttamente
# UserService con la sessione di test, e i test ricevono oggetti models.User
# veri (non JSON).

import pytest
from pydantic import SecretStr
from sqlalchemy.ext.asyncio import AsyncSession

from app.db import models
from app.schemas.users import UserCreate
from app.services.auth_service import AuthService
from app.services.post_service import PostService
from app.services.user_service import UserService
from tests.helpers import TEST_PASSWORD, MakeUser


@pytest.fixture
def post_service(db_session: AsyncSession) -> PostService:
    return PostService(db_session)


@pytest.fixture
def auth_service(db_session: AsyncSession) -> AuthService:
    return AuthService(db_session)


@pytest.fixture
def user_service(db_session: AsyncSession) -> UserService:
    return UserService(db_session)


# FACTORY FIXTURE: invece di restituire un utente, restituisce una FUNZIONE che
# crea utenti. Serve quando un test ha bisogno di più oggetti dello stesso tipo
# con dati diversi:
#
#   async def test_xxx(make_user):
#       alice = await make_user("alice")
#       bob = await make_user("bob")
#
# La funzione interna "ricorda" db_session (è una closure), quindi il test non
# deve passarla.
@pytest.fixture
def make_user(db_session: AsyncSession) -> MakeUser:
    async def _make_user(username: str) -> models.User:
        return await UserService(db_session).create_user(
            UserCreate(
                username=username,
                email=f"{username}@example.com",
                password=SecretStr(TEST_PASSWORD),
                confirm_password=SecretStr(TEST_PASSWORD),
            )
        )

    return _make_user


# L'utente che la maggior parte dei test usa come autore dei post.
@pytest.fixture
async def author(make_user: MakeUser) -> models.User:
    return await make_user("author")
