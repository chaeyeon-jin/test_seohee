from motor.motor_asyncio import AsyncIOMotorClient
import os

MONGO_URL = os.getenv("MONGO_URL", "mongodb://mongodb:27017")
DB_NAME = "support_saas"

# 단일 클라이언트 사용 (커넥션 누수 방지, Task 7)
_client: AsyncIOMotorClient | None = None


async def connect_mongo() -> None:
    """앱 시작 시 호출. MongoDB 클라이언트를 한 번만 생성합니다."""
    global _client
    _client = AsyncIOMotorClient(MONGO_URL)


async def close_mongo() -> None:
    """앱 종료 시 호출. 클라이언트를 닫습니다."""
    global _client
    if _client is not None:
        _client.close()
        _client = None


async def get_db():
    """
    DB 인스턴스 반환. connect_mongo()가 먼저 호출되어 있어야 합니다.
    """
    if _client is None:
        raise RuntimeError("MongoDB client not initialized. Call connect_mongo() at startup.")
    return _client[DB_NAME]