from fastapi.templating import Jinja2Templates

from app.core.config import APP_DIR

# Unica istanza Jinja2 dell'app: la usano le pagine HTML (routers/pages.py),
# le pagine di errore (main.py) e le email (utils/email.py, con il prefisso
# "email/"). Il percorso è assoluto, quindi non dipende dalla cartella corrente.
templates = Jinja2Templates(directory=APP_DIR / "templates")
