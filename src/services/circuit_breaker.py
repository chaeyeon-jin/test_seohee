"""
Task 11: Circuit Breaker 서비스

외부 알림 API의 장애 상황에 대응하기 위한 Circuit Breaker 패턴을 구현하세요.
pybreaker 등 외부 라이브러리는 사용할 수 없습니다.

상태 전이 조건:
- CLOSED → OPEN: 최근 10회 요청 중 5회 이상 실패
- OPEN → HALF_OPEN: 30초 경과 후
- HALF_OPEN → CLOSED: 1회 성공
- HALF_OPEN → OPEN: 1회 실패
"""

import asyncio
import time
from enum import Enum
from typing import Callable, Any, Optional
from collections import deque
from dataclasses import dataclass


class CircuitState(Enum):
    CLOSED = "closed"       # 정상 상태 - 요청 통과
    OPEN = "open"           # 차단 상태 - 요청 즉시 실패
    HALF_OPEN = "half_open" # 테스트 상태 - 제한적 요청 허용


@dataclass
class CircuitBreakerConfig:
    """Circuit Breaker 설정"""
    failure_threshold: int = 5        # OPEN 전환 실패 횟수
    success_threshold: int = 1        # CLOSED 전환 성공 횟수
    window_size: int = 10             # 실패율 계산 윈도우 크기
    timeout_seconds: float = 30.0     # OPEN 상태 유지 시간
    half_open_max_calls: int = 1      # HALF_OPEN에서 허용할 동시 요청 수


class CircuitBreakerOpenError(Exception):
    """Circuit이 OPEN 상태일 때 발생하는 예외"""
    def __init__(self, retry_after: float):
        self.retry_after = retry_after
        super().__init__(f"Circuit is OPEN. Retry after {retry_after:.1f} seconds")


class CircuitBreaker:
    """
    Circuit Breaker 구현

    사용 예시:
    ```python
    cb = CircuitBreaker("notify_api")

    try:
        result = await cb.call(notify_function, ticket_id, tenant_id)
    except CircuitBreakerOpenError as e:
        print(f"Circuit open, retry after {e.retry_after}s")
    ```
    """

    def __init__(self, name: str, config: Optional[CircuitBreakerConfig] = None):
        self.name = name
        self.config = config or CircuitBreakerConfig()

        self._state = CircuitState.CLOSED
        self._failure_count = 0
        self._success_count = 0
        self._last_failure_time: Optional[float] = None
        self._opened_at: Optional[float] = None

        # 최근 요청 결과 기록 (True=성공, False=실패)
        self._recent_results: deque = deque(maxlen=self.config.window_size)

        self._lock = asyncio.Lock()
        self._half_open_calls = 0

    @property
    def state(self) -> CircuitState:
        """현재 상태 (자동 상태 전이 확인 포함)"""
        # OPEN 상태에서 timeout 경과 시 HALF_OPEN으로 전이
        if self._state == CircuitState.OPEN:
            if self._opened_at and time.time() - self._opened_at >= self.config.timeout_seconds:
                self._state = CircuitState.HALF_OPEN
                self._half_open_calls = 0
        return self._state

    async def call(self, func: Callable, *args, **kwargs) -> Any:
        """
        Circuit Breaker를 통해 함수 호출
        - CLOSED: 정상 호출, 실패 시 기록 후 OPEN 여부 판단
        - OPEN: 즉시 CircuitBreakerOpenError
        - HALF_OPEN: 1회 허용, 성공 시 CLOSED, 실패 시 OPEN
        """
        async with self._lock:
            state = self.state
            if state == CircuitState.OPEN:
                retry_after = self.config.timeout_seconds
                if self._opened_at:
                    retry_after = max(
                        0,
                        self.config.timeout_seconds - (time.time() - self._opened_at),
                    )
                raise CircuitBreakerOpenError(retry_after)
            if state == CircuitState.HALF_OPEN:
                if self._half_open_calls >= self.config.half_open_max_calls:
                    retry_after = self.config.timeout_seconds - (
                        time.time() - (self._opened_at or 0)
                    )
                    raise CircuitBreakerOpenError(max(0, retry_after))
                self._half_open_calls += 1

        try:
            result = await func(*args, **kwargs)
            async with self._lock:
                await self._on_success()
            return result
        except Exception:
            async with self._lock:
                await self._on_failure()
            raise
        finally:
            if state == CircuitState.HALF_OPEN:
                async with self._lock:
                    self._half_open_calls = max(0, self._half_open_calls - 1)

    async def _on_success(self) -> None:
        """성공 시: 기록 추가, HALF_OPEN이면 CLOSED로 전이"""
        self._recent_results.append(True)
        self._success_count += 1
        if self._state == CircuitState.HALF_OPEN:
            self._state = CircuitState.CLOSED
            self._half_open_calls = 0

    async def _on_failure(self) -> None:
        """실패 시: 기록 추가, HALF_OPEN이면 OPEN, CLOSED면 _should_open() 시 OPEN"""
        self._recent_results.append(False)
        self._failure_count += 1
        self._last_failure_time = time.time()
        if self._state == CircuitState.HALF_OPEN:
            self._state = CircuitState.OPEN
            self._opened_at = time.time()
        elif self._state == CircuitState.CLOSED and self._should_open():
            self._state = CircuitState.OPEN
            self._opened_at = time.time()

    def _should_open(self) -> bool:
        """최근 window_size 요청 중 failure_threshold 이상 실패 시 True"""
        failures = sum(1 for r in self._recent_results if not r)
        return failures >= self.config.failure_threshold

    def get_status(self) -> dict:
        """
        현재 Circuit Breaker 상태 조회

        Returns:
            {
                "name": str,
                "state": str,
                "failure_count": int,
                "success_count": int,
                "recent_failure_rate": float,
                "opened_at": Optional[str],
                "retry_after": Optional[float]
            }
        """
        state = self.state  # 자동 상태 전이 확인

        failure_rate = 0.0
        if self._recent_results:
            failures = sum(1 for r in self._recent_results if not r)
            failure_rate = failures / len(self._recent_results)

        retry_after = None
        if state == CircuitState.OPEN and self._opened_at:
            remaining = self.config.timeout_seconds - (time.time() - self._opened_at)
            retry_after = max(0, remaining)

        return {
            "name": self.name,
            "state": state.value,
            "failure_count": self._failure_count,
            "success_count": self._success_count,
            "recent_failure_rate": failure_rate,
            "opened_at": self._opened_at,
            "retry_after": retry_after
        }

    def reset(self) -> None:
        """Circuit Breaker 상태 초기화"""
        self._state = CircuitState.CLOSED
        self._failure_count = 0
        self._success_count = 0
        self._last_failure_time = None
        self._opened_at = None
        self._recent_results.clear()
        self._half_open_calls = 0


# 전역 Circuit Breaker 인스턴스 관리
_circuit_breakers: dict[str, CircuitBreaker] = {}


def get_circuit_breaker(name: str) -> CircuitBreaker:
    """
    이름으로 Circuit Breaker 인스턴스 가져오기 (없으면 생성)
    """
    if name not in _circuit_breakers:
        _circuit_breakers[name] = CircuitBreaker(name)
    return _circuit_breakers[name]
