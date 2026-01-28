from src.db.mongo import get_db
import pymongo


async def create_indexes():
    """
    Create MongoDB indexes required for common query patterns and to keep
    the dataset manageable over time (e.g. compound indexes, unique
    constraints, TTL on old data).
    """
    db = await get_db()
    tickets = db.tickets

    # 멱등성: (tenant_id, external_id) 유니크 (Task 1, 디버그 E)
    await tickets.create_index(
        [("tenant_id", pymongo.ASCENDING), ("external_id", pymongo.ASCENDING)],
        unique=True,
    )
    # tenant 기준 조회/정렬 (stats, 리스트)
    await tickets.create_index([
        ("tenant_id", pymongo.ASCENDING),
        ("created_at", pymongo.DESCENDING),
    ])
    # 다중 조건 쿼리 (status, urgency 등)
    await tickets.create_index([
        ("tenant_id", pymongo.ASCENDING),
        ("status", pymongo.ASCENDING),
        ("created_at", pymongo.DESCENDING),
    ])
    # TTL: 오래된 데이터 자동 삭제 (90일)
    await tickets.create_index(
        [("created_at", pymongo.ASCENDING)],
        expireAfterSeconds=60 * 60 * 24 * 90,
    )

    # ingestion_jobs 컬렉션 인덱스
    ingestion_jobs = db.ingestion_jobs
    await ingestion_jobs.create_index([("tenant_id", pymongo.ASCENDING)])
    await ingestion_jobs.create_index([("status", pymongo.ASCENDING)])

    # ingestion_logs 컬렉션 인덱스
    ingestion_logs = db.ingestion_logs
    await ingestion_logs.create_index([("tenant_id", pymongo.ASCENDING)])
    await ingestion_logs.create_index([("job_id", pymongo.ASCENDING)])

    # Task 8: 분산 락 - resource_id 유니크 (동시 락 획득 시 한 명만 성공)
    distributed_locks = db.distributed_locks
    await distributed_locks.create_index([("resource_id", pymongo.ASCENDING)], unique=True)


# ============================================================
# 힌트: 올바른 인덱스 설계
# ============================================================
# 아래는 주석 처리된 올바른 인덱스 예시입니다.
# 디버그 Task E를 해결하려면 위의 잘못된 인덱스를 이 패턴으로 수정하세요.
#
# # 멱등성을 위한 유니크 인덱스
# await tickets.create_index(
#     [("tenant_id", pymongo.ASCENDING), ("external_id", pymongo.ASCENDING)],
#     unique=True
# )
#
# # 효율적인 복합 인덱스 (tenant_id가 먼저, 그 다음 created_at)
# await tickets.create_index([
#     ("tenant_id", pymongo.ASCENDING),
#     ("created_at", pymongo.DESCENDING)
# ])
#
# # 다중 조건 쿼리를 위한 복합 인덱스
# await tickets.create_index([
#     ("tenant_id", pymongo.ASCENDING),
#     ("status", pymongo.ASCENDING),
#     ("created_at", pymongo.DESCENDING)
# ])
#
# # TTL 인덱스 (오래된 데이터 자동 삭제)
# await tickets.create_index(
#     [("created_at", pymongo.ASCENDING)],
#     expireAfterSeconds=60 * 60 * 24 * 90  # 90일
# )
