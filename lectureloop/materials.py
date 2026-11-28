"""Course catalog and per-student topic synchronization."""

from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path
from typing import Any

from .store import read_json, write_json


def material_path(materials_dir: Path, course_id: str) -> Path:
    if not course_id.replace("-", "").replace("_", "").isalnum():
        raise ValueError("course_id may contain only letters, numbers, hyphens, and underscores")
    return materials_dir / f"{course_id}.json"


def read_material(materials_dir: Path, course_id: str) -> dict[str, Any]:
    path = material_path(materials_dir, course_id)
    if not path.exists():
        raise ValueError(f"No generated material exists for '{course_id}'")
    return json.loads(path.read_text(encoding="utf-8"))


def read_catalog(materials_dir: Path) -> list[dict[str, Any]]:
    index_path = materials_dir / "index.json"
    if not index_path.exists():
        return []
    courses = json.loads(index_path.read_text(encoding="utf-8")).get("courses", [])
    return courses if isinstance(courses, list) else []


def infer_category(course_id: str, title: str, explicit: str | None = None) -> str:
    if explicit and explicit.strip():
        return explicit.strip()
    hay = f"{course_id} {title}".lower()
    if "java" in hay:
        return "Java"
    if any(k in hay for k in ("dbms", "database", "sql", "normal")):
        return "DBMS"
    if any(k in hay for k in ("os", "operating", "process", "thread")):
        return "Operating Systems"
    if "python" in hay:
        return "Python"
    return "General"


def update_catalog(materials_dir: Path, course_id: str, materials: dict[str, Any]) -> None:
    index_path = materials_dir / "index.json"
    catalog = {item["id"]: item for item in read_catalog(materials_dir) if isinstance(item, dict) and "id" in item}
    catalog[course_id] = {
        "id": course_id,
        "title": str(materials["title"]),
        "category": infer_category(course_id, str(materials["title"]), materials.get("category")),
        "file": f"{course_id}.json",
        "topic_count": len(materials.get("topics", [])),
        "flashcard_count": len(materials.get("flashcards", [])),
        "quiz_count": len(materials.get("quiz", [])),
    }
    index_path.write_text(json.dumps({"courses": sorted(catalog.values(), key=lambda item: item["title"].lower())}, indent=2) + "\n", encoding="utf-8")


def sync_student_topics(store_path: Path, course_id: str, materials: dict[str, Any], now: datetime) -> int:
    """Make every generated topic immediately available to every configured student."""
    data = read_json(store_path)
    quiz_by_topic = {item["topic_id"]: item for item in materials.get("quiz", [])}
    created = 0
    for student in data["students"]:
        student.setdefault("courses", [])
        if course_id not in student["courses"]:
            student["courses"].append(course_id)
        topics = student.setdefault("topics", {})
        for item in materials.get("topics", []):
            topic_key = f"{course_id}:{item['id']}"
            quiz = quiz_by_topic.get(item["id"], {})
            if topic_key not in topics:
                topics[topic_key] = {
                    "title": item["title"],
                    "attempts": 0,
                    "correct": 0,
                    "streak": 0,
                    "ease_factor": 2.5,
                    "difficulty": str(item.get("difficulty", "medium")).lower(),
                    "next_review_at": now.isoformat(),
                    "last_question": quiz.get("question", f"Explain {item['title']} in your own words."),
                    "last_answer": quiz.get("answer", item["notes"]),
                    "last_hint": quiz.get("hint", ""),
                    "question_cursor": 0,
                }
                created += 1
    write_json(store_path, data)
    return created


def pick_next_question(materials_dir: Path, topic_key: str, raw_topic: dict[str, Any]) -> dict[str, str]:
    """Rotate through quiz questions for a topic instead of repeating the first question forever."""
    if ":" not in topic_key:
        return {
            "question": str(raw_topic.get("last_question", f"Explain {raw_topic.get('title', 'this topic')} in your own words.")),
            "answer": str(raw_topic.get("last_answer", "")),
            "hint": str(raw_topic.get("last_hint", "")),
        }
    course_id, topic_id = topic_key.split(":", 1)
    try:
        material = read_material(materials_dir, course_id)
    except ValueError:
        return {
            "question": str(raw_topic.get("last_question", f"Explain {raw_topic.get('title', 'this topic')} in your own words.")),
            "answer": str(raw_topic.get("last_answer", "")),
            "hint": str(raw_topic.get("last_hint", "")),
        }
    topic_questions = [q for q in material.get("quiz", []) if q.get("topic_id") == topic_id]
    if not topic_questions:
        topic_questions = material.get("quiz", [])
    if not topic_questions:
        return {
            "question": str(raw_topic.get("last_question", f"Explain {raw_topic.get('title', 'this topic')} in your own words.")),
            "answer": str(raw_topic.get("last_answer", "")),
            "hint": str(raw_topic.get("last_hint", "")),
        }
    cursor = int(raw_topic.get("question_cursor", 0)) % len(topic_questions)
    chosen = topic_questions[cursor]
    raw_topic["question_cursor"] = (cursor + 1) % len(topic_questions)
    return {
        "question": str(chosen["question"]),
        "answer": str(chosen["answer"]),
        "hint": str(chosen.get("hint", "")),
    }
