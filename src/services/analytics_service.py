"""
Task 3: 통계 API — MongoDB Aggregation Pipeline만 사용 (Python for-loop 금지)
"""

from datetime import datetime, timedelta
from typing import Optional
from src.db.mongo import get_db


class AnalyticsService:
    async def get_tenant_stats(
        self,
        tenant_id: str,
        from_date: Optional[datetime] = None,
        to_date: Optional[datetime] = None,
    ) -> dict:
        """
        DB 단에서만 집계. total_tickets, by_status, urgency_high_ratio,
        negative_sentiment_ratio, hourly_trend (최근 24h).
        """
        db = await get_db()
        now = datetime.utcnow()
        last_24h = now - timedelta(hours=24)

        match_base: dict = {
            "tenant_id": tenant_id,
            "$or": [
                {"deleted_at": {"$exists": False}},
                {"deleted_at": None},
            ],
        }
        if from_date is not None or to_date is not None:
            date_range = {}
            if from_date is not None:
                date_range["$gte"] = from_date
            if to_date is not None:
                date_range["$lte"] = to_date
            match_base["created_at"] = date_range

        pipeline = [
            {"$match": match_base},
            {
                "$facet": {
                    "summary": [
                        {
                            "$group": {
                                "_id": None,
                                "total": {"$sum": 1},
                                "high": {
                                    "$sum": {
                                        "$cond": [
                                            {"$eq": ["$urgency", "high"]},
                                            1,
                                            0,
                                        ]
                                    },
                                },
                                "negative": {
                                    "$sum": {
                                        "$cond": [
                                            {"$eq": ["$sentiment", "negative"]},
                                            1,
                                            0,
                                        ]
                                    },
                                },
                            }
                        }
                    ],
                    "by_status": [
                        {"$group": {"_id": "$status", "count": {"$sum": 1}}},
                        {"$sort": {"_id": 1}},
                    ],
                    "hourly_trend": [
                        {
                            "$match": {
                                "created_at": {"$gte": last_24h},
                            }
                        },
                        {
                            "$group": {
                                "_id": {"$hour": "$created_at"},
                                "count": {"$sum": 1},
                            }
                        },
                        {"$sort": {"_id": 1}},
                        {
                            "$project": {
                                "hour": "$_id",
                                "count": 1,
                                "_id": 0,
                            }
                        },
                    ],
                }
            },
        ]

        # 디버그 Task E: 대량 데이터에서도 500ms 이내 (인덱스 tenant_id+created_at 활용)
        cursor = db.tickets.aggregate(pipeline, allowDiskUse=True)
        raw = await cursor.to_list(length=1)
        if not raw:
            return self._empty_stats()

        facet = raw[0]
        summary_list = facet.get("summary") or []
        summary = summary_list[0] if summary_list else None
        if not summary:
            return self._empty_stats()

        total = summary["total"]
        high = summary.get("high", 0)
        negative = summary.get("negative", 0)
        urgency_high_ratio = (high / total) if total else 0.0
        negative_sentiment_ratio = (negative / total) if total else 0.0

        by_status_list = facet.get("by_status") or []
        by_status = {doc["_id"]: doc["count"] for doc in by_status_list}

        hourly_trend = facet.get("hourly_trend") or []

        return {
            "total_tickets": total,
            "by_status": by_status,
            "urgency_high_ratio": round(urgency_high_ratio, 4),
            "negative_sentiment_ratio": round(negative_sentiment_ratio, 4),
            "hourly_trend": hourly_trend,
            "top_keywords": None,
            "at_risk_customers": None,
        }

    def _empty_stats(self) -> dict:
        return {
            "total_tickets": 0,
            "by_status": {},
            "urgency_high_ratio": 0.0,
            "negative_sentiment_ratio": 0.0,
            "hourly_trend": [],
            "top_keywords": None,
            "at_risk_customers": None,
        }
