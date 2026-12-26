# =============================================================================
# Test delle API dei post, tramite client HTTP
# =============================================================================
#
# In breve: ogni test fa una richiesta HTTP vera all'app (in memoria, senza
# server) e controlla status code e JSON, come farebbe il frontend.
#
# TIPO DI TEST: integrazione. Attraversano tutti gli strati dell'app con un
# database Postgres vero:
#
#   test -> client.post("/api/posts") -> validazione Pydantic -> CurrentUser
#        -> router -> PostService -> Postgres (test_blog) -> JSON di risposta
#
# Cosa verificano BENE questi test, e i test dei service no:
#   - il "contratto" dell'API: URL, metodo, status code, forma del JSON
#   - autenticazione (401 senza token) e validazione (422)
#   - la traduzione delle eccezioni di dominio in status HTTP (main.py)
#
# I casi limite della logica (combinazioni di paginazione, permessi) sono
# testati in modo più diretto in tests/services/test_post_service.py.
#
# `pytestmark` applica il marker a tutti i test del file: equivale a scrivere
# @pytest.mark.anyio sopra ogni funzione (serve per eseguire i test async).

import pytest
from httpx import AsyncClient

from tests.helpers import auth_header, create_test_user, login_user

pytestmark = pytest.mark.anyio


# Fixture locale: vale solo per i test di questo file. Crea 5 post con
# l'utente di auth_headers e restituisce i loro JSON.
@pytest.fixture
async def five_posts(
    client: AsyncClient, auth_headers: dict[str, str]
) -> list[dict]:
    posts = []
    for i in range(5):
        response = await client.post(
            "/api/posts",
            json={"title": f"Post {i}", "content": f"Content for post {i}"},
            headers=auth_headers,
        )
        assert response.status_code == 201
        posts.append(response.json())
    return posts


async def test_get_posts_empty(client: AsyncClient):
    """Senza post la lista è vuota e has_more è False."""
    response = await client.get("/api/posts")

    assert response.status_code == 200
    data = response.json()
    assert data["posts"] == []
    assert data["total"] == 0
    assert data["has_more"] is False


async def test_get_post_not_found(client: AsyncClient):
    """Un id inesistente dà 404: PostService lancia PostNotFoundError e
    main.py la traduce nel JSON {"detail": "Post not found"}."""
    response = await client.get("/api/posts/999")

    assert response.status_code == 404
    assert response.json()["detail"] == "Post not found"


async def test_create_post_success(
    client: AsyncClient, registered_user: dict, auth_headers: dict[str, str]
):
    """Un utente loggato crea un post: la risposta contiene i campi generati
    dal database (id, data) e l'autore."""
    response = await client.post(
        "/api/posts",
        json={"title": "My First Post", "content": "This is the content"},
        headers=auth_headers,
    )

    assert response.status_code == 201
    data = response.json()
    assert data["title"] == "My First Post"
    assert data["content"] == "This is the content"
    assert data["user_id"] == registered_user["id"]
    assert "id" in data
    assert "date_posted" in data
    assert data["author"]["username"] == "testuser"


async def test_create_post_unauthorized(client: AsyncClient):
    """Senza header Authorization la route protetta risponde 401."""
    response = await client.post(
        "/api/posts",
        json={"title": "Test Post", "content": "Test content"},
    )

    assert response.status_code == 401
    assert response.json()["detail"] == "Not authenticated"


