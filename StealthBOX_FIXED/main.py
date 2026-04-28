from kivy.storage.jsonstore import JsonStore
from kivy.clock import Clock
from kivy.logger import Logger
import os
import re
from kivy.app import App
from kivy.uix.screenmanager import ScreenManager, Screen
from kivy.uix.boxlayout import BoxLayout
from kivy.properties import StringProperty, BooleanProperty, NumericProperty
from kivy.lang import Builder
from kivy.metrics import dp
from kivy.uix.label import Label
from kivy.uix.anchorlayout import AnchorLayout
from kivy.graphics import Color, RoundedRectangle


def _sanitize_kv_file():
    try:
        kv_path = os.path.join(os.path.dirname(__file__), "stealthbox.kv")
        with open(kv_path, "rb") as f:
            data = f.read()
        if data.startswith(b"\xef\xbb\xbf"):
            with open(kv_path, "wb") as f:
                f.write(data[3:])
    except Exception:
        Logger.debug("KV sanitize skipped")




# ---------- Splash Screen ----------
class SplashScreen(Screen):
    pass

# ---------- Instruction Screen ----------
class InstructionScreen(Screen):
    def go_next(self):
        app = App.get_running_app()
        app.store.put("first_launch", shown=True)
        app.go_to_chat(self.manager)



