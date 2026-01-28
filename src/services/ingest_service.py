from typing import Optional
from datetime import datetime
import httpx
import asyncio
from bson import ObjectId
from src.core.config import settings
from src.db.mongo import get_db
from src.services.classify_service import ClassifyService
from src.services.notify_service import NotifyService
from src.services.rate_limiter import get_rate_limiter
from src.services.sync_service import SyncService
from src.services.lock_service import LockService

# 디버그 Task C: 메모리 누수 방지 — 캐시 미사용 (테스트 호환용 빈 dict만 유지)
_ingestion_cache: dict = {}


class IngestService:
    def __init__(self):
        self.base_url = settings.EXTERNAL_API_URL.rstrip("/")
        self.tickets_path = f"{self.base_url}/external/support-tickets"
        self.classify_service = ClassifyService()
        self.notify_service = NotifyService()
        self.sync_service = SyncService()
        self.page_size = 50

    async def _fetch_page(self, client: httpx.AsyncClient, page: int) -> dict:
        """한 페이지 조회. Rate limit 준수 + 429 시 Retry-After 대기 후 재시도 (Task 10)."""
        while True:
            await get_rate_limiter().wait_and_acquire()
            r = await client.get(
                self.tickets_path,
                params={"page": page, "page_size": self.page_size},
            )
            if r.status_code == 429:
                retry_after = int(r.headers.get("Retry-After", 60))
                await asyncio.sleep(retry_after)
                continue
            r.raise_for_status()
            return r.json()

    def _ticket_to_doc(self, tenant_id: str, raw: dict) -> dict:
        """외부 API 티켓 → DB 문서 (분류 포함)."""
        text = (raw.get("message") or "") + " " + (raw.get("subject") or "")
        classified = self.classify_service.classify(
            raw.get("message", ""), raw.get("subject", "")
        )
        created_at = raw.get("created_at")
        if isinstance(created_at, str):
            created_at = datetime.fromisoformat(created_at.replace("Z", "+00:00"))
        updated_at = raw.get("updated_at") or raw.get("created_at")
        if isinstance(updated_at, str):
            updated_at = datetime.fromisoformat(updated_at.replace("Z", "+00:00"))

        return {
            "tenant_id": tenant_id,
            "external_id": raw["id"],
            "source": raw.get("source", ""),
            "customer_id": raw.get("customer_id", ""),
            "subject": raw.get("subject", ""),
            "message": raw.get("message", ""),
            "created_at": created_at,
            "updated_at": updated_at,
            "status": raw.get("status", "open"),
            "urgency": classified["urgency"],
            "sentiment": classified["sentiment"],
            "requires_action": classified["requires_action"],
        }

    async def run_ingestion(self, tenant_id: str, job_id: Optional[str] = None) -> dict:
        """
        외부 API에서 티켓을 페이지네이션으로 수집하고 DB에 upsert.
        job_id가 주어지면 해당 ID로 job 문서 생성 (락 연동용).
        """
        db = await get_db()
        now = datetime.utcnow()

        if job_id is None:
            job_id = str(ObjectId())
        else:
            try:
                ObjectId(job_id)
            except Exception:
                job_id = str(ObjectId())

        job_doc = {
            "_id": ObjectId(job_id),
            "tenant_id": tenant_id,
            "status": "running",
            "started_at": now,
            "progress": 0,
            "total_pages": None,
            "processed_pages": 0,
        }
        await db.ingestion_jobs.insert_one(job_doc)

        new_ingested = 0
        updated = 0
        errors = 0
        start_time = now
        log_status = "FAILED"
        cancelled = False

        try:
            async with httpx.AsyncClient(timeout=30.0) as client:
                page = 1
                total_pages = None
                seen_external_ids: set = set()

                while True:
                    # 취소 여부 확인 (Task 9)
                    job = await db.ingestion_jobs.find_one({"_id": ObjectId(job_id)})
                    if job and job.get("status") == "cancelled":
                        cancelled = True
                        log_status = "PARTIAL_SUCCESS"
                        break

                    data = await self._fetch_page(client, page)
                    tickets = data.get("tickets", [])
                    next_page = data.get("next_page")
                    if total_pages is None and data.get("total_count") is not None:
                        total_pages = max(
                            1,
                            (data["total_count"] + self.page_size - 1)
                            // self.page_size,
                        )
                        await db.ingestion_jobs.update_one(
                            {"_id": ObjectId(job_id)},
                            {"$set": {"total_pages": total_pages}},
                        )

                    # Task 12: 변경 감지·동기화 (updated_at 비교, 이력 기록)
                    for t in tickets:
                        if t.get("tenant_id") != tenant_id:
                            continue
                        try:
                            doc = self._ticket_to_doc(tenant_id, t)
                            seen_external_ids.add(doc["external_id"])
                            result = await self.sync_service.sync_ticket(t, tenant_id, doc)
                            if result["action"] == "created":
                                new_ingested += 1
                            elif result["action"] == "updated":
                                updated += 1

                            if doc.get("urgency") == "high":
                                asyncio.create_task(
                                    self.notify_service.send_notification(
                                        doc["external_id"],
                                        tenant_id,
                                        doc["urgency"],
                                        "high_urgency_ticket",
                                    )
                                )
                        except Exception:
                            errors += 1

                    processed = page  # processed_pages = page
                    progress = (
                        int(100 * processed / total_pages) if total_pages else 0
                    )
                    await db.ingestion_jobs.update_one(
                        {"_id": ObjectId(job_id)},
                        {
                            "$set": {
                                "processed_pages": processed,
                                "progress": progress,
                            }
                        },
                    )
                    # Task 8: 60초 TTL 유지 — 페이지마다 락 갱신 (장시간 수집 시 좀비 락 방지)
                    lock_svc = LockService()
                    await lock_svc.refresh_lock(f"ingest:{tenant_id}", job_id)

                    if next_page is None:
                        break
                    page = next_page

                # Task 12: 외부에서 삭제된 티켓 soft delete
                deleted_ids = await self.sync_service.detect_deleted_tickets(
                    tenant_id, list(seen_external_ids)
                )
                if deleted_ids:
                    await self.sync_service.mark_deleted(tenant_id, deleted_ids)

                if not cancelled:
                    log_status = "SUCCESS" if errors == 0 else "PARTIAL_SUCCESS"
                    await db.ingestion_jobs.update_one(
                        {"_id": ObjectId(job_id)},
                        {"$set": {"status": "completed", "ended_at": datetime.utcnow()}},
                    )

        except Exception as e:
            log_status = "FAILED"
            await db.ingestion_jobs.update_one(
                {"_id": ObjectId(job_id)},
                {"$set": {"status": "failed", "ended_at": datetime.utcnow()}},
            )
            raise
        finally:
            # Task 6: 실패/성공 관계없이 감사 로그 기록 (테스트: start_time, tickets_processed, status)
            tickets_processed = new_ingested + updated
            await db.ingestion_logs.insert_one({
                "tenant_id": tenant_id,
                "job_id": job_id,
                "status": log_status,
                "start_time": start_time,
                "ended_at": datetime.utcnow(),
                "tickets_processed": tickets_processed,
                "new_ingested": new_ingested,
                "updated": updated,
                "errors": errors,
            })

        return {
            "status": "cancelled" if cancelled else "completed",
            "job_id": job_id,
            "new_ingested": new_ingested,
            "new_tickets": new_ingested,
            "updated": updated,
            "errors": errors,
        }

    async def get_job_status(self, job_id: str) -> Optional[dict]:
        """수집 작업 상태 조회 (Task 9: progress, total_pages, processed_pages)."""
        db = await get_db()
        try:
            job = await db.ingestion_jobs.find_one({"_id": ObjectId(job_id)})
        except Exception:
            return None
        if not job:
            return None
        total = job.get("total_pages")
        processed = job.get("processed_pages", 0)
        progress = int(100 * processed / total) if total else job.get("progress", 0)
        return {
            "job_id": job_id,
            "tenant_id": job["tenant_id"],
            "status": job["status"],
            "progress": progress,
            "total_pages": total,
            "processed_pages": processed,
            "started_at": job["started_at"].isoformat() if job.get("started_at") else None,
            "ended_at": job["ended_at"].isoformat() if job.get("ended_at") else None,
        }

    async def cancel_job(self, job_id: str) -> bool:
        """수집 작업 취소 (Task 9)."""
        db = await get_db()
        try:
            result = await db.ingestion_jobs.update_one(
                {"_id": ObjectId(job_id), "status": "running"},
                {"$set": {"status": "cancelled", "ended_at": datetime.utcnow()}},
            )
        except Exception:
            return False
        return result.modified_count > 0

    async def get_ingestion_status(self, tenant_id: str) -> Optional[dict]:
        """특정 tenant의 현재 수집 상태 조회 (Task 8)."""
        db = await get_db()
        job = await db.ingestion_jobs.find_one(
            {"tenant_id": tenant_id, "status": "running"},
            sort=[("started_at", -1)],
        )
        if not job:
            return None
        return {
            "job_id": str(job["_id"]),
            "tenant_id": tenant_id,
            "status": job["status"],
            "started_at": job["started_at"].isoformat() if job.get("started_at") else None,
        }
