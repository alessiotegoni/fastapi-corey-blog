# =============================================================================
# UserService: registrazione, profilo e foto profilo
# =============================================================================
#
# Stesso schema di PostService (vedi l'intestazione di post_service.py): il
# router legge la richiesta HTTP e chiama un metodo, qui stanno query, regole e
# chiamate a S3. Gli errori sono eccezioni di dominio.
#
# Le operazioni sul proprio account ricevono sia `user_id` (dall'URL) sia
# `current_user` (dal token): l'URL dice su quale account agire, il token dice
# chi sta chiedendo. Se non coincidono la richiesta viene rifiutata.

from typing import Annotated

from botocore.exceptions import ClientError
from fastapi import Depends
from PIL import UnidentifiedImageError
from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.concurrency import run_in_threadpool

from app.core.config import settings
from app.core.exceptions import (
    EmailTakenError,
    ImageTooLargeError,
    ImageUploadError,
    InvalidImageError,
    NoProfilePictureError,
    NotAccountOwnerError,
    UsernameOrEmailTakenError,
    UsernameTakenError,
    UserNotFoundError,
)
from app.db import models
from app.db.session import Session
from app.schemas.users import UserCreate, UserUpdate
from app.utils.auth import hash_password
from app.utils.images import (
    delete_profile_image,
    process_profile_image,
    upload_profile_image,
)


class UserService:
    def __init__(self, db: AsyncSession) -> None:
        self.db = db

    async def get_user(self, user_id: int) -> models.User:
        """Restituisce l'utente, o UserNotFoundError.

        db.get cerca per chiave primaria: prima guarda gli oggetti già
        caricati nella sessione, poi interroga il database.
        """
        user = await self.db.get(models.User, user_id)
        if user is None:
            raise UserNotFoundError()
        return user

    async def create_user(self, data: UserCreate) -> models.User:
        """Registra un utente salvando solo l'hash della password.

        Rifiuta la registrazione se username o email sono già usati.
        """
        existing_user = await self.db.scalar(
            select(models.User).where(
                or_(
                    models.User.username == data.username,
                    models.User.email == data.email,
                )
            )
        )
        if existing_user:
            raise UsernameOrEmailTakenError()

        user = models.User(
            username=data.username,
            email=data.email,
            password_hash=hash_password(data.password),
        )
        self.db.add(user)
        await self.db.commit()
        await self.db.refresh(user)
        return user

    async def update_user(
        self, user_id: int, current_user: models.User, data: UserUpdate
    ) -> models.User:
        """Aggiorna username e/o email del proprio account.

        Controlla l'unicità solo dei campi che cambiano davvero: reinviare il
        proprio username attuale non è un conflitto.
        """
        _ensure_is_account_owner(user_id, current_user)

        if (
            data.username is not None
            and data.username != current_user.username
        ):
            await self._ensure_username_available(data.username)

        if data.email is not None and data.email != current_user.email:
            await self._ensure_email_available(data.email)

        for field, value in data.model_dump(exclude_unset=True).items():
            setattr(current_user, field, value)

        await self.db.commit()
        await self.db.refresh(current_user)
        return current_user

    async def update_profile_picture(
        self, user_id: int, current_user: models.User, image_bytes: bytes
    ) -> models.User:
        """Ritaglia l'immagine a 300x300, la carica su S3 e la imposta come
        foto profilo. La foto precedente viene cancellata da S3 solo dopo il
        salvataggio nel database, così un errore a metà non lascia l'utente
        senza foto.
        """
        _ensure_is_account_owner(user_id, current_user)

        if len(image_bytes) > settings.max_upload_size_bytes:
            raise ImageTooLargeError(settings.max_upload_size_bytes)

        # Pillow è sincrono e usa la CPU: run_in_threadpool lo esegue in un
        # thread separato, così il server intanto risponde ad altre richieste.
        try:
            processed_bytes, new_filename = await run_in_threadpool(
                process_profile_image, image_bytes
            )
        except UnidentifiedImageError as err:
            raise InvalidImageError() from err

        try:
            await upload_profile_image(processed_bytes, new_filename)
        except ClientError as err:
            raise ImageUploadError() from err

        old_filename = current_user.image_file
        current_user.image_file = new_filename
        await self.db.commit()
        await self.db.refresh(current_user)

        if old_filename:
            await delete_profile_image(old_filename)

        return current_user

    async def delete_profile_picture(
        self, user_id: int, current_user: models.User
    ) -> models.User:
        """Rimuove la foto profilo: l'utente torna all'immagine di default."""
        _ensure_is_account_owner(user_id, current_user)

        old_filename = current_user.image_file
        if old_filename is None:
            raise NoProfilePictureError()

        current_user.image_file = None
        await self.db.commit()
        await self.db.refresh(current_user)

        await delete_profile_image(old_filename)
        return current_user

    async def delete_user(
        self, user_id: int, current_user: models.User
    ) -> None:
        """Cancella l'account. Post e token di reset spariscono in cascata
        (cascade="all, delete-orphan" nei models); la foto va tolta da S3 a
        mano, perché S3 non sa nulla del database."""
        _ensure_is_account_owner(user_id, current_user)

        image_file = current_user.image_file
        await self.db.delete(current_user)
        await self.db.commit()

        if image_file:
            await delete_profile_image(image_file)

    async def _ensure_username_available(self, username: str) -> None:
        existing_user = await self.db.scalar(
            select(models.User).where(
                func.lower(models.User.username) == username
            )
        )
        if existing_user:
            raise UsernameTakenError()

    async def _ensure_email_available(self, email: str) -> None:
        existing_user = await self.db.scalar(
            select(models.User).where(models.User.email == email)
        )
        if existing_user:
            raise EmailTakenError()


def _ensure_is_account_owner(user_id: int, current_user: models.User) -> None:
    """Rifiuta le operazioni sull'account di un altro utente."""
    if user_id != current_user.id:
        raise NotAccountOwnerError()


def get_user_service(db: Session) -> UserService:
    return UserService(db)


type UserServiceDep = Annotated[UserService, Depends(get_user_service)]
