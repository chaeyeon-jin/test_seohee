"""
Task 8: 분산 락 서비스

MongoDB의 atomic operation을 활용하여 분산 락을 구현합니다.
외부 분산 락 라이브러리(redis-lock, pottery 등)는 사용할 수 없습니다.

요구사항:
1. 동일 tenant에 대한 동시 수집 방지
2. 락 획득 실패 시 409 Conflict 반환
3. 60초 이내 갱신 없으면 자동 해제 (좀비 락 방지)
4. 락 상태 조회 기능
"""

from datetime import datetime, timedelta
from typing import Optional
from pymongo import ReturnDocument
from pymongo.errors import DuplicateKeyError
from src.db.mongo import get_db


class LockService:
    """
    MongoDB 기반 분산 락 서비스
    - findOneAndUpdate + upsert로 atomic 획득
    - TTL(60초) 기반 자동 만료
    """

    LOCK_COLLECTION = "distributed_locks"
    LOCK_TTL_SECONDS = 60

    def _now(self) -> datetime:
        return datetime.utcnow()

    def _expires_at(self) -> datetime:
        return self._now() + timedelta(seconds=self.LOCK_TTL_SECONDS)

    async def acquire_lock(self, resource_id: str, owner_id: str) -> bool:
        """
        락 획득 시도 (atomic)
        - 락이 없거나 만료된 경우에만 새 락 설정
        """
        db = await get_db()
        coll = db[self.LOCK_COLLECTION]
        now = self._now()
        expires = self._expires_at()

        filter_ = {
            "resource_id": resource_id,
            "$or": [
                {"expires_at": {"$exists": False}},
                {"expires_at": {"$lt": now}},
            ],
        }
        update = {
            "$set": {
                "resource_id": resource_id,
                "owner_id": owner_id,
                "acquired_at": now,
                "expires_at": expires,
            }
        }

        try:
            result = await coll.find_one_and_update(
                filter_,
                update,
                upsert=True,
                return_document=ReturnDocument.AFTER,
            )
            return result is not None
        except DuplicateKeyError:
            return False

    async def release_lock(self, resource_id: str, owner_id: str) -> bool:
        """
        락 해제 (owner_id 일치 시에만)
        """
        db = await get_db()
        result = await db[self.LOCK_COLLECTION].find_one_and_delete(
            {"resource_id": resource_id, "owner_id": owner_id}
        )
        return result is not None

    async def refresh_lock(self, resource_id: str, owner_id: str) -> bool:
        """
        락 갱신 (TTL 연장). 소유자만 갱신 가능.
        """
        db = await get_db()
        now = self._now()
        expires = self._expires_at()

        result = await db[self.LOCK_COLLECTION].find_one_and_update(
            {"resource_id": resource_id, "owner_id": owner_id},
            {"$set": {"expires_at": expires}},
            return_document=ReturnDocument.AFTER,
        )
        return result is not None

    async def get_lock_status(self, resource_id: str) -> Optional[dict]:
        """
        락 상태 조회

        Returns:
            락 정보 dict 또는 None (락 없음)
            {
                "resource_id": str,
                "owner_id": str,
                "acquired_at": datetime,
                "expires_at": datetime,
                "is_expired": bool
            }
        """
        db = await get_db()
        lock = await db[self.LOCK_COLLECTION].find_one({"resource_id": resource_id})

        if not lock:
            return None

        now = datetime.utcnow()
        expires_at = lock.get("expires_at", now)

        return {
            "resource_id": lock["resource_id"],
            "owner_id": lock["owner_id"],
            "acquired_at": lock.get("acquired_at"),
            "expires_at": expires_at,
            "is_expired": now > expires_at
        }

    async def cleanup_expired_locks(self) -> int:
        """
        만료된 락 정리 (선택적 구현)

        Returns:
            삭제된 락 수
        """
        db = await get_db()
        result = await db[self.LOCK_COLLECTION].delete_many({
            "expires_at": {"$lt": datetime.utcnow()}
        })
        return result.deleted_count
