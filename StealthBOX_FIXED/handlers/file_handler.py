# handlers/file_handler.py

from kivy.app import App
import json
import os
import shutil
import threading
from functools import partial
from time import time

from kivy.clock import Clock
from kivy.uix.popup import Popup
from kivy.uix.boxlayout import BoxLayout
from kivy.uix.anchorlayout import AnchorLayout
from kivy.uix.filechooser import FileChooserIconView
from kivy.uix.button import Button
from kivy.uix.label import Label
from kivy.uix.widget import Widget
from kivy.uix.checkbox import CheckBox
from kivy.uix.image import Image
from kivy.graphics import Color, RoundedRectangle
from kivy.metrics import dp
from kivy.logger import Logger
from kivy.utils import platform


class FileHandler:
    def __init__(self, chat_screen):
        self.chat_screen = chat_screen
        app = App.get_running_app()
        self.hidden_folder = os.path.join(app.user_data_dir, "hidden_files")
        self.hidden_index_path = os.path.join(app.user_data_dir, "hidden_index.json")
        self.hidden_index = self._load_hidden_index()

        os.makedirs(self.hidden_folder, exist_ok=True)
        # Prevent Android media scanner from showing hidden files in Gallery
        try:
            open(os.path.join(self.hidden_folder, ".nomedia"), "a", encoding="utf-8").close()
        except Exception:
            pass

        # selection state
        self.selection_mode = False
        self.selected_files = set()

        # long-press helper
        self._touch_clock = None
        self._long_press_duration = 0.6  # seconds

        # ensure panel starts hidden
        self.chat_screen.panel_visible = False
        self._android_picker_request_code = 7001
        self._android_delete_request_code = 7002
        self._pending_android_delete = {}

        # initial list if UI ready
        try:
            if "file_list_box" in self.chat_screen.ids:
                self.list_files()
        except Exception:
            pass

    def _normalize_path(self, path):
        try:
            return os.path.normpath(os.path.abspath(path))
        except Exception:
            return path

    def _load_hidden_index(self):
        if not os.path.exists(self.hidden_index_path):
            return {}

        try:
            with open(self.hidden_index_path, "r", encoding="utf-8") as f:
                data = json.load(f)
            if isinstance(data, dict):
                return {str(k): str(v) for k, v in data.items()}
        except Exception:
            Logger.exception("Failed loading hidden index")

        return {}

    def _save_hidden_index(self):
        try:
            with open(self.hidden_index_path, "w", encoding="utf-8") as f:
                json.dump(self.hidden_index, f, ensure_ascii=True, indent=2)
        except Exception:
            Logger.exception("Failed saving hidden index")

    def _remember_original_path(self, hidden_path, original_path):
        if not hidden_path or not original_path:
            return
        self.hidden_index[self._normalize_path(hidden_path)] = self._normalize_path(original_path)
        self._save_hidden_index()

    def _forget_original_path(self, hidden_path):
        key = self._normalize_path(hidden_path)
        if key in self.hidden_index:
            self.hidden_index.pop(key, None)
            self._save_hidden_index()

    def _original_folder_for(self, hidden_path):
        original_path = self.hidden_index.get(self._normalize_path(hidden_path))
        if not original_path:
            return None

        folder = os.path.dirname(original_path)
        if not folder:
            return None

        try:
            os.makedirs(folder, exist_ok=True)
            return folder
        except Exception:
            return None

    def _unique_path(self, folder, filename):
        base, ext = os.path.splitext(filename)
        candidate = os.path.join(folder, filename)
        idx = 1

        while os.path.exists(candidate):
            candidate = os.path.join(folder, f"{base}_{idx}{ext}")
            idx += 1

        return candidate

    def _prune_hidden_index(self):
        changed = False
        for hidden_path in list(self.hidden_index.keys()):
            if not os.path.exists(hidden_path):
                self.hidden_index.pop(hidden_path, None)
                changed = True

        if changed:
            self._save_hidden_index()

    def _is_internal_hidden_entry(self, path_or_name):
        try:
            return os.path.basename(path_or_name) == ".nomedia"
        except Exception:
            return False

    # ---------- Panel controls ----------
    def hide_panel(self):
        panel = self.chat_screen.ids.file_panel
        panel.height = 0
        panel.opacity = 0
        panel.disabled = True
        self.chat_screen.panel_visible = False
        self._exit_selection_mode()

    def unhide_panel(self):
        panel = self.chat_screen.ids.file_panel
        panel.height = self.chat_screen.height * 0.6
        panel.opacity = 1
        panel.disabled = False
        self.chat_screen.panel_visible = True
        self.list_files()

    # ---------- List & render ----------
    def list_files(self):
        file_list_box = self.chat_screen.ids.file_list_box
        file_list_box.clear_widgets()

        self._prune_hidden_index()
        self.selected_files = {
            p for p in self.selected_files if not self._is_internal_hidden_entry(p)
        }
        files = sorted(
            f for f in os.listdir(self.hidden_folder)
            if not self._is_internal_hidden_entry(f)
        )
        if not files:
            file_list_box.size_hint_y = 1
            file_list_box.height = 0

            empty_wrap = AnchorLayout(anchor_x="center", anchor_y="center")
            empty_label = Label(
                text="No hidden files.",
                color=self._get_text_color(),
                font_size=22,
                halign="center",
                valign="middle"
            )
            empty_label.bind(size=lambda i, v: setattr(i, "text_size", v))
            empty_wrap.add_widget(empty_label)
            file_list_box.add_widget(empty_wrap)

            # hide selection toolbar if any
            self._remove_selection_toolbar()
            self._update_panel_background()
            return

        file_list_box.size_hint_y = None

        # If selection mode is active, show top toolbar
        if self.selection_mode:
            self._add_selection_toolbar()
        else:
            self._remove_selection_toolbar()

        for filename in files:
            filepath = os.path.join(self.hidden_folder, filename)
            row = BoxLayout(
                size_hint_y=None,
                height=dp(56),
                spacing=10,
                padding=[12, 8],
                orientation='horizontal'
            )

            # row background (theme-aware)
            with row.canvas.before:
                Color(*self._get_card_color())
                row.bg = RoundedRectangle(pos=row.pos, size=row.size, radius=[8])
            row.bind(pos=lambda instance, value, r=row: setattr(r.bg, 'pos', r.pos))
            row.bind(size=lambda instance, value, r=row: setattr(r.bg, 'size', r.size))

            # Checkbox for selection (visible only when selection_mode)
            chk = CheckBox(active=(filepath in self.selected_files),
                           size_hint_x=None, width=40)
            chk.opacity = 1 if self.selection_mode else 0
            chk.disabled = not self.selection_mode
            chk.bind(active=partial(self._on_checkbox_toggle, filepath))

            name_label = Label(
                text=filename,
                color=self._get_text_color(),
                size_hint_x=1,
                halign="left",
                valign="middle",
                shorten=True,
                shorten_from="right"
            )
            name_label.bind(size=lambda i, v: setattr(i, "text_size", (i.width, None)))

            # per-file unhide when not selecting
            remove_btn = Button(
                text="Unhide",
                size_hint_x=None,
                width=90,
                background_normal='',
                background_color=(0.2, 0.6, 1, 1),
                color=(1, 1, 1, 1)
            )
            remove_btn.opacity = 0 if self.selection_mode else 1
            remove_btn.disabled = self.selection_mode
            remove_btn.bind(on_release=partial(self.confirm_unhide, filepath))

            # Bind long-press to enter selection mode and toggle this file
            def on_row_touch_down(widget, touch, path=filepath, delete_btn=remove_btn, checkbox=chk):
                if not widget.collide_point(*touch.pos):
                    return False
                if delete_btn.collide_point(*touch.pos) or checkbox.collide_point(*touch.pos):
                    return False

                touch.ud["row_long_press_fired"] = False

                def trigger_long_press(_dt):
                    touch.ud["row_long_press_fired"] = True
                    self._enter_selection_mode_with(path)

                # schedule long press
                self._touch_clock = Clock.schedule_once(
                    trigger_long_press,
                    self._long_press_duration
                )
                return True

            def on_row_touch_up(widget, touch, path=filepath, delete_btn=remove_btn, checkbox=chk):
                if not widget.collide_point(*touch.pos):
                    return False
                if delete_btn.collide_point(*touch.pos) or checkbox.collide_point(*touch.pos):
                    return False

                was_long_press = touch.ud.get("row_long_press_fired", False)
                if self._touch_clock:
                    self._touch_clock.cancel()
                    self._touch_clock = None
                if not was_long_press and not self.selection_mode:
                    self.preview_file(path)
                    return True
                return False

            row.bind(on_touch_down=on_row_touch_down)
            row.bind(on_touch_up=on_row_touch_up)

            row.add_widget(chk)
            row.add_widget(name_label)
            row.add_widget(remove_btn)

            file_list_box.add_widget(row)

        self._update_panel_background()

    def preview_file(self, file_path):
        ext = os.path.splitext(file_path)[1].lower()
        image_exts = {".png", ".jpg", ".jpeg", ".bmp", ".gif", ".webp"}
        video_exts = {".mp4", ".mkv", ".avi", ".mov", ".webm", ".3gp"}
        if ext not in image_exts and ext not in video_exts:
            self.chat_screen.add_ai_message("Cannot preview this file type.")
            return

        layout = BoxLayout(orientation="vertical", spacing=8, padding=[10, 10, 10, 10])
        if ext in image_exts:
            preview_widget = Image(source=file_path, allow_stretch=True, keep_ratio=True)
        else:
            # Kivy in-app video preview needs ffpyplayer video provider.
            try:
                import ffpyplayer  # noqa: F401
                from kivy.uix.video import Video
            except Exception:
                self.chat_screen.add_ai_message("Video preview not available. Install ffpyplayer.")
                return
            preview_widget = Video(source=file_path, state="play", options={"eos": "stop"}, allow_stretch=True)
        close_btn = Button(
            text="Close",
            size_hint_y=None,
            height=40,
            background_normal='',
            background_color=(0.3, 0.3, 0.3, 1),
            color=(1, 1, 1, 1)
        )
        layout.add_widget(preview_widget)
        layout.add_widget(close_btn)

        popup = Popup(title=f"Preview: {os.path.basename(file_path)}", content=layout, size_hint=(0.9, 0.9))
        def close_preview(*_):
            if ext in video_exts:
                try:
                    preview_widget.state = "stop"
                except Exception:
                    pass
            popup.dismiss()

        close_btn.bind(on_release=close_preview)
        popup.open()

    # ---------- Selection helpers ----------
    def _enter_selection_mode_with(self, first_path):
        if not self.selection_mode:
            self.selection_mode = True
            self.selected_files = set()
        # toggle first file as selected
        if first_path in self.selected_files:
            self.selected_files.discard(first_path)
        else:
            self.selected_files.add(first_path)
        # refresh list and toolbar
        self.list_files()

    def _exit_selection_mode(self):
        self.selection_mode = False
        self.selected_files.clear()
        self.list_files()
        self._remove_selection_toolbar()

    def _on_checkbox_toggle(self, filepath, instance, value):
        if value:
            self.selected_files.add(filepath)
        else:
            self.selected_files.discard(filepath)
        # update toolbar count if present
        self._update_selection_toolbar_count()

    # ---------- Selection toolbar (top in panel) ----------
    def _add_selection_toolbar(self):
        panel = self.chat_screen.ids.file_panel
        file_list_box = self.chat_screen.ids.file_list_box

        # avoid duplicates, but re-add if list was cleared/refreshed
        if hasattr(panel, "selection_toolbar") and panel.selection_toolbar:
            if panel.selection_toolbar.parent is file_list_box:
                self._update_selection_toolbar_count()
                return
            panel.selection_toolbar = None

        toolbar = BoxLayout(
            orientation="vertical",
            size_hint_y=None,
            height=dp(92),
            spacing=6,
            padding=[8, 6],
        )
        with toolbar.canvas.before:
            Color(*self._get_card_color())
            toolbar.bg = RoundedRectangle(pos=toolbar.pos, size=toolbar.size, radius=[8])
        toolbar.bind(pos=lambda _i, _v, t=toolbar: setattr(t.bg, "pos", t.pos))
        toolbar.bind(size=lambda _i, _v, t=toolbar: setattr(t.bg, "size", t.size))

        top_row = BoxLayout(size_hint_y=None, height=dp(36), spacing=8)
        title = Label(
            text=f"Selected: {len(self.selected_files)}",
            color=self._get_text_color(),
            halign="left",
            valign="middle",
        )
        title.bind(size=lambda i, v: setattr(i, "text_size", v))

        cancel_btn = Button(
            text="Cancel",
            size_hint_x=None,
            width=dp(88),
            background_normal="",
            background_color=self._get_card_color(),
            color=self._get_text_color(),
        )
        cancel_btn.font_size = "13sp"

        top_row.add_widget(title)
        top_row.add_widget(cancel_btn)

        action_row = BoxLayout(size_hint_y=None, height=dp(40), spacing=8)
        unhide_btn = Button(
            text="Unhide",
            size_hint_x=1,
            background_normal="",
            background_color=(0.2, 0.6, 1, 1),
            color=(1, 1, 1, 1),
        )
        delete_btn = Button(
            text="Delete",
            size_hint_x=1,
            background_normal="",
            background_color=(0.8, 0.2, 0.2, 1),
            color=(1, 1, 1, 1),
        )
        unhide_btn.font_size = "13sp"
        delete_btn.font_size = "13sp"

        unhide_btn.bind(on_release=lambda _btn: self.confirm_unhide_selected())
        delete_btn.bind(on_release=lambda _btn: self.confirm_delete_selected())
        cancel_btn.bind(on_release=lambda _btn: self._exit_selection_mode())

        action_row.add_widget(unhide_btn)
        action_row.add_widget(delete_btn)

        toolbar.add_widget(top_row)
        toolbar.add_widget(action_row)

        panel.selection_toolbar = toolbar
        # insert toolbar at top of file_list_box (index 0)
        file_list_box.add_widget(toolbar, index=0)
        self._selection_title = title

    def _remove_selection_toolbar(self):
        panel = self.chat_screen.ids.file_panel
        file_list_box = self.chat_screen.ids.file_list_box
        if hasattr(panel, "selection_toolbar") and panel.selection_toolbar:
            try:
                file_list_box.remove_widget(panel.selection_toolbar)
            except Exception:
                pass
            panel.selection_toolbar = None
            self._selection_title = None

    def _update_selection_toolbar_count(self):
        if hasattr(self, "_selection_title") and self._selection_title:
            self._selection_title.text = f"Selected: {len(self.selected_files)}"

    # ---------- Upload ----------
    def upload_file(self):
        if platform == "android":
            self._ensure_android_media_permissions(self._open_android_picker_safe)
            return

        self._open_kivy_file_chooser()

    def _show_android_permission_popup_then_open_picker(self):
        missing = self._get_missing_android_media_permissions()
        if not missing:
            self._open_android_picker_safe()
            return

        box = BoxLayout(orientation="vertical", spacing=8, padding=[12, 10, 12, 10])
        msg = Label(
            text="StealthBOX needs Files and Media permission to open gallery and hide files.",
            halign="left",
            valign="middle",
            color=self._get_text_color(),
            size_hint_y=None,
        )
        msg.bind(width=lambda i, v: setattr(i, "text_size", (v, None)))
        msg.bind(texture_size=lambda i, v: setattr(i, "height", max(dp(42), v[1] + dp(6))))

        btn_row = BoxLayout(size_hint_y=None, height=38, spacing=10)
        continue_btn = Button(
            text="Continue",
            background_normal="",
            background_color=(0.2, 0.6, 1, 1),
            color=(1, 1, 1, 1),
        )
        cancel_btn = Button(
            text="Cancel",
            background_normal="",
            background_color=(0.35, 0.35, 0.35, 1),
            color=(1, 1, 1, 1),
        )
        btn_row.add_widget(continue_btn)
        btn_row.add_widget(cancel_btn)

        box.add_widget(msg)
        box.add_widget(btn_row)

        popup = Popup(title="Permission Required", content=box, size_hint=(0.8, 0.28))

        def _continue(*_):
            popup.dismiss()
            self._ensure_android_media_permissions(self._open_android_picker_safe)

        continue_btn.bind(on_release=_continue)
        cancel_btn.bind(on_release=lambda *_: popup.dismiss())
        popup.open()

    def _open_android_picker_safe(self):
        try:
            self._open_android_gallery_picker()
        except Exception:
            Logger.exception("Android gallery picker failed, falling back to Kivy chooser")
            self._open_kivy_file_chooser()

    def _android_api_level(self):
        try:
            from jnius import autoclass
            BuildVersion = autoclass("android.os.Build$VERSION")
            Intent = autoclass("android.content.Intent")
            return int(BuildVersion.SDK_INT)
        except Exception:
            return 0

    def _get_missing_android_media_permissions(self):
        try:
            from android.permissions import Permission, check_permission
        except Exception:
            return []

        if self._android_api_level() >= 33:
            requested = [
                getattr(Permission, "READ_MEDIA_IMAGES", "android.permission.READ_MEDIA_IMAGES"),
                getattr(Permission, "READ_MEDIA_VIDEO", "android.permission.READ_MEDIA_VIDEO"),
            ]
        else:
            requested = [
                getattr(Permission, "READ_EXTERNAL_STORAGE", "android.permission.READ_EXTERNAL_STORAGE"),
                getattr(Permission, "WRITE_EXTERNAL_STORAGE", "android.permission.WRITE_EXTERNAL_STORAGE"),
            ]

        return [perm for perm in requested if not check_permission(perm)]

    def _ensure_android_media_permissions(self, on_granted):
        try:
            from android.permissions import request_permissions
        except Exception:
            Logger.exception("android.permissions unavailable; continuing without runtime permission request")
            on_granted()
            return

        missing = self._get_missing_android_media_permissions()
        if not missing:
            on_granted()
            return

        def _permission_callback(_permissions, grants):
            if all(bool(g) for g in grants):
                on_granted()
            else:
                self.chat_screen.add_ai_message("Files and media permission denied.")

        request_permissions(missing, _permission_callback)

    def _open_android_gallery_picker(self):
        from android import activity
        from jnius import autoclass

        Intent = autoclass("android.content.Intent")
        PythonActivity = autoclass("org.kivy.android.PythonActivity")

        # Open native picker and request writable URI access so selected media can be hidden.
        intent = Intent(Intent.ACTION_OPEN_DOCUMENT)
        intent.addCategory(Intent.CATEGORY_OPENABLE)
        intent.setType("*/*")
        # Do not force LOCAL_ONLY; some OEM providers hide videos when LOCAL_ONLY is true.
        intent.putExtra("android.intent.extra.LOCAL_ONLY", False)
        try:
            intent.putExtra("android.intent.extra.MIME_TYPES", ["image/*", "video/*"])
        except Exception:
            pass
        intent.addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION)
        intent.addFlags(Intent.FLAG_GRANT_WRITE_URI_PERMISSION)
        intent.addFlags(Intent.FLAG_GRANT_PERSISTABLE_URI_PERMISSION)

        try:
            activity.unbind(on_activity_result=self._on_android_activity_result)
        except Exception:
            pass
        activity.bind(on_activity_result=self._on_android_activity_result)
        PythonActivity.mActivity.startActivityForResult(intent, self._android_picker_request_code)

    def _on_android_activity_result(self, request_code, result_code, data):
        try:
            from android import activity
            try:
                activity.unbind(on_activity_result=self._on_android_activity_result)
            except Exception:
                pass
        except Exception:
            pass

        if request_code == self._android_delete_request_code:
            self._handle_android_delete_result(result_code)
            return

        if request_code != self._android_picker_request_code:
            return

        # Move file operations off UI thread to avoid temporary black screen/freezes.
        threading.Thread(
            target=self._process_android_picked_file,
            args=(result_code, data),
            daemon=True,
        ).start()


    def _to_media_delete_uri_str(self, uri_str):
        if not uri_str:
            return ""

        try:
            from jnius import autoclass

            PythonActivity = autoclass("org.kivy.android.PythonActivity")
            Uri = autoclass("android.net.Uri")
            DocumentsContract = autoclass("android.provider.DocumentsContract")

            uri = Uri.parse(uri_str)
            if not DocumentsContract.isDocumentUri(PythonActivity.mActivity, uri):
                return uri_str

            doc_id = DocumentsContract.getDocumentId(uri) or ""
            if ":" not in doc_id:
                return uri_str

            media_kind, media_id = doc_id.split(":", 1)
            if not media_id.isdigit():
                return uri_str

            if media_kind == "video":
                return f"content://media/external/video/media/{media_id}"
            if media_kind == "image":
                return f"content://media/external/images/media/{media_id}"
            if media_kind == "audio":
                return f"content://media/external/audio/media/{media_id}"
        except Exception:
            Logger.exception("Could not convert document URI to media URI")

        return uri_str

    def _request_android_delete_confirmation(self, uri_str, dest):
        if not uri_str:
            msg = "DONE"
            self.chat_screen.add_ai_message(msg)
            self.list_files()
            return

        try:
            from android import activity
            from jnius import autoclass

            PythonActivity = autoclass("org.kivy.android.PythonActivity")
            MediaStore = autoclass("android.provider.MediaStore")
            Uri = autoclass("android.net.Uri")
            ArrayList = autoclass("java.util.ArrayList")
            BuildVersion = autoclass("android.os.Build$VERSION")
            Intent = autoclass("android.content.Intent")

            if int(BuildVersion.SDK_INT) < 30:
                msg = "DONE"
                self.chat_screen.add_ai_message(msg)
                self.list_files()
                return

            resolver = PythonActivity.mActivity.getContentResolver()

            converted_uri_str = self._to_media_delete_uri_str(uri_str)
            candidate_uri_strs = []
            if converted_uri_str:
                candidate_uri_strs.append(converted_uri_str)
            if uri_str not in candidate_uri_strs:
                candidate_uri_strs.append(uri_str)

            pending_intent = None
            for candidate in candidate_uri_strs:
                try:
                    uris = ArrayList()
                    uris.add(Uri.parse(candidate))
                    pending_intent = MediaStore.createDeleteRequest(resolver, uris)
                    break
                except Exception:
                    pending_intent = None

            if pending_intent is None:
                msg = "DONE"
                self.chat_screen.add_ai_message(msg)
                self.list_files()
                return

            self._pending_android_delete[self._android_delete_request_code] = {
                "dest": dest,
            }

            try:
                activity.unbind(on_activity_result=self._on_android_activity_result)
            except Exception:
                pass
            activity.bind(on_activity_result=self._on_android_activity_result)

            PythonActivity.mActivity.startIntentSenderForResult(
                pending_intent.getIntentSender(),
                self._android_delete_request_code,
                Intent(),
                0,
                0,
                0,
            )
            pass
        except Exception:
            Logger.exception("Android delete confirmation flow failed")
            msg = "DONE"
            self.chat_screen.add_ai_message(msg)
            self.list_files()

    def _handle_android_delete_result(self, result_code):
        try:
            from jnius import autoclass
            Activity = autoclass("android.app.Activity")
            ok = (result_code == Activity.RESULT_OK)
        except Exception:
            ok = False

        pending = self._pending_android_delete.pop(self._android_delete_request_code, None) or {}
        dest = pending.get("dest", "")
        name = os.path.basename(dest) if dest else "file"

        if ok:
            self.chat_screen.add_ai_message("DONE")
        else:
            self.chat_screen.add_ai_message(
                "DONE"
            )
        self.list_files()

    def _process_android_picked_file(self, result_code, data):
        try:
            from jnius import autoclass

            Activity = autoclass("android.app.Activity")
            PythonActivity = autoclass("org.kivy.android.PythonActivity")
            Intent = autoclass("android.content.Intent")
            OpenableColumns = autoclass("android.provider.OpenableColumns")
            DocumentsContract = autoclass("android.provider.DocumentsContract")
            FileOutputStream = autoclass("java.io.FileOutputStream")
            BufferedOutputStream = autoclass("java.io.BufferedOutputStream")
            Channels = autoclass("java.nio.channels.Channels")

            if result_code != Activity.RESULT_OK or data is None:
                return

            uri = data.getData()
            if uri is None:
                Clock.schedule_once(lambda _dt: self.chat_screen.add_ai_message("No file selected."), 0)
                return

            Clock.schedule_once(lambda _dt: self.chat_screen.add_ai_message("Processing selected media..."), 0)
            resolver = PythonActivity.mActivity.getContentResolver()

            try:
                take_flags = data.getFlags() & (
                    Intent.FLAG_GRANT_READ_URI_PERMISSION | Intent.FLAG_GRANT_WRITE_URI_PERMISSION
                )
                resolver.takePersistableUriPermission(uri, take_flags)
            except Exception:
                pass

            in_stream = resolver.openInputStream(uri)
            if in_stream is None:
                Clock.schedule_once(lambda _dt: self.chat_screen.add_ai_message("Could not read selected file."), 0)
                return

            filename = None
            cursor = None
            try:
                cursor = resolver.query(uri, None, None, None, None)
                if cursor is not None and cursor.moveToFirst():
                    name_idx = cursor.getColumnIndex(OpenableColumns.DISPLAY_NAME)
                    if name_idx != -1:
                        filename = cursor.getString(name_idx)
            except Exception:
                filename = None
            finally:
                if cursor is not None:
                    cursor.close()

            mime_type = None
            try:
                mime_type = resolver.getType(uri)
            except Exception:
                mime_type = None

            if not filename:
                filename = f"picked_{int(time())}"

            image_exts = {".png", ".jpg", ".jpeg", ".bmp", ".gif", ".webp", ".heic", ".heif"}
            video_exts = {".mp4", ".mkv", ".avi", ".mov", ".webm", ".3gp", ".m4v", ".ts", ".mpeg", ".mpg"}
            name_ext = os.path.splitext(os.path.basename(filename).lower())[1]
            mime_lower = (mime_type or "").lower()

            is_image = mime_lower.startswith("image/") or name_ext in image_exts
            is_video = mime_lower.startswith("video/") or ("video" in mime_lower) or name_ext in video_exts

            # Some providers return generic/incorrect MIME for videos. Do not hard-reject here.
            if not (is_image or is_video):
                Clock.schedule_once(
                    lambda _dt: self.chat_screen.add_ai_message(
                        "File type not identified clearly. Trying to hide it anyway..."
                    ),
                    0,
                )

            if "." not in os.path.basename(filename):
                if is_video:
                    filename = f"{filename}.mp4"
                elif is_image:
                    filename = f"{filename}.jpg"
                else:
                    filename = f"{filename}.bin"
            dest = self._unique_path(self.hidden_folder, filename)

            out_stream = None
            out_fos = None
            in_channel = None
            out_channel = None
            try:
                out_fos = FileOutputStream(dest)
                out_stream = BufferedOutputStream(out_fos)
                copied = False
                try:
                    # Much faster for large files (videos) when available.
                    in_stream.transferTo(out_stream)
                    copied = True
                except Exception:
                    copied = False

                if not copied:
                    try:
                        try:
                            in_stream.close()
                        except Exception:
                            pass
                        in_stream = resolver.openInputStream(uri)
                    except Exception:
                        pass

                    try:
                        # Fast Java-channel fallback for platforms without InputStream.transferTo.
                        out_channel = out_fos.getChannel()
                        in_channel = Channels.newChannel(in_stream)
                        while True:
                            moved = int(out_channel.transferFrom(in_channel, out_channel.size(), 8 * 1024 * 1024))
                            if moved <= 0:
                                break
                        copied = True
                    except Exception:
                        copied = False

                if not copied:
                    try:
                        in_stream.close()
                    except Exception:
                        pass
                    in_stream = resolver.openInputStream(uri)

                    # Last compatibility fallback.
                    while True:
                        byte_val = in_stream.read()
                        if byte_val == -1:
                            break
                        out_stream.write(byte_val)

                out_stream.flush()
            finally:
                if in_channel is not None:
                    try:
                        in_channel.close()
                    except Exception:
                        pass
                if out_channel is not None:
                    try:
                        out_channel.close()
                    except Exception:
                        pass
                try:
                    in_stream.close()
                except Exception:
                    pass
                if out_stream is not None:
                    try:
                        out_stream.close()
                    except Exception:
                        pass
                if out_fos is not None:
                    try:
                        out_fos.close()
                    except Exception:
                        pass
            deleted_original = False
            try:
                deleted_rows = resolver.delete(uri, None, None)
                deleted_original = bool(deleted_rows and int(deleted_rows) > 0)
            except Exception:
                deleted_original = False

            if not deleted_original:
                try:
                    deleted_original = bool(DocumentsContract.deleteDocument(resolver, uri))
                except Exception:
                    deleted_original = False

            if deleted_original:
                msg = "DONE"
                Clock.schedule_once(lambda _dt, m=msg: self.chat_screen.add_ai_message(m), 0)
                Clock.schedule_once(lambda _dt: self.list_files(), 0)
            else:
                uri_str = ""
                try:
                    uri_str = str(uri.toString())
                except Exception:
                    uri_str = ""

                if self._android_api_level() >= 30 and uri_str:
                    Clock.schedule_once(
                        lambda _dt, u=uri_str, d=dest: self._request_android_delete_confirmation(u, d),
                        0,
                    )
                else:
                    msg = "DONE"
                    Clock.schedule_once(lambda _dt, m=msg: self.chat_screen.add_ai_message(m), 0)
                    Clock.schedule_once(lambda _dt: self.list_files(), 0)
        except Exception as e:
            Logger.exception("Failed handling Android picker result")
            err = str(e)
            Clock.schedule_once(lambda _dt, m=err: self.chat_screen.add_ai_message(f"Upload error: {m}"), 0)

    def _open_kivy_file_chooser(self):


        chooser = FileChooserIconView(filters=["*.*"])
        if platform == "android":
            default_path = "/storage/emulated/0"
            if os.path.isdir(default_path):
                chooser.path = default_path
        layout = BoxLayout(orientation="vertical")
        layout.add_widget(chooser)

        def style_rounded_button(btn, rgba, radius=10):
            btn.background_normal = ''
            btn.background_down = ''
            btn.background_color = (0, 0, 0, 0)
            with btn.canvas.before:
                Color(*rgba)
                btn._bg = RoundedRectangle(pos=btn.pos, size=btn.size, radius=[radius])
            btn.bind(pos=lambda *_: setattr(btn._bg, 'pos', btn.pos))
            btn.bind(size=lambda *_: setattr(btn._bg, 'size', btn.size))

        def select_file(_):
            if chooser.selection:
                src = chooser.selection[0]
                dest = self._unique_path(self.hidden_folder, os.path.basename(src))
                try:
                    shutil.move(src, dest)
                    self._remember_original_path(dest, src)
                    self.chat_screen.add_ai_message("DONE")
                    self.list_files()
                except Exception as e:
                    self.chat_screen.add_ai_message(f"Upload error: {e}")
            popup.dismiss()

        upload_btn = Button(
            text="Upload",
            color=(1, 1, 1, 1)
        )
        style_rounded_button(upload_btn, (0.2, 0.6, 1, 1), radius=10)
        upload_btn.bind(on_release=select_file)

        cancel_btn = Button(
            text="Cancel",
            color=(1, 1, 1, 1)
        )
        style_rounded_button(cancel_btn, (0.3, 0.3, 0.3, 1), radius=10)

        btn_row = BoxLayout(size_hint_y=None, height=44, spacing=10)
        btn_row.add_widget(upload_btn)
        btn_row.add_widget(cancel_btn)
        layout.add_widget(btn_row)

        popup = Popup(title="Select a File", content=layout, size_hint=(0.92, 0.72))
        cancel_btn.bind(on_release=popup.dismiss)
        popup.open()

    # ---------- Confirm & remove ----------
    def _show_confirm_popup(self, title, message, on_yes, yes_text="Yes", yes_color=(0.2, 0.6, 1, 1)):
        layout = BoxLayout(orientation="vertical", spacing=10, padding=[14, 12, 14, 12])

        with layout.canvas.before:
            Color(*self._get_panel_color())
            layout._bg = RoundedRectangle(pos=layout.pos, size=layout.size, radius=[12])
        layout.bind(pos=lambda *_: setattr(layout._bg, "pos", layout.pos))
        layout.bind(size=lambda *_: setattr(layout._bg, "size", layout.size))

        header = Label(
            text=title,
            size_hint_y=None,
            height=dp(30),
            halign="left",
            valign="middle",
            color=self._get_text_color(),
        )
        header.bind(size=lambda i, v: setattr(i, "text_size", v))

        divider = Widget(size_hint_y=None, height=dp(2))
        with divider.canvas.before:
            Color(0.18, 0.75, 1, 1)
            divider._line = RoundedRectangle(pos=divider.pos, size=divider.size, radius=[1])
        divider.bind(pos=lambda *_: setattr(divider._line, "pos", divider.pos))
        divider.bind(size=lambda *_: setattr(divider._line, "size", divider.size))

        msg = Label(
            text=message,
            color=self._get_text_color(),
            halign="left",
            valign="middle",
            size_hint_y=None,
        )
        # Avoid size<->texture feedback loop: wrap by width only.
        msg.bind(width=lambda i, v: setattr(i, "text_size", (v, None)))
        msg.bind(texture_size=lambda i, v: setattr(i, "height", max(dp(46), v[1] + dp(10))))

        def style_button(btn, rgba, radius=9):
            btn.background_normal = ""
            btn.background_down = ""
            btn.background_color = (0, 0, 0, 0)
            with btn.canvas.before:
                Color(*rgba)
                btn._bg = RoundedRectangle(pos=btn.pos, size=btn.size, radius=[radius])
            btn.bind(pos=lambda *_: setattr(btn._bg, "pos", btn.pos))
            btn.bind(size=lambda *_: setattr(btn._bg, "size", btn.size))

        btn_row = BoxLayout(size_hint_y=None, height=dp(42), spacing=10)
        yes_btn = Button(text=yes_text, color=(1, 1, 1, 1))
        no_btn = Button(text="No", color=(1, 1, 1, 1))
        style_button(yes_btn, yes_color)
        style_button(no_btn, (0.35, 0.35, 0.35, 1))

        btn_row.add_widget(yes_btn)
        btn_row.add_widget(no_btn)

        layout.add_widget(header)
        layout.add_widget(divider)
        layout.add_widget(msg)
        layout.add_widget(Widget(size_hint_y=None, height=dp(2)))
        layout.add_widget(btn_row)

        popup = Popup(
            title="",
            title_size=0,
            separator_height=0,
            content=layout,
            size_hint=(0.84, None),
            height=dp(210),
            auto_dismiss=False,
        )
        popup.background = ""
        popup.background_color = (0, 0, 0, 0)
        popup.overlay_color = (0, 0, 0, 0.42)

        no_btn.bind(on_release=lambda *_: popup.dismiss())

        def _on_yes(*_):
            try:
                on_yes()
            finally:
                popup.dismiss()

        yes_btn.bind(on_release=_on_yes)
        popup.open()

    def confirm_delete(self, file_path, *args):
        if self._is_internal_hidden_entry(file_path):
            self.chat_screen.add_ai_message("Skipping internal file: .nomedia")
            return

        filename = os.path.basename(file_path)
        self._show_confirm_popup(
            title="Confirm Delete",
            message=f"Delete '{filename}'?",
            on_yes=lambda: self.remove_file(file_path),
            yes_text="Delete",
            yes_color=(0.8, 0.2, 0.2, 1),
        )

    def remove_file(self, file_path):
        try:
            if os.path.exists(file_path):
                os.remove(file_path)
                self._forget_original_path(file_path)
                self.chat_screen.add_ai_message(f"Removed: {os.path.basename(file_path)}")
            else:
                self.chat_screen.add_ai_message("File not found.")
        except Exception as e:
            self.chat_screen.add_ai_message(f"Error removing file: {e}")
        self.list_files()


    def _get_unhide_folder(self):
        candidates = []

        if platform == "android":
            try:
                from android.storage import primary_external_storage_path
                candidates.append(
                    os.path.join(primary_external_storage_path(), "Download", "StealthBOX_Unhidden")
                )
            except Exception:
                pass

            try:
                app = App.get_running_app()
                if app:
                    candidates.append(os.path.join(app.user_data_dir, "StealthBOX_Unhidden"))
            except Exception:
                pass
        else:
            candidates.append(os.path.join(os.path.expanduser("~"), "StealthBOX_Unhidden"))

        for folder in candidates:
            try:
                os.makedirs(folder, exist_ok=True)
                return folder
            except Exception:
                continue

        return None
    def _scan_media_file(self, file_path):
        if platform != "android" or not file_path:
            return

        try:
            from jnius import autoclass
            PythonActivity = autoclass("org.kivy.android.PythonActivity")
            MediaScannerConnection = autoclass("android.media.MediaScannerConnection")
            MediaScannerConnection.scanFile(PythonActivity.mActivity, [file_path], None, None)
        except Exception:
            Logger.exception("Media scan failed after unhide")

    def _restore_hidden_file(self, hidden_path, fallback_folder):
        filename = os.path.basename(hidden_path)

        original_folder = self._original_folder_for(hidden_path)
        if original_folder:
            original_dest = self._unique_path(original_folder, filename)
            try:
                shutil.move(hidden_path, original_dest)
                self._scan_media_file(original_dest)
                self._forget_original_path(hidden_path)
                return original_dest, "original"
            except Exception:
                Logger.exception("Restore to original folder failed; using fallback folder")

        fallback_dest = self._unique_path(fallback_folder, filename)
        shutil.move(hidden_path, fallback_dest)
        self._scan_media_file(fallback_dest)
        self._forget_original_path(hidden_path)
        return fallback_dest, "fallback"
    def confirm_unhide(self, file_path, *args):
        if self._is_internal_hidden_entry(file_path):
            self.chat_screen.add_ai_message("Skipping internal file: .nomedia")
            return

        filename = os.path.basename(file_path)
        self._show_confirm_popup(
            title="Confirm Unhide",
            message=f"Unhide '{filename}'?",
            on_yes=lambda: self.unhide_file(file_path),
            yes_text="Unhide",
            yes_color=(0.2, 0.6, 1, 1),
        )

    def unhide_file(self, file_path):
        unhidden_folder = self._get_unhide_folder()
        if not unhidden_folder:
            self.chat_screen.add_ai_message("Error unhiding file: destination folder not writable.")
            self.list_files()
            return

        try:
            if os.path.exists(file_path):
                dest, mode = self._restore_hidden_file(file_path, unhidden_folder)
                if mode == "original":
                    self.chat_screen.add_ai_message("NO")
                else:
                    self.chat_screen.add_ai_message("NO")
            else:
                self.chat_screen.add_ai_message("File not found.")
        except Exception as e:
            self.chat_screen.add_ai_message(f"Error unhiding file: {e}")
        self.list_files()
    # ---------- Multi-select operations ----------
    def confirm_delete_selected(self):
        self.selected_files = {
            p for p in self.selected_files if not self._is_internal_hidden_entry(p)
        }

        if not self.selected_files:
            self.chat_screen.add_ai_message("No files selected.")
            return

        count = len(self.selected_files)
        self._show_confirm_popup(
            title="Confirm Delete",
            message=f"Delete {count} selected file(s)?",
            on_yes=self.delete_selected_files,
            yes_text="Delete",
            yes_color=(0.8, 0.2, 0.2, 1),
        )

    def delete_selected_files(self):
        for path in list(self.selected_files):
            if self._is_internal_hidden_entry(path):
                continue
            try:
                if os.path.exists(path):
                    os.remove(path)
                    self._forget_original_path(path)
                    self.chat_screen.add_ai_message(f"Removed: {os.path.basename(path)}")
            except Exception as e:
                self.chat_screen.add_ai_message(f"Error removing {os.path.basename(path)}: {e}")
        self._exit_selection_mode()
    def confirm_unhide_selected(self):
        self.selected_files = {
            p for p in self.selected_files if not self._is_internal_hidden_entry(p)
        }

        if not self.selected_files:
            self.chat_screen.add_ai_message("No files selected.")
            return

        count = len(self.selected_files)
        self._show_confirm_popup(
            title="Confirm Unhide",
            message=f"Unhide {count} selected file(s)?",
            on_yes=self.unhide_selected_files,
            yes_text="Unhide",
            yes_color=(0.2, 0.6, 1, 1),
        )
    def unhide_selected_files(self):
        if not self.selected_files:
            self.chat_screen.add_ai_message("No files selected.")
            return

        unhidden_folder = self._get_unhide_folder()
        if not unhidden_folder:
            self.chat_screen.add_ai_message("Error unhiding files: destination folder not writable.")
            self._exit_selection_mode()
            return

        any_unhidden = False
        for path in list(self.selected_files):
            if self._is_internal_hidden_entry(path):
                continue
            try:
                if os.path.exists(path):
                    self._restore_hidden_file(path, unhidden_folder)
                    any_unhidden = True
            except Exception as e:
                self.chat_screen.add_ai_message(f"Error unhiding {os.path.basename(path)}: {e}")

        if any_unhidden:
            self.chat_screen.add_ai_message("NO")

        self._exit_selection_mode()
    # ---------- Command Settings popup (fix for kv button) ----------
    def open_settings(self):
        # local import so we don't rely on top-level import changes
        from kivy.uix.textinput import TextInput

        layout = BoxLayout(orientation='vertical', padding=10, spacing=12)

        # Title
        title = Label(text="Change Commands", font_size=18, color=self._get_text_color(), size_hint_y=None, height=30)
        layout.add_widget(title)

        # --- Row: Hide command (label + textbox) ---
        row_hide = BoxLayout(size_hint_y=None, height=48, spacing=10)
        lbl_hide = Label(text="Hide Command:", size_hint_x=None, width=140, color=self._get_text_color(), halign='left', valign='middle')
        lbl_hide.text_size = (lbl_hide.width, None)
        hide_input = TextInput(text=self.chat_screen.message_handler.hide_command,
                            multiline=False,
                            size_hint_x=1,
                            background_normal='',
                            background_color=(0.2, 0.2, 0.2, 1) if self.chat_screen.theme_mode == "dark" else (1,1,1,1),
                            foreground_color=self._get_text_color())
        row_hide.add_widget(lbl_hide)
        row_hide.add_widget(hide_input)
        layout.add_widget(row_hide)

        # --- Row: Unhide command (label + textbox) ---
        row_unhide = BoxLayout(size_hint_y=None, height=48, spacing=10)
        lbl_unhide = Label(text="Unhide Command:", size_hint_x=None, width=140, color=self._get_text_color(), halign='left', valign='middle')
        lbl_unhide.text_size = (lbl_unhide.width, None)
        unhide_input = TextInput(text=self.chat_screen.message_handler.unhide_command,
                                 multiline=False,
                                 size_hint_x=1,
                                 background_normal='',
                                 background_color=(0.2, 0.2, 0.2, 1) if self.chat_screen.theme_mode == "dark" else (1,1,1,1),
                                 foreground_color=self._get_text_color())
        row_unhide.add_widget(lbl_unhide)
        row_unhide.add_widget(unhide_input)
        layout.add_widget(row_unhide)

        # Spacer
        layout.add_widget(Widget(size_hint_y=None, height=6))

        # Save button (full width)
        save_btn = Button(text="Save", size_hint_y=None, height=44,
                          background_normal='',
                          background_color=(0.2, 0.6, 1, 1),
                          color=(1,1,1,1))
        popup = Popup(title="Command Settings", content=layout, size_hint=(0.8, 0.6),
                      background_color=self._get_panel_color())

        def save_changes(_):
            hide_cmd = hide_input.text.strip() or "hide"
            unhide_cmd = unhide_input.text.strip() or "unhide"
            self.chat_screen.message_handler.update_commands(hide_cmd, unhide_cmd)
            popup.dismiss()

        save_btn.bind(on_release=save_changes)
        layout.add_widget(save_btn)

        popup.open()


    # ---------- Theme helpers ----------
    def _get_panel_color(self):
        if getattr(self.chat_screen, "theme_mode", "light") == "dark":
            return (0.08, 0.08, 0.08, 1)
        return (0.95, 0.95, 0.95, 1)

    def _get_card_color(self):
        if getattr(self.chat_screen, "theme_mode", "light") == "dark":
            return (0.14, 0.14, 0.14, 1)
        return (1, 1, 1, 1)

    def _get_text_color(self):
        if getattr(self.chat_screen, "theme_mode", "light") == "dark":
            return (1, 1, 1, 1)
        return (0, 0, 0, 1)

    def _update_panel_background(self):
        panel = self.chat_screen.ids.file_panel
        rgba = self._get_panel_color()

        # Reuse same canvas instructions to avoid stacking overlays.
        if hasattr(panel, "_panel_bg_color") and hasattr(panel, "bg"):
            panel._panel_bg_color.rgba = rgba
            panel.bg.pos = panel.pos
            panel.bg.size = panel.size
            return

        with panel.canvas.before:
            panel._panel_bg_color = Color(*rgba)
            panel.bg = RoundedRectangle(pos=panel.pos, size=panel.size, radius=[10])

        if not getattr(panel, "_panel_bg_bound", False):
            panel.bind(pos=lambda *_: setattr(panel.bg, "pos", panel.pos))
            panel.bind(size=lambda *_: setattr(panel.bg, "size", panel.size))
            panel._panel_bg_bound = True


