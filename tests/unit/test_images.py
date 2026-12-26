# =============================================================================
# Unit test dell'elaborazione delle foto profilo (app/utils/images.py)
# =============================================================================
#
# process_profile_image riceve byte e restituisce byte: si testa senza S3 né
# database. Le immagini di input si generano in memoria con Pillow, così il
# test non dipende da file su disco e copre più formati.
#
# Questo file mostra anche SKIPIF dentro un parametrize.

from io import BytesIO

import pytest
from PIL import Image, UnidentifiedImageError, features

from app.utils.images import process_profile_image


def make_image_bytes(image_format: str, mode: str) -> bytes:
    """Crea in memoria un'immagine 800x600 nel formato richiesto e ne
    restituisce i byte, come se fosse un file caricato dall'utente."""
    image = Image.new(mode, (800, 600))
    buffer = BytesIO()
    image.save(buffer, format=image_format)
    return buffer.getvalue()


# SKIP e SKIPIF: saltano un test invece di eseguirlo.
#   @pytest.mark.skip(reason=...)               salta sempre ("non ora")
#   @pytest.mark.skipif(condizione, reason=...) salta solo se la condizione è vera
#
# Qui: Pillow può essere compilato senza supporto WebP (dipende da come è stato
# installato). In quel caso il caso WebP verrebbe segnato come fallito anche se
# il nostro codice è corretto. Con skipif risulta "SKIPPED" con il motivo, e
# gli altri formati vengono testati normalmente.
#
# pytest.param(..., marks=...) applica il marker a UN solo caso del parametrize.
# `uv run pytest -rs` elenca a fine run i test saltati e il motivo.
WEBP_NOT_SUPPORTED = not features.check("webp")


@pytest.mark.parametrize(
    ("image_format", "mode"),
    [
        pytest.param("JPEG", "RGB", id="jpeg"),
        # RGBA = con trasparenza: il JPEG non la supporta, la funzione deve
        # convertire in RGB prima di salvare.
        pytest.param("PNG", "RGBA", id="png-trasparente"),
        # P = a palette (colori indicizzati), tipico delle GIF.
        pytest.param("GIF", "P", id="gif"),
        pytest.param(
            "WEBP",
            "RGB",
            id="webp",
            marks=pytest.mark.skipif(
                WEBP_NOT_SUPPORTED, reason="Pillow installato senza supporto WebP"
            ),
        ),
    ],
)
def test_process_profile_image_returns_300px_jpeg(image_format: str, mode: str):
    """Qualunque formato in ingresso diventa un JPEG 300x300 con nome .jpg."""
    output_bytes, filename = process_profile_image(make_image_bytes(image_format, mode))

    with Image.open(BytesIO(output_bytes)) as result:
        assert result.format == "JPEG"
        assert result.size == (300, 300)
    assert filename.endswith(".jpg")


def test_process_profile_image_gives_unique_filenames():
    """Ogni chiamata genera un nome diverso (uuid): due upload non si
    sovrascrivono su S3."""
    image_bytes = make_image_bytes("JPEG", "RGB")

    _, first_name = process_profile_image(image_bytes)
    _, second_name = process_profile_image(image_bytes)

    assert first_name != second_name


def test_process_profile_image_rejects_non_images():
    """Byte che non sono un'immagine sollevano UnidentifiedImageError, che
    UserService trasforma in InvalidImageError (400)."""
    with pytest.raises(UnidentifiedImageError):
        process_profile_image(b"this is not an image")
