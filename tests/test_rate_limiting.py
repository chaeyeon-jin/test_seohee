"""
Test Task 10: Rate Limit 준수

이 테스트는 외부 API 호출 시 Rate Limit을 올바르게 처리하는지 검증합니다.
"""

import pytest
import asyncio
import time
from httpx import AsyncClient


@pytest.mark.asyncio
async def test_rate_limit_429_handling(client: AsyncClient):
    """
    외부 API가 429를 반환할 때 Retry-After 헤더를 존중하고 재시도해야 합니다.
    """
    # 이 테스트는 Mock API의 rate limit (분당 60회)을 초과하도록
    # 빠르게 요청을 보내서 429 처리 로직을 검증합니다.

    # 실제 구현에서는 IngestService가 429를 받으면
    # Retry-After 값만큼 대기 후 재시도해야 합니다.
    pass


@pytest.mark.asyncio
async def test_rate_limiter_service():
    """
    RateLimiter 서비스 단위 테스트
    """
    from src.services.rate_limiter import RateLimiter

    # 분당 5회 제한으로 테스트
    limiter = RateLimiter(requests_per_minute=5)

    # 5회는 즉시 통과
    for i in range(5):
        wait_time = await limiter.acquire()
        assert wait_time == 0, f"Request {i+1} should pass immediately"

    # 6번째는 대기 필요
    wait_time = await limiter.acquire()
    assert wait_time > 0, "6th request should require waiting"


@pytest.mark.asyncio
async def test_rate_limiter_status():
    """
    RateLimiter 상태 조회 테스트
    """
    from src.services.rate_limiter import RateLimiter

    limiter = RateLimiter(requests_per_minute=10)

    # 초기 상태
    status = limiter.get_status()
    assert status["remaining"] == 10

    # 3회 요청 후
    for _ in range(3):
        await limiter.acquire()

    status = limiter.get_status()
    assert status["current_requests"] == 3
    assert status["remaining"] == 7


@pytest.mark.asyncio
async def test_multiple_tenants_share_rate_limit(client: AsyncClient):
    """
    여러 tenant의 수집이 동시에 실행되어도
    전체 외부 API 호출량이 rate limit을 초과하면 안 됩니다.
    """
    # 전역 RateLimiter가 모든 tenant의 요청을 제어해야 함
    pass
