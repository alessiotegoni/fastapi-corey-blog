# =============================================================================
# Test di PostService, chiamato direttamente (senza HTTP)
# =============================================================================
#
# In breve: invece di fare una richiesta HTTP, il test crea PostService con la
# sessione del database di test e chiama i suoi metodi, come fa il router.
#
#   tests/api/test_posts.py         test -> HTTP -> router -> PostService -> DB
#   tests/services/ (questo file)   test ---------------------> PostService -> DB
#
# TIPO DI TEST: ancora integrazione, perché il database Postgres è vero. Non è
# un unit test: per esserlo bisognerebbe sostituire anche la sessione con un
# finto, ma simulare SQLAlchemy è fragile (il test finirebbe per verificare le
# query scritte, non il comportamento).
#
# Rispetto ai test via client:
#   + niente registrazione, login e header: l'autore è un oggetto models.User
#     passato al metodo (fixture `author` in tests/services/conftest.py)
#   + gli errori si verificano come eccezioni di dominio (pytest.raises), non
#     come status code: si testa la regola, non la sua traduzione HTTP
#   + più veloci da scrivere per i casi limite (vedi la paginazione)
#   - non verificano URL, autenticazione, validazione del JSON e status code:
#     quelli restano compito dei test in tests/api/
#
# Quando usare quale: i test via client coprono il percorso principale di ogni
# endpoint e gli errori HTTP (401, 422); i test dei service coprono le regole e
# le loro combinazioni.

import pytest

from app.core.exceptions import NotPostAuthorError, PostNotFoundError
from app.db import models
from app.schemas.posts import PostCreate, PostUpdate
from app.services.post_service import PostService
from tests.helpers import MakeUser

pytestmark = pytest.mark.anyio


async def create_posts(
    post_service: PostService, author: models.User, count: int
) -> list[models.Post]:
    """Crea `count` post di `author`, titolati "Post 0", "Post 1", ..."""
    return [
        await post_service.create_post(
            author, PostCreate(title=f"Post {i}", content=f"Content {i}")
        )
        for i in range(count)
    ]


async def test_create_post_saves_post_with_author(
    post_service: PostService, author: models.User
):
    """Il post restituito ha id e data generati dal DB e l'autore caricato."""
    post = await post_service.create_post(
        author, PostCreate(title="Hello", content="World!")
    )

    assert post.id is not None
    assert post.date_posted is not None
    assert post.author.username == "author"


async def test_get_post_raises_when_missing(post_service: PostService):
    """Un id inesistente solleva PostNotFoundError.

    pytest.raises(X) è un context manager: il test passa solo se il codice
    dentro il `with` solleva X. Se non solleva nulla, il test fallisce.
    """
    with pytest.raises(PostNotFoundError):
        await post_service.get_post(999)


# Con 5 post nel database, ogni riga è una combinazione di skip e limit con il
# risultato atteso. Aggiungere un caso significa aggiungere una riga: niente
# utenti, login o richieste HTTP da preparare.
@pytest.mark.parametrize(
    ("skip", "limit", "expected_count", "expected_has_more"),
    [
        (0, 10, 5, False),  # tutto in una pagina
        (0, 5, 5, False),  # limit uguale al totale: nessuna pagina dopo
        (0, 4, 4, True),  # ne resta uno
        (2, 2, 2, True),  # pagina in mezzo
        (4, 3, 1, False),  # ultima pagina incompleta
        (5, 3, 0, False),  # oltre la fine: lista vuota, nessun errore
    ],
)
async def test_list_posts_pagination(
    post_service: PostService,
    author: models.User,
    skip: int,
    limit: int,
    expected_count: int,
    expected_has_more: bool,
):
    await create_posts(post_service, author, count=5)

    page = await post_service.list_posts(skip=skip, limit=limit)

    assert page.total == 5
    assert len(page.posts) == expected_count
    assert page.has_more is expected_has_more


async def test_list_posts_filters_by_author(
    post_service: PostService, author: models.User, make_user: MakeUser
):
    """Con author_id la pagina e il totale considerano solo i post di
    quell'utente."""
    other_author = await make_user("other")
    await create_posts(post_service, author, count=3)
    await create_posts(post_service, other_author, count=2)

    page = await post_service.list_posts(
        skip=0, limit=10, author_id=other_author.id
    )

    assert page.total == 2
    assert all(post.user_id == other_author.id for post in page.posts)


async def test_update_post_changes_only_sent_fields(
    post_service: PostService, author: models.User
):
    """PostUpdate con il solo titolo lascia invariato il contenuto.

    PostUpdate(title="New") equivale al JSON {"title": "New"}: content non è
    "impostato" e model_dump(exclude_unset=True) lo esclude.
    """
    post = await post_service.create_post(
        author, PostCreate(title="Old title", content="Same content")
    )

    updated = await post_service.update_post(
        post.id, author, PostUpdate(title="New title", content=None)
    )

    assert updated.title == "New title"
    assert updated.content == "Same content"


async def test_update_post_by_another_user_raises(
    post_service: PostService, author: models.User, make_user: MakeUser
):
    """Solo l'autore può modificare: per gli altri NotPostAuthorError.

    `as exc_info` dà accesso all'eccezione sollevata, per controllarne il
    messaggio.
    """
    post = await post_service.create_post(
        author, PostCreate(title="Mine", content="Mine!")
    )
    intruder = await make_user("intruder")

    with pytest.raises(NotPostAuthorError) as exc_info:
        await post_service.update_post(
            post.id, intruder, PostUpdate(title="Hacked", content=None)
        )

    assert exc_info.value.message == "Not authorized to update this post"


async def test_delete_post_removes_it(
    post_service: PostService, author: models.User
):
    """Dopo la cancellazione il post non si trova più."""
    post = await post_service.create_post(
        author, PostCreate(title="Bye", content="Bye!")
    )

    await post_service.delete_post(post.id, author)

    with pytest.raises(PostNotFoundError):
        await post_service.get_post(post.id)
