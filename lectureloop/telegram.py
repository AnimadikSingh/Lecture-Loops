"""Minimal Telegram Bot API client with deliberately narrow capabilities."""

from __future__ import annotations

import json
import urllib.error
import urllib.request
from typing import Any


class TelegramClient:
    def __init__(self, token: str) -> None:
        if not token.strip():
            raise ValueError("TELEGRAM_BOT_TOKEN is required")
        self.token = token
        self.base_url = f"https://api.telegram.org/bot{token}"

    def _post(self, method: str, payload: dict[str, Any], timeout: int = 20) -> Any:
        request = urllib.request.Request(
            f"{self.base_url}/{method}",
            data=json.dumps(payload).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        try:
            with urllib.request.urlopen(request, timeout=timeout) as response:
                body = json.loads(response.read().decode("utf-8"))
        except urllib.error.URLError as exc:
            raise RuntimeError(f"Telegram {method} failed: {exc.reason}") from exc
        if not body.get("ok"):
            raise RuntimeError(f"Telegram {method} rejected request: {body.get('description')}")
        return body["result"]

    def send_revision(self, chat_id: str, topic_title: str, question: str, urgency: str) -> None:
        text = (
            "LectureLoop revision\n"
            f"Your {urgency}-priority topic is {topic_title}.\n\n"
            f"⚡ Quick challenge: {question}\n\n"
            "Reply with your answer. I will update your revision schedule, or use /status to see your learning profile."
        )
        buttons = [
            {"text": "💡 Hint", "callback_data": "action|hint"},
            {"text": "⏭️ Skip", "callback_data": "action|skip"},
            {"text": "📊 Status", "callback_data": "action|status"},
        ]
        self._post("sendMessage", {"chat_id": chat_id, "text": text, "reply_markup": {"inline_keyboard": [buttons]}})

    def send_quiz_prompt(self, chat_id: str | int, topic_title: str, question: str) -> None:
        text = f"Quiz ({topic_title}): {question}\n\nReply with your answer and I will grade it."
        buttons = [
            {"text": "💡 Hint", "callback_data": "action|hint"},
            {"text": "⏭️ Skip", "callback_data": "action|skip"},
        ]
        self._post("sendMessage", {"chat_id": chat_id, "text": text, "reply_markup": {"inline_keyboard": [buttons]}})

    def send_message(self, chat_id: str | int, text: str, reply_markup: dict[str, Any] | None = None) -> int | None:
        parts = _message_chunks(text)
        last_msg_id: int | None = None
        for idx, part in enumerate(parts):
            payload: dict[str, Any] = {"chat_id": chat_id, "text": part}
            if reply_markup and idx == len(parts) - 1:
                payload["reply_markup"] = reply_markup
            res = self._post("sendMessage", payload)
            if isinstance(res, dict) and "message_id" in res:
                last_msg_id = int(res["message_id"])
        return last_msg_id

    def edit_message(self, chat_id: str | int, message_id: int | None, text: str) -> None:
        if not message_id:
            self.send_message(chat_id, text)
            return
        try:
            self._post("editMessageText", {"chat_id": chat_id, "message_id": message_id, "text": text[:4000]})
        except Exception:
            pass

    def send_flashcard(self, chat_id: str | int, course_id: str, index: int, card: dict[str, Any], total: int, answer: bool = False) -> None:
        text = f"Flashcard {index + 1}/{total}\n\nQ: {card['front']}"
        if answer:
            text += f"\n\nA: {card['back']}"
        buttons = [] if answer else [{"text": "Reveal answer", "callback_data": f"card|{course_id}|{index}|reveal"}]
        buttons.append({"text": "Next card", "callback_data": f"card|{course_id}|{(index + 1) % total}|show"})
        self._post("sendMessage", {"chat_id": chat_id, "text": text, "reply_markup": {"inline_keyboard": [buttons]}})

    def answer_callback(self, callback_id: str) -> None:
        self._post("answerCallbackQuery", {"callback_query_id": callback_id})

    def updates(self, offset: int, timeout: int = 0) -> list[dict[str, Any]]:
        return self._post(
            "getUpdates",
            {"offset": offset, "timeout": timeout, "allowed_updates": ["message", "callback_query"]},
            timeout=max(20, timeout + 10),
        )

    def download_file(self, file_id: str, dest_dir: Any, filename: str) -> Any:
        from pathlib import Path

        info = self._post("getFile", {"file_id": file_id})
        remote_path = str(info["file_path"])
        url = f"https://api.telegram.org/file/bot{self.token}/{remote_path}"
        out_dir = Path(dest_dir)
        out_dir.mkdir(parents=True, exist_ok=True)
        safe_name = Path(filename).name or Path(remote_path).name
        dest = out_dir / safe_name
        try:
            with urllib.request.urlopen(url, timeout=60) as resp:
                dest.write_bytes(resp.read())
        except urllib.error.URLError as exc:
            raise RuntimeError(f"Telegram file download failed: {exc.reason}") from exc
        return dest

    def set_webhook(self, url: str, secret_token: str) -> None:
        if not url.startswith("https://"):
            raise ValueError("Telegram webhooks require a public HTTPS URL")
        if len(secret_token) < 16:
            raise ValueError("TELEGRAM_WEBHOOK_SECRET must contain at least 16 characters")
        self._post(
            "setWebhook",
            {
                "url": url,
                "secret_token": secret_token,
                "allowed_updates": ["message", "callback_query"],
                "drop_pending_updates": False,
            },
        )

    def delete_webhook(self) -> None:
        self._post("deleteWebhook", {"drop_pending_updates": False})


def _message_chunks(text: str, limit: int = 4000) -> list[str]:
    """Telegram caps messages at 4096 characters; preserve line boundaries where possible."""
    if len(text) <= limit:
        return [text]
    chunks: list[str] = []
    remaining = text
    while remaining:
        cut = remaining.rfind("\n", 0, limit)
        cut = cut if cut > 0 else limit
        chunks.append(remaining[:cut])
        remaining = remaining[cut:].lstrip("\n")
    return chunks

