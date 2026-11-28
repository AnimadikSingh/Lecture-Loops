"""Agent entry points for content ingestion, reminders, and Telegram feedback."""

from __future__ import annotations

import json
import os
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from .content import (
    answer_student_doubt,
    assess_answer,
    extract_source_smart,
    generate_materials,
    generate_remedial_question,
)
from .materials import infer_category, pick_next_question, read_catalog, read_material, sync_student_topics, update_catalog
from .models import TopicPerformance
from .scheduler import mastery_label, next_ease_factor, next_review_at, progress_bar, rank_weak_topics
from .store import due_revisions, find_student, read_json, write_json
from .telegram import TelegramClient


def ingest(source_path: Path, course_id: str, output_path: Path, store_path: Path | None = None) -> dict[str, Any]:
    if not course_id.replace("-", "").replace("_", "").isalnum():
        raise ValueError("course_id may contain only letters, numbers, hyphens, and underscores")
    materials = generate_materials(extract_source_smart(source_path), course_id)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(json.dumps(materials, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    update_catalog(output_path.parent, course_id, materials)
    if store_path:
        sync_student_topics(store_path, course_id, materials, datetime.now(timezone.utc))
    return materials


def _select_question_for_topic(
    materials_dir: Path, topic_key: str, raw_topic: dict[str, Any]
) -> dict[str, str]:
    """Pick next quiz question, or generate a remedial question when student repeatedly struggles."""
    misconceptions = raw_topic.get("misconceptions") or []
    attempts = int(raw_topic.get("attempts", 0))
    streak = int(raw_topic.get("streak", 0))
    if misconceptions and streak == 0 and attempts >= 2 and os.getenv("GEMINI_API_KEY") and ":" in topic_key:
        course_id, topic_id = topic_key.split(":", 1)
        try:
            material = read_material(materials_dir, course_id)
            topic_meta = next((t for t in material.get("topics", []) if t.get("id") == topic_id), None)
            if topic_meta:
                return generate_remedial_question(str(topic_meta["title"]), str(topic_meta["notes"]), list(misconceptions))
        except Exception:
            pass
    return pick_next_question(materials_dir, topic_key, raw_topic)


def dispatch_reminders(
    store_path: Path, token: str, now: datetime | None = None, materials_dir: Path = Path("materials")
) -> int:
    now = now or datetime.now(timezone.utc)
    data = read_json(store_path)
    telegram = TelegramClient(token)
    student_index = {str(s["student_id"]): s for s in data["students"]}
    delivered = 0
    # One focused prompt at a time is less noisy and guarantees that a free-text
    # response can be associated with a single topic.
    candidates: dict[str, Any] = {}
    for revision in due_revisions(data, now):
        current = candidates.get(revision.student_id)
        if current is None or revision.topic.accuracy < current.topic.accuracy or (
            revision.topic.accuracy == current.topic.accuracy and revision.due_at < current.due_at
        ):
            candidates[revision.student_id] = revision
    for revision in candidates.values():
        student = student_index[revision.student_id]
        if student.get("active_revision"):
            continue
        raw_topic = student["topics"][revision.topic_id]
        chosen = _select_question_for_topic(materials_dir, revision.topic_id, raw_topic)
        raw_topic["last_question"] = chosen["question"]
        raw_topic["last_answer"] = chosen["answer"]
        raw_topic["last_hint"] = chosen.get("hint", "")
        telegram.send_revision(
            str(student["telegram_chat_id"]),
            revision.topic.title,
            chosen["question"],
            mastery_label(revision.topic),
        )
        student["active_revision"] = revision.topic_id
        student["active_revision_at"] = now.isoformat()
        student.pop("active_revision_nudged", None)
        # Reserve the next review before this state is persisted so this topic is not resent next run.
        raw_topic["next_review_at"] = next_review_at(revision.topic, now).isoformat()
        delivered += 1
    if delivered:
        write_json(store_path, data)
    return delivered


def update_topic_after_attempt(
    raw_topic: dict[str, Any],
    correct: bool,
    now: datetime,
    score: float | None = None,
    misconception: str | None = None,
) -> TopicPerformance:
    """Record one answer and immediately calculate a revision date from the new mastery."""
    raw_topic["attempts"] = int(raw_topic.get("attempts", 0)) + 1
    raw_topic["correct"] = int(raw_topic.get("correct", 0)) + int(correct)
    raw_topic["streak"] = (int(raw_topic.get("streak", 0)) + 1) if correct else 0
    raw_topic["ease_factor"] = next_ease_factor(float(raw_topic.get("ease_factor", 2.5)), correct, score)
    raw_topic["last_reviewed_at"] = now.isoformat()
    if misconception and misconception.strip() and not correct:
        history = list(raw_topic.get("misconceptions", []))
        history.append(misconception.strip())
        raw_topic["misconceptions"] = history[-5:]
    topic = TopicPerformance.from_dict(raw_topic)
    raw_topic["next_review_at"] = next_review_at(topic, now).isoformat()
    return topic


def _register_or_get_student(
    data: dict[str, Any], chat: dict[str, Any], materials_dir: Path, now: datetime
) -> tuple[dict[str, Any], bool]:
    """Auto-onboard any new Telegram user and enroll them in all available courses."""
    chat_id = str(chat.get("id", ""))
    existing = find_student(data, chat_id)
    if existing is not None:
        return existing, False
    username = str(chat.get("username") or chat.get("first_name") or f"tg-{chat_id}")
    student: dict[str, Any] = {
        "student_id": f"tg-{chat_id}",
        "name": username,
        "telegram_chat_id": chat_id,
        "timezone": "UTC",
        "courses": [],
        "topics": {},
    }
    for entry in read_catalog(materials_dir):
        cid = str(entry["id"])
        student["courses"].append(cid)
        try:
            material = read_material(materials_dir, cid)
        except ValueError:
            continue
        quiz_by_topic = {q["topic_id"]: q for q in material.get("quiz", [])}
        for item in material.get("topics", []):
            tkey = f"{cid}:{item['id']}"
            quiz = quiz_by_topic.get(item["id"], {})
            student["topics"][tkey] = {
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
    data.setdefault("students", []).append(student)
    return student, True


def _format_digest(student: dict[str, Any]) -> str:
    weak = rank_weak_topics(student.get("topics", {}), limit=3)
    total = len(student.get("topics", {}))
    avg = 0 if total == 0 else round(sum(TopicPerformance.from_dict(t).accuracy for t in student["topics"].values()) * 100 / total)
    lines = [f"📚 Autonomous Study Digest — {total} topics | Avg mastery: {avg}%"]
    if weak:
        lines.append("\nTop focus areas:")
        for _, perf in weak:
            lines.append(f"• {perf.title} ({round(perf.accuracy * 100)}%)")
    lines.append("\nReply to any question or run /weak to practice your lowest-mastery topic.")
    return "\n".join(lines)


def _sync_materials_to_github(materials_dir: Path, course_id: str) -> None:
    """Optionally push newly ingested Telegram materials to GitHub so GitHub Pages stays in sync."""
    token = os.getenv("GITHUB_TOKEN", "").strip()
    repo = os.getenv("GITHUB_REPO", "AnimadikSingh/Lecture-Loops").strip()
    if not token or not repo:
        return
    import base64
    import urllib.request

    headers = {
        "Authorization": f"Bearer {token}",
        "Accept": "application/vnd.github+json",
        "Content-Type": "application/json",
        "User-Agent": "LectureLoop-Agent",
    }
    for rel in (f"materials/{course_id}.json", "materials/index.json"):
        local_file = materials_dir / Path(rel).name
        if not local_file.exists():
            continue
        url = f"https://api.github.com/repos/{repo}/contents/{rel}"
        sha: str | None = None
        try:
            req = urllib.request.Request(url, headers=headers, method="GET")
            with urllib.request.urlopen(req, timeout=15) as resp:
                sha = json.loads(resp.read().decode("utf-8")).get("sha")
        except Exception:
            sha = None
        payload: dict[str, Any] = {
            "message": f"docs: sync {course_id} from Telegram autonomous bot",
            "content": base64.b64encode(local_file.read_bytes()).decode("ascii"),
        }
        if sha:
            payload["sha"] = sha
        req_put = urllib.request.Request(
            url, data=json.dumps(payload).encode("utf-8"), headers=headers, method="PUT"
        )
        try:
            with urllib.request.urlopen(req_put, timeout=20):
                pass
        except Exception as exc:
            print(f"[github-sync warning] {rel}: {exc}")


def _handle_uploaded_lecture(
    data: dict[str, Any],
    telegram: TelegramClient,
    message: dict[str, Any],
    materials_dir: Path,
    lectures_dir: Path,
    now: datetime,
) -> bool:
    """Download a PDF/transcript/audio/video sent on Telegram and ingest it autonomously."""
    import re
    from .content import SUPPORTED_EXTENSIONS

    chat_id = message["chat"]["id"]
    attachment = message.get("document") or message.get("audio") or message.get("voice") or message.get("video")
    if not attachment:
        return False
    file_id = str(attachment["file_id"])
    raw_name = str(attachment.get("file_name") or "")
    if not raw_name:
        ext = ".ogg" if message.get("voice") else (".mp4" if message.get("video") else ".mp3")
        raw_name = f"telegram-lecture-{now.strftime('%Y%m%d-%H%M%S')}{ext}"
    suffix = Path(raw_name).suffix.lower()
    if suffix not in SUPPORTED_EXTENSIONS:
        telegram.send_message(chat_id, f"Unsupported file '{suffix}'. Send a .pdf, .txt, .md, .mp3, .wav, .m4a, .ogg, or .mp4.")
        return True

    status_msg_id = telegram.send_message(
        chat_id,
        f"⏳ Downloading '{raw_name}'…",
    )
    try:
        saved_path = telegram.download_file(file_id, lectures_dir, raw_name)
        extracted = extract_source_smart(saved_path)
        page_info = f" ({extracted.page_count} pages)" if extracted.page_count else ""
        total_chunks = max(1, len(extracted.chunks))
        telegram.edit_message(
            chat_id,
            status_msg_id,
            f"📄 Extracted '{raw_name}'{page_info} into {total_chunks} section(s).\n[░░░░░░░░░░] 0% — Starting Gemini AI…",
        )

        def on_progress(done: int, total: int, label: str) -> None:
            pct = round((done / max(1, total)) * 100)
            bar = progress_bar(done / max(1, total), width=10)
            telegram.edit_message(
                chat_id,
                status_msg_id,
                f"⚙️ Ingesting '{raw_name}'{page_info}\n[{bar}] {pct}% — {label}",
            )

        stem = saved_path.stem.lower().replace("_", "-")
        course_id = re.sub(r"[^a-z0-9-]+", "-", stem).strip("-") or "telegram-lecture"
        materials = generate_materials(extracted, course_id, progress_cb=on_progress)
    except Exception as exc:
        telegram.edit_message(chat_id, status_msg_id, f"❌ Failed to process '{raw_name}': {exc}")
        return True
    materials_dir.mkdir(parents=True, exist_ok=True)
    (materials_dir / f"{course_id}.json").write_text(json.dumps(materials, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    update_catalog(materials_dir, course_id, materials)
    _sync_materials_to_github(materials_dir, course_id)

    quiz_by_topic = {item["topic_id"]: item for item in materials.get("quiz", [])}
    for st in data.get("students", []):
        st.setdefault("courses", [])
        if course_id not in st["courses"]:
            st["courses"].append(course_id)
        topics = st.setdefault("topics", {})
        for item in materials.get("topics", []):
            tkey = f"{course_id}:{item['id']}"
            quiz = quiz_by_topic.get(item["id"], {})
            if tkey not in topics:
                topics[tkey] = {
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
    telegram.send_message(
        chat_id,
        f"✅ Ingested '{materials['title']}'!\n"
        f"• {len(materials['topics'])} topics\n"
        f"• {len(materials['flashcards'])} flashcards\n"
        f"• {len(materials['quiz'])} quiz questions\n\n"
        "Tap below to start studying right now:",
        reply_markup={
            "inline_keyboard": [[
                {"text": "📖 Read Notes", "callback_data": f"nav|notes|{course_id}"},
                {"text": "🃏 Flashcards", "callback_data": f"nav|cards|{course_id}"},
                {"text": "⚡ Start Quiz", "callback_data": f"nav|quiz|{course_id}"},
            ]]
        },
    )
    return True


def run_autonomous_tick(
    store_path: Path,
    token: str,
    materials_dir: Path = Path("materials"),
    now: datetime | None = None,
) -> dict[str, int]:
    """Autonomous scheduler tick: escalate stale questions, dispatch due reminders, and send daily digests."""
    now = now or datetime.now(timezone.utc)
    data = read_json(store_path)
    telegram = TelegramClient(token)
    nudged = 0
    digests = 0
    changed = False

    for student in data.get("students", []):
        chat_id = str(student.get("telegram_chat_id", ""))
        if not chat_id:
            continue
        active_id = student.get("active_revision")
        if active_id:
            sent_at_raw = student.get("active_revision_at")
            if sent_at_raw:
                sent_at = datetime.fromisoformat(sent_at_raw)
                if (now - sent_at).total_seconds() >= 24 * 3600 and not student.get("active_revision_nudged"):
                    topic = student.get("topics", {}).get(active_id, {})
                    hint = topic.get("last_hint") or "Think about the core definition from your notes."
                    telegram.send_message(
                        chat_id,
                        f"👋 Quick nudge on {topic.get('title', 'your active question')}!\n💡 Hint: {hint}\n\nReply with your attempt or tap /skip.",
                    )
                    student["active_revision_nudged"] = True
                    nudged += 1
                    changed = True

        today_str = now.date().isoformat()
        if student.get("last_digest_date") != today_str and now.hour >= 14 and student.get("topics"):
            telegram.send_message(chat_id, _format_digest(student))
            student["last_digest_date"] = today_str
            digests += 1
            changed = True

    if changed:
        write_json(store_path, data)
    delivered = dispatch_reminders(store_path, token, now=now, materials_dir=materials_dir)
    return {"delivered": delivered, "nudged": nudged, "digests": digests}
def _course_id(argument: str, student: dict[str, Any], materials_dir: Path) -> str:
    available = [item["id"] for item in read_catalog(materials_dir)]
    allowed = [course for course in student.get("courses", available) if course in available]
    if argument and argument in allowed:
        return argument
    if len(allowed) == 1:
        return allowed[0]
    raise ValueError("Choose a course: " + ", ".join(allowed or available))


def _send_course_list(telegram: TelegramClient, chat_id: int | str, student: dict[str, Any], materials_dir: Path) -> None:
    catalog = read_catalog(materials_dir)
    courses = [item for item in catalog if item["id"] in student.get("courses", [entry["id"] for entry in catalog])]
    if not courses:
        telegram.send_message(chat_id, "No course material is available yet. Send a lecture PDF or recording here to start!")
        return
    grouped: dict[str, list[dict[str, Any]]] = {}
    for item in courses:
        cat = infer_category(item["id"], item["title"], item.get("category"))
        grouped.setdefault(cat, []).append(item)

    lines = ["📚 Your Study Library\nTap any button below to open Notes, Flashcards, or a Quiz:"]
    keyboard: list[list[dict[str, str]]] = []
    for cat, items in sorted(grouped.items()):
        lines.append(f"\n📂 {cat.upper()} ({len(items)} module{'s' if len(items) != 1 else ''})")
        for item in items:
            lines.append(f"  • {item['title']} — {item['topic_count']} topics, {item['flashcard_count']} cards")
            short_title = item["title"][:18] + ("…" if len(item["title"]) > 18 else "")
            keyboard.append([
                {"text": f"📖 {short_title}", "callback_data": f"nav|notes|{item['id']}"},
                {"text": "🃏 Cards", "callback_data": f"nav|cards|{item['id']}"},
                {"text": "⚡ Quiz", "callback_data": f"nav|quiz|{item['id']}"},
            ])
    telegram.send_message(chat_id, "\n".join(lines), reply_markup={"inline_keyboard": keyboard})


def _format_status(student: dict[str, Any]) -> str:
    topics = student.get("topics", {})
    if not topics:
        return "No topics tracked yet. Add a lecture to get started."
    lines = ["Your LectureLoop Mastery Profile"]
    for topic_id, topic in topics.items():
        perf = TopicPerformance.from_dict(topic)
        pct = round(perf.accuracy * 100)
        bar = progress_bar(perf.accuracy)
        streak_txt = f" 🔥{perf.streak}" if perf.streak >= 2 else ""
        lines.append(f"- {perf.title}: {bar} {pct}% ({mastery_label(perf)} priority{streak_txt})")
    return "\n".join(lines)


def _send_weak_drill(telegram: TelegramClient, chat_id: int | str, student: dict[str, Any], materials_dir: Path) -> None:
    ranked = rank_weak_topics(student.get("topics", {}), limit=1)
    if not ranked:
        telegram.send_message(chat_id, "No topics available to drill yet.")
        return
    topic_key, perf = ranked[0]
    raw_topic = student["topics"][topic_key]
    chosen = _select_question_for_topic(materials_dir, topic_key, raw_topic)
    raw_topic["last_question"] = chosen["question"]
    raw_topic["last_answer"] = chosen["answer"]
    raw_topic["last_hint"] = chosen.get("hint", "")
    student["active_revision"] = topic_key
    telegram.send_quiz_prompt(chat_id, f"{perf.title} · {round(perf.accuracy * 100)}%", chosen["question"])


def _handle_action_callback(
    telegram: TelegramClient, callback: dict[str, Any], student: dict[str, Any]
) -> bool:
    parts = str(callback.get("data", "")).split("|")
    if len(parts) != 2 or parts[0] != "action":
        return False
    action = parts[1]
    chat_id = callback["message"]["chat"]["id"]
    telegram.answer_callback(str(callback["id"]))
    if action == "hint":
        topic_id = student.get("active_revision")
        topic = student.get("topics", {}).get(topic_id)
        hint = (topic or {}).get("last_hint") or "Think back to the core definition and key trade-offs from your notes."
        telegram.send_message(chat_id, f"💡 Hint: {hint}")
        return True
    if action == "skip":
        if student.pop("active_revision", None):
            telegram.send_message(chat_id, "⏭️ Skipped active question. Use /quiz or /weak whenever you're ready.")
        else:
            telegram.send_message(chat_id, "No active question to skip.")
        return True
    if action == "status":
        telegram.send_message(chat_id, _format_status(student))
        return True
    return False


def _send_course_picker(
    telegram: TelegramClient, chat_id: int | str, student: dict[str, Any], materials_dir: Path, action: str
) -> None:
    catalog = read_catalog(materials_dir)
    courses = [item for item in catalog if item["id"] in student.get("courses", [entry["id"] for entry in catalog])]
    if not courses:
        telegram.send_message(chat_id, "No courses available yet. Send a PDF or audio lecture here to get started!")
        return
    labels = {"notes": "📖 Read Notes", "cards": "🃏 Flashcards", "quiz": "⚡ Start Quiz"}
    keyboard: list[list[dict[str, str]]] = []
    for item in courses:
        cat = infer_category(item["id"], item["title"], item.get("category"))
        icon = "☕" if cat == "Java" else ("🗄️" if cat == "DBMS" else "📚")
        keyboard.append([{"text": f"{icon} {cat}: {item['title']}", "callback_data": f"nav|{action}|{item['id']}"}])
    telegram.send_message(
        chat_id,
        f"Choose a course for {labels.get(action, action)}:",
        reply_markup={"inline_keyboard": keyboard},
    )


def _format_notes_message(material: dict[str, Any]) -> str:
    sections = [f"📖 {material['title']}\n\n{material['summary']}"]
    for topic in material.get("topics", []):
        block = [f"▸ {topic['title']}\n{topic['notes']}"]
        takeaways = topic.get("key_takeaways") or []
        if takeaways:
            block.append("Key Points:\n" + "\n".join(f"• {pt}" for pt in takeaways))
        if topic.get("example"):
            block.append(f"Example:\n{topic['example']}")
        sections.append("\n".join(block))
    return "\n\n".join(sections)


def _handle_nav_callback(
    telegram: TelegramClient, callback: dict[str, Any], student: dict[str, Any], materials_dir: Path
) -> bool:
    parts = str(callback.get("data", "")).split("|")
    if len(parts) != 3 or parts[0] != "nav":
        return False
    _, action, course_id = parts
    chat_id = callback["message"]["chat"]["id"]
    telegram.answer_callback(str(callback["id"]))
    if action == "courses":
        _send_course_list(telegram, chat_id, student, materials_dir)
        return True
    if action == "weak":
        _send_weak_drill(telegram, chat_id, student, materials_dir)
        return True
    material = read_material(materials_dir, course_id)
    if action == "notes":
        telegram.send_message(chat_id, _format_notes_message(material))
        return True
    if action == "cards":
        cards = material.get("flashcards", [])
        if not cards:
            telegram.send_message(chat_id, "This course has no flashcards yet.")
        else:
            telegram.send_flashcard(chat_id, course_id, 0, cards[0], len(cards))
        return True
    if action == "quiz":
        course_topics = {k: v for k, v in student.get("topics", {}).items() if k.startswith(f"{course_id}:")}
        if not course_topics:
            telegram.send_message(chat_id, "No quiz topics prepared for this course yet.")
            return True
        topic_key, perf = rank_weak_topics(course_topics, limit=1)[0]
        raw_topic = student["topics"][topic_key]
        chosen = _select_question_for_topic(materials_dir, topic_key, raw_topic)
        raw_topic["last_question"] = chosen["question"]
        raw_topic["last_answer"] = chosen["answer"]
        raw_topic["last_hint"] = chosen.get("hint", "")
        student["active_revision"] = topic_key
        telegram.send_quiz_prompt(chat_id, perf.title, chosen["question"])
        return True
    return False


def _handle_flashcard_callback(telegram: TelegramClient, callback: dict[str, Any], student: dict[str, Any], materials_dir: Path) -> bool:
    parts = str(callback.get("data", "")).split("|")
    if len(parts) != 4 or parts[0] != "card":
        return False
    _, course_id, raw_index, action = parts
    if course_id not in student.get("courses", [course_id]):
        return False
    material = read_material(materials_dir, course_id)
    cards = material.get("flashcards", [])
    index = int(raw_index)
    if not 0 <= index < len(cards):
        return False
    telegram.answer_callback(str(callback["id"]))
    telegram.send_flashcard(callback["message"]["chat"]["id"], course_id, index, cards[index], len(cards), answer=action == "reveal")
    return True


def process_update(data: dict[str, Any], telegram: TelegramClient, update: dict[str, Any], materials_dir: Path, now: datetime) -> int:
    """Process one Telegram update; shared by scheduled polling and real-time webhooks."""
    callback = update.get("callback_query")
    if callback:
        chat_id = str(callback.get("message", {}).get("chat", {}).get("id", ""))
        student = find_student(data, chat_id)
        try:
            if not student:
                return 0
            if _handle_action_callback(telegram, callback, student):
                return 1
            if _handle_nav_callback(telegram, callback, student, materials_dir):
                return 1
            return int(_handle_flashcard_callback(telegram, callback, student, materials_dir))
        except (ValueError, KeyError):
            return 0
    message = update.get("message", {})
    chat = message.get("chat", {})
    if not chat.get("id"):
        return 0
    student, is_new = _register_or_get_student(data, chat, materials_dir, now)
    if message.get("document") or message.get("audio") or message.get("voice") or message.get("video"):
        return int(_handle_uploaded_lecture(data, telegram, message, materials_dir, Path("lectures"), now))
    raw_text = str(message.get("text", "")).strip()
    command = raw_text.split(maxsplit=1)[0].lower() if raw_text else ""
    argument = raw_text.partition(" ")[2].strip()
    if command == "/start":
        prefix = "Welcome! Your autonomous LectureLoop profile is now active.\n\n" if is_new else ""
        telegram.send_message(
            chat["id"],
            f"{prefix}LectureLoop is connected! Send any PDF, transcript, or audio/video lecture anytime to auto-generate notes, flashcards & quizzes.\n\n"
            "Tap a button below or use /courses, /notes, /flashcards, /quiz, /weak, /ask, /status, /digest:",
            reply_markup={
                "inline_keyboard": [[
                    {"text": "📚 Browse Courses", "callback_data": "nav|courses|all"},
                    {"text": "⚡ Drill Weakest", "callback_data": "nav|weak|all"},
                    {"text": "📊 Status", "callback_data": "action|status"},
                ]]
            },
        )
    elif command in {"/help", "/courses"}:
        _send_course_list(telegram, chat["id"], student, materials_dir)
    elif command == "/notes":
        if not argument:
            _send_course_picker(telegram, chat["id"], student, materials_dir, "notes")
        else:
            try:
                material = read_material(materials_dir, _course_id(argument, student, materials_dir))
                telegram.send_message(chat["id"], _format_notes_message(material))
            except ValueError:
                _send_course_picker(telegram, chat["id"], student, materials_dir, "notes")
    elif command == "/flashcards":
        if not argument:
            _send_course_picker(telegram, chat["id"], student, materials_dir, "cards")
        else:
            try:
                course_id = _course_id(argument, student, materials_dir)
                material = read_material(materials_dir, course_id)
                cards = material.get("flashcards", [])
                if not cards:
                    raise ValueError("This course has no flashcards yet.")
                telegram.send_flashcard(chat["id"], course_id, 0, cards[0], len(cards))
            except ValueError:
                _send_course_picker(telegram, chat["id"], student, materials_dir, "cards")
    elif command == "/quiz":
        if not argument:
            _send_course_picker(telegram, chat["id"], student, materials_dir, "quiz")
        else:
            try:
                course_id = _course_id(argument, student, materials_dir)
                course_topics = {
                    k: v for k, v in student.get("topics", {}).items() if k.startswith(f"{course_id}:")
                }
                if not course_topics:
                    raise ValueError("Run the material-generation workflow again to prepare this student's quiz topics.")
                topic_key, perf = rank_weak_topics(course_topics, limit=1)[0]
                raw_topic = student["topics"][topic_key]
                chosen = _select_question_for_topic(materials_dir, topic_key, raw_topic)
                raw_topic["last_question"] = chosen["question"]
                raw_topic["last_answer"] = chosen["answer"]
                raw_topic["last_hint"] = chosen.get("hint", "")
                student["active_revision"] = topic_key
                telegram.send_quiz_prompt(chat["id"], perf.title, chosen["question"])
            except ValueError:
                _send_course_picker(telegram, chat["id"], student, materials_dir, "quiz")
    elif command == "/weak":
        _send_weak_drill(telegram, chat["id"], student, materials_dir)
    elif command == "/hint":
        topic_id = student.get("active_revision")
        topic = student.get("topics", {}).get(topic_id)
        if not topic:
            telegram.send_message(chat["id"], "No active question right now. Use /quiz or /weak to start one.")
        else:
            hint = topic.get("last_hint") or "Focus on the core definition and why it matters."
            telegram.send_message(chat["id"], f"💡 Hint: {hint}")
    elif command == "/skip":
        if student.pop("active_revision", None):
            telegram.send_message(chat["id"], "⏭️ Skipped active question.")
        else:
            telegram.send_message(chat["id"], "No active question to skip.")
    elif command == "/status":
        telegram.send_message(chat["id"], _format_status(student))
    elif command == "/digest":
        weak = rank_weak_topics(student.get("topics", {}), limit=3)
        total = len(student.get("topics", {}))
        avg = 0 if total == 0 else round(sum(TopicPerformance.from_dict(t).accuracy for t in student["topics"].values()) * 100 / total)
        lines = [f"📚 Study Digest — {total} topics tracked | Avg mastery: {avg}%"]
        if weak:
            lines.append("\nTop focus areas:")
            for _, perf in weak:
                lines.append(f"• {perf.title} ({round(perf.accuracy * 100)}%)")
        lines.append("\nRun /weak to practice your lowest-mastery topic now.")
        telegram.send_message(chat["id"], "\n".join(lines))
    elif command == "/ask":
        if not argument:
            telegram.send_message(chat["id"], "Usage: /ask <your question about any lecture>")
            return 1
        catalog = read_catalog(materials_dir)
        allowed = set(student.get("courses", [c["id"] for c in catalog]))
        notes_chunks: list[str] = []
        title = "your courses"
        for item in catalog:
            if item["id"] in allowed:
                mat = read_material(materials_dir, item["id"])
                title = mat.get("title", title)
                notes_chunks.extend(f"[{t['title']}] {t['notes']}" for t in mat.get("topics", []))
        if not notes_chunks:
            telegram.send_message(chat["id"], "No lecture notes available yet to answer your question.")
            return 1
        reply = answer_student_doubt(title, "\n\n".join(notes_chunks), argument)
        telegram.send_message(chat["id"], reply)
    elif command and not command.startswith("/"):
        topic_id = student.get("active_revision")
        topic = student.get("topics", {}).get(topic_id)
        if not topic or not topic.get("last_question") or not topic.get("last_answer"):
            # Autonomous conversational fallback: answer as Socratic tutor from enrolled notes
            catalog = read_catalog(materials_dir)
            allowed = set(student.get("courses", [c["id"] for c in catalog]))
            notes_chunks: list[str] = []
            title = "your courses"
            for item in catalog:
                if item["id"] in allowed:
                    mat = read_material(materials_dir, item["id"])
                    title = mat.get("title", title)
                    notes_chunks.extend(f"[{t['title']}] {t['notes']}" for t in mat.get("topics", []))
            if notes_chunks:
                telegram.send_message(chat["id"], answer_student_doubt(title, "\n\n".join(notes_chunks), raw_text))
            else:
                telegram.send_message(chat["id"], "Send me a lecture PDF/recording or use /courses to get started!")
            return 1
        assessment = assess_answer(str(topic["last_question"]), str(topic["last_answer"]), str(message["text"]))
        updated = update_topic_after_attempt(
            topic,
            bool(assessment["correct"]),
            now,
            score=assessment.get("score"),
            misconception=assessment.get("misconception"),
        )
        student.pop("active_revision", None)
        student.pop("active_revision_at", None)
        student.pop("active_revision_nudged", None)
        result = "✅ Correct" if assessment["correct"] else "❌ Not quite"
        telegram.send_message(
            chat["id"],
            f"{result}. {assessment['feedback']}\nNext {updated.title} revision: {topic['next_review_at']}.",
        )
    else:
        return 0
    return 1


def process_updates(store_path: Path, token: str, materials_dir: Path = Path("materials"), now: datetime | None = None) -> int:
    """Poll and process pending Telegram updates for the GitHub Actions fallback."""
    now = now or datetime.now(timezone.utc)
    data = read_json(store_path)
    telegram = TelegramClient(token)
    handled = 0
    next_offset = int(data.get("telegram_offset", 0))
    for update in telegram.updates(next_offset):
        next_offset = max(next_offset, int(update["update_id"]) + 1)
        handled += process_update(data, telegram, update, materials_dir, now)
    data["telegram_offset"] = next_offset
    write_json(store_path, data)
    return handled


def _start_health_server_if_port_set(materials_dir: Path = Path("materials")) -> None:
    """Bind $PORT with /health plus live dashboard & materials serving for Render/Railway/Fly.io."""
    port_raw = os.getenv("PORT", "").strip()
    if not port_raw:
        return
    import mimetypes
    import threading
    from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

    dashboard_dir = Path("dashboard").resolve()
    mat_dir = materials_dir.resolve()

    class HealthHandler(BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            clean_path = self.path.split("?", 1)[0].lstrip("/")
            if clean_path == "health":
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.end_headers()
                self.wfile.write(b'{"status":"ok","mode":"autonomous"}')
                return

            if clean_path.startswith("materials/"):
                target = (mat_dir / clean_path.removeprefix("materials/")).resolve()
                root = mat_dir
            else:
                rel = "index.html" if not clean_path else clean_path
                target = (dashboard_dir / rel).resolve()
                root = dashboard_dir

            if target.is_relative_to(root) and target.is_file():
                ctype, _ = mimetypes.guess_type(str(target))
                self.send_response(200)
                self.send_header("Content-Type", ctype or "application/octet-stream")
                self.send_header("Cache-Control", "no-cache")
                self.end_headers()
                self.wfile.write(target.read_bytes())
                return

            self.send_response(404)
            self.end_headers()

        def log_message(self, format: str, *args: Any) -> None:
            return

    server = ThreadingHTTPServer(("0.0.0.0", int(port_raw)), HealthHandler)
    threading.Thread(target=server.serve_forever, daemon=True).start()


def run_autonomous_loop(
    store_path: Path,
    token: str,
    materials_dir: Path = Path("materials"),
    poll_timeout: int = 25,
    tick_interval_seconds: int = 60,
) -> None:
    """Always-on autonomous Telegram agent using long-polling + proactive spaced-repetition ticks."""
    import time

    _start_health_server_if_port_set(materials_dir)
    telegram = TelegramClient(token)
    try:
        telegram.delete_webhook()
    except Exception as exc:
        print(f"[autonomous-loop webhook cleanup warning] {exc}")

    in_memory_offset = int(read_json(store_path).get("telegram_offset", 0))
    # Drain stale backlog on fresh container startup so old /start messages are never replayed.
    try:
        stale = telegram.updates(-1, timeout=0)
        if stale:
            latest = stale[-1]
            msg_date = int((latest.get("message") or {}).get("date", 0))
            if msg_date and (datetime.now(timezone.utc).timestamp() - msg_date) > 60:
                in_memory_offset = max(in_memory_offset, int(latest["update_id"]) + 1)
                telegram.updates(in_memory_offset, timeout=0)
    except Exception as exc:
        print(f"[autonomous-loop startup drain warning] {exc}")

    seen_update_ids: set[int] = set()
    last_tick = 0.0
    print("LectureLoop autonomous agent started. Listening for Telegram updates and running spaced-repetition ticks...")
    while True:
        try:
            now = datetime.now(timezone.utc)
            updates = telegram.updates(in_memory_offset, timeout=poll_timeout)
            if updates:
                in_memory_offset = max([in_memory_offset, *(int(u["update_id"]) + 1 for u in updates)])
                data = read_json(store_path)
                data["telegram_offset"] = in_memory_offset
                write_json(store_path, data)
                for update in updates:
                    uid = int(update["update_id"])
                    if uid in seen_update_ids:
                        continue
                    seen_update_ids.add(uid)
                    try:
                        process_update(data, telegram, update, materials_dir, now)
                    except Exception as exc:
                        print(f"[autonomous-loop update error] {exc}")
                data["telegram_offset"] = in_memory_offset
                write_json(store_path, data)
            if time.monotonic() - last_tick >= tick_interval_seconds:
                run_autonomous_tick(store_path, token, materials_dir=materials_dir, now=datetime.now(timezone.utc))
                last_tick = time.monotonic()
        except KeyboardInterrupt:
            print("LectureLoop autonomous agent stopped.")
            break
        except Exception as exc:
            print(f"[autonomous-loop warning] {exc}")
            time.sleep(5)

