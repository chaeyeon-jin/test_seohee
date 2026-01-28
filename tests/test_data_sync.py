"""
Test Task 12: 데이터 변경 감지 및 동기화

이 테스트는 외부 API와의 데이터 동기화가 올바르게 동작하는지 검증합니다.
"""

import pytest
from datetime import datetime, timedelta
from httpx import AsyncClient


@pytest.mark.asyncio
async def test_updated_ticket_is_synced(client: AsyncClient, db):
    """
    외부 API에서 티켓이 수정되면 우리 DB도 업데이트되어야 합니다.
    """
    from src.services.sync_service import SyncService

    sync_service = SyncService()
    tenant_id = "test_tenant_sync"

    # 기존 티켓 생성
    old_ticket = {
        "external_id": "ext-001",
        "tenant_id": tenant_id,
        "subject": "Original subject",
        "message": "Original message",
        "created_at": datetime.utcnow() - timedelta(days=1),
        "updated_at": datetime.utcnow() - timedelta(days=1)
    }
    await db.tickets.insert_one(old_ticket)

    # 외부 API에서 가져온 수정된 티켓
    external_ticket = {
        "id": "ext-001",
        "tenant_id": tenant_id,
        "subject": "Updated subject",
        "message": "Updated message",
        "created_at": (datetime.utcnow() - timedelta(days=1)).isoformat() + "Z",
        "updated_at": datetime.utcnow().isoformat() + "Z"  # 더 최신
    }

    # 동기화 실행
    result = await sync_service.sync_ticket(external_ticket, tenant_id)

    # 업데이트되어야 함
    assert result["action"] == "updated"
    assert "subject" in result["changes"] or "message" in result["changes"]


@pytest.mark.asyncio
async def test_deleted_ticket_soft_delete(client: AsyncClient, db):
    """
    외부 API에서 삭제된 티켓은 soft delete 처리되어야 합니다.
    """
    from src.services.sync_service import SyncService

    sync_service = SyncService()
    tenant_id = "test_tenant_delete"

    # 기존 티켓들 생성
    await db.tickets.insert_many([
        {"external_id": "ext-001", "tenant_id": tenant_id, "subject": "Ticket 1"},
        {"external_id": "ext-002", "tenant_id": tenant_id, "subject": "Ticket 2"},
        {"external_id": "ext-003", "tenant_id": tenant_id, "subject": "Ticket 3"},
    ])

    # 외부 API에서 ext-002가 삭제됨
    external_ids = ["ext-001", "ext-003"]  # ext-002 없음

    # 삭제 감지
    deleted = await sync_service.detect_deleted_tickets(tenant_id, external_ids)
    assert "ext-002" in deleted

    # soft delete 처리
    count = await sync_service.mark_deleted(tenant_id, deleted)
    assert count == 1

    # DB에서 확인
    ticket = await db.tickets.find_one({"external_id": "ext-002", "tenant_id": tenant_id})
    assert ticket is not None
    assert "deleted_at" in ticket


@pytest.mark.asyncio
async def test_ticket_history_recorded(client: AsyncClient, db):
    """
    티켓 변경 시 이력이 기록되어야 합니다.
    """
    from src.services.sync_service import SyncService

    sync_service = SyncService()
    tenant_id = "test_tenant_history"
    ticket_id = "ext-history-001"

    # 이력 기록
    await sync_service.record_history(
        ticket_id=ticket_id,
        tenant_id=tenant_id,
        action="updated",
        changes={
            "subject": {"old": "Old title", "new": "New title"},
            "status": {"old": "open", "new": "closed"}
        }
    )

    # 이력 조회
    history = await sync_service.get_ticket_history(ticket_id, tenant_id)

    assert len(history) > 0
    assert history[0]["action"] == "updated"
    assert "subject" in history[0]["changes"]


@pytest.mark.asyncio
async def test_ticket_history_api(client: AsyncClient, db):
    """
    티켓 이력 조회 API 테스트
    """
    tenant_id = "test_tenant_api"
    ticket_id = "ext-api-001"

    # 테스트 이력 데이터 생성
    await db.ticket_history.insert_one({
        "ticket_id": ticket_id,
        "tenant_id": tenant_id,
        "action": "created",
        "changes": {},
        "recorded_at": datetime.utcnow()
    })

    response = await client.get(
        f"/tickets/{ticket_id}/history",
        params={"tenant_id": tenant_id}
    )
    assert response.status_code == 200

    data = response.json()
    assert data["ticket_id"] == ticket_id
    assert len(data["history"]) > 0


@pytest.mark.asyncio
async def test_unchanged_ticket_not_updated(client: AsyncClient, db):
    """
    변경되지 않은 티켓은 업데이트하지 않아야 합니다.
    """
    from src.services.sync_service import SyncService

    sync_service = SyncService()
    tenant_id = "test_tenant_unchanged"

    timestamp = datetime.utcnow() - timedelta(hours=1)

    # 기존 티켓 생성
    await db.tickets.insert_one({
        "external_id": "ext-unchanged",
        "tenant_id": tenant_id,
        "subject": "Same subject",
        "updated_at": timestamp
    })

    # 동일한 updated_at으로 동기화 시도
    external_ticket = {
        "id": "ext-unchanged",
        "subject": "Same subject",
        "updated_at": timestamp.isoformat() + "Z"
    }

    result = await sync_service.sync_ticket(external_ticket, tenant_id)

    # 변경 없음
    assert result["action"] == "unchanged"
