"""
Task 4: 알림 및 재시도 (외부 retry 라이브러리 금지, asyncio/sleep으로 직접 구현)
Task 11: Circuit Breaker로 감싸서 호출
"""

import asyncio
import httpx
from src.core.config import settings
from src.core.logging import logger
from src.services.circuit_breaker import get_circuit_breaker, CircuitBreakerOpenError


class NotifyService:
    MAX_RETRIES = 3
    INITIAL_BACKOFF_SEC = 1.0
    BACKOFF_MULTIPLIER = 2.0

    def __init__(self):
        self.notify_url = f"{settings.EXTERNAL_API_URL.rstrip('/')}/notify"

    async def _do_post(self, ticket_id: str, tenant_id: str, urgency: str, reason: str) -> None:
        """재시도 로직만 수행 (asyncio.sleep으로 백오프). 5xx/지연 시 재시도."""
        last_error = None
        backoff = self.INITIAL_BACKOFF_SEC
        for attempt in range(1, self.MAX_RETRIES + 1):
            try:
                async with httpx.AsyncClient(timeout=10.0) as client:
                    r = await client.post(
                        self.notify_url,
                        json={
                            "ticket_id": ticket_id,
                            "tenant_id": tenant_id,
                            "urgency": urgency,
                            "reason": reason,
                        },
                    )
                if 200 <= r.status_code < 300:
                    return
                if r.status_code < 500:
                    r.raise_for_status()
                last_error = f"status={r.status_code}"
            except (httpx.HTTPError, httpx.TimeoutException) as e:
                last_error = str(e)
            if attempt < self.MAX_RETRIES:
                logger.info(
                    "notify retry attempt=%s backoff=%.1fs error=%s",
                    attempt, backoff, last_error,
                )
                await asyncio.sleep(backoff)
                backoff *= self.BACKOFF_MULTIPLIER
        if last_error:
            raise RuntimeError(f"Notify failed after {self.MAX_RETRIES} attempts: {last_error}")

    async def send_notification(
        self, ticket_id: str, tenant_id: str, urgency: str, reason: str
    ) -> None:
        """
        Circuit Breaker를 통해 알림 전송. 실패해도 예외를 올리지 않고 로그만 남기면
        수집 흐름을 막지 않음 (호출처에서 CircuitBreakerOpenError 처리).
        """
        cb = get_circuit_breaker("notify")
        try:
            await cb.call(
                self._do_post,
                ticket_id,
                tenant_id,
                urgency,
                reason,
            )
        except CircuitBreakerOpenError as e:
            logger.warning(
                "notify circuit open ticket_id=%s retry_after=%.1fs",
                ticket_id, e.retry_after,
            )
        except Exception as e:
            logger.warning("notify failed ticket_id=%s error=%s", ticket_id, e)
