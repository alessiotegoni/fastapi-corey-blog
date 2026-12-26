# =============================================================================
# Test di AuthService, chiamato direttamente (senza HTTP)
# =============================================================================
#
# Il reset password è l'esempio più chiaro di quando conviene testare il
# service invece dell'API. Via HTTP il token in chiaro arriva solo nell'email:
# per usarlo bisognerebbe intercettare la mail con un mock e leggerne gli
# argomenti. Il service invece lo restituisce (IssuedResetToken), quindi il
# test lo prende direttamente.
#
# Stesso discorso per la scadenza: per simulare un token scaduto basta
# modificare expires_at nel database di test, cosa impossibile via API.

from datetime import UTC, datetime, timedelta

import pytest
from pydantic import SecretStr
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import (
    InvalidCredentialsError,
    InvalidResetTokenError,
)
from app.db import models
from app.services.auth_service import AuthService
from tests.helpers import TEST_PASSWORD

pytestmark = pytest.mark.anyio

NEW_PASSWORD = SecretStr("brand-new-password")


async def test_login_with_wrong_password_raises(
    auth_service: AuthService, author: models.User
):
    """Password sbagliata: InvalidCredentialsError, lo stesso errore di
    un'email inesistente."""
    with pytest.raises(InvalidCredentialsError):
        await auth_service.login(author.email, SecretStr("wrong-password"))


async def test_issue_reset_token_for_unknown_email_returns_none(
    auth_service: AuthService,
):
    """Email non registrata: nessun token e nessun errore."""
    assert await auth_service.issue_reset_token("nobody@example.com") is None


async def test_reset_password_with_valid_token_changes_password(
    auth_service: AuthService, author: models.User
):
    """Flusso completo: token emesso -> nuova password -> il login funziona
    con la nuova e non più con la vecchia."""
    issued = await auth_service.issue_reset_token(author.email)
    assert issued is not None

    await auth_service.reset_password(issued.token, NEW_PASSWORD)

    assert await auth_service.login(author.email, NEW_PASSWORD)
    with pytest.raises(InvalidCredentialsError):
        await auth_service.login(author.email, SecretStr(TEST_PASSWORD))


async def test_reset_token_works_only_once(
    auth_service: AuthService, author: models.User
):
    """Dopo l'uso il token viene cancellato: riusarlo dà InvalidResetTokenError."""
    issued = await auth_service.issue_reset_token(author.email)
    assert issued is not None
    await auth_service.reset_password(issued.token, NEW_PASSWORD)

    with pytest.raises(InvalidResetTokenError):
        await auth_service.reset_password(issued.token, NEW_PASSWORD)


async def test_reset_password_with_expired_token_fails_and_deletes_it(
    auth_service: AuthService, author: models.User, db_session: AsyncSession
):
    """Un token scaduto viene rifiutato e cancellato dal database.

    Il test porta indietro expires_at direttamente nel DB: è la stessa
    sessione usata dal service, quindi il service vede la modifica.
    """
    issued = await auth_service.issue_reset_token(author.email)
    assert issued is not None

    stored_token = await db_session.scalar(select(models.PasswordResetToken))
    assert stored_token is not None
    stored_token.expires_at = datetime.now(UTC) - timedelta(minutes=1)
    await db_session.commit()

    with pytest.raises(InvalidResetTokenError):
        await auth_service.reset_password(issued.token, NEW_PASSWORD)

    assert await db_session.scalar(select(models.PasswordResetToken)) is None
