import os
import platform
import re
import threading

import requests
from kivy.clock import Clock
from kivy.graphics import Color, RoundedRectangle
from kivy.metrics import dp
from kivy.uix.boxlayout import BoxLayout
from kivy.uix.label import Label

IS_ANDROID = platform.system() == "Linux" and "ANDROID_ARGUMENT" in os.environ

DEFAULT_API_KEY = "AIzaSyB_tpSQfodn3y5i7fo4Ugk_5snTDW9Sk2U"


class AIHandler:
    def __init__(self, chat_screen):
        self.chat_screen = chat_screen
        self.font_path = "assets/fonts/NotoSansDevanagari.ttf"
        self.api_key = os.getenv("GOOGLE_API_KEY", DEFAULT_API_KEY).strip()
        # Keep candidates modern; 404 models are skipped in _ask_gemini.
        self.model_candidates = [
            "gemini-2.5-flash",
            "gemini-2.5-flash-lite",
            "gemini-flash-latest",
            "gemini-2.0-flash-lite",
        ]

        # In-memory short context for single chat session only.
        # Keeps recent turns, does not persist across app restart.
        self.max_memory_turns = 6
        self.max_chars_per_message = 1200
        self._conversation = []
        self._history_lock = threading.Lock()

    def _build_url(self, model_name):
        return (
            f"https://generativelanguage.googleapis.com/v1beta/models/"
            f"{model_name}:generateContent?key={self.api_key}"
        )

    def _extract_text(self, payload):
        candidates = payload.get("candidates") or []
        if not candidates:
            return "[No response]"

        content = candidates[0].get("content") or {}
        parts = content.get("parts") or []
        texts = [part.get("text", "") for part in parts if part.get("text")]
        return "\n".join(texts).strip() or "[No response]"

    def _normalize_history_text(self, text):
        if text is None:
            return ""
        cleaned = str(text).strip()
        if len(cleaned) > self.max_chars_per_message:
            cleaned = cleaned[: self.max_chars_per_message]
        return cleaned

    def _get_recent_contents(self, latest_user_input):
        with self._history_lock:
            recent = self._conversation[-(self.max_memory_turns * 2):]

        contents = []
        for item in recent:
            role = item.get("role")
            msg_text = self._normalize_history_text(item.get("text", ""))
            if role in ("user", "model") and msg_text:
                contents.append({"role": role, "parts": [{"text": msg_text}]})

        current_text = self._normalize_history_text(latest_user_input)
        if current_text:
            contents.append({"role": "user", "parts": [{"text": current_text}]})

        return contents

    def _remember_exchange(self, user_input, ai_output):
        user_text = self._normalize_history_text(user_input)
        ai_text = self._normalize_history_text(ai_output)
        if not user_text or not ai_text:
            return

        with self._history_lock:
            self._conversation.append({"role": "user", "text": user_text})
            self._conversation.append({"role": "model", "text": ai_text})
            keep = self.max_memory_turns * 2
            if len(self._conversation) > keep:
                self._conversation = self._conversation[-keep:]

    def _ask_gemini(self, user_input):
        if not self.api_key:
            return None, "GOOGLE_API_KEY not found"

        contents = self._get_recent_contents(user_input)
        if not contents:
            return None, "Empty prompt"

        body = {"contents": contents}

        last_error = "Unknown error"
        for model in self.model_candidates:
            try:
                res = requests.post(
                    self._build_url(model),
                    json=body,
                    headers={"Content-Type": "application/json"},
                    timeout=10,
                )
            except Exception as e:
                last_error = str(e)
                continue

            if res.status_code == 200:
                try:
                    return self._extract_text(res.json()), None
                except Exception as e:
                    last_error = f"Response parse failed: {e}"
                    continue

            try:
                err = res.json().get("error", {}).get("message", res.text)
            except Exception:
                err = res.text

            # Stop immediately on quota/rate errors so we do not
            # overwrite the real cause with later 404 model errors.
            if res.status_code == 429:
                return None, f"HTTP 429: {err}"

            # Auth/permission problems should also fail fast.
            if res.status_code in (401, 403):
                return None, f"HTTP {res.status_code}: {err}"

            # Model not available for this endpoint/account: try next candidate.
            if res.status_code == 404:
                last_error = f"HTTP 404: {err}"
                continue

            last_error = f"HTTP {res.status_code}: {err}"

        return None, last_error

    def handle_ai_response(self, user_input):
        # Show typing indicator if API takes time.
        Clock.schedule_once(lambda _dt: self.chat_screen.on_ai_request_started(), 0)

        # Run network call off the UI thread to avoid app freeze / "Not Responding".
        threading.Thread(
            target=self._handle_ai_response_worker,
            args=(user_input,),
            daemon=True,
        ).start()

    def _handle_ai_response_worker(self, user_input):
        try:
            ai_text, err_text = self._ask_gemini(user_input)

            if ai_text is not None:
                self._remember_exchange(user_input, ai_text)
                Clock.schedule_once(lambda _dt: self.chat_screen.add_ai_message(ai_text), 0)
                return

            err_text = err_text or "Something went wrong"
            print("AI Error:", err_text)
            err_lower = err_text.lower()

            if "429" in err_text or "quota" in err_lower or "rate" in err_lower:
                wait_match = re.search(r"retry in ([0-9.]+)s", err_text, re.IGNORECASE)
                wait_text = f" Please retry in {round(float(wait_match.group(1)))}s." if wait_match else ""
                msg = (
                    "Daily free API quota reached for Gemini."
                    " Wait a bit or check billing/limits in Google AI Studio."
                    f"{wait_text}"
                )
                Clock.schedule_once(lambda _dt: self.chat_screen.add_ai_message(msg), 0)
                return

            if "api key not valid" in err_lower or "permission denied" in err_lower or "api_key_invalid" in err_lower:
                msg = "Invalid Gemini API key. Please set a valid GOOGLE_API_KEY and rebuild app."
                Clock.schedule_once(lambda _dt: self.chat_screen.add_ai_message(msg), 0)
                return

            if "failed to establish a new connection" in err_lower or "name or service not known" in err_lower:
                msg = "Network error: internet ya DNS issue. Please check connection."
                Clock.schedule_once(lambda _dt: self.chat_screen.add_ai_message(msg), 0)
                return

            short_error = err_text.strip().replace("\n", " ")
            if len(short_error) > 140:
                short_error = short_error[:140] + "..."
            Clock.schedule_once(
                lambda _dt: self.chat_screen.add_ai_message(f"AI request failed: {short_error}"),
                0,
            )
        except Exception as e:
            short_error = str(e).strip().replace("\n", " ")
            if len(short_error) > 140:
                short_error = short_error[:140] + "..."
            Clock.schedule_once(
                lambda _dt: self.chat_screen.add_ai_message(f"AI request failed: {short_error}"),
                0,
            )
        finally:
            Clock.schedule_once(lambda _dt: self.chat_screen.on_ai_request_finished(), 0)

    def show_error_bubble(self, message):
        container = BoxLayout(
            size_hint_y=None,
            padding=[10, 5, 10, 5],
            height=dp(0)
        )

        error_label = Label(
            text=f"[b]AI Error:[/b] {message}",
            markup=True,
            font_name=self.font_path,
            color=(1, 0.2, 0.2, 1),
            halign="left",
            valign="middle",
            text_size=(self.chat_screen.width * 0.7, None),
            size_hint_x=None,
            size_hint_y=None
        )

        def update_height(instance, size):
            instance.height = size[1] + dp(20)
            container.height = instance.height + dp(10)

        error_label.bind(texture_size=update_height)

        with error_label.canvas.before:
            Color(0.3, 0.1, 0.1, 0.8)
            error_label.bg = RoundedRectangle(radius=[15], pos=error_label.pos, size=error_label.size)

        error_label.bind(pos=lambda i, v: setattr(error_label.bg, "pos", v))
        error_label.bind(size=lambda i, v: setattr(error_label.bg, "size", v))

        container.add_widget(error_label)
        self.chat_screen.ids.chat_log_layout.add_widget(container)
