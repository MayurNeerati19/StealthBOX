import os
import sqlite3
from kivy.app import App
from kivy.utils import platform


class SettingsDB:
    def __init__(self):
        # 🔹 Android safe directory
        app = App.get_running_app()

        if platform == "android" and app:
            base_dir = app.user_data_dir
        else:
            base_dir = "."

        os.makedirs(base_dir, exist_ok=True)

        self.db_path = os.path.join(base_dir, "settings.db")

        self._create_table()

    def _reset_db(self):
        try:
            if os.path.exists(self.db_path):
                os.remove(self.db_path)
        except Exception:
            pass

    def _create_table(self):
        try:
            conn = sqlite3.connect(self.db_path)
            c = conn.cursor()

            c.execute("""
                CREATE TABLE IF NOT EXISTS user_settings (
                    id INTEGER PRIMARY KEY,
                    theme TEXT DEFAULT 'light',
                    hide_command TEXT DEFAULT 'close',
                    unhide_command TEXT DEFAULT 'open'
                )
            """)

            # Insert default row if empty
            c.execute("SELECT COUNT(*) FROM user_settings")
            count = c.fetchone()[0]

            if count == 0:
                c.execute("""
                    INSERT INTO user_settings (id, theme, hide_command, unhide_command)
                    VALUES (1, 'light', 'close', 'open')
                """)

            conn.commit()
            conn.close()
        except sqlite3.Error:
            # Recovery path for corrupted/incompatible DB on device.
            self._reset_db()
            conn = sqlite3.connect(self.db_path)
            c = conn.cursor()
            c.execute("""
                CREATE TABLE IF NOT EXISTS user_settings (
                    id INTEGER PRIMARY KEY,
                    theme TEXT DEFAULT 'light',
                    hide_command TEXT DEFAULT 'close',
                    unhide_command TEXT DEFAULT 'open'
                )
            """)
            c.execute("""
                INSERT OR REPLACE INTO user_settings (id, theme, hide_command, unhide_command)
                VALUES (1, 'light', 'close', 'open')
            """)
            conn.commit()
            conn.close()

    def load_settings(self):
        try:
            conn = sqlite3.connect(self.db_path)
            c = conn.cursor()
            c.execute("SELECT theme, hide_command, unhide_command FROM user_settings WHERE id=1")
            row = c.fetchone()
            conn.close()
        except sqlite3.Error:
            self._create_table()
            return {
                "theme": "light",
                "hide_command": "close",
                "unhide_command": "open"
            }

        if row:
            return {
                "theme": row[0],
                "hide_command": row[1],
                "unhide_command": row[2]
            }
        else:
            return {
                "theme": "light",
                "hide_command": "close",
                "unhide_command": "open"
            }

    def save_settings(self, theme, hide_cmd, unhide_cmd):
        try:
            conn = sqlite3.connect(self.db_path)
            c = conn.cursor()
            c.execute("""
                UPDATE user_settings
                SET theme=?, hide_command=?, unhide_command=?
                WHERE id=1
            """, (theme, hide_cmd, unhide_cmd))
            conn.commit()
            conn.close()
        except sqlite3.Error:
            self._create_table()
