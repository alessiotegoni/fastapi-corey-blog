# Funzioni e tipi di supporto condivisi dai test.
#
# Sono funzioni normali, non fixture: prendono parametri e i test le chiamano
# quando servono (per esempio per creare un secondo utente con un'altra email).
# Passano dalle API vere, quindi testano anche gli endpoint che usano.
#
# Stanno in un file a parte e non in conftest.py perché conftest.py è pensato
# per le fixture, che pytest carica da solo: la documentazione di pytest
# sconsiglia di importare funzioni da conftest.py.

from collections.abc import Awaitable, Callable
from pathlib import Path

from httpx import AsyncClient

from app.db import models

# Immagine JPEG usata dai test di upload della foto profilo.
TEST_IMAGE_PATH = Path(__file__).parent / "test_image.jpg"

# Password degli utenti creati dalla factory fixture `make_user`.
TEST_PASSWORD = "password123"

# Tipo della factory fixture `make_user` (tests/services/conftest.py): una
# funzione async che riceve uno username e restituisce l'utente creato.
type MakeUser = Callable[[str], Awaitable[models.User]]


async def create_test_user(
    client: AsyncClient,
    *,
    username: str = "testuser",
    email: str = "test@example.com",
    password: str = "testpassword123",
    confirm_password: str = "testpassword123",
) -> dict:
    """Registra un utente con POST /api/users e ne restituisce il JSON.

    L'assert include il testo della risposta: se la registrazione fallisce, il
    messaggio del test mostra subito il motivo.
    """
    response = await client.post(
        "/api/users",
        json={
            "username": username,
            "email": email,
            "password": password,
            "confirm_password": confirm_password,
        },
    )
    assert response.status_code == 201, f"Failed to create user: {response.text}"
    return response.json()


async def login_user(
    client: AsyncClient,
    email: str = "test@example.com",
    password: str = "testpassword123",
) -> str:
    """Fa il login con POST /api/auth/token e restituisce l'access token.

    `data=` invia il body come form e non come JSON, perché
    OAuth2PasswordRequestForm legge un form.
    """
    response = await client.post(
        "/api/auth/token",
        data={"username": email, "password": password},
    )
    assert response.status_code == 200, f"Failed to login: {response.text}"
    return response.json()["access_token"]


def auth_header(token: str) -> dict[str, str]:
    """Header per le route protette: client.get(url, headers=auth_header(token))."""
    return {"Authorization": f"Bearer {token}"}
