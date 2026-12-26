# Esempio minimo di riferimento: il TestClient SINCRONO di FastAPI su un'app
# creata qui dentro, senza database né fixture.
#
# TestClient fa girare l'app in un thread separato con un proprio event loop,
# quindi il test può essere una normale funzione `def`. Va bene per app senza
# risorse async condivise. Il blog invece usa AsyncClient (vedi `client` in
# conftest.py), perché la sessione async del database di test deve vivere
# nello stesso event loop del test.

from fastapi import FastAPI
from fastapi.testclient import TestClient

demo_app = FastAPI()


@demo_app.get("/")
def demo_home():
    return {"message": "Hello"}


client = TestClient(demo_app)


def test_homepage():
    response = client.get("/")
    assert response.status_code == 200
