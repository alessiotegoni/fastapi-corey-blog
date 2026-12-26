# =============================================================================
# PostService: tutta la logica dei post
# =============================================================================
#
# In breve: il router gestisce HTTP (URL, status, dipendenze), il service fa il
# lavoro (query, regole come "solo l'autore modifica il post", calcoli).
#
#   routers/posts.py  -->  PostService  -->  database
#   routers/users.py  --+  (stessa logica, scritta una volta sola)
#   routers/pages.py  --+
#
# Le stesse query di paginazione servono all'API JSON, alla home HTML e alla
# pagina dei post di un utente: stanno qui, e le route si limitano a chiamarle.
#
# Il service riceve la sessione del database nel costruttore e la usa in ogni
# metodo. Nelle route arriva tramite la dependency PostServiceDep (in fondo al
# file); nei test si crea a mano: PostService(db_session).
#
# Gli errori sono eccezioni di dominio (services/exceptions.py), mai
# HTTPException: il service non sa di essere chiamato via HTTP.

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Annotated, Any

from fastapi import Depends
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.core.exceptions import NotPostAuthorError, PostNotFoundError
from app.db import models
from app.db.session import Session
from app.schemas.posts import PostCreate, PostUpdate


@dataclass(frozen=True)
class PostPage:
    """Una pagina di post con i dati per chiedere la successiva.

    Ha gli stessi nomi di campo di PaginatedPostsResponse, quindi il router la
    converte con `PaginatedPostsResponse.model_validate(page)`.
    """

    posts: Sequence[models.Post]
    total: int
    skip: int
    limit: int

    @property
    def has_more(self) -> bool:
        """True se dopo questa pagina ci sono altri post.

        Esempio con 5 post: skip=2 e limit=2 restituisce i post 3 e 4,
        2 + 2 < 5, quindi c'è ancora il quinto.
        """
        return self.skip + len(self.posts) < self.total


class PostService:
    def __init__(self, db: AsyncSession) -> None:
        self.db = db

    async def list_posts(
        self, skip: int, limit: int, author_id: int | None = None
    ) -> PostPage:
        """Restituisce i post dal più recente, `limit` alla volta saltando i
        primi `skip`. Con `author_id` considera solo i post di quell'utente.

        Fa due query: una conta il totale (serve a has_more), l'altra prende
        la pagina con l'autore già caricato.
        """
        # Lista di condizioni WHERE: vuota = nessun filtro. `.where(*[])`
        # non aggiunge niente alla query.
        filters = (
            [] if author_id is None else [models.Post.user_id == author_id]
        )

        # db.scalar(...) = esegue la query e restituisce il primo valore della
        # prima riga (qui il numero). È la scorciatoia di
        # (await db.execute(...)).scalar().
        total = await self.db.scalar(
            select(func.count()).select_from(models.Post).where(*filters)
        )

        # db.scalars(...) = esegue la query e restituisce gli oggetti Post
        # invece delle righe. Scorciatoia di (await db.execute(...)).scalars().
        result = await self.db.scalars(
            select(models.Post)
            .options(selectinload(models.Post.author))
            .where(*filters)
            .order_by(models.Post.date_posted.desc())
            .offset(skip)
            .limit(limit)
        )

        return PostPage(
            posts=result.all(), total=total or 0, skip=skip, limit=limit
        )

    async def get_post(self, post_id: int) -> models.Post:
        """Restituisce il post con l'autore caricato, o PostNotFoundError."""
        post = await self.db.scalar(
            select(models.Post)
            .options(selectinload(models.Post.author))
            .where(models.Post.id == post_id)
        )
        if post is None:
            raise PostNotFoundError()
        return post

    async def create_post(
        self, author: models.User, data: PostCreate
    ) -> models.Post:
        """Salva un nuovo post di `author` e lo restituisce con id, data e
        autore valorizzati dal database."""
        post = models.Post(
            title=data.title, content=data.content, user_id=author.id
        )

        self.db.add(post)
        await self.db.commit()
        # refresh rilegge dal DB i campi generati (id, date_posted) e, con
        # attribute_names, carica anche la relazione author.
        await self.db.refresh(post, attribute_names=["author"])
        return post

    async def replace_post(
        self, post_id: int, author: models.User, data: PostCreate
    ) -> models.Post:
        """PUT: sostituisce tutti i campi modificabili del post."""
        post = await self._get_post_owned_by(post_id, author, action="update")
        return await self._apply_changes(post, data.model_dump())

    async def update_post(
        self, post_id: int, author: models.User, data: PostUpdate
    ) -> models.Post:
        """PATCH: cambia solo i campi che il client ha inviato.

        exclude_unset=True esclude i campi non presenti nel JSON: con
        {"title": "Nuovo"} il contenuto resta quello di prima invece di
        diventare None.
        """
        post = await self._get_post_owned_by(post_id, author, action="update")
        return await self._apply_changes(
            post, data.model_dump(exclude_unset=True)
        )

    async def delete_post(self, post_id: int, author: models.User) -> None:
        """Cancella il post, solo se `author` ne è l'autore."""
        post = await self._get_post_owned_by(post_id, author, action="delete")
        await self.db.delete(post)
        await self.db.commit()

    async def _get_post_owned_by(
        self, post_id: int, user: models.User, *, action: str
    ) -> models.Post:
        """Restituisce il post se appartiene a `user`, altrimenti
        NotPostAuthorError. Il controllo usa la colonna user_id, che è già
        caricata: non serve leggere la relazione author."""
        post = await self.get_post(post_id)
        if post.user_id != user.id:
            raise NotPostAuthorError(action)
        return post

    async def _apply_changes(
        self, post: models.Post, changes: dict[str, Any]
    ) -> models.Post:
        """Copia i valori di `changes` sul post e salva."""
        for field, value in changes.items():
            setattr(post, field, value)

        await self.db.commit()
        await self.db.refresh(post)
        return post


# Dependency FastAPI: crea un PostService con la sessione della richiesta.
# FastAPI riusa la stessa sessione per tutte le dipendenze di una richiesta,
# quindi il service e CurrentUser lavorano sulla stessa transazione.
def get_post_service(db: Session) -> PostService:
    return PostService(db)


type PostServiceDep = Annotated[PostService, Depends(get_post_service)]