# XFAIL: "mi aspetto che questo test fallisca".
# Documenta un bug noto senza far diventare rossa tutta la suite:
#   - PostCreate non limita il titolo, ma la colonna nel DB è String(100)
#   - con 101 caratteri Postgres rifiuta l'INSERT e l'app va in errore (500)
#     invece di rispondere 422 con un messaggio chiaro
#
# Esiti possibili:
#   - il test fallisce       -> "xfailed" (atteso, la suite resta verde)
#   - il test passa          -> con strict=True diventa un FALLIMENTO: il bug è
#                               stato corretto e il marker va tolto
#
# Per correggerlo: max_length=100 sul titolo in PostBase (schemas/posts.py),
# poi rimuovere il decoratore.
@pytest.mark.xfail(
    strict=True,
    reason="Bug noto: PostCreate non limita il titolo a 100 caratteri come la colonna del DB",
)
async def test_create_post_with_too_long_title_returns_422(
    client: AsyncClient, auth_headers: dict[str, str]
):
    """Un titolo più lungo della colonna del DB dovrebbe essere rifiutato
    dalla validazione (422) prima di arrivare al database."""
    response = await client.post(
        "/api/posts",
        json={"title": "x" * 101, "content": "Valid content"},
        headers=auth_headers,
    )

    assert response.status_code == 422


async def test_update_post_success(
    client: AsyncClient, auth_headers: dict[str, str]
):
    """PATCH cambia solo i campi inviati: il contenuto resta quello originale."""
    response = await client.post(
        "/api/posts",
        json={"title": "Original Title", "content": "Original content"},
        headers=auth_headers,
    )
    post_id = response.json()["id"]

    response = await client.patch(
        f"/api/posts/{post_id}",
        json={"title": "Updated Title"},
        headers=auth_headers,
    )

    assert response.status_code == 200
    data = response.json()
    assert data["title"] == "Updated Title"
    assert data["content"] == "Original content"


# PARAMETRIZE: lo stesso test eseguito più volte con dati diversi.
# pytest lo mostra come tre test separati, uno per riga:
#
#   test_modify_post_of_another_user_is_forbidden[PUT]     PASSED
#   test_modify_post_of_another_user_is_forbidden[PATCH]   PASSED
#   test_modify_post_of_another_user_is_forbidden[DELETE]  PASSED
#
# Il primo argomento elenca i nomi dei parametri, il secondo i valori; `ids`
# dà il nome che compare tra parentesi quadre. Se fallisce un solo caso, gli
# altri due vengono comunque eseguiti e riportati.
@pytest.mark.parametrize(
    ("method", "body", "expected_detail"),
    [
        (
            "PUT",
            {"title": "Hacked", "content": "Hacked content"},
            "Not authorized to update this post",
        ),
        ("PATCH", {"title": "Hacked"}, "Not authorized to update this post"),
        ("DELETE", None, "Not authorized to delete this post"),
    ],
    ids=["PUT", "PATCH", "DELETE"],
)
async def test_modify_post_of_another_user_is_forbidden(
    client: AsyncClient,
    five_posts: list[dict],
    method: str,
    body: dict | None,
    expected_detail: str,
):
    """Un utente diverso dall'autore riceve 403 su modifica e cancellazione."""
    post_id = five_posts[0]["id"]
    await create_test_user(
        client, username="intruder", email="intruder@example.com"
    )
    intruder_token = await login_user(client, email="intruder@example.com")

    response = await client.request(
        method,
        f"/api/posts/{post_id}",
        json=body,
        headers=auth_header(intruder_token),
    )

    assert response.status_code == 403
    assert response.json()["detail"] == expected_detail


@pytest.mark.parametrize(
    ("query", "expected_count", "expected_has_more"),
    [
        ("", 5, False),
        ("?limit=2", 2, True),
        ("?skip=2&limit=3", 3, False),
        ("?skip=4&limit=3", 1, False),
    ],
    ids=[
        "default",
        "prima-pagina",
        "ultima-pagina-piena",
        "ultima-pagina-parziale",
    ],
)
async def test_get_posts_with_pagination(
    client: AsyncClient,
    five_posts: list[dict],
    query: str,
    expected_count: int,
    expected_has_more: bool,
):
    """Con 5 post, ogni combinazione di skip e limit restituisce il numero
    giusto di post e has_more corretto. Il totale è sempre 5."""
    response = await client.get(f"/api/posts{query}")

    assert response.status_code == 200
    data = response.json()
    assert data["total"] == 5
    assert len(data["posts"]) == expected_count
    assert data["has_more"] is expected_has_more