# ---------- Chat Screen ----------
class ChatScreen(Screen):
    theme_mode = StringProperty("light")
    show_prompt = BooleanProperty(True)
    has_sent_first_message = BooleanProperty(False)
    keyboard_bottom_padding = NumericProperty(dp(16))
    panel_visible = False

    long_press_event = None
    long_press_duration = 15  # seconds

    def start_long_press(self):
        self.long_press_event = Clock.schedule_once(
            self.open_command_settings,
            self.long_press_duration
        )

    def cancel_long_press(self):
        if self.long_press_event:
            self.long_press_event.cancel()
            self.long_press_event = None

    def __init__(self, **kwargs):
        # on_kv_post may run during super().__init__, so set flags first.
        self._keyboard_bound = False
        self._normal_window_height = 0
        super().__init__(**kwargs)

        from handlers.settings_db import SettingsDB
        from handlers.message_handler import MessageHandler
        from handlers.file_handler import FileHandler
        from handlers.ai_handler import AIHandler

        self.db = SettingsDB()
        settings = self.db.load_settings()

        self.theme_mode = settings.get("theme", "light")

        self.message_handler = MessageHandler(self)
        raw_hide = settings.get("hide_command")
        raw_unhide = settings.get("unhide_command")
        norm_hide = self.message_handler.normalize_command(raw_hide, "close")
        norm_unhide = self.message_handler.normalize_command(raw_unhide, "open")
        self.message_handler.hide_command = norm_hide
        self.message_handler.unhide_command = norm_unhide

        # Persist cleaned commands if old stored value had invisible chars.
        if raw_hide != norm_hide or raw_unhide != norm_unhide:
            self.db.save_settings(self.theme_mode, norm_hide, norm_unhide)

        self.file_handler = FileHandler(self)
        self.ai_handler = AIHandler(self)

    # ---------- SAFE SCROLL ----------
    def _scroll_safe(self, label):
        if "chat_scroll" in self.ids:
            self.ids.chat_scroll.scroll_to(label)

    # ---------- THEME ----------
    def apply_theme(self, mode):
        self.theme_mode = mode
        self.db.save_settings(
            mode,
            self.message_handler.hide_command,
            self.message_handler.unhide_command
        )

        # Refresh hidden panel colors/items immediately when theme changes.
        try:
            if hasattr(self, "file_handler"):
                self.file_handler.list_files()
        except Exception:
            Logger.exception("Failed to refresh hidden panel after theme change")

    def open_theme_settings(self):
        from kivy.uix.popup import Popup
        from kivy.uix.button import Button
        from kivy.uix.label import Label
        from kivy.uix.widget import Widget
        from kivy.uix.boxlayout import BoxLayout
        from kivy.graphics import Color, RoundedRectangle

        is_dark = self.theme_mode == "dark"
        panel_color = (0.14, 0.15, 0.17, 1) if is_dark else (0.95, 0.95, 0.95, 1)
        text_color = (1, 1, 1, 1) if is_dark else (0, 0, 0, 1)
        inactive_btn_color = (0.38, 0.38, 0.38, 1)
        active_btn_color = (0.2, 0.6, 1, 1)

        box = BoxLayout(orientation="vertical", spacing=10, padding=[14, 12, 14, 12])
        with box.canvas.before:
            Color(*panel_color)
            box._panel_bg = RoundedRectangle(pos=box.pos, size=box.size, radius=[14])
        box.bind(pos=lambda *_: setattr(box._panel_bg, "pos", box.pos))
        box.bind(size=lambda *_: setattr(box._panel_bg, "size", box.size))

        header = Label(
            text="Theme Settings",
            size_hint_y=None,
            height=dp(30),
            halign="left",
            valign="middle",
            color=text_color,
        )
        header.bind(size=lambda i, v: setattr(i, "text_size", v))

        divider = Widget(size_hint_y=None, height=dp(2))
        with divider.canvas.before:
            Color(0.18, 0.75, 1, 1)
            divider._line = RoundedRectangle(pos=divider.pos, size=divider.size, radius=[1])
        divider.bind(pos=lambda *_: setattr(divider._line, "pos", divider.pos))
        divider.bind(size=lambda *_: setattr(divider._line, "size", divider.size))

        def style_rounded_button(btn, rgba, radius=10):
            btn.background_normal = ""
            btn.background_down = ""
            btn.background_color = (0, 0, 0, 0)
            with btn.canvas.before:
                Color(*rgba)
                btn._bg = RoundedRectangle(pos=btn.pos, size=btn.size, radius=[radius])
            btn.bind(pos=lambda *_: setattr(btn._bg, "pos", btn.pos))
            btn.bind(size=lambda *_: setattr(btn._bg, "size", btn.size))

        light_btn = Button(text="Light Mode", size_hint_y=None, height=dp(42), color=(1, 1, 1, 1))
        dark_btn = Button(text="Dark Mode", size_hint_y=None, height=dp(42), color=(1, 1, 1, 1))

        style_rounded_button(light_btn, active_btn_color if self.theme_mode == "light" else inactive_btn_color)
        style_rounded_button(dark_btn, active_btn_color if self.theme_mode == "dark" else inactive_btn_color)

        options_col = BoxLayout(orientation="vertical", size_hint_y=None, height=dp(94), spacing=10)
        options_col.add_widget(light_btn)
        options_col.add_widget(dark_btn)

        cancel_btn = Button(text="Cancel", size_hint_y=None, height=dp(40), color=(1, 1, 1, 1))
        style_rounded_button(cancel_btn, inactive_btn_color)

        box.add_widget(header)
        box.add_widget(divider)
        box.add_widget(options_col)
        box.add_widget(Widget(size_hint_y=None, height=dp(2)))
        box.add_widget(cancel_btn)

        popup = Popup(
            title="",
            title_size=0,
            separator_height=0,
            content=box,
            size_hint=(0.82, None),
            height=dp(230),
            auto_dismiss=True,
        )
        popup.background = ""
        popup.background_color = (0, 0, 0, 0)

        popup.overlay_color = (0, 0, 0, 0.42)

        light_btn.bind(on_release=lambda _x: (self.apply_theme("light"), popup.dismiss()))
        dark_btn.bind(on_release=lambda _x: (self.apply_theme("dark"), popup.dismiss()))
        cancel_btn.bind(on_release=lambda _x: popup.dismiss())

        popup.open()

    def open_how_to_use(self):
        from kivy.uix.popup import Popup
        from kivy.uix.label import Label
        from kivy.uix.button import Button
        from kivy.uix.boxlayout import BoxLayout
        from kivy.uix.scrollview import ScrollView
        from kivy.graphics import Color, RoundedRectangle

        box = BoxLayout(orientation="vertical", spacing=10, padding=[14, 12, 14, 12])
        with box.canvas.before:
            Color(0.14, 0.15, 0.17, 1)
            box._panel_bg = RoundedRectangle(pos=box.pos, size=box.size, radius=[14])
        box.bind(pos=lambda *_: setattr(box._panel_bg, "pos", box.pos))
        box.bind(size=lambda *_: setattr(box._panel_bg, "size", box.size))

        header = Label(
            text="How to Use ?",
            size_hint_y=None,
            height=dp(28),
            halign="center",
            valign="middle",
            color=(1, 1, 1, 1),
        )
        header.bind(size=lambda i, v: setattr(i, "text_size", v))

        divider = BoxLayout(size_hint_y=None, height=dp(2))
        with divider.canvas.before:
            Color(0.18, 0.75, 1, 1)
            divider._line = RoundedRectangle(pos=divider.pos, size=divider.size, radius=[1])
        divider.bind(pos=lambda *_: setattr(divider._line, "pos", divider.pos))
        divider.bind(size=lambda *_: setattr(divider._line, "size", divider.size))

        help_text = (
            "1. Type message and press Send.\n\n"
            "2. Type 'open' to open hidden files panel.\n\n"
            "3. Type 'close' to hide the panel.\n\n"
            "4. Use Upload to add files in hidden list.\n\n"
            "5. Use Unhide/Delete with confirmation popups.\n\n"
            "6. Use Theme button to switch light/dark.\n\n"
            "7. Long press 'Send' to reset command settings."
        )

        scroll = ScrollView(do_scroll_x=False, bar_width=6)
        info = Label(
            text=help_text,
            halign="left",
            valign="top",
            size_hint_y=None,
        )
        info.bind(width=lambda i, v: setattr(i, "text_size", (v, None)))
        info.bind(texture_size=lambda i, v: setattr(i, "height", v[1] + dp(12)))
        scroll.add_widget(info)

        close_btn = Button(text="Close", size_hint_y=None, height=40)
        close_btn.background_normal = ""
        close_btn.background_down = ""
        close_btn.background_color = (0, 0, 0, 0)
        with close_btn.canvas.before:
            Color(0.38, 0.38, 0.38, 1)
            close_btn._bg = RoundedRectangle(pos=close_btn.pos, size=close_btn.size, radius=[10])
        close_btn.bind(pos=lambda *_: setattr(close_btn._bg, "pos", close_btn.pos))
        close_btn.bind(size=lambda *_: setattr(close_btn._bg, "size", close_btn.size))
        box.add_widget(header)
        box.add_widget(divider)
        box.add_widget(scroll)
        box.add_widget(close_btn)

        popup = Popup(title="", separator_height=0, content=box, size_hint=(0.85, 0.7))
        popup.background = ""
        popup.background_color = (0, 0, 0, 0 )
        close_btn.bind(on_release=popup.dismiss)
        popup.open()
    # ---------- COMMAND SETTINGS ----------
    def open_command_settings(self, *args):
        from kivy.uix.popup import Popup
        from kivy.uix.textinput import TextInput
        from kivy.uix.button import Button
        from kivy.uix.label import Label
        from kivy.uix.boxlayout import BoxLayout
        from kivy.uix.widget import Widget
        from kivy.graphics import Color, RoundedRectangle

        is_dark = self.theme_mode == "dark"
        panel_color = (0.14, 0.15, 0.17, 1) if is_dark else (0.95, 0.95, 0.95, 1)
        text_color = (1, 1, 1, 1) if is_dark else (0, 0, 0, 1)
        # Keep command input fields default-like on all themes.
        input_color = (1, 1, 1, 1)
        input_text_color = (0, 0, 0, 1)

        main_box = BoxLayout(orientation="vertical", spacing=10, padding=[14, 12, 14, 12])

        with main_box.canvas.before:
            Color(*panel_color)
            main_box._panel_bg = RoundedRectangle(pos=main_box.pos, size=main_box.size, radius=[12])
        main_box.bind(pos=lambda *_: setattr(main_box._panel_bg, "pos", main_box.pos))
        main_box.bind(size=lambda *_: setattr(main_box._panel_bg, "size", main_box.size))

        def round_widget_bg(widget, rgba, radius=10):
            with widget.canvas.before:
                Color(*rgba)
                widget._bg = RoundedRectangle(pos=widget.pos, size=widget.size, radius=[radius])
            widget.bind(pos=lambda *_: setattr(widget._bg, "pos", widget.pos))
            widget.bind(size=lambda *_: setattr(widget._bg, "size", widget.size))

        title = Label(
            text="Command Settings",
            size_hint_y=None,
            height=dp(28),
            halign="left",
            valign="middle",
            color=text_color,
        )
        title.bind(size=lambda i, v: setattr(i, "text_size", v))

        divider = Widget(size_hint_y=None, height=dp(2))
        with divider.canvas.before:
            Color(0.18, 0.75, 1, 1)
            divider._line = RoundedRectangle(pos=divider.pos, size=divider.size, radius=[1])
        divider.bind(pos=lambda *_: setattr(divider._line, "pos", divider.pos))
        divider.bind(size=lambda *_: setattr(divider._line, "size", divider.size))

        def make_field(label_text, default_text):
            container = BoxLayout(orientation="vertical", size_hint_y=None, height=dp(74), spacing=6)

            lbl = Label(
                text=label_text,
                size_hint_y=None,
                height=dp(20),
                halign="left",
                valign="middle",
                color=text_color,
            )
            lbl.bind(size=lambda i, v: setattr(i, "text_size", v))

            hint = "close" if "Close" in label_text else "open"
            value = self.message_handler.normalize_command(default_text, hint)
            inp = TextInput(
                text=value,
                hint_text=hint,
                hint_text_color=(0.45, 0.45, 0.45, 1),
                multiline=False,
                size_hint_y=None,
                height=dp(46),
                padding=[10, 12],
                background_normal="",
                background_active="",
                background_color=input_color,
                foreground_color=input_text_color,
                disabled_foreground_color=input_text_color,
                cursor_color=(0.18, 0.75, 1, 1),
                selection_color=(0.2, 0.6, 1, 0.35),
            )

            container.add_widget(lbl)
            container.add_widget(inp)
            return container, inp

        hide_current = self.message_handler.normalize_command(self.message_handler.hide_command, "close")
        unhide_current = self.message_handler.normalize_command(self.message_handler.unhide_command, "open")
        close_field, hide_input = make_field("Close Command", hide_current)
        open_field, unhide_input = make_field("Open Command", unhide_current)

        # Force visible values even if stored data had invalid/invisible chars.
        hide_input.text = hide_current
        unhide_input.text = unhide_current

        save_btn = Button(text="Save", size_hint_y=None, height=dp(42), color=(1, 1, 1, 1))
        cancel_btn = Button(text="Cancel", size_hint_y=None, height=dp(42), color=(1, 1, 1, 1))
        save_btn.background_normal = ""
        save_btn.background_down = ""
        save_btn.background_color = (0, 0, 0, 0)
        cancel_btn.background_normal = ""
        cancel_btn.background_down = ""
        cancel_btn.background_color = (0, 0, 0, 0)
        round_widget_bg(save_btn, (0.2, 0.6, 1, 1), radius=10)
        round_widget_bg(cancel_btn, (0.38, 0.38, 0.38, 1), radius=10)

        action_row = BoxLayout(size_hint_y=None, height=dp(42), spacing=10)
        action_row.add_widget(save_btn)
        action_row.add_widget(cancel_btn)

        main_box.add_widget(title)
        main_box.add_widget(divider)
        main_box.add_widget(close_field)
        main_box.add_widget(open_field)
        main_box.add_widget(Widget(size_hint_y=None, height=dp(2)))
        main_box.add_widget(action_row)

        popup = Popup(
            title="",
            title_size=0,
            separator_height=0,
            content=main_box,
            size_hint=(0.9, None),
            height=dp(286),
        )
        popup.background = ""
        popup.background_color = (0, 0, 0, 0)

        def ensure_visible_inputs(_dt=0):
            hide_visible = self.message_handler.normalize_command(
                self.message_handler.hide_command, "close"
            )
            unhide_visible = self.message_handler.normalize_command(
                self.message_handler.unhide_command, "open"
            )
            hide_input.foreground_color = input_text_color
            unhide_input.foreground_color = input_text_color
            hide_input.disabled_foreground_color = input_text_color
            unhide_input.disabled_foreground_color = input_text_color
            hide_input.background_color = input_color
            unhide_input.background_color = input_color
            hide_input.text = hide_visible
            unhide_input.text = unhide_visible

        def save_cmd(_):
            hide_cmd = self.message_handler.normalize_command(hide_input.text, "close")
            unhide_cmd = self.message_handler.normalize_command(unhide_input.text, "open")
            self.message_handler.update_commands(hide_cmd, unhide_cmd)
            hide_input.text = self.message_handler.hide_command
            unhide_input.text = self.message_handler.unhide_command
            popup.dismiss()

        save_btn.bind(on_release=save_cmd)
        cancel_btn.bind(on_release=lambda _: popup.dismiss())
        popup.open()
        Clock.schedule_once(ensure_visible_inputs, 0)
        Clock.schedule_once(ensure_visible_inputs, 0.05)

    def open_command_settings_safe(self):
        try:
            self.open_command_settings()
        except Exception as e:
            self.add_ai_message(f"Error: {e}")

    def on_input_text(self, text):
        if self.has_sent_first_message:
            self.show_prompt = False
            return
        self.show_prompt = not bool(text.strip())

    def animate_send_button(self, button):
        from kivy.animation import Animation
        Animation.cancel_all(button, "background_color")
        button.background_color = (0, 0, 0, 0)
        (
            Animation(background_color=(0.2, 0.6, 1, 0.35), d=0.09, t="out_quad")
            + Animation(background_color=(0, 0, 0, 0), d=0.14, t="out_quad")
        ).start(button)

    # ---------- SEND MESSAGE ----------
    def send_message(self):
        if "user_input" not in self.ids:
            return

        text = self.ids.user_input.text.strip()
        if not text:
            return

        self.has_sent_first_message = True
        self.show_prompt = False
        self.ids.user_input.text = ""
        # Hide keyboard after sending so input bar goes back down.
        self.ids.user_input.focus = False
        self.add_user_message(text)
        # Defer processing to next frame to keep UI event loop responsive.
        Clock.schedule_once(lambda _dt: self.message_handler.handle_message(text), 0)

    def on_enter_pressed(self):
        # Enter key on soft keyboard triggers send.
        if "send_btn" in self.ids:
            self.animate_send_button(self.ids.send_btn)
        self.cancel_long_press()
        self.send_message()

    def on_kv_post(self, base_widget):
        # Fallback for platforms where TextInput on_text_validate is inconsistent.
        from kivy.core.window import Window
        Window.unbind(on_key_down=self._on_window_key_down)
        Window.bind(on_key_down=self._on_window_key_down)
        self._bind_keyboard_handling()

    def _bind_keyboard_handling(self):
        from kivy.core.window import Window
        if getattr(self, "_keyboard_bound", False):
            return
        self._keyboard_bound = True
        self._normal_window_height = Window.height
        Window.unbind(keyboard_height=self._on_keyboard_height)
        Window.bind(keyboard_height=self._on_keyboard_height)

        if "user_input" in self.ids:
            self.ids.user_input.unbind(focus=self._on_input_focus)
            self.ids.user_input.bind(focus=self._on_input_focus)

        self._on_keyboard_height(Window, getattr(Window, "keyboard_height", 0))

    def _on_input_focus(self, _instance, focused):
        if not focused:
            self.keyboard_bottom_padding = dp(16)
            if (not self.has_sent_first_message) and (not (_instance.text or "").strip()):
                self.show_prompt = True
            return

        # Focused: keep chat UX clean like messaging apps.
        self.show_prompt = False
        self.keyboard_bottom_padding = dp(16)
        Clock.schedule_once(lambda _dt: self._scroll_to_bottom(), 0)

    def _apply_keyboard_fallback(self):
        # No large fallback jump; rely on Android resize behavior.
        if "user_input" in self.ids and self.ids.user_input.focus:
            self.keyboard_bottom_padding = dp(16)
            Clock.schedule_once(lambda _dt: self._scroll_to_bottom(), 0)
        else:
            self.keyboard_bottom_padding = dp(16)

    def _on_keyboard_height(self, _window, height):
        kb_height = max(0.0, float(height or 0.0))
        if kb_height > 0 and "user_input" in self.ids and self.ids.user_input.focus:
            self.keyboard_bottom_padding = dp(16)
            Clock.schedule_once(lambda _dt: self._scroll_to_bottom(), 0)
        else:
            self.keyboard_bottom_padding = dp(16)

    def _scroll_to_bottom(self):
        if "chat_scroll" in self.ids:
            self.ids.chat_scroll.scroll_y = 0

    def _on_window_key_down(self, _window, key, _scancode, _codepoint, _modifiers):
        # Common enter key codes across desktop/android keyboards.
        if key not in (13, 40, 271):
            return False
        if not self.manager or self.manager.current != "chat":
            return False
        if "user_input" not in self.ids or not self.ids.user_input.focus:
            return False
        self.on_enter_pressed()
        return True

    # ---------- MESSAGE UI ----------
    def add_user_message(self, text):
        self._add_message_bubble(text, "right", "You", (1, 1, 1, 1))

    def add_ai_message(self, text):
        self._add_message_bubble(self._format_ai_text(text), "left", "AI", (1, 1, 1, 1))

    def _format_ai_text(self, text):
        text = text.replace("\r\n", "\n")
        text = re.sub(r"(?m)^\s*#{1,6}\s*(.+)$", r"[b]\1[/b]", text)
        text = re.sub(r"\*\*(.*?)\*\*", r"[b]\1[/b]", text)
        text = re.sub(r"(?<!\*)\*([^*\n]+)\*(?!\*)", r"[b]\1[/b]", text)
        text = re.sub(r"`([^`\n]+)`", r"\1", text)
        text = re.sub(r"(?m)^\s*[-*+]\s+", "â€¢ ", text)
        text = re.sub(r"(?m)^\s*>\s?", "", text)
        text = re.sub(r"(?m)^\s*```+\s*$", "", text)
        text = re.sub(r"\n{3,}", "\n\n", text).strip()
        return text
    def _add_message_bubble(self, text, side, prefix, color):
        container = AnchorLayout(anchor_x=side, size_hint_y=None, padding=[10, 5])
        container.height = dp(0)
        max_bubble_width = self.width * 0.68

        label = Label(
            text=text,
            markup=True,
            halign="left" if side == "left" else "right",
            valign="middle",
            text_size=(None, None),
            size_hint=(None, None),
            color=color
        )

        # Size bubble to content for short text; wrap only when it reaches max width.
        label.texture_update()
        bubble_width = min(label.texture_size[0] + dp(28), max_bubble_width)
        label.width = bubble_width
        label.text_size = (bubble_width - dp(28), None)
        label.texture_update()
        label.height = label.texture_size[1] + dp(30)
        container.height = label.height + dp(10)

        with label.canvas.before:
            Color(0.1, 0.4, 0.8, 0.9) if side == "right" else Color(0.2, 0.2, 0.2, 0.8)
            label.bg = RoundedRectangle(radius=[15], pos=label.pos, size=label.size)

        label.bind(pos=lambda i, v: setattr(label.bg, "pos", v))
        label.bind(size=lambda i, v: setattr(label.bg, "size", v))

        container.add_widget(label)
        self.ids.chat_log_layout.add_widget(container)

        Clock.schedule_once(lambda dt: self._scroll_safe(label), 0.5)


