import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

from lectureloop import agent
from lectureloop.cli import slugify_course_id
from lectureloop.content import extract_source_smart
from lectureloop.materials import pick_next_question
from lectureloop.models import TopicPerformance
from lectureloop.scheduler import progress_bar, rank_weak_topics, review_delay


class FakeTelegram:
    def __init__(self) -> None:
        self.messages: list[tuple[str, str]] = []
        self.markups: list[dict | None] = []
        self.quizzes: list[tuple[str, str, str]] = []
        self.revisions: list[tuple[str, str, str, str]] = []
        self.callbacks: list[str] = []

    def send_message(self, chat_id, text: str, reply_markup=None) -> int:
        self.messages.append((str(chat_id), text))
        self.markups.append(reply_markup)
        return len(self.messages)

    def send_quiz_prompt(self, chat_id, topic_title: str, question: str) -> None:
        self.quizzes.append((str(chat_id), topic_title, question))

    def send_revision(self, chat_id: str, topic_title: str, question: str, urgency: str) -> None:
        self.revisions.append((str(chat_id), topic_title, question, urgency))

    def answer_callback(self, callback_id: str) -> None:
        self.callbacks.append(callback_id)


def test_extract_source_smart_supports_media_and_text(tmp_path):
    txt = tmp_path / "notes.txt"
    txt.write_text("Database normalization reduces redundancy across relational tables.", encoding="utf-8")
    res_txt = extract_source_smart(txt)
    assert res_txt.text is not None and "normalization" in res_txt.text

    audio = tmp_path / "lecture1.mp3"
    audio.write_bytes(b"ID3dummy-audio-bytes")
    res_audio = extract_source_smart(audio)
    assert res_audio.media_path == audio
    assert res_audio.mime_type == "audio/mpeg"


def test_sm2_streak_scaling_and_misconception_tracking():
    topic = TopicPerformance("Normalization", attempts=10, correct=9, streak=4, ease_factor=2.6)
    assert review_delay(topic) >= timedelta(days=7)

    raw = {"title": "Normalization", "attempts": 2, "correct": 1, "streak": 2, "ease_factor": 2.5}
    now = datetime(2026, 11, 28, 12, 0, tzinfo=timezone.utc)
    agent.update_topic_after_attempt(raw, False, now, score=0.2, misconception="Confused 2NF with 3NF")
    assert raw["streak"] == 0
    assert raw["ease_factor"] < 2.5
    assert raw["misconceptions"] == ["Confused 2NF with 3NF"]


def test_question_rotation_cycles_through_topic_quiz(tmp_path):
    materials_dir = tmp_path / "materials"
    materials_dir.mkdir()
    (materials_dir / "dbms.json").write_text(
        json.dumps(
            {
                "title": "DBMS",
                "summary": "Summary",
                "topics": [{"id": "nf", "title": "Normal Forms", "notes": "Notes"}],
                "flashcards": [],
                "quiz": [
                    {"topic_id": "nf", "question": "Q1?", "answer": "A1", "hint": "H1"},
                    {"topic_id": "nf", "question": "Q2?", "answer": "A2", "hint": "H2"},
                ],
            }
        ),
        encoding="utf-8",
    )
    raw_topic = {"title": "Normal Forms", "question_cursor": 0}
    first = pick_next_question(materials_dir, "dbms:nf", raw_topic)
    second = pick_next_question(materials_dir, "dbms:nf", raw_topic)
    third = pick_next_question(materials_dir, "dbms:nf", raw_topic)
    assert [first["question"], second["question"], third["question"]] == ["Q1?", "Q2?", "Q1?"]


def test_telegram_commands_weak_hint_skip_digest_and_ask(tmp_path, monkeypatch):
    materials_dir = tmp_path / "materials"
    materials_dir.mkdir()
    (materials_dir / "index.json").write_text(
        json.dumps({"courses": [{"id": "dbms", "title": "DBMS", "file": "dbms.json", "topic_count": 1, "flashcard_count": 0, "quiz_count": 1}]}),
        encoding="utf-8",
    )
    (materials_dir / "dbms.json").write_text(
        json.dumps(
            {
                "title": "DBMS",
                "summary": "Database systems",
                "topics": [{"id": "joins", "title": "SQL Joins", "notes": "Inner joins match keys."}],
                "flashcards": [],
                "quiz": [{"topic_id": "joins", "question": "What does INNER JOIN return?", "answer": "Matching rows.", "hint": "Think intersection."}],
            }
        ),
        encoding="utf-8",
    )
    data = {
        "students": [
            {
                "student_id": "s1",
                "telegram_chat_id": "42",
                "courses": ["dbms"],
                "topics": {
                    "dbms:joins": {
                        "title": "SQL Joins",
                        "attempts": 4,
                        "correct": 1,
                        "streak": 0,
                        "next_review_at": "2026-11-28T00:00:00+00:00",
                    }
                },
            }
        ]
    }
    tg = FakeTelegram()
    now = datetime(2026, 11, 28, 12, 0, tzinfo=timezone.utc)

    assert agent.process_update(data, tg, {"message": {"chat": {"id": 42}, "text": "/weak"}}, materials_dir, now) == 1
    assert data["students"][0]["active_revision"] == "dbms:joins"
    assert len(tg.quizzes) == 1

    assert agent.process_update(data, tg, {"callback_query": {"id": "cb1", "data": "action|hint", "message": {"chat": {"id": 42}}}}, materials_dir, now) == 1
    assert "Think intersection." in tg.messages[-1][1]

    assert agent.process_update(data, tg, {"callback_query": {"id": "cb2", "data": "action|skip", "message": {"chat": {"id": 42}}}}, materials_dir, now) == 1
    assert "active_revision" not in data["students"][0]

    assert agent.process_update(data, tg, {"message": {"chat": {"id": 42}, "text": "/digest"}}, materials_dir, now) == 1
    assert "Study Digest" in tg.messages[-1][1]

    monkeypatch.setattr(agent, "answer_student_doubt", lambda title, notes, q: f"Tutor answer for: {q}")
    assert agent.process_update(data, tg, {"message": {"chat": {"id": 42}, "text": "/ask What is a join?"}}, materials_dir, now) == 1
    assert "Tutor answer for: What is a join?" in tg.messages[-1][1]


