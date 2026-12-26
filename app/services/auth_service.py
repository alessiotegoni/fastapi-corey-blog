# =============================================================================
# AuthService: login, cambio password e reset password via email
# =============================================================================
#
# Stesso schema di PostService (vedi l'intestazione di post_service.py).
#
# Il service NON invia l'email di reset: crea il token e lo restituisce. È il
# router a pianificare l'invio con BackgroundTasks, che è un meccanismo di
# FastAPI (esegue un lavoro dopo aver mandato la risposta). Così il service
# resta indipendente da FastAPI e i test possono leggere il token direttamente.
#
# Flusso del reset password:
#
#   POST /forgot-password  -> issue_reset_token(email)
#                               DB: salva solo l'HASH del token
#                               restituisce il token IN CHIARO -> email
#   POST /reset-password   -> reset_password(token, nuova_password)
#                               hash(token) == hash nel DB? non scaduto?
#                               -> nuova password, token cancellati

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Annotated

from fastapi import Depends
from pydantic import SecretStr
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.exceptions import (
    InvalidCredentialsError,
    InvalidResetTokenError,
    WrongCurrentPasswordError,
)
from app.db import models
from app.db.session import Session
from app.utils.auth import (
    create_access_token,
    generate_reset_token,
    hash_password,
    hash_reset_token,
    verify_password,
)


@dataclass(frozen=True)
class IssuedResetToken:
    """Token di reset appena creato, con i dati per scrivere l'email."""

    email: str
    username: str
    token: SecretStr


class AuthService:
    def __init__(self, db: AsyncSession) -> None:
        self.db = db

    async def login(self, email: str, password: SecretStr) -> str:
        """Verifica le credenziali e restituisce un access token JWT.

        Email inesistente e password sbagliata producono lo stesso errore, così
        dalla risposta non si capisce quali email sono registrate.
        """
        user = await self.db.scalar(
            select(models.User).where(models.User.email == email.lower())
        )
        if user is None or not verify_password(password, user.password_hash):
            raise InvalidCredentialsError()

        return create_access_token(data={"sub": str(user.id)})

    async def change_password(
        self,
        user: models.User,
        current_password: SecretStr,
        new_password: SecretStr,
    ) -> None:
        """Cambia la password dopo aver verificato quella attuale, e invalida
        i token di reset ancora aperti."""
        if not verify_password(current_password, user.password_hash):
            raise WrongCurrentPasswordError()

        user.password_hash = hash_password(new_password)
        await self._delete_reset_tokens(user.id)
        await self.db.commit()

    async def issue_reset_token(self, email: str) -> IssuedResetToken | None:
        """Crea un token di reset per l'utente con questa email.

        Nel database salva solo l'hash SHA-256: chi legge il DB non può usare i
        token. Il token in chiaro esce solo da qui, per finire nell'email.
        Se l'email non è registrata restituisce None senza errori: la route
        risponde allo stesso modo nei due casi.
        """
        user = await self.db.scalar(
            select(models.User).where(models.User.email == email.lower())
        )
        if user is None:
            return None

        # Un solo token valido per utente: i precedenti vengono cancellati.
        await self._delete_reset_tokens(user.id)

        token = generate_reset_token()
        expires_at = datetime.now(UTC) + timedelta(
            minutes=settings.reset_pwd_token_expire_minutes
        )
        self.db.add(
            models.PasswordResetToken(
                user_id=user.id,
                token_hash=hash_reset_token(token),
                expires_at=expires_at,
            )
        )
        await self.db.commit()

        return IssuedResetToken(
            email=user.email, username=user.username, token=token
        )

    async def reset_password(
        self, token: SecretStr, new_password: SecretStr
    ) -> None:
        """Imposta la nuova password se il token esiste e non è scaduto.

        Token inesistente, scaduto o di un utente cancellato danno tutti lo
        stesso errore. Un token scaduto viene cancellato subito.
        """
        reset_token = await self.db.scalar(
            select(models.PasswordResetToken).where(
                models.PasswordResetToken.token_hash == hash_reset_token(token)
            )
        )
        if reset_token is None:
            raise InvalidResetTokenError()

        if reset_token.expires_at < datetime.now(UTC):
            await self.db.delete(reset_token)
            await self.db.commit()
            raise InvalidResetTokenError()

        user = await self.db.get(models.User, reset_token.user_id)
        if user is None:
            raise InvalidResetTokenError()

        user.password_hash = hash_password(new_password)
        await self._delete_reset_tokens(user.id)
        await self.db.commit()

    async def _delete_reset_tokens(self, user_id: int) -> None:
        await self.db.execute(
            delete(models.PasswordResetToken).where(
                models.PasswordResetToken.user_id == user_id
            )
        )


def get_auth_service(db: Session) -> AuthService:
    return AuthService(db)


type AuthServiceDep = Annotated[AuthService, Depends(get_auth_service)]
