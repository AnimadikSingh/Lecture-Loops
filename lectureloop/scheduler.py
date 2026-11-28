"""Adaptive spaced-repetition policy, isolated from transport code."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any

from .models import TopicPerformance


def review_delay(topic: TopicPerformance) -> timedelta:
    """Return the next interval from mastery bands with SM-2 streak scaling for long-term retention."""
    mastery = topic.accuracy
    if mastery < 0.60:
        return timedelta(days=1)
    if mastery < 0.85:
        return timedelta(days=3)
    if topic.streak >= 3:
        scaled = min(30, round(7 * (topic.ease_factor / 2.5) * (1 + 0.25 * (topic.streak - 2))))
        return timedelta(days=max(7, scaled))
    return timedelta(days=7)


def next_ease_factor(current_ease: float, correct: bool, score: float | None = None) -> float:
    """Adjust SM-2 ease factor based on answer correctness and quality score (0..1)."""
    q = (score * 5.0) if score is not None else (4.5 if correct else 1.5)
    updated = current_ease + (0.1 - (5.0 - q) * (0.08 + (5.0 - q) * 0.02))
    return round(max(1.3, min(3.0, updated)), 2)


def next_review_at(topic: TopicPerformance, now: datetime | None = None) -> datetime:
    if now is None:
        now = datetime.now(timezone.utc)
    if now.tzinfo is None:
        raise ValueError("now must be timezone-aware")
    return now + review_delay(topic)


def mastery_label(topic: TopicPerformance) -> str:
    if topic.accuracy < 0.60:
        return "high"
    if topic.accuracy < 0.85:
        return "medium"
    return "low"


def progress_bar(accuracy: float, width: int = 10) -> str:
    filled = max(0, min(width, round(accuracy * width)))
    return "█" * filled + "░" * (width - filled)


def rank_weak_topics(topics: dict[str, dict[str, Any]], limit: int = 5) -> list[tuple[str, TopicPerformance]]:
    """Return topics sorted by urgency: lowest accuracy first, then fewest attempts."""
    parsed: list[tuple[str, TopicPerformance]] = []
    for topic_id, raw in topics.items():
        parsed.append((topic_id, TopicPerformance.from_dict(raw)))
    parsed.sort(key=lambda item: (item[1].accuracy, item[1].attempts, item[1].title.lower()))
    return parsed[:limit]

