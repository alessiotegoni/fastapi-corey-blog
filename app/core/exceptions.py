# =============================================================================
# Eccezioni di dominio
# =============================================================================
#
# In breve: i service segnalano un problema lanciando una di queste eccezioni,
# mai una HTTPException. È main.py a tradurle in risposte HTTP, in un punto solo.
#
# Perché: il service non sa chi lo sta chiamando. Può essere una route, uno
# script (scripts/populate_db.py) o un test. Un "404" ha senso solo per HTTP;
# "il post non esiste" ha senso ovunque.
#
#   services/post_service.py         raise PostNotFoundError()
#                                              |
#   main.py                          domain_exception_handler
#                                    PostNotFoundError è un NotFoundError -> 404
#                                              |
#   client API                       404 {"detail": "Post not found"}
#   pagina HTML                      error.html.j2 con status 404
#
# Le classi sono su due livelli:
#   - CATEGORIE (NotFoundError, PermissionDeniedError, ...): dicono che tipo di
#     problema è. Sono le uniche che main.py conosce e associa a uno status.
#   - ECCEZIONI CONCRETE (PostNotFoundError, ...): ereditano da una categoria e
#     portano il messaggio. Aggiungerne una nuova non richiede di toccare main.py.


class DomainError(Exception):
    """Base di tutte le eccezioni di dominio.

    `message` è il testo che arriva al client. Le sottoclassi lo fissano come
    attributo di classe; chi ha bisogno di un testo dinamico lo passa al
    costruttore.
    """

    message = "An error occurred"

    def __init__(self, message: str | None = None) -> None:
        self.message = message or self.message
        super().__init__(self.message)


# --- Categorie ---------------------------------------------------------------


class NotFoundError(DomainError):
    """La risorsa richiesta non esiste."""


class PermissionDeniedError(DomainError):
    """L'utente è autenticato ma non può agire su questa risorsa."""


class AuthenticationError(DomainError):
    """Credenziali sbagliate: l'utente non è riconosciuto."""


class BusinessRuleError(DomainError):
    """La richiesta è valida nella forma ma viola una regola dell'applicazione
    (username già preso, token scaduto, password attuale sbagliata)."""


class ExternalServiceError(DomainError):
    """Un servizio esterno (S3, SMTP) non ha risposto come previsto."""


# --- Post --------------------------------------------------------------------


class PostNotFoundError(NotFoundError):
    message = "Post not found"


class NotPostAuthorError(PermissionDeniedError):
    """Solo l'autore può modificare o cancellare un post. `action` finisce nel
    messaggio: "Not authorized to update this post"."""

    def __init__(self, action: str) -> None:
        super().__init__(f"Not authorized to {action} this post")


# --- Utenti ------------------------------------------------------------------


class UserNotFoundError(NotFoundError):
    message = "User not found"


class NotAccountOwnerError(PermissionDeniedError):
    message = "Not authorized to modify this account"


class UsernameOrEmailTakenError(BusinessRuleError):
    message = "Username or Email already exists"


class UsernameTakenError(BusinessRuleError):
    message = "Username already exists"


class EmailTakenError(BusinessRuleError):
    message = "Email already registered"


class ImageTooLargeError(BusinessRuleError):
    def __init__(self, max_size_bytes: int) -> None:
        max_size_mb = max_size_bytes // (1024 * 1024)
        super().__init__(f"File too large. Maximum size is {max_size_mb}MB")


class InvalidImageError(BusinessRuleError):
    message = "Invalid image file. Please upload a valid image (JPEG, PNG, GIF, WebP)."


class NoProfilePictureError(BusinessRuleError):
    message = "No profile picture to delete"


class ImageUploadError(ExternalServiceError):
    message = "Failed to upload image. Please try again."


# --- Autenticazione ----------------------------------------------------------


class InvalidCredentialsError(AuthenticationError):
    # Messaggio unico per email inesistente e password sbagliata: chi prova
    # non deve poter scoprire quali email sono registrate.
    message = "Incorrect email or password"


class WrongCurrentPasswordError(BusinessRuleError):
    message = "Current password is incorrect"


class InvalidResetTokenError(BusinessRuleError):
    message = "Invalid or expired reset token"