# ---------- SCREEN MANAGER ----------
class RootManager(ScreenManager):
    pass


# ---------- APP ----------
class StealthBoxApp(App):

    def build(self):
        import os
        from kivy.utils import platform
        from kivy.core.window import Window

        # Keep full layout stable while keyboard opens.
        Window.softinput_mode = "below_target"

        if platform == "android":
            app_dir = self.user_data_dir
            self.store = JsonStore(os.path.join(app_dir, "app_state.json"))
        else:
            self.store = JsonStore("app_state.json")

        sm = RootManager()
        sm.add_widget(SplashScreen(name="splash"))
        sm.add_widget(InstructionScreen(name="instruction"))
        sm.current = "splash"
        Clock.schedule_once(lambda dt: self._hide_android_presplash(), 0)
        Clock.schedule_once(lambda dt: self.decide_next_screen(sm), 2.5)
        return sm
    def _hide_android_presplash(self):
        try:
            from kivy.utils import platform
            if platform != "android":
                return
            from android import loadingscreen
            loadingscreen.hide_loading_screen()
        except Exception:
            Logger.debug("Presplash hide skipped")
    def _has_screen(self, sm, name):
        return any(screen.name == name for screen in sm.screens)

    def ensure_chat_screen(self, sm):
        if self._has_screen(sm, "chat"):
            return True
        try:
            sm.add_widget(ChatScreen(name="chat"))
            return True
        except Exception:
            Logger.exception("Failed creating ChatScreen during startup")
            return False

    def go_to_chat(self, sm):
        if self.ensure_chat_screen(sm):
            sm.current = "chat"
        else:
            sm.current = "instruction"

    def decide_next_screen(self, sm):
        if not self.store.exists("first_launch"):
            sm.current = "instruction"
            self.store.put("first_launch", shown=True)
        else:
            self.go_to_chat(sm)



if __name__ == "__main__":
    _sanitize_kv_file()
    StealthBoxApp().run()
















