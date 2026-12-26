# Punto di ingresso dell'app: crea FastAPI, registra router, middleware e
# gestori degli errori. Non contiene logica né query (a parte /health):
# le route stanno in routers/, la logica in services/.
#
# `fastapi dev` e `fastapi run` trovano questo file da soli (cercano anche
# app/main.py); nel Dockerfile il percorso è comunque esplicito.

from contextlib import asynccontextmanager

from fastapi import FastAPI, HTTPException, Request, status
from fastapi.exception_handlers import (
    http_exception_handler,
    request_validation_exception_handler,
)
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles
from sqlalchemy import text

# starlette gestisce vari errori di fastapi es. quelli di pagina non trovata
from starlette.exceptions import HTTPException as StarletteHTTPException

from app.core.config import APP_DIR
from app.core.exceptions import (
    AuthenticationError,
    BusinessRuleError,
    DomainError,
    ExternalServiceError,
    NotFoundError,
    PermissionDeniedError,
)
from app.core.templates import templates
from app.db.session import Session, engine
from app.middlewares import security, timing
from app.routers import auth, pages, posts, users


@asynccontextmanager
async def lifespan(_app: FastAPI):
    try:
        # Crea le tabelle db in modo ASINCRONO
        # da utilizzare senza alembic in quanto
        # non esegue nessun tipo di migrazione (solo creazione)
        # async with engine.begin() as conn:
        #     await conn.run_sync(Base.metadata.create_all)
        yield
    finally:
        await engine.dispose()


# uv add fastapi[standard] per installare ulteriori librerie (extras)
# utili come jinja2 per la costruzione di template dinamici

app = FastAPI(lifespan=lifespan)

app.mount(
    "/static", name="static", app=StaticFiles(directory=APP_DIR / "static")
)

# tags=[] permette alle docs autogenerate di suddividere le rotte per sezioni
app.include_router(users.router, prefix="/api/users", tags=["users"])
app.include_router(posts.router, prefix="/api/posts", tags=["posts"])
app.include_router(auth.router, prefix="/api/auth", tags=["auth"])
app.include_router(pages.router)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.middleware("http")(security.add_security_headers)
app.middleware("http")(timing.timing_middleware)


@app.get("/health")
async def health_check(db: Session):
    try:
        await db.execute(text("SELECT 1"))
    except Exception as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Session unavailable",
        ) from exc
    return {"status": "healthy"}


# --- Exception handlers ------------------------------------------------------


# Cattura solo eccezioni di starlette, ovvero pagine non trovate o
# errori lanciati manualmente con HTTPException di fastapi dato che
# e' figlio di StarletteHTTPException
@app.exception_handler(StarletteHTTPException)
async def general_http_exception_handler(
    request: Request, exception: StarletteHTTPException
):

    if request.url.path.startswith("/api"):
        return await http_exception_handler(request, exception)

    message = (
        exception.detail
        if exception.detail
        else "An error occurred. Please check your request and try again."
    )
    return templates.TemplateResponse(
        request,
        "error.html.j2",
        status_code=exception.status_code,
        context={
            "status_code": exception.status_code,
            "title": exception.status_code,
            "message": message,
        },
    )


# Categoria di eccezione di dominio -> status HTTP. È l'unico punto dell'app
# in cui le eccezioni dei service diventano codici HTTP.
DOMAIN_ERROR_STATUS_CODES: dict[type[DomainError], int] = {
    NotFoundError: status.HTTP_404_NOT_FOUND,
    PermissionDeniedError: status.HTTP_403_FORBIDDEN,
    AuthenticationError: status.HTTP_401_UNAUTHORIZED,
    BusinessRuleError: status.HTTP_400_BAD_REQUEST,
    ExternalServiceError: status.HTTP_500_INTERNAL_SERVER_ERROR,
}


# Cattura ogni eccezione di dominio lanciata da un service (FastAPI sceglie il
# gestore guardando le classi madri dell'eccezione, quindi PostNotFoundError
# arriva qui). La trasforma in una HTTPException e la passa al gestore sopra,
# così le API rispondono in JSON e le pagine con error.html.j2.
@app.exception_handler(DomainError)
async def domain_exception_handler(request: Request, exception: DomainError):
    status_code = next(
        (
            code
            for category, code in DOMAIN_ERROR_STATUS_CODES.items()
            if isinstance(exception, category)
        ),
        status.HTTP_500_INTERNAL_SERVER_ERROR,
    )
    # Lo standard OAuth2 chiede questo header sulle risposte 401.
    headers = (
        {"WWW-Authenticate": "Bearer"}
        if isinstance(exception, AuthenticationError)
        else None
    )

    http_exception = StarletteHTTPException(
        status_code=status_code, detail=exception.message, headers=headers
    )
    return await general_http_exception_handler(request, http_exception)


# Cattura errori di validazione automatici
@app.exception_handler(RequestValidationError)
async def validation_exception_handler(
    request: Request, exception: RequestValidationError
):
    if request.url.path.startswith("/api"):
        return await request_validation_exception_handler(request, exception)

    return templates.TemplateResponse(
        request,
        "error.html.j2",
        status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
        context={
            "status_code": status.HTTP_422_UNPROCESSABLE_CONTENT,
            "title": status.HTTP_422_UNPROCESSABLE_CONTENT,
            "message": "Invalid request. Please check your input and try again.",
        },
    )
