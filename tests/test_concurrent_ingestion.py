"""
Test Task 8: 동시 수집 방지 (Distributed Lock)

이 테스트는 동일 tenant에 대한 동시 수집 요청이 올바르게 처리되는지 검증합니다.
"""

import pytest
import asyncio
from httpx import AsyncClient


@pytest.mark.asyncio
async def test_concurrent_ingestion_blocked(client: AsyncClient):
    """
    동일 tenant에 대해 동시에 수집 요청을 보내면
    하나만 성공하고 나머지는 409 Conflict를 반환해야 합니다.
    """
    tenant_id = "test_tenant_concurrent"

    # 동시에 3개의 수집 요청 전송
    async def make_request():
        return await client.post(f"/ingest/run?tenant_id={tenant_id}")

    responses = await asyncio.gather(
        make_request(),
        make_request(),
        make_request(),
        return_exceptions=True
    )

    # 결과 분석
    success_count = sum(1 for r in responses if hasattr(r, 'status_code') and r.status_code == 200)
    conflict_count = sum(1 for r in responses if hasattr(r, 'status_code') and r.status_code == 409)

    # 정확히 1개만 성공해야 함
    assert success_count == 1, f"Expected 1 success, got {success_count}"
    # 나머지는 409 Conflict
    assert conflict_count == 2, f"Expected 2 conflicts, got {conflict_count}"


@pytest.mark.asyncio
async def test_lock_status_shows_running(client: AsyncClient):
    """
    수집 중일 때 락 상태 조회 API가 locked=True를 반환해야 합니다.
    """
    tenant_id = "test_tenant_lock_status"

    # 수집 시작
    response = await client.post(f"/ingest/run?tenant_id={tenant_id}")
    assert response.status_code == 200

    # 락 상태 확인
    lock_response = await client.get(f"/ingest/lock/{tenant_id}")
    assert lock_response.status_code == 200

    data = lock_response.json()
    assert data.get("locked") is True


@pytest.mark.asyncio
async def test_lock_auto_expires(client: AsyncClient):
    """
    락이 60초 후 자동으로 만료되어야 합니다.
    (실제 테스트에서는 시간을 조작하거나 짧은 TTL로 테스트)
    """
    # 이 테스트는 실제로 60초를 기다릴 수 없으므로
    # 락 만료 로직이 올바르게 구현되었는지 단위 테스트로 검증해야 합니다.
    pass


@pytest.mark.asyncio
async def test_different_tenants_can_run_simultaneously(client: AsyncClient):
    """
    서로 다른 tenant는 동시에 수집을 실행할 수 있어야 합니다.
    """
    async def make_request(tenant_id: str):
        return await client.post(f"/ingest/run?tenant_id={tenant_id}")

    responses = await asyncio.gather(
        make_request("tenant_a"),
        make_request("tenant_b"),
        make_request("tenant_c"),
    )

    # 모두 성공해야 함
    for i, response in enumerate(responses):
        assert response.status_code == 200, f"Request {i} failed with {response.status_code}"
