import asyncio
import logging
import os
from contextlib import asynccontextmanager, suppress
from decimal import ROUND_HALF_UP, Decimal
from typing import Annotated

import psycopg
from fastapi import FastAPI, HTTPException, Path, Response
from fastapi.responses import JSONResponse
from prometheus_client import (
    CONTENT_TYPE_LATEST,
    CollectorRegistry,
    Counter,
    Info,
    generate_latest,
)
from psycopg.rows import dict_row
from pydantic import BaseModel, ConfigDict, Field, StringConstraints, computed_field

logger = logging.getLogger(__name__)
ProductId = Annotated[int, Path(gt=0, le=9223372036854775807)]


def database_options():
    # Pass values separately so passwords containing URL characters work as-is.
    return {
        "host": os.environ.get("DB_HOST", "localhost"),
        "port": int(os.environ.get("DB_PORT", "5432")),
        "user": os.environ["DB_USER"],
        "password": os.environ["DB_PASSWORD"],
        "dbname": os.environ["DB_NAME"],
        "connect_timeout": 2,
        "options": "-c statement_timeout=5000 -c lock_timeout=5000",
        "row_factory": dict_row,
    }


async def connect():
    return await psycopg.AsyncConnection.connect(**database_options())


async def initialize_database(app):
    while True:
        try:
            async with await connect() as connection:
                # Serialize DDL across replicas, including PostgreSQL catalog writes.
                await connection.execute("SELECT pg_advisory_xact_lock(82001601)")
                await connection.execute("""
                    CREATE TABLE IF NOT EXISTS products (
                        id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
                        name VARCHAR(255) NOT NULL CHECK (length(trim(name)) > 0),
                        price NUMERIC(12, 2) NOT NULL CHECK (price >= 0)
                    )
                """)
            app.state.schema_ready = True
            return
        except psycopg.Error:
            # Avoid logging connection errors that may contain credentials.
            logger.warning("Database initialization unavailable, retrying in 2 seconds")
            await asyncio.sleep(2)


@asynccontextmanager
async def lifespan(app):
    database_options()  # Fail immediately for missing or invalid configuration.
    app.state.schema_ready = False
    initializer = asyncio.create_task(initialize_database(app))
    try:
        yield
    finally:
        initializer.cancel()
        with suppress(asyncio.CancelledError):
            await initializer


app = FastAPI(title="Product API", lifespan=lifespan)
metrics_registry = CollectorRegistry()
http_requests = Counter(
    "http_requests_total", "Completed HTTP requests",
    ["method", "path", "status"], registry=metrics_registry,
)
build_info = Info("product_web_build", "Running application build", registry=metrics_registry)


def app_version():
    return os.environ.get("APP_VERSION", "unknown")


@app.middleware("http")
async def count_requests(request, call_next):
    status = 500
    try:
        response = await call_next(request)
        status = response.status_code
        return response
    finally:
        # Routing has resolved by this point. Never use the raw URL as a label.
        path = getattr(request.scope.get("route"), "path", "__unmatched__")
        http_requests.labels(method=request.method, path=path, status=str(status)).inc()


@app.get("/metrics", include_in_schema=False)
async def metrics():
    build_info.info({"sha": app_version()})
    return Response(generate_latest(metrics_registry), headers={"Content-Type": CONTENT_TYPE_LATEST})


@app.exception_handler(psycopg.Error)
async def database_error(request, exc):
    return JSONResponse(status_code=503, content={"detail": "Database unavailable"})


class ProductInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=255)]
    price: Decimal = Field(ge=0, max_digits=12, decimal_places=2, allow_inf_nan=False)


class Product(ProductInput):
    id: int

    @computed_field
    @property
    def promo_price(self) -> Decimal | None:
        if self.price >= Decimal(100000):
            return (self.price * Decimal("0.90")).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
        return None


def require_schema():
    if not app.state.schema_ready:
        raise HTTPException(status_code=503, detail="Database initialization pending")


@app.get("/health/live")
async def live():
    return {"status": "ok"}


@app.get("/health/ready")
async def ready():
    require_schema()
    async with await connect() as connection:
        await connection.execute("SELECT 1")
    return {"status": "ready"}


@app.get("/version")
async def version():
    return {"sha": app_version()}


@app.post("/products", response_model=Product, status_code=201)
async def create_product(product: ProductInput):
    require_schema()
    async with await connect() as connection:
        cursor = await connection.execute(
            "INSERT INTO products (name, price) VALUES (%s, %s) RETURNING id, name, price",
            (product.name, product.price),
        )
        return await cursor.fetchone()


@app.get("/products", response_model=list[Product])
async def list_products():
    require_schema()
    async with await connect() as connection:
        cursor = await connection.execute("SELECT id, name, price FROM products ORDER BY id")
        return await cursor.fetchall()


@app.get("/products/{product_id}", response_model=Product)
async def get_product(product_id: ProductId):
    require_schema()
    async with await connect() as connection:
        cursor = await connection.execute(
            "SELECT id, name, price FROM products WHERE id = %s", (product_id,)
        )
        product = await cursor.fetchone()
    if product is None:
        raise HTTPException(status_code=404, detail="Product not found")
    return product


@app.put("/products/{product_id}", response_model=Product)
async def update_product(product_id: ProductId, product: ProductInput):
    require_schema()
    async with await connect() as connection:
        cursor = await connection.execute(
            "UPDATE products SET name = %s, price = %s WHERE id = %s RETURNING id, name, price",
            (product.name, product.price, product_id),
        )
        updated = await cursor.fetchone()
    if updated is None:
        raise HTTPException(status_code=404, detail="Product not found")
    return updated


@app.delete("/products/{product_id}", status_code=204)
async def delete_product(product_id: ProductId):
    require_schema()
    async with await connect() as connection:
        cursor = await connection.execute(
            "DELETE FROM products WHERE id = %s RETURNING id", (product_id,)
        )
        deleted = await cursor.fetchone()
    if deleted is None:
        raise HTTPException(status_code=404, detail="Product not found")
    return Response(status_code=204)
