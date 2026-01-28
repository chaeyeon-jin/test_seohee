import pytest
from httpx import AsyncClient
from src.main import app


@pytest.fixture
async def client():
    """AsyncClient fixture for tests that need client: AsyncClient."""
    async with AsyncClient(app=app, base_url="http://test") as ac:
        yield ac


@pytest.fixture
async def db(client):
    """DB fixture; triggers app lifespan via one request so get_db() works."""
    await client.get("/health")
    from src.db.mongo import get_db
    return await get_db()