def test_progress_bar_rank_and_slugify():
    assert progress_bar(0.5, width=10) == "█████░░░░░"
    ranked = rank_weak_topics({"a": {"title": "Strong", "attempts": 5, "correct": 5}, "b": {"title": "Weak", "attempts": 5, "correct": 1}}, limit=1)
    assert ranked[0][0] == "b"
    assert slugify_course_id(Path("lectures/Java_Continuation_Part_2.pdf")) == "java-continuation-part-2"


def test_autonomous_self_onboarding_and_conversational_fallback(tmp_path, monkeypatch):
    materials_dir = tmp_path / "materials"
    materials_dir.mkdir()
    (materials_dir / "index.json").write_text(
        json.dumps({"courses": [{"id": "os", "title": "OS", "file": "os.json", "topic_count": 1, "flashcard_count": 0, "quiz_count": 1}]}),
        encoding="utf-8",
    )
    (materials_dir / "os.json").write_text(
        json.dumps(
            {
                "title": "Operating Systems",
                "summary": "Processes and threads",
                "topics": [{"id": "threads", "title": "Threads", "notes": "Threads share process memory."}],
                "flashcards": [],
                "quiz": [{"topic_id": "threads", "question": "What do threads share?", "answer": "Process memory."}],
            }
        ),
        encoding="utf-8",
    )
    data = {"students": []}
    tg = FakeTelegram()
    now = datetime(2026, 11, 28, 12, 0, tzinfo=timezone.utc)

    # Brand new user sends /start -> auto-enrolled
    assert agent.process_update(data, tg, {"message": {"chat": {"id": 999, "username": "alex"}, "text": "/start"}}, materials_dir, now) == 1
    assert len(data["students"]) == 1
    assert data["students"][0]["courses"] == ["os"]
    assert "os:threads" in data["students"][0]["topics"]

    # Free-text question with no active_revision -> conversational Socratic tutor
    monkeypatch.setattr(agent, "answer_student_doubt", lambda title, notes, q: f"Socratic: {q}")
    assert agent.process_update(data, tg, {"message": {"chat": {"id": 999}, "text": "Why do threads share memory?"}}, materials_dir, now) == 1
    assert "Socratic: Why do threads share memory?" in tg.messages[-1][1]

    # /flashcards with no arg shows interactive course picker buttons
    assert agent.process_update(data, tg, {"message": {"chat": {"id": 999}, "text": "/flashcards"}}, materials_dir, now) == 1
    assert tg.markups[-1] is not None
    assert tg.markups[-1]["inline_keyboard"][0][0]["callback_data"] == "nav|cards|os"


def test_autonomous_tick_nudges_stale_and_sends_daily_digest(tmp_path, monkeypatch):
    store = tmp_path / "students.json"
    now = datetime(2026, 11, 28, 15, 0, tzinfo=timezone.utc)
    stale_time = (now - timedelta(hours=25)).isoformat()
    store.write_text(
        json.dumps(
            {
                "students": [
                    {
                        "student_id": "s1",
                        "telegram_chat_id": "77",
                        "active_revision": "dbms:nf",
                        "active_revision_at": stale_time,
                        "topics": {
                            "dbms:nf": {
                                "title": "Normal Forms",
                                "attempts": 2,
                                "correct": 0,
                                "last_hint": "Check transitive dependencies.",
                                "next_review_at": (now + timedelta(days=1)).isoformat(),
                            }
                        },
                    }
                ]
            }
        ),
        encoding="utf-8",
    )
    sent: list[tuple[str, str]] = []

    class StubClient:
        def __init__(self, token: str) -> None:
            pass

        def send_message(self, chat_id, text: str) -> None:
            sent.append((str(chat_id), text))

    monkeypatch.setattr(agent, "TelegramClient", StubClient)
    result = agent.run_autonomous_tick(store, "fake-token", materials_dir=tmp_path, now=now)
    assert result["nudged"] == 1
    assert result["digests"] == 1
    assert any("Check transitive dependencies." in m[1] for m in sent)
    assert any("Autonomous Study Digest" in m[1] for m in sent)
