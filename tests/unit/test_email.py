# =============================================================================
# Unit test dell'invio email (app/utils/email.py), con mock
# =============================================================================
#
# Qui il mock serve a ISOLARE la funzione: send_email chiama il server SMTP,
# che nel test non esiste. Si sostituisce la chiamata di rete con un AsyncMock
# e si controlla COSA la funzione gli avrebbe passato.
#
# La spiegazione completa di patch e AsyncMock è in tests/api/test_users.py,
# sopra test_forgot_password_sends_email. Questo file mostra le due forme del
# patch, che dipendono da come il codice importa il nome:
#
#   nel codice                               nel test si fa il patch di
#   ---------------------------------------  -----------------------------------
#   import aiosmtplib                         "aiosmtplib.send"
#   await aiosmtplib.send(...)                (il nome viene cercato nel modulo
#                                              aiosmtplib a ogni chiamata)
#
#   async def send_email(...)                 "app.utils.email.send_email"
#   await send_email(...)  (stesso modulo)    (il nome viene cercato nel modulo
#                                              app.utils.email)

from email.message import EmailMessage
from unittest.mock import AsyncMock, patch

import pytest
from pydantic import SecretStr

from app.utils.email import send_email, send_password_reset_email

pytestmark = pytest.mark.anyio


async def test_send_email_with_plain_text_only_is_sent():
    """Una mail senza versione HTML parte comunque, con mittente,
    destinatario e oggetto impostati."""
    with patch("aiosmtplib.send", new_callable=AsyncMock) as mock_smtp_send:
        await send_email(
            to_email="someone@example.com",
            subject="Hello",
            plain_text="Plain text body",
        )

    mock_smtp_send.assert_awaited_once()
    # Il primo argomento posizionale di aiosmtplib.send è il messaggio.
    message: EmailMessage = mock_smtp_send.call_args.args[0]
    assert message["To"] == "someone@example.com"
    assert message["Subject"] == "Hello"


async def test_password_reset_email_contains_reset_link():
    """La mail di reset contiene, nel testo e nell'HTML, il link con il token
    in chiaro."""
    with patch(
        "app.utils.email.send_email", new_callable=AsyncMock
    ) as mock_send_email:
        await send_password_reset_email(
            to_email="mario@example.com",
            username="mario",
            token=SecretStr("abc123"),
        )

    call_kwargs = mock_send_email.call_args.kwargs
    assert call_kwargs["to_email"] == "mario@example.com"
    assert "/reset-password?token=abc123" in call_kwargs["plain_text"]
    assert "/reset-password?token=abc123" in call_kwargs["html_content"]
