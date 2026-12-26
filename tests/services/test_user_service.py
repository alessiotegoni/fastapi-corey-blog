# =============================================================================
# Test di UserService, chiamato direttamente (senza HTTP)
# =============================================================================
#
# Stesso approccio di test_post_service.py (vedi la sua intestazione per il
# confronto con i test via client): il service riceve la sessione del database
# di test e i test passano oggetti models.User veri.
#
# Qui si testano le regole del profilo che via API richiederebbero più
# preparazione (due utenti registrati e loggati, header, upload multipart):
#   - unicità di username ed email quando cambiano
#   - un utente non può agire sull'account di un altro
#   - la foto profilo: sostituzione su S3 e casi di errore
#
# I test sulla foto usano la fixture `mocked_aws` di tests/conftest.py: il
# service carica davvero l'immagine, ma su un S3 finto in memoria che il test
# può interrogare.

from collections.abc import Awaitable, Callable

import pytest

from app.core.config import settings
from app.core.exceptions import (
    EmailTakenError,
    InvalidImageError,
    NoProfilePictureError,
    NotAccountOwnerError,
    UsernameTakenError,
)
from app.db import models
from app.schemas.users import UserUpdate
from app.services.user_service import UserService
from tests.helpers import TEST_IMAGE_PATH, MakeUser

pytestmark = pytest.mark.anyio

# Un'operazione sul proprio account: riceve il service, l'id dell'account su
# cui agire (dall'URL) e l'utente che la chiede (dal token).
type AccountOperation = Callable[
    [UserService, int, models.User], Awaitable[object]
]


# PARAMETRIZE SU UN CAMPO: lo stesso scenario per username ed email. Il caso
# indica quale campo copiare dall'altro utente e quale eccezione aspettarsi.
#
# UserUpdate.model_validate({...}) costruisce lo schema da un dizionario, come
# fa FastAPI con il JSON della richiesta: comodo quando il nome del campo è
# esso stesso un parametro.
@pytest.mark.parametrize(
    ("field", "expected_error"),
    [
        ("username", UsernameTakenError),
        ("email", EmailTakenError),
    ],
)
async def test_update_user_to_value_of_another_user_raises(
    user_service: UserService,
    author: models.User,
    make_user: MakeUser,
    field: str,
    expected_error: type[Exception],
):
    """Prendere lo username o l'email di un altro utente viene rifiutato con
    l'eccezione specifica del campo."""
    other_user = await make_user("other")
    update = UserUpdate.model_validate({field: getattr(other_user, field)})

    with pytest.raises(expected_error):
        await user_service.update_user(author.id, author, update)


async def test_update_user_with_own_current_values_is_allowed(
    user_service: UserService, author: models.User
):
    """Reinviare il proprio username e la propria email non è un conflitto:
    il controllo di unicità parte solo se il valore cambia davvero.

    È il caso tipico di un form profilo che invia tutti i campi anche se
    l'utente ne ha modificato uno solo.
    """
    update = UserUpdate(username=author.username, email=author.email)

    updated = await user_service.update_user(author.id, author, update)

    assert updated.username == "author"
    assert updated.email == "author@example.com"


async def test_update_user_changes_only_sent_fields(
    user_service: UserService, author: models.User
):
    """Con il solo username, l'email resta quella di prima."""
    updated = await user_service.update_user(
        author.id,
        author,
        UserUpdate(username="renamed", email=None),
    )

    assert updated.username == "renamed"
    assert updated.email == "author@example.com"


# PARAMETRIZE SU UNA FUNZIONE: i valori di un parametrize possono essere
# anche funzioni. Ogni lambda chiama un metodo diverso del service con la
# stessa forma (service, id dell'account, utente che chiede), e il test le
# esegue tutte nello stesso scenario.
#
# La lambda non fa partire nulla da sola: restituisce la coroutine, che il
# test esegue con `await operation(...)` dentro pytest.raises.
#
# Il controllo di proprietà è la prima cosa che ogni metodo fa, quindi
# nessuna di queste chiamate arriva al database o a S3.
@pytest.mark.parametrize(
    "operation",
    [
        pytest.param(
            lambda service, user_id, current_user: service.update_user(
                user_id,
                current_user,
                UserUpdate(username="hacked", email=None),
            ),
            id="update_user",
        ),
        pytest.param(
            lambda service, user_id, current_user: (
                service.update_profile_picture(
                    user_id, current_user, b"any bytes"
                )
            ),
            id="update_profile_picture",
        ),
        pytest.param(
            lambda service, user_id, current_user: (
                service.delete_profile_picture(user_id, current_user)
            ),
            id="delete_profile_picture",
        ),
        pytest.param(
            lambda service, user_id, current_user: service.delete_user(
                user_id, current_user
            ),
            id="delete_user",
        ),
    ],
)
async def test_operations_on_another_account_raise(
    user_service: UserService,
    author: models.User,
    make_user: MakeUser,
    operation: AccountOperation,
):
    """Un utente che agisce sull'id di un altro account riceve
    NotAccountOwnerError, qualunque sia l'operazione."""
    intruder = await make_user("intruder")

    with pytest.raises(NotAccountOwnerError):
        await operation(user_service, author.id, intruder)


async def test_update_profile_picture_replaces_old_one_on_s3(
    user_service: UserService, author: models.User, mocked_aws
):
    """Caricando una seconda foto, la prima viene cancellata da S3: nel
    bucket resta un solo file, quello indicato da image_file."""
    image_bytes = TEST_IMAGE_PATH.read_bytes()

    await user_service.update_profile_picture(author.id, author, image_bytes)
    first_filename = author.image_file
    await user_service.update_profile_picture(author.id, author, image_bytes)

    s3_objects = mocked_aws.list_objects_v2(Bucket=settings.s3_bucket_name)
    stored_keys = [s3_object["Key"] for s3_object in s3_objects["Contents"]]
    assert author.image_file != first_filename
    assert stored_keys == [f"profile_pics/{author.image_file}"]


async def test_update_profile_picture_rejects_non_images(
    user_service: UserService, author: models.User
):
    """Byte che non sono un'immagine danno InvalidImageError e la foto
    dell'utente non cambia."""
    with pytest.raises(InvalidImageError):
        await user_service.update_profile_picture(
            author.id, author, b"not an image"
        )

    assert author.image_file is None


async def test_delete_profile_picture_without_picture_raises(
    user_service: UserService, author: models.User
):
    """Senza foto caricata non c'è niente da cancellare: NoProfilePictureError."""
    with pytest.raises(NoProfilePictureError):
        await user_service.delete_profile_picture(author.id, author)
