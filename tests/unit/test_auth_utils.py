# =============================================================================
# Unit test delle funzioni di sicurezza (app/utils/auth.py)
# =============================================================================
#
# UNIT TEST: verifica UNA funzione isolata, senza database, rete o app.
# Input -> funzione -> output, in millisecondi.
#
# Sono candidate ideali le funzioni PURE (stesso input, stesso output, nessun
# effetto esterno) come hash_reset_token, o le coppie che si verificano a
# vicenda come create_access_token / verify_access_token.
#
# Questi test sono `def` normali, non async: le funzioni testate sono
# sincrone, quindi non serve pytestmark = pytest.mark.anyio.

from datetime import timedelta

from pydantic import SecretStr

from app.utils.auth import (
    create_access_token,
    hash_password,
    hash_reset_token,
    verify_access_token,
    verify_password,
)


def test_hash_reset_token_is_deterministic_sha256():
    """Stesso token, stesso hash: è ciò che permette di ritrovare il token
    nel DB confrontando gli hash. L'hash SHA-256 in esadecimale è lungo 64
    caratteri, come la colonna token_hash."""
    token = SecretStr("my-reset-token")

    first_hash = hash_reset_token(token)

    assert first_hash == hash_reset_token(token)
    assert len(first_hash) == 64
    assert first_hash != "my-reset-token"


def test_password_hash_verifies_only_the_right_password():
    """L'hash Argon2 non contiene la password in chiaro e la verifica
    riconosce solo quella giusta."""
    password_hash = hash_password(SecretStr("correct-password"))

    assert "correct-password" not in password_hash
    assert verify_password(SecretStr("correct-password"), password_hash)
    assert not verify_password(SecretStr("wrong-password"), password_hash)


def test_access_token_roundtrip_returns_subject():
    """Il token creato con sub="42" viene verificato e restituisce "42"."""
    token = create_access_token(data={"sub": "42"})

    assert verify_access_token(token) == "42"


def test_expired_access_token_is_rejected():
    """Un token con scadenza nel passato non è valido: verify restituisce None.

    expires_delta negativo è il modo più semplice di creare un token già
    scaduto senza aspettare.
    """
    token = create_access_token(data={"sub": "42"}, expires_delta=timedelta(seconds=-1))

    assert verify_access_token(token) is None


def test_forged_access_token_is_rejected():
    """Un JWT è "header.payload.firma" e la firma dipende dal payload.

    Il test simula chi ha il proprio token (utente 42) e vuole spacciarsi per
    l'utente 1. Header e payload sono solo base64, quindi può scriverli a mano
    con sub="1" (qui, per comodità, si prendono da un token creato apposta);
    la firma invece non può calcolarla senza la SECRET_KEY, e lascia la
    propria. La firma non corrisponde al payload e il token viene rifiutato.
    """
    own_token = create_access_token(data={"sub": "42"})
    wanted_token = create_access_token(data={"sub": "1"})

    wanted_header_and_payload, _ = wanted_token.rsplit(".", 1)
    _, own_signature = own_token.rsplit(".", 1)
    forged_token = f"{wanted_header_and_payload}.{own_signature}"

    assert verify_access_token(forged_token) is None
