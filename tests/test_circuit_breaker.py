"""
Test Task 11: Circuit Breaker 패턴

이 테스트는 Circuit Breaker가 올바르게 상태를 전이하고
장애 상황에서 시스템을 보호하는지 검증합니다.
"""

import pytest
import asyncio
from httpx import AsyncClient


@pytest.mark.asyncio
async def test_circuit_breaker_opens_on_failures():
    """
    연속 실패 시 Circuit이 OPEN 상태로 전이해야 합니다.
    """
    from src.services.circuit_breaker import CircuitBreaker, CircuitState, CircuitBreakerConfig

    config = CircuitBreakerConfig(
        failure_threshold=3,
        window_size=5,
        timeout_seconds=1.0
    )
    cb = CircuitBreaker("test_service", config)

    # 실패하는 함수
    async def failing_func():
        raise Exception("Service unavailable")

    # 3회 실패
    for i in range(3):
        try:
            await cb.call(failing_func)
        except Exception:
            pass

    # Circuit이 OPEN 상태여야 함
    assert cb.state == CircuitState.OPEN


@pytest.mark.asyncio
async def test_circuit_breaker_rejects_when_open():
    """
    OPEN 상태에서는 실제 요청 없이 즉시 실패해야 합니다.
    """
    from src.services.circuit_breaker import (
        CircuitBreaker, CircuitState, CircuitBreakerConfig, CircuitBreakerOpenError
    )

    config = CircuitBreakerConfig(
        failure_threshold=2,
        window_size=5,
        timeout_seconds=10.0
    )
    cb = CircuitBreaker("test_open", config)

    # 수동으로 OPEN 상태로 설정
    cb._state = CircuitState.OPEN
    cb._opened_at = asyncio.get_event_loop().time()

    call_count = 0

    async def tracked_func():
        nonlocal call_count
        call_count += 1
        return "success"

    # OPEN 상태에서 호출 시도
    with pytest.raises(CircuitBreakerOpenError):
        await cb.call(tracked_func)

    # 실제 함수는 호출되지 않아야 함
    assert call_count == 0


@pytest.mark.asyncio
async def test_circuit_breaker_half_open_after_timeout():
    """
    OPEN 상태에서 timeout 경과 후 HALF_OPEN으로 전이해야 합니다.
    """
    from src.services.circuit_breaker import CircuitBreaker, CircuitState, CircuitBreakerConfig
    import time

    config = CircuitBreakerConfig(
        failure_threshold=2,
        window_size=5,
        timeout_seconds=0.1  # 100ms로 짧게 설정
    )
    cb = CircuitBreaker("test_half_open", config)

    # OPEN 상태로 설정
    cb._state = CircuitState.OPEN
    cb._opened_at = time.time() - 0.2  # 200ms 전에 열림

    # 상태 확인 시 자동으로 HALF_OPEN으로 전이
    assert cb.state == CircuitState.HALF_OPEN


@pytest.mark.asyncio
async def test_circuit_breaker_closes_on_success():
    """
    HALF_OPEN 상태에서 성공하면 CLOSED로 전이해야 합니다.
    """
    from src.services.circuit_breaker import CircuitBreaker, CircuitState, CircuitBreakerConfig

    config = CircuitBreakerConfig(
        failure_threshold=2,
        window_size=5,
        timeout_seconds=0.1,
        success_threshold=1
    )
    cb = CircuitBreaker("test_close", config)

    # HALF_OPEN 상태로 설정
    cb._state = CircuitState.HALF_OPEN

    async def success_func():
        return "success"

    # 성공적인 호출
    result = await cb.call(success_func)
    assert result == "success"

    # CLOSED 상태로 전이
    assert cb.state == CircuitState.CLOSED


@pytest.mark.asyncio
async def test_circuit_status_api(client: AsyncClient):
    """
    Circuit Breaker 상태 조회 API 테스트
    """
    response = await client.get("/circuit/notify/status")
    assert response.status_code == 200

    data = response.json()
    assert "state" in data
    assert "failure_count" in data
    assert data["state"] in ["closed", "open", "half_open"]


@pytest.mark.asyncio
async def test_circuit_reset_api(client: AsyncClient):
    """
    Circuit Breaker 초기화 API 테스트
    """
    response = await client.post("/circuit/notify/reset")
    assert response.status_code == 200

    data = response.json()
    assert data["status"] == "reset"
