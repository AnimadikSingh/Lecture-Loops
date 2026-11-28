# LectureLoop — Complete System & Architecture Guide

## 1. What is LectureLoop?
**LectureLoop** is an autonomous AI-powered study companion built to solve a common student problem: students receive large lecture PDFs, slide decks, transcripts, and recordings, but they don't know **what** to revise, **when** to revise it, or **which topics** they keep getting wrong.

Instead of just generating static notes and stopping, LectureLoop runs a **continuous adaptive learning loop**:
1. **Ingest** any lecture (`.pdf`, `.txt`, `.md`, or audio/video recording `.mp3`, `.wav`, `.m4a`, `.mp4`).
2. **Generate** structured, textbook-quality notes, key takeaways, concrete examples, visual concept flow diagrams, flashcards, and practice quizzes using **Google Gemini AI**.
3. **Study & Practice** on the interactive **Web Dashboard** or directly inside the **Telegram Bot**.
4. **Evaluate & Adapt**: Every quiz answer is graded by Gemini AI, which tracks topic-by-topic accuracy, streaks, and misconceptions.
5. **Schedule & Remind**: Using an **SM-2 + Mastery Band Spaced-Repetition Engine**, weak topics come back **sooner (1 day)** while strong topics come back **later (3–30 days)**—sent proactively via Telegram.

---

## 2. High-Level Architecture (How Everything Connects)

```text
  Lecture File (.pdf / .txt / .mp3 / .mp4)
        │
        ├──► Option A: Upload directly in Telegram Bot
        └──► Option B: Push to GitHub `lectures/` folder
                    │
                    ▼
        [ Gemini AI Content Engine ]
        (Splits large PDFs into chunks, extracts
         notes, examples, diagrams, cards & quiz)
                    │
                    ▼
        `materials/<course-id>.json` + `materials/index.json`
                    │
        ┌───────────┴───────────┐
        ▼                       ▼
[ GitHub Pages Dashboard ]   [ Render 24/7 Autonomous Bot ]
 • ZEROGRID Dark/Lime UI      • Instant long-polling (`getUpdates`)
 • Java / DBMS Subject Cards  • Self-onboarding (`/start`)
 • Rich Notes + SVG Diagrams  • Live PDF progress bar (`editMessageText`)
 • 3D Flashcards & Quiz       • Adaptive `/weak` & `/quiz` drills
 • Mastery Radar              • Socratic `/ask` tutor & daily `/digest`
```

---

## 3. How the AI Agent & Spaced Repetition Work (`lectureloop/`)

LectureLoop is a true **AI Agent** because it follows the loop:
`Observe → Understand → Reason → Decide → Act → Learn → Repeat`.

### Key Python Modules
- **`lectureloop/content.py`** — *The Content & Assessment Brain*
  - `extract_source_smart()`: Reads `.txt`/`.md` files, extracts text from PDFs with `pypdf`, and automatically falls back to Gemini multimodal upload (`client.files.upload`) for scanned PDFs and audio/video lecture recordings.
  - `split_into_chunks()`: Splits massive textbooks (e.g., an 899-page PDF) into balanced sections so Gemini processes the entire document without timing out, reporting live progress after each section.
  - `generate_materials()`: Uses Gemini with strict JSON schema validation (`MATERIAL_SCHEMA`) to generate `category`, multi-paragraph `notes`, `key_takeaways`, `example`, `visual_steps`, `flashcards`, and `quiz` questions with `hint`s.
  - `assess_answer()`: Grades a student's free-text answer against the reference answer, returning `correct`, `score` (0.0–1.0), `feedback`, and any `misconception`.
  - `answer_student_doubt()`: Powers the Socratic tutor (`/ask`), answering student questions strictly from their enrolled lecture notes.
  - `generate_remedial_question()`: If a student repeatedly misses a topic, generates a custom follow-up question targeting their specific misconception.

- **`lectureloop/scheduler.py`** & **`lectureloop/models.py`** — *The Adaptive Memory Engine*
  - Tracks `attempts`, `correct`, `streak`, `ease_factor`, and `misconceptions` per topic.
  - **Spaced-Repetition Policy (`review_delay`)**:
    - **Mastery < 60%** → High priority → Revise in **1 day**.
    - **Mastery 60% – 84%** → Medium priority → Revise in **3 days**.
    - **Mastery ≥ 85%** → Low priority (Mastered) → Revise in **7 days**, scaling up to **30 days** as the student's consecutive `streak` grows (SM-2 style).

- **`lectureloop/materials.py`** — *Course Catalog & Smart Question Rotation*
  - `infer_category()`: Automatically groups courses into subjects like **Java**, **DBMS**, **Operating Systems**, **Python**, or **General**.
  - `pick_next_question()`: Rotates through all quiz questions for a topic using `question_cursor` so students never get stuck on the same question twice.
  - `sync_student_topics()`: Automatically adds newly generated topics to student profiles.

