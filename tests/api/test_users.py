# =============================================================================
# Test delle API degli utenti e del recupero password, tramite client HTTP
# =============================================================================
#
# Come tests/api/test_posts.py: richieste HTTP vere all'app in memoria, con il
# database di test. In più qui ci sono due servizi esterni da non chiamare
# davvero, sostituiti con due tecniche diverse:
#
#   S3 (foto profilo)  -> moto, fixture `mocked_aws` in conftest.py
#                         finge il server S3: il codice dell'app non cambia
#   SMTP (email)       -> unittest.mock.patch + AsyncMock
#                         sostituisce una funzione Python con una finta
#
# La spiegazione di patch e AsyncMock è sopra test_forgot_password_sends_email.

from io import BytesIO
from unittest.mock import AsyncMock, patch

import pytest
from httpx import AsyncClient

from tests.helpers import TEST_IMAGE_PATH, create_test_user

pytestmark = pytest.mark.anyio

# Dati validi di registrazione. I test di validazione ne cambiano un campo alla
# volta, così ogni caso ha un solo motivo per fallire.
VALID_USER = {
    "username": "newuser",
    "email": "new@example.com",
    "password": "password123",
    "confirm_password": "password123",
}


# Ogni caso sovrascrive alcuni campi di VALID_USER e indica dove deve trovarsi
# l'errore nel JSON di risposta. FastAPI risponde 422 con una lista di errori,
# ciascuno con un "loc" (location, il percorso del campo):
#
#   {"detail": [{"loc": ["body", "email"], "msg": "value is not a valid email address", ...}]}
#
# Controllare il loc è più preciso di cercare "password" nel testo della
# risposta, che risulterebbe vero anche per un errore su confirm_password.
#
# pytest.param(...) permette di dare un id a ogni singolo caso (e, se serve,
# dei marker: vedi tests/unit/test_images.py).
@pytest.mark.parametrize(
    ("overrides", "expected_error_loc"),
    [
        pytest.param({"username": ""}, ["body", "username"], id="username-vuoto"),
        pytest.param({"email": "not-an-email"}, ["body", "email"], id="email-non-valida"),
        pytest.param(
            {"password": "short", "confirm_password": "short"},
            ["body", "password"],
            id="password-troppo-corta",
        ),
        # Il controllo "le password coincidono" è un model_validator: riguarda
        # tutto il modello e non un campo, quindi il loc è solo ["body"].
        pytest.param(
            {"confirm_password": "different123"},
            ["body"],
            id="password-diverse",
        ),
    ],
)
async def test_create_user_validation_error(
    client: AsyncClient, overrides: dict, expected_error_loc: list[str]
):
    """Dati di registrazione non validi danno 422 con l'errore sul campo giusto."""
    response = await client.post("/api/users", json={**VALID_USER, **overrides})

    assert response.status_code == 422
    error_locs = [error["loc"] for error in response.json()["detail"]]
    assert expected_error_loc in error_locs


async def test_create_duplicate_user(client: AsyncClient, registered_user: dict):
    """Registrarsi con username o email già usati dà 400 (UsernameOrEmailTakenError)."""
    response = await client.post(
        "/api/users",
        json={
            "email": registered_user["email"],
            "username": registered_user["username"],
            "password": "12345678",
            "confirm_password": "12345678",
        },
    )

    assert response.status_code == 400
    assert response.json()["detail"] == "Username or Email already exists"


async def test_create_user_success(client: AsyncClient):
    """La registrazione restituisce i dati pubblici e privati dell'utente, mai
    la password o il suo hash."""
    user = await create_test_user(
        client,
        username=VALID_USER["username"],
        email=VALID_USER["email"],
        password=VALID_USER["password"],
        confirm_password=VALID_USER["confirm_password"],
    )

    assert user["email"] == VALID_USER["email"]
    assert user["username"] == VALID_USER["username"]
    assert "id" in user
    assert "image_path" in user
    assert "password" not in user
    assert "confirm_password" not in user
    assert "password_hash" not in user


async def test_upload_profile_picture(
    client: AsyncClient,
    registered_user: dict,
    auth_headers: dict[str, str],
    mocked_aws,
):
    """Caricare una foto la salva nel finto S3 e aggiorna image_path.

    `mocked_aws` è lo stesso finto S3 che usa il client (una fixture viene
    creata una volta per test), quindi qui si può interrogare il bucket per
    vedere cosa ci ha scritto l'app.
    """
    image_bytes = TEST_IMAGE_PATH.read_bytes()

    # `files=` invia un form multipart, come un <input type="file">:
    # nome del campo -> (nome del file, contenuto, content type)
    response = await client.patch(
        f"/api/users/{registered_user['id']}/picture",
        files={"file": ("profile.jpg", BytesIO(image_bytes), "image/jpeg")},
        headers=auth_headers,
    )

    assert response.status_code == 200
    image_path = response.json()["image_path"]
    assert image_path.endswith(".jpg")

    s3_objects = mocked_aws.list_objects_v2(Bucket="test-bucket")
    assert len(s3_objects["Contents"]) == 1
    assert image_path.endswith(s3_objects["Contents"][0]["Key"])


