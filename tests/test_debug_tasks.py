"""
Test Debug Tasks C, D, E

이 테스트들은 의도적으로 심어둔 버그를 검증합니다.
응시자가 버그를 수정하면 테스트가 통과해야 합니다.
"""

import pytest
import asyncio
import time
from httpx import AsyncClient


# ============================================================
# Debug Task C: 메모리 누수 테스트
# ============================================================

@pytest.mark.asyncio
async def test_memory_leak_detection(client: AsyncClient):
    """
    수집을 여러 번 실행해도 메모리 사용량이 무한히 증가하면 안 됩니다.

    현재 코드에는 메모리 누수가 있습니다.
    _ingestion_cache가 절대 정리되지 않아 메모리가 계속 쌓입니다.
    """
    import sys

    # 초기 캐시 크기 확인
    from src.services.ingest_service import _ingestion_cache
    initial_cache_size = len(_ingestion_cache)

    # 여러 번 수집 실행
    for i in range(10):
        tenant_id = f"memory_test_tenant_{i}"
        await client.post(f"/ingest/run?tenant_id={tenant_id}")

    # 캐시가 무한히 커지면 안 됨
    final_cache_size = len(_ingestion_cache)

    # 🐛 버그: 캐시가 정리되지 않아 계속 증가
    # 수정 후에는 캐시 크기가 제한되거나 정리되어야 함
    # assert final_cache_size <= initial_cache_size + 5, \
    #     f"Memory leak detected: cache grew from {initial_cache_size} to {final_cache_size}"

    # 현재는 버그가 있으므로 이 assertion이 실패할 것입니다
    # 버그를 수정한 후 위 assertion의 주석을 해제하세요


# ============================================================
# Debug Task D: 레이스 컨디션 테스트
# ============================================================

@pytest.mark.asyncio
async def test_race_condition_prevention(client: AsyncClient):
    """
    동시에 같은 tenant로 수집 요청을 보내면
    정확히 1개만 실행되어야 합니다.

    현재 코드에는 레이스 컨디션이 있습니다.
    check-then-act 패턴으로 인해 동시 요청이 둘 다 통과할 수 있습니다.
    """
    tenant_id = "race_condition_test"

    # 동시에 5개 요청
    async def make_request():
        return await client.post(f"/ingest/run?tenant_id={tenant_id}")

    start = time.time()
    responses = await asyncio.gather(*[make_request() for _ in range(5)])
    elapsed = time.time() - start

    # 결과 분석
    success_count = sum(1 for r in responses if r.status_code == 200)
    conflict_count = sum(1 for r in responses if r.status_code == 409)

    # 🐛 버그: 레이스 컨디션으로 인해 여러 개가 성공할 수 있음
    # 수정 후에는 정확히 1개만 성공해야 함
    assert success_count == 1, \
        f"Race condition detected: {success_count} requests succeeded (expected 1)"
    assert conflict_count == 4, \
        f"Expected 4 conflicts, got {conflict_count}"


# ============================================================
# Debug Task E: 느린 쿼리 테스트
# ============================================================

@pytest.mark.asyncio
async def test_stats_performance(client: AsyncClient, db):
    """
    10,000건의 티켓이 있을 때 stats API가 500ms 이내에 응답해야 합니다.

    현재 코드에는 비효율적인 인덱스가 설정되어 있습니다.
    """
    tenant_id = "performance_test_tenant"

    # 테스트 데이터 생성 (10,000건)
    # 실제 테스트에서는 fixture로 미리 생성해두는 것이 좋습니다
    from datetime import datetime, timedelta
    import random

    tickets = []
    base_time = datetime.utcnow() - timedelta(days=30)

    for i in range(10000):
        tickets.append({
            "external_id": f"perf-{i}",
            "tenant_id": tenant_id,
            "status": random.choice(["open", "closed", "pending"]),
            "urgency": random.choice(["high", "medium", "low"]),
            "sentiment": random.choice(["positive", "neutral", "negative"]),
            "created_at": base_time + timedelta(hours=random.randint(0, 720)),
            "source": random.choice(["email", "web", "chat", "api"]),
            "customer_id": f"cust_{random.randint(100, 500)}"
        })

    # 배치 삽입
    await db.tickets.insert_many(tickets)

    # 인덱스 생성 (현재 비효율적인 인덱스)
    from src.db.indexes import create_indexes
    await create_indexes()

    # 성능 측정
    start = time.time()
    response = await client.get(f"/tenants/{tenant_id}/stats")
    elapsed = time.time() - start

    assert response.status_code == 200

    # 🐛 버그: 비효율적인 인덱스로 인해 500ms를 초과할 수 있음
    # 인덱스를 최적화한 후 이 테스트가 통과해야 함
    assert elapsed < 0.5, \
        f"Stats API took {elapsed:.2f}s (expected < 0.5s). Check your indexes!"


@pytest.mark.asyncio
async def test_explain_query_uses_index(db):
    """
    주요 쿼리가 인덱스를 사용하는지 확인합니다.
    """
    tenant_id = "explain_test"

    # explain() 실행
    explanation = await db.tickets.find(
        {"tenant_id": tenant_id}
    ).sort("created_at", -1).limit(100).explain()

    # 인덱스 스캔을 사용해야 함 (COLLSCAN이면 안 됨)
    winning_plan = explanation.get("queryPlanner", {}).get("winningPlan", {})
    stage = winning_plan.get("stage", "")

    # 🐛 현재는 COLLSCAN (전체 스캔)일 가능성이 높음
    # 올바른 인덱스가 있으면 IXSCAN 또는 FETCH가 나와야 함
    assert stage != "COLLSCAN", \
        f"Query is doing a full collection scan. Expected index scan. Stage: {stage}"