- **`lectureloop/agent.py`** — *Central Coordinator & Autonomous Loop*
  - **Self-Onboarding (`_register_or_get_student`)**: Any new user who sends `/start` is automatically registered and enrolled in all available courses.
  - **Direct File Ingestion (`_handle_uploaded_lecture`)**: Downloads PDFs/audio/video sent in Telegram and runs chunked Gemini ingestion while updating a live `[███░░░]` progress bar via `editMessageText`.
  - **Proactive Ticks (`run_autonomous_tick`)**: Every 60 seconds, checks for due revisions, nudges students who have an unanswered question older than 24 hours with a hint, and sends a daily study digest.
  - **Always-On Polling (`run_autonomous_loop`)**: Runs long-polling (`getUpdates` with `timeout=25`), drains stale backlog on container startup, deduplicates `update_id`s in memory, and persists `telegram_offset` immediately so messages never loop.

- **`lectureloop/telegram.py`** — *Telegram Bot API Client*
  - Sends chunked messages (handling Telegram's 4096-character limit), inline keyboard buttons (`💡 Hint`, `⏭️ Skip`, `📊 Status`, `📖 Notes`, `🃏 Cards`, `⚡ Quiz`), edits live progress messages, and downloads uploaded files.

- **`lectureloop/cli.py`** — *Command-Line Interface*
  - Supports `ingest`, `ingest-batch` (multiple files at once), `updates`, `dispatch`, and `autonomous` (the 24/7 daemon mode).

---

## 4. How Render Works (24/7 Instant Cloud Hosting)

GitHub Actions alone can only run on a 15-minute cron schedule. To make Telegram replies **instant (under 1 second)** and allow **direct file uploads**, LectureLoop runs continuously on **Render** using:
- **`Dockerfile`** & **`render.yaml`**: Packages Python 3.12 and all dependencies, then starts:
  ```text
  python -m lectureloop.cli autonomous --store data/students.json --materials materials
  ```
- **Built-in Healthcheck Server (`_start_health_server_if_port_set`)**: Render's Web Service expects the app to listen on `$PORT`. LectureLoop spins up a lightweight background HTTP server answering `200 OK` on `/health` while the main thread runs Telegram long-polling + spaced-repetition ticks.
- **No Polling Conflict**: Setting `TELEGRAM_WEBHOOK_URL` in GitHub Secrets disables GitHub Actions' 15-minute poller so Render owns Telegram 100%.

---

## 5. How GitHub & GitHub Actions Work

GitHub serves three automated roles in `.github/workflows/`:
1. **`lectureloop-ingest.yml` (Material Agent)**:
   - Triggers automatically whenever new `.pdf`, `.txt`, `.md`, or audio/video files are pushed to `lectures/`.
   - Runs `ingest-batch`, executes `pytest`, and commits the generated `materials/*.json` back to the repository.
2. **`lectureloop-dashboard.yml` (Dashboard Publisher)**:
   - Triggers automatically after `materials/` or `dashboard/` changes.
   - Packages `dashboard/` and `materials/` into a static site and deploys it to **GitHub Pages** (keeping `data/students.json` and API keys private).
3. **`lectureloop-ci.yml` (Continuous Integration)**:
   - Runs `python -m pytest -v` on every push and pull request to `main` to guarantee code quality.
4. **`lectureloop-revision.yml` (Scheduled Fallback)**:
   - Optional 15-minute GitHub Actions runner if no always-on Render host is used.

---

## 6. How the Web Dashboard Works (`dashboard/`)

Built with pure HTML, CSS, and JavaScript (no build step required, deploys directly to GitHub Pages) in a dark, high-contrast **ZEROGRID** editorial design (`#08080a` canvas + `#c8ff00` acid-lime accents + 4-column architectural grid):

1. **Hero & Live Telemetry**: Displays real-time clock, total courses, live mastery percentage, and top topic progress bars.
2. **4-Step Mastery Loop Guide**: Plain-English visual explanation of how studying, quizzing, and Telegram spaced repetition work together.
3. **Big Subject Hub Cards**: Groups courses into large visual subject cards (**JAVA**, **DBMS**, **ALL SUBJECTS**) with custom SVG icons and module counts. Clicking a subject expands its modules cleanly.
4. **4 Interactive Study Tabs**:
   - **`[01] RICH NOTES & DIAGRAMS`**: Multi-paragraph explanations, dynamic **inline SVG Concept Flow Diagrams / Concept Maps**, Key Takeaways bullet lists, Concrete Examples, "Mark Reviewed" tracking, and direct jump buttons to Flashcards/Quiz.
   - **`[02] FLASHCARDS`**: Interactive flip cards with keyboard shortcuts (`Space` to flip, `←`/`→` to navigate), Shuffle, and "Needs Review" filtering.
   - **`[03] PRACTICE QUIZ`**: Type an answer to get instant concept-overlap scoring, reveal hints, self-grade (`Got It` / `Missed`), and filter by "Retry Missed".
   - **`[04] MASTERY RADAR`**: Visual progress bars per topic showing exact spaced-repetition intervals (`1D`, `3D`, `7D+`), persisted in browser `localStorage`.
