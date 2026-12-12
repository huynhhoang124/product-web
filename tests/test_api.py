"""Exercise app code in the pytest process against an isolated PostgreSQL DB."""

import asyncio
import secrets
import time

import psycopg
import pytest
from fastapi.testclient import TestClient

from app.main import app
from tests.test_integration import TEST_SHA, docker


@pytest.fixture(scope="session")
def database():
    name = "tv2-pytest-" + secrets.token_hex(6)
    password = secrets.token_urlsafe(24)
    try:
        docker(
            "run", "-d", "--name", name, "-p", "127.0.0.1::5432",
            "-e", "POSTGRES_USER=product_test", "-e", "POSTGRES_DB=product_test",
            "-e", f"POSTGRES_PASSWORD={password}", "postgres:16-alpine",
        )
        port = docker("port", name, "5432/tcp").split(":")[-1]
        options = {
            "host": "127.0.0.1", "port": port, "user": "product_test",
            "password": password, "dbname": "product_test", "connect_timeout": 2,
        }
        deadline = time.monotonic() + 60
        while True:
            try:
                with psycopg.connect(**options):
                    break
            except psycopg.OperationalError:
                if time.monotonic() >= deadline:
                    raise
                time.sleep(0.5)
        yield name, options
    finally:
        docker("rm", "-f", "-v", name, check=False)


@pytest.fixture
def configured_database(database, monkeypatch):
    name, options = database
    for variable, key in {
        "DB_HOST": "host", "DB_PORT": "port", "DB_USER": "user",
        "DB_PASSWORD": "password", "DB_NAME": "dbname",
    }.items():
        monkeypatch.setenv(variable, options[key])
    monkeypatch.setenv("APP_VERSION", TEST_SHA)
    return name, options


def wait_ready(client):
    deadline = time.monotonic() + 60
    while client.get("/health/ready").status_code != 200:
        assert time.monotonic() < deadline, "Database readiness timed out"
        time.sleep(0.1)


@pytest.fixture
def client(configured_database):
    _, options = configured_database
    # Psycopg async connections require a selector event loop on Windows.
    with TestClient(app, backend_options={"loop_factory": asyncio.SelectorEventLoop}) as client:
        wait_ready(client)
        with psycopg.connect(**options) as connection:
            connection.execute("TRUNCATE products RESTART IDENTITY")
        yield client


def test_crud(client):
    assert client.get("/products").json() == []
    response = client.post("/products", json={"name": "  Coffee  ", "price": "12.30"})
    assert response.status_code == 201
    product = response.json()
    assert product == {"id": 1, "name": "Coffee", "price": "12.30"}
    path = f"/products/{product['id']}"
    assert client.get(path).json() == product
    assert client.get("/products").json() == [product]
    response = client.put(path, json={"name": "Tea", "price": "0.00"})
    assert response.status_code == 200
    assert response.json() == {"id": product["id"], "name": "Tea", "price": "0.00"}
    assert client.get(path).json() == response.json()
    response = client.delete(path)
    assert response.status_code == 204
    assert response.content == b""
    assert client.get("/products").json() == []
    assert client.get(path).status_code == 404


@pytest.mark.parametrize("method", ["post", "put"])
@pytest.mark.parametrize("payload", [
    {}, {"name": "", "price": 1}, {"name": "  ", "price": 1},
    {"name": "x" * 256, "price": 1}, {"name": 123, "price": 1},
    {"name": "x", "price": -1}, {"name": "x", "price": "NaN"},
    {"name": "x", "price": "Infinity"}, {"name": "x", "price": "1.001"},
    {"name": "x", "price": "10000000000"}, {"name": "x", "price": None},
    {"name": "x", "price": 1, "id": 99},
])
def test_invalid_product(client, method, payload):
    product = client.post("/products", json={"name": "Original", "price": 1}).json()
    path = "/products" if method == "post" else f"/products/{product['id']}"
    assert client.request(method, path, json=payload).status_code == 422
    assert client.get("/products").json() == [product]


@pytest.mark.parametrize("method", ["get", "put", "delete"])
def test_missing_product(client, method):
    kwargs = {"json": {"name": "Missing", "price": 1}} if method == "put" else {}
    response = client.request(method, "/products/999999", **kwargs)
    assert response.status_code == 404
    assert response.json() == {"detail": "Product not found"}


@pytest.mark.parametrize("identifier", ["0", "-1", "abc", "9223372036854775808"])
@pytest.mark.parametrize("method", ["get", "put", "delete"])
def test_invalid_id(client, identifier, method):
    kwargs = {"json": {"name": "Example", "price": 1}} if method == "put" else {}
    assert client.request(method, f"/products/{identifier}", **kwargs).status_code == 422


def test_health_and_version(client, monkeypatch):
    assert client.get("/health/live").json() == {"status": "ok"}
    assert client.get("/health/ready").json() == {"status": "ready"}
    response = client.get("/version")
    assert response.status_code == 200
    assert response.json() == {"sha": TEST_SHA}
    monkeypatch.delenv("APP_VERSION")
    assert client.get("/version").json() == {"sha": "unknown"}


def test_database_outage(client, configured_database):
    name, _ = configured_database
    try:
        # Pause preserves Docker's randomly assigned host port during the outage.
        docker("pause", name)
        assert client.get("/health/live").status_code == 200
        assert client.get("/version").json() == {"sha": TEST_SHA}
        assert client.get("/health/ready").status_code == 503
        assert client.get("/products").status_code == 503
    finally:
        docker("unpause", name)
        wait_ready(client)


def test_startup_retries_database(configured_database, caplog):
    name, _ = configured_database
    try:
        docker("pause", name)
        with TestClient(app, backend_options={"loop_factory": asyncio.SelectorEventLoop}) as client:
            assert client.get("/health/live").status_code == 200
            assert client.get("/version").json() == {"sha": TEST_SHA}
            assert client.get("/health/ready").status_code == 503
            assert client.get("/products").status_code == 503
            deadline = time.monotonic() + 30
            while not any(
                "Database initialization unavailable" in record.message
                for record in caplog.records
            ):
                assert time.monotonic() < deadline, "Startup retry was not observed"
                time.sleep(0.1)
            docker("unpause", name)
            wait_ready(client)
            assert client.get("/products").status_code == 200
    finally:
        docker("unpause", name, check=False)
