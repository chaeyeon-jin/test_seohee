"""
Task 12: 데이터 동기화 서비스

- updated_at 기준 변경된 티켓만 업데이트
- 삭제된 티켓 soft delete (deleted_at)
- ticket_history에 변경 이력 기록
"""

from datetime import datetime
from typing import List, Optional, Dict, Any
from src.db.mongo import get_db


def _parse_dt(value) -> Optional[datetime]:
    if value is None:
        return None
    if isinstance(value, datetime):
        return value
    if isinstance(value, str):
        return datetime.fromisoformat(value.replace("Z", "+00:00"))
    return None


class SyncService:
    HISTORY_COLLECTION = "ticket_history"
    TRACKED_FIELDS = [
        "subject", "message", "status", "source", "customer_id",
        "urgency", "sentiment", "requires_action", "updated_at", "created_at",
    ]

    async def sync_ticket(
        self,
        external_ticket: dict,
        tenant_id: str,
        new_doc: Optional[dict] = None,
    ) -> dict:
        """
        단일 티켓 동기화. updated_at 비교 후 변경된 경우만 업데이트 + 이력 기록.
        Returns: {"action": "created"|"updated"|"unchanged", "ticket_id": str, "changes": List[str]}
        """
        db = await get_db()
        external_id = external_ticket.get("id") or (new_doc and new_doc.get("external_id"))
        if not external_id:
            return {"action": "unchanged", "ticket_id": "", "changes": []}

        external_updated = _parse_dt(external_ticket.get("updated_at") or external_ticket.get("created_at"))
        existing = await db.tickets.find_one({"tenant_id": tenant_id, "external_id": external_id})

        if not new_doc and not existing:
            return {"action": "unchanged", "ticket_id": external_id, "changes": []}
        if not new_doc:
            new_doc = self._external_to_doc(external_ticket, tenant_id, external_id, external_updated)

        if not existing:
            await db.tickets.insert_one(new_doc)
            await self.record_history(external_id, tenant_id, "created", None)
            return {"action": "created", "ticket_id": external_id, "changes": list(new_doc.keys())}

        existing_updated = existing.get("updated_at")
        if existing_updated is not None and external_updated is not None:
            if external_updated <= existing_updated:
                return {"action": "unchanged", "ticket_id": external_id, "changes": []}

        changes_dict = self.compute_changes(existing, new_doc, self.TRACKED_FIELDS)
        await db.tickets.update_one(
            {"tenant_id": tenant_id, "external_id": external_id},
            {"$set": new_doc},
        )
        await self.record_history(external_id, tenant_id, "updated", changes_dict)
        return {
            "action": "updated",
            "ticket_id": external_id,
            "changes": list(changes_dict.keys()),
        }

    async def mark_deleted(self, tenant_id: str, external_ids: List[str]) -> int:
        """삭제된 티켓 soft delete (deleted_at 설정) + 이력 기록."""
        if not external_ids:
            return 0
        db = await get_db()
        now = datetime.utcnow()
        count = 0
        for eid in external_ids:
            result = await db.tickets.update_one(
                {"tenant_id": tenant_id, "external_id": eid},
                {"$set": {"deleted_at": now}},
            )
            if result.modified_count:
                count += 1
                await self.record_history(eid, tenant_id, "deleted", {"deleted_at": {"old": None, "new": now}})
        return count

    async def detect_deleted_tickets(
        self, tenant_id: str, external_ids: List[str]
    ) -> List[str]:
        """DB에는 있지만 external_ids에 없고, 아직 삭제되지 않은 티켓 ID 목록."""
        db = await get_db()
        seen = set(external_ids)
        cursor = db.tickets.find(
            {
                "tenant_id": tenant_id,
                "external_id": {"$nin": list(seen)},
                "$or": [
                    {"deleted_at": {"$exists": False}},
                    {"deleted_at": None},
                ],
            },
            {"external_id": 1},
        )
        docs = await cursor.to_list(length=100_000)
        return [d["external_id"] for d in docs]

    async def record_history(
        self,
        ticket_id: str,
        tenant_id: str,
        action: str,
        changes: Optional[Dict[str, Any]] = None,
    ) -> str:
        """변경 이력 기록 (ticket_history)."""
        db = await get_db()
        history_doc = {
            "ticket_id": ticket_id,
            "tenant_id": tenant_id,
            "action": action,
            "changes": changes or {},
            "recorded_at": datetime.utcnow(),
        }
        result = await db[self.HISTORY_COLLECTION].insert_one(history_doc)
        return str(result.inserted_id)

    async def get_ticket_history(
        self,
        ticket_id: str,
        tenant_id: str,
        limit: int = 50,
    ) -> List[dict]:
        """티켓 변경 이력 조회 (최신순)."""
        db = await get_db()
        cursor = (
            db[self.HISTORY_COLLECTION]
            .find({"ticket_id": ticket_id, "tenant_id": tenant_id})
            .sort("recorded_at", -1)
            .limit(limit)
        )
        return await cursor.to_list(length=limit)

    def _external_to_doc(
        self,
        external_ticket: dict,
        tenant_id: str,
        external_id: str,
        external_updated: Optional[datetime],
    ) -> dict:
        """외부 API 티켓 → 업데이트용 최소 문서 (sync_ticket에서 new_doc 없을 때)."""
        created = _parse_dt(external_ticket.get("created_at"))
        return {
            "tenant_id": tenant_id,
            "external_id": external_id,
            "subject": external_ticket.get("subject", ""),
            "message": external_ticket.get("message", ""),
            "status": external_ticket.get("status", "open"),
            "source": external_ticket.get("source", ""),
            "customer_id": external_ticket.get("customer_id", ""),
            "created_at": created,
            "updated_at": external_updated,
        }

    def compute_changes(
        self, old_doc: dict, new_doc: dict, fields: List[str]
    ) -> Dict[str, Any]:
        """두 문서 간 변경 필드와 이전/이후 값."""
        changes = {}
        for field in fields:
            old_val = old_doc.get(field)
            new_val = new_doc.get(field)
            if old_val != new_val:
                changes[field] = {"old": old_val, "new": new_val}
        return changes
