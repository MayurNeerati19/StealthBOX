class MessageHandler:
    @staticmethod
    def normalize_command(value, default=""):
        text = (value or "").lower()
        # Remove invisible unicode chars that can make value look blank.
        for codepoint in (0x200B, 0x200C, 0x200D, 0xFEFF, 0x2060):
            text = text.replace(chr(codepoint), "")

        # Keep only ASCII command chars to avoid blank-looking unicode letters.
        allowed = []
        for ch in text:
            if ("a" <= ch <= "z") or ("0" <= ch <= "9") or ch in ("_", "-", " "):
                allowed.append(ch)
        text = "".join(allowed)

        # Normalize inner spaces and trim.
        text = " ".join(text.split())
        return text or default

    def __init__(self, chat_screen):
        self.chat_screen = chat_screen
        self.hide_command = "close"
        self.unhide_command = "open"

    def handle_message(self, text):
        text = self.normalize_command(text, "")
        hide_cmd = self.normalize_command(self.hide_command, "close")
        unhide_cmd = self.normalize_command(self.unhide_command, "open")

        if text == hide_cmd:
            self.chat_screen.file_handler.hide_panel()
        elif text == unhide_cmd:
            self.chat_screen.file_handler.unhide_panel()
        else:
            self.chat_screen.ai_handler.handle_ai_response(text)

    def update_commands(self, hide_cmd, unhide_cmd):
        self.hide_command = self.normalize_command(hide_cmd, "close")
        self.unhide_command = self.normalize_command(unhide_cmd, "open")

        if hasattr(self.chat_screen, "db"):
            self.chat_screen.db.save_settings(
                self.chat_screen.theme_mode,
                self.hide_command,
                self.unhide_command
            )

        self.chat_screen.add_ai_message(
            f"Commands updated:\nOpen hidden files: {self.unhide_command}\nClose hidden files: {self.hide_command}"
        )
