"""
Task 2: 티켓 분류 (디버그 Task B: 위험 티켓 보완)

키워드 기반 룰: refund, lawsuit, urgent, angry, broken, GDPR, 법적 위협 등
- Urgency: high / medium / low
- Sentiment: negative / neutral / positive
- Requires Action: true / false
"""


class ClassifyService:
    # high urgency: 법적·금전·규제·감정 위험 (환불, 법적 위협, 긴급, GDPR 등)
    HIGH_KEYWORDS = {
        "urgent", "lawsuit", "refund", "gdpr", "angry", "broken",
        "legal", "sue", "suing", "lawyer", "court", "threat", "threaten",
        "complaint", "escalat", "cancel", "chargeback",
    }
    # medium: 환불·법적 이슈
    MEDIUM_KEYWORDS = {"refund", "lawsuit", "cancel", "billing"}
    # negative sentiment
    NEGATIVE_KEYWORDS = {"angry", "broken", "frustrated", "unhappy", "complaint", "terrible", "worst"}
    # requires_action: 조치 필요 (위험 키워드)
    ACTION_KEYWORDS = {
        "refund", "lawsuit", "urgent", "gdpr", "broken", "angry",
        "legal", "sue", "threat", "complaint", "escalat", "cancel",
    }

    @classmethod
    def _normalize(cls, text: str) -> str:
        if not text:
            return ""
        return text.lower().strip()

    @classmethod
    def classify(cls, message: str, subject: str) -> dict:
        text = cls._normalize(message) + " " + cls._normalize(subject)

        # Urgency: high > medium > low
        urgency = "low"
        if any(k in text for k in cls.HIGH_KEYWORDS):
            urgency = "high"
        elif any(k in text for k in cls.MEDIUM_KEYWORDS):
            urgency = "medium"

        # Sentiment
        sentiment = "neutral"
        if any(k in text for k in cls.NEGATIVE_KEYWORDS):
            sentiment = "negative"
        elif any(w in text for w in ("thank", "happy", "great", "resolved")):
            sentiment = "positive"

        # Requires action: 위험 키워드 있으면 true
        requires_action = any(k in text for k in cls.ACTION_KEYWORDS)

        return {
            "urgency": urgency,
            "sentiment": sentiment,
            "requires_action": requires_action,
        }
