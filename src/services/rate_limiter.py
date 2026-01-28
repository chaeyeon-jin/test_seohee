"""
Task 10: Rate Limiter 서비스

외부 API 호출 시 Rate Limit을 준수하기 위한 클라이언트 측 Rate Limiter입니다.

요구사항:
1. 분당 60회 호출 제한 준수
2. 429 응답 시 Retry-After 헤더 값만큼 대기 후 재시도
3. 여러 tenant의 수집이 동시에 실행되어도 전체 호출량 제어

구현 방식:
- Token Bucket 또는 Sliding Window 알고리즘 직접 구현
- 외부 rate limiting 라이브러리 사용 가능
"""

import asyncio
import time
from typing import Optional
from collections import deque


class RateLimiter:
    """
    Sliding Window Rate Limiter

    분당 허용 요청 수를 제한합니다.
    """

    def __init__(self, requests_per_minute: int = 60):
        self.requests_per_minute = requests_per_minute
        self.window_seconds = 60
        self.request_times: deque = deque()
        self._lock = asyncio.Lock()

    async def acquire(self) -> float:
        """
        요청 권한 획득 (Sliding Window).
        Returns: 대기해야 하는 시간(초). 0이면 즉시 요청 가능.
        """
        async with self._lock:
            now = time.time()
            while self.request_times and now - self.request_times[0] > self.window_seconds:
                self.request_times.popleft()
            if len(self.request_times) < self.requests_per_minute:
                self.request_times.append(now)
                return 0.0
            wait_until = self.request_times[0] + self.window_seconds
            return max(0.0, wait_until - now)

    async def wait_and_acquire(self) -> None:
        """제한 초과 시 대기 후 권한 획득 (분당 제한 준수)."""
        while True:
            wait_sec = await self.acquire()
            if wait_sec <= 0:
                return
            await asyncio.sleep(wait_sec)

    def get_status(self) -> dict:
        """
        현재 Rate Limiter 상태 조회

        Returns:
            {
                "limit": int,
                "window_seconds": int,
                "current_requests": int,
                "remaining": int
            }
        """
        now = time.time()
        # 윈도우 밖의 오래된 요청 제거
        while self.request_times and now - self.request_times[0] > self.window_seconds:
            self.request_times.popleft()

        current = len(self.request_times)
        return {
            "limit": self.requests_per_minute,
            "window_seconds": self.window_seconds,
            "current_requests": current,
            "remaining": max(0, self.requests_per_minute - current)
        }


class TokenBucketRateLimiter:
    """
    Token Bucket Rate Limiter (대안 구현)

    토큰 버킷 알고리즘을 사용한 Rate Limiter입니다.
    """

    def __init__(self, tokens_per_second: float = 1.0, bucket_size: int = 60):
        self.tokens_per_second = tokens_per_second
        self.bucket_size = bucket_size
        self.tokens = bucket_size
        self.last_update = time.time()
        self._lock = asyncio.Lock()

    async def acquire(self) -> float:
        """
        토큰 획득 시도

        Returns:
            대기해야 하는 시간(초). 0이면 즉시 요청 가능.

        TODO: 구현하세요
        - 토큰 리필 계산
        - 토큰이 있으면 1개 소비하고 0 반환
        - 토큰이 없으면 다음 토큰까지 대기 시간 반환
        """
        # TODO: implement
        return 0

    async def wait_and_acquire(self) -> None:
        """
        필요시 대기 후 토큰 획득

        TODO: 구현하세요
        """
        # TODO: implement
        pass


# 전역 Rate Limiter 인스턴스 (싱글톤)
_global_rate_limiter: Optional[RateLimiter] = None


def get_rate_limiter() -> RateLimiter:
    """전역 Rate Limiter 인스턴스 반환"""
    global _global_rate_limiter
    if _global_rate_limiter is None:
        _global_rate_limiter = RateLimiter(requests_per_minute=60)
    return _global_rate_limiter