# -----------------------------------------------------------------------------
# PATCH E ASYNCMOCK
# -----------------------------------------------------------------------------
#
# Il problema: POST /forgot-password invia una email. Nel test non deve partire
# nessuna email, ma vogliamo verificare che l'app ABBIA PROVATO a inviarla, e
# con i dati giusti.
#
# 1. COME È FATTO UN MODULO IN MEMORIA
# Un modulo Python è in pratica un dizionario: nome -> oggetto. La riga
#   from app.utils.email import send_password_reset_email
# in app/routers/auth.py COPIA il riferimento alla funzione nel dizionario del
# modulo auth:
#
#   app.utils.email                         app.routers.auth
#   +---------------------------+           +---------------------------+
#   | send_password_reset_email |---+       | router                    |
#   +---------------------------+   |       | send_password_reset_email |---+
#                                   |       +---------------------------+   |
#                                   +----> <funzione vera> <----------------+
#
# 2. COSA FA patch
# Dentro il `with`, patch sostituisce il valore di UNA chiave di UN modulo:
#
#   app.routers.auth
#   +---------------------------+
#   | send_password_reset_email |----> AsyncMock (finto)
#   +---------------------------+
#
# All'uscita dal `with` rimette la funzione vera, anche se il test fallisce.
# Il router, quando chiama send_password_reset_email, la cerca nel PROPRIO
# dizionario e trova il finto.
#
# Da qui la regola: si fa il patch DOVE IL NOME VIENE USATO, non dove è
# definito. patch("app.utils.email.send_password_reset_email") cambierebbe
# solo il dizionario di sinistra, e il router userebbe ancora la funzione vera.
# (Caso diverso: con `import aiosmtplib` + `aiosmtplib.send(...)` il nome viene
# cercato nel modulo aiosmtplib a ogni chiamata, quindi si fa il patch lì.
# Esempio in tests/unit/test_email.py.)
#
# 3. COSA È UN AsyncMock
# Un oggetto che si può chiamare e await-are come una funzione async, non fa
# nulla e REGISTRA ogni chiamata. Dopo la richiesta il suo stato è:
#
#   mock_send.await_count       -> 1
#   mock_send.call_args.kwargs  -> {"to_email": "test@example.com",
#                                   "username": "testuser",
#                                   "token": SecretStr('**********')}
#
# Serve AsyncMock (e non MagicMock, il finto per funzioni normali) perché
# send_password_reset_email è `async`: viene await-ata, e solo AsyncMock
# registra gli await (assert_awaited_once).
#
# new_callable=AsyncMock dice a patch quale tipo di finto creare; `as mock_send`
# dà un nome al finto per interrogarlo.
#
# 4. PERCHÉ L'ASSERT FUNZIONA SUBITO DOPO LA RICHIESTA
# L'email parte in un BackgroundTask, cioè dopo l'invio della risposta. Con
# ASGITransport il client restituisce la risposta solo quando anche i
# background task sono finiti, quindi il finto è già stato chiamato.
# -----------------------------------------------------------------------------


async def test_forgot_password_sends_email(client: AsyncClient, registered_user: dict):
    """Con un'email registrata l'app pianifica l'invio della mail di reset,
    con destinatario, username e token."""
    with patch(
        "app.routers.auth.send_password_reset_email",
        new_callable=AsyncMock,
    ) as mock_send:
        response = await client.post(
            "/api/auth/forgot-password",
            json={"email": registered_user["email"]},
        )

    assert response.status_code == 202
    mock_send.assert_awaited_once()
    call_kwargs = mock_send.call_args.kwargs
    assert call_kwargs["to_email"] == "test@example.com"
    assert call_kwargs["username"] == "testuser"
    assert "token" in call_kwargs


async def test_forgot_password_unknown_email_sends_nothing(client: AsyncClient):
    """Con un'email non registrata la risposta è identica (202), così non si
    scopre quali email esistono, ma nessuna mail viene inviata."""
    with patch(
        "app.routers.auth.send_password_reset_email",
        new_callable=AsyncMock,
    ) as mock_send:
        response = await client.post(
            "/api/auth/forgot-password",
            json={"email": "nobody@example.com"},
        )

    assert response.status_code == 202
    mock_send.assert_not_awaited()
