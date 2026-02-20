"""
NexMesh Telegram Bot — Phone ↔ Mac Bridge.

Features:
  - Send voice/text commands from phone → execute on Mac
  - Biometric auth confirmation (phone's Telegram is fingerprint-locked)
  - File transfer: Mac → Phone, Phone → Mac
  - Browse Mac files from phone
  - Real-time status and notifications
  - Voice notes transcription (phone mic → text command)

Setup:
  1. Create bot via @BotFather on Telegram → get token
  2. Run: nexmesh setup → enter Telegram bot token
  3. Start bot: nexmesh live (runs bot alongside dashboard)
  4. Open your bot on phone → /start → pairs automatically

Security:
  - Only the FIRST user to /start becomes the owner
  - All other users are ignored
  - Sensitive actions pop up [✅ Allow] [❌ Deny] buttons on phone
  - Phone's Telegram app is biometric-locked (user enables in Telegram settings)
"""

import asyncio
import json
import logging
import mimetypes
import os
import threading
import time
from pathlib import Path
from typing import Optional

logger = logging.getLogger("nexmesh.telegram")

# Telegram API base
API_BASE = "https://api.telegram.org/bot{token}"


class TelegramBot:
    """
    Telegram bot for NexMesh phone ↔ Mac communication.
    Uses long polling (no webhook needed, works behind NAT).
    """

    def __init__(self, token: str, gateway=None, auth_manager=None, config: dict = None):
        self.token = token
        self.gateway = gateway
        self.auth = auth_manager
        self.config = config or {}
        self.api_base = API_BASE.format(token=token)
        self.running = False
        self.offset = 0
        self._thread = None

        # File paths for phone access
        self.shared_dir = Path.home() / "NexMesh-Shared"
        self.shared_dir.mkdir(parents=True, exist_ok=True)

        # Pending file list for inline button callbacks
        self._pending_files = []

        # Wire up auth callback
        if self.auth:
            self.auth.telegram_confirm_callback = self._send_auth_confirmation

        logger.info("Telegram bot initialized")

    # ── HTTP Helpers ─────────────────────────────────────────

    def _api(self, method: str, data: dict = None, files: dict = None) -> dict:
        """Call Telegram Bot API."""
        import requests
        url = f"{self.api_base}/{method}"
        try:
            if files:
                resp = requests.post(url, data=data or {}, files=files, timeout=30)
            else:
                resp = requests.post(url, json=data, timeout=30)
            result = resp.json()
            if not result.get("ok"):
                logger.error(f"Telegram API error: {result}")
            return result
        except Exception as e:
            logger.error(f"Telegram API call failed: {e}")
            return {"ok": False, "error": str(e)}

    def _send_message(self, chat_id: int, text: str, reply_markup: dict = None,
                      parse_mode: str = "HTML") -> dict:
        """Send a text message."""
        data = {"chat_id": chat_id, "text": text, "parse_mode": parse_mode}
        if reply_markup:
            data["reply_markup"] = reply_markup
        return self._api("sendMessage", data)

    def _send_document(self, chat_id: int, file_path: str, caption: str = "") -> dict:
        """Send a file."""
        with open(file_path, "rb") as f:
            return self._api("sendDocument",
                             data={"chat_id": chat_id, "caption": caption},
                             files={"document": (os.path.basename(file_path), f)})

    def _answer_callback(self, callback_id: str, text: str = "") -> dict:
        """Answer an inline keyboard callback."""
        return self._api("answerCallbackQuery", {"callback_query_id": callback_id, "text": text})

    def _download_file(self, file_id: str, dest_dir: str = None) -> Optional[str]:
        """Download a file from Telegram."""
        import requests

        result = self._api("getFile", {"file_id": file_id})
        if not result.get("ok"):
            return None

        file_path = result["result"]["file_path"]
        file_name = os.path.basename(file_path)
        url = f"https://api.telegram.org/file/bot{self.token}/{file_path}"

        dest = Path(dest_dir or str(self.shared_dir)) / file_name
        resp = requests.get(url, timeout=30)
        dest.write_bytes(resp.content)
        return str(dest)

    # ── Bot Loop ─────────────────────────────────────────────

    def start(self):
        """Start the bot in a background thread."""
        if self.running:
            return
        self.running = True
        self._thread = threading.Thread(target=self._poll_loop, daemon=True, name="telegram-bot")
        self._thread.start()

        # Verify bot token
        me = self._api("getMe")
        if me.get("ok"):
            bot_name = me["result"].get("username", "unknown")
            logger.info(f"Telegram bot started: @{bot_name}")
            print(f"  📱 Telegram bot: @{bot_name}")
            print(f"     Open https://t.me/{bot_name} on your phone")
        else:
            logger.error("Invalid Telegram bot token!")
            self.running = False

    def stop(self):
        self.running = False
        if self._thread:
            self._thread.join(timeout=5)

    def _poll_loop(self):
        """Long polling loop for receiving messages."""
        while self.running:
            try:
                result = self._api("getUpdates", {
                    "offset": self.offset,
                    "timeout": 20,
                    "allowed_updates": ["message", "callback_query"],
                })

                if result.get("ok") and result.get("result"):
                    for update in result["result"]:
                        self.offset = update["update_id"] + 1
                        self._handle_update(update)

            except Exception as e:
                logger.error(f"Poll error: {e}")
                time.sleep(5)

    # ── Update Handler ───────────────────────────────────────

    def _handle_update(self, update: dict):
        """Route incoming Telegram update."""
        # Callback query (inline button press)
        if "callback_query" in update:
            self._handle_callback(update["callback_query"])
            return

        msg = update.get("message")
        if not msg:
            return

        chat_id = msg["chat"]["id"]
        user_id = msg["from"]["id"]
        user_name = msg["from"].get("first_name", "User")

        # Security: only respond to owner
        if self.auth and self.auth.owner_telegram_id:
            if not self.auth.is_owner(user_id):
                self._send_message(chat_id, "⛔ Unauthorized. This bot is paired with another device.")
                return
        elif self.auth:
            # First user becomes owner (auto-pair)
            self.auth.set_owner(user_id, user_name)
            logger.info(f"Auto-paired with {user_name} (ID: {user_id})")

        # Text message
        if "text" in msg:
            self._handle_text(chat_id, user_id, msg["text"])

        # Voice note (transcribe → execute)
        elif "voice" in msg:
            self._handle_voice(chat_id, msg["voice"])

        # Document/file upload (phone → Mac)
        elif "document" in msg:
            self._handle_file_upload(chat_id, msg["document"], msg.get("caption", ""))

        # Photo
        elif "photo" in msg:
            self._handle_photo_upload(chat_id, msg["photo"])

    # ── Text Commands ────────────────────────────────────────

    def _handle_text(self, chat_id: int, user_id: int, text: str):
        """Handle text message or command."""
        text = text.strip()

        # Bot commands
        if text.startswith("/"):
            self._handle_command(chat_id, user_id, text)
            return

        # Smart file requests ("send me pdfs from downloads")
        file_result = self._try_file_request(chat_id, text)
        if file_result:
            return

        # Natural language → NexMesh gateway
        self._execute_command(chat_id, text)

    def _handle_command(self, chat_id: int, user_id: int, text: str):
        """Handle /slash commands."""
        parts = text.split(maxsplit=1)
        cmd = parts[0].lower()
        args = parts[1] if len(parts) > 1 else ""

        if cmd == "/start":
            self._cmd_start(chat_id, user_id)
        elif cmd == "/help":
            self._cmd_help(chat_id)
        elif cmd == "/status":
            self._cmd_status(chat_id)
        elif cmd == "/files":
            self._cmd_files(chat_id, args)
        elif cmd == "/get":
            self._cmd_get_file(chat_id, args)
        elif cmd == "/desktop":
            self._cmd_files(chat_id, str(Path.home() / "Desktop"))
        elif cmd == "/documents":
            self._cmd_files(chat_id, str(Path.home() / "Documents"))
        elif cmd == "/downloads":
            self._cmd_files(chat_id, str(Path.home() / "Downloads"))
        elif cmd == "/screenshot":
            self._cmd_screenshot(chat_id)
        elif cmd == "/setpin":
            self._cmd_set_pin(chat_id, args)
        elif cmd == "/auth":
            self._cmd_auth_status(chat_id)
        elif cmd == "/shared":
            self._cmd_files(chat_id, str(self.shared_dir))
        elif cmd == "/find":
            if args:
                parts2 = args.split(maxsplit=1)
                file_type = parts2[0].lower()
                folder = parts2[1].lower() if len(parts2) > 1 else None
                self._smart_file_list(chat_id, file_type, folder)
            else:
                self._send_message(chat_id, "Usage: /find pdf downloads")
        elif cmd == "/pdfs":
            self._smart_file_list(chat_id, "pdf", args.lower() if args else None)
        elif cmd == "/photos":
            self._smart_file_list(chat_id, "photos", args.lower() if args else None)
        elif cmd == "/videos":
            self._smart_file_list(chat_id, "videos", args.lower() if args else None)
        elif cmd == "/docs":
            self._smart_file_list(chat_id, "documents", args.lower() if args else None)
        else:
            # Treat unknown commands as natural language
            self._execute_command(chat_id, text[1:])

    def _cmd_start(self, chat_id: int, user_id: int):
        """Welcome message and pairing."""
        self._send_message(chat_id, """
🧠 <b>NexMesh Connected!</b>

Your phone is now linked to your Mac.

<b>🎙️ Voice:</b> Send a voice note — I'll transcribe and execute it.

<b>⌨️ Text:</b> Type any command naturally:
• <i>Check my emails</i>
• <i>Send whatsapp to Mom saying I'll be late</i>
• <i>Play lofi on youtube</i>
• <i>Write a leave application in pdf</i>

<b>📁 Files:</b>
• /desktop — Browse Desktop files
• /documents — Browse Documents
• /downloads — Browse Downloads
• /get &lt;path&gt; — Send file to phone
• Upload any file here → saves to Mac

<b>🔐 Security:</b>
• /setpin &lt;code&gt; — Set security PIN
• /auth — Check auth status
• Sensitive actions require your approval ✅

<b>📊 Status:</b>
• /status — NexMesh status
• /screenshot — Mac screenshot

Enable <b>Telegram Passcode Lock</b> with Biometrics:
Settings → Privacy → Passcode Lock → Enable Face ID/Fingerprint
This makes every auth confirmation biometric-secured! 🔒
""")

    def _cmd_help(self, chat_id: int):
        self._send_message(chat_id, """
<b>📋 NexMesh Commands</b>

<b>Just type naturally:</b>
• <i>Open chrome</i>
• <i>Google python tutorials</i>
• <i>Post on twitter: hello world</i>
• <i>What time is it</i>

<b>Slash commands:</b>
/status — Mesh status & stats
/files [path] — Browse files
/desktop — Desktop files
/documents — Documents files
/downloads — Downloads files
/get &lt;path&gt; — Send file to phone
/screenshot — Mac screenshot
/setpin &lt;code&gt; — Set security PIN
/auth — Auth status
/shared — Shared folder (phone uploads)
/help — This message
""")

    def _cmd_status(self, chat_id: int):
        """Send NexMesh status."""
        if not self.gateway:
            self._send_message(chat_id, "Gateway not connected.")
            return

        result = self.gateway.process_message("status")
        text = result.get("text", "Unknown status")

        auth_status = ""
        if self.auth:
            s = self.auth.get_status()
            auth_status = (
                f"\n\n🔐 <b>Auth:</b>\n"
                f"  PIN: {'✅ Set' if s['has_pin'] else '❌ Not set'}\n"
                f"  Owner: {'✅ Paired' if s['owner_paired'] else '❌ Not paired'}\n"
                f"  Sessions: {s['active_sessions']}\n"
                f"  Pending: {s['pending_requests']}"
            )

        self._send_message(chat_id, f"📊 <b>NexMesh Status</b>\n\n{text}{auth_status}")

    def _cmd_files(self, chat_id: int, path_str: str = ""):
        """List files in a directory."""
        path = Path(path_str) if path_str else Path.home() / "Desktop"
        if not path.exists():
            self._send_message(chat_id, f"❌ Path not found: {path}")
            return

        if path.is_file():
            # Send the file directly
            self._send_document(chat_id, str(path), f"📄 {path.name}")
            return

        # List directory
        entries = sorted(path.iterdir(), key=lambda p: (p.is_file(), p.name.lower()))
        lines = [f"📂 <b>{path.name or path}</b>\n"]

        dirs = []
        files = []
        for entry in entries[:40]:
            if entry.name.startswith("."):
                continue
            if entry.is_dir():
                dirs.append(f"📁 {entry.name}/")
            else:
                size = entry.stat().st_size
                size_str = self._format_size(size)
                files.append(f"📄 {entry.name} ({size_str})")

        for d in dirs[:15]:
            lines.append(d)
        for f in files[:25]:
            lines.append(f)

        lines.append(f"\n<i>To download: /get {path}/filename</i>")
        self._send_message(chat_id, "\n".join(lines))

    def _cmd_get_file(self, chat_id: int, path_str: str):
        """Send a file from Mac to phone."""
        if not path_str:
            self._send_message(chat_id, "Usage: /get ~/Desktop/report.pdf")
            return

        # Expand ~ and resolve
        path = Path(path_str).expanduser().resolve()
        if not path.exists():
            self._send_message(chat_id, f"❌ File not found: {path}")
            return

        if path.is_dir():
            self._cmd_files(chat_id, str(path))
            return

        size = path.stat().st_size
        if size > 50 * 1024 * 1024:  # 50MB Telegram limit
            self._send_message(chat_id, f"❌ File too large ({self._format_size(size)}). Max: 50MB.")
            return

        self._send_message(chat_id, f"📤 Sending: {path.name} ({self._format_size(size)})...")
        self._send_document(chat_id, str(path), f"📄 {path.name}")

    def _cmd_screenshot(self, chat_id: int):
        """Take and send Mac screenshot."""
        import subprocess
        import tempfile

        self._send_message(chat_id, "📸 Taking screenshot...")

        with tempfile.NamedTemporaryFile(suffix=".png", delete=False) as f:
            tmp_path = f.name

        try:
            import platform
            if platform.system() == "Darwin":
                subprocess.run(["screencapture", "-x", tmp_path], timeout=10)
            elif platform.system() == "Linux":
                subprocess.run(["scrot", tmp_path], timeout=10)
            else:
                self._send_message(chat_id, "❌ Screenshot not supported on this OS.")
                return

            if os.path.exists(tmp_path) and os.path.getsize(tmp_path) > 0:
                with open(tmp_path, "rb") as f:
                    self._api("sendPhoto",
                              data={"chat_id": chat_id, "caption": "🖥️ Mac Screenshot"},
                              files={"photo": ("screenshot.png", f)})
            else:
                self._send_message(chat_id, "❌ Screenshot failed.")
        finally:
            try:
                os.unlink(tmp_path)
            except Exception:
                pass

    def _cmd_set_pin(self, chat_id: int, pin: str):
        """Set security PIN."""
        if not self.auth:
            self._send_message(chat_id, "Auth not enabled.")
            return
        pin = pin.strip()
        if len(pin) < 4:
            self._send_message(chat_id, "PIN must be at least 4 digits. Usage: /setpin 1234")
            return
        if not pin.isdigit():
            self._send_message(chat_id, "PIN must be numbers only. Usage: /setpin 1234")
            return

        self.auth.set_pin(pin)
        self._send_message(chat_id, "✅ PIN set successfully! This will be required for critical actions.")

    def _cmd_auth_status(self, chat_id: int):
        """Show auth status."""
        if not self.auth:
            self._send_message(chat_id, "Auth not configured.")
            return
        s = self.auth.get_status()
        self._send_message(chat_id, f"""
🔐 <b>Auth Status</b>

Enabled: {'✅' if s['enabled'] else '❌'}
PIN: {'✅ Set' if s['has_pin'] else '❌ Not set (/setpin XXXX)'}
Owner: {'✅ Paired' if s['owner_paired'] else '❌ Not paired'}
Active Sessions: {s['active_sessions']}
Pending Requests: {s['pending_requests']}

<b>Tip:</b> Enable Telegram Passcode Lock with Biometrics for max security:
Settings → Privacy → Passcode Lock → Face ID / Fingerprint
""")

    # ── File Uploads (Phone → Mac) ───────────────────────────

    def _handle_file_upload(self, chat_id: int, document: dict, caption: str):
        """Save a file uploaded from phone to Mac."""
        file_id = document["file_id"]
        file_name = document.get("file_name", f"upload_{int(time.time())}")
        file_size = document.get("file_size", 0)

        self._send_message(chat_id, f"📥 Receiving: {file_name} ({self._format_size(file_size)})...")

        saved_path = self._download_file(file_id)
        if saved_path:
            # Rename to original name
            dest = self.shared_dir / file_name
            os.rename(saved_path, str(dest))
            self._send_message(chat_id, f"✅ Saved to Mac: {dest}")
        else:
            self._send_message(chat_id, "❌ Download failed.")

    def _handle_photo_upload(self, chat_id: int, photos: list):
        """Save a photo from phone."""
        # Get highest resolution
        photo = photos[-1]
        file_id = photo["file_id"]

        saved_path = self._download_file(file_id)
        if saved_path:
            dest = self.shared_dir / f"photo_{int(time.time())}.jpg"
            os.rename(saved_path, str(dest))
            self._send_message(chat_id, f"✅ Photo saved: {dest}")

    # ── Voice Notes ──────────────────────────────────────────

    def _handle_voice(self, chat_id: int, voice: dict):
        """Download voice note, transcribe, and execute as command."""
        file_id = voice["file_id"]
        duration = voice.get("duration", 0)

        self._send_message(chat_id, f"🎙️ Voice note ({duration}s) — transcribing...")

        # Download voice file
        voice_path = self._download_file(file_id)
        if not voice_path:
            self._send_message(chat_id, "❌ Couldn't download voice note.")
            return

        # Transcribe with Whisper or Google
        text = self._transcribe_voice(voice_path)

        # Clean up
        try:
            os.unlink(voice_path)
        except Exception:
            pass

        if not text:
            self._send_message(chat_id, "❌ Couldn't transcribe voice. Try typing instead.")
            return

        self._send_message(chat_id, f"🎙️ Heard: <i>\"{text}\"</i>\n\nProcessing...")
        self._execute_command(chat_id, text)

    def _transcribe_voice(self, file_path: str) -> str:
        """Transcribe a voice file to text."""
        # Try Whisper first (offline)
        try:
            import whisper
            model = whisper.load_model("base")
            result = model.transcribe(file_path)
            return result.get("text", "").strip()
        except ImportError:
            pass

        # Try speech_recognition with Google
        try:
            import speech_recognition as sr
            import subprocess

            # Convert OGG/OGA to WAV (Telegram sends OGG)
            wav_path = file_path + ".wav"
            subprocess.run(
                ["ffmpeg", "-i", file_path, "-ar", "16000", "-ac", "1", wav_path, "-y"],
                capture_output=True, timeout=10,
            )

            r = sr.Recognizer()
            with sr.AudioFile(wav_path) as source:
                audio = r.record(source)
            text = r.recognize_google(audio)

            try:
                os.unlink(wav_path)
            except Exception:
                pass

            return text.strip()
        except Exception as e:
            logger.warning(f"Voice transcription failed: {e}")
            return ""


    # ── Smart File Requests ─────────────────────────────────

    FILE_TYPES = {
        "pdf": [".pdf"], "pdfs": [".pdf"],
        "document": [".pdf",".docx",".doc",".txt",".rtf",".odt"],
        "documents": [".pdf",".docx",".doc",".txt",".rtf",".odt"],
        "doc": [".docx",".doc"], "docs": [".docx",".doc"],
        "word": [".docx",".doc"],
        "excel": [".xlsx",".xls",".csv"],
        "spreadsheet": [".xlsx",".xls",".csv"], "spreadsheets": [".xlsx",".xls",".csv"],
        "ppt": [".pptx",".ppt"], "presentation": [".pptx",".ppt",".key"],
        "photo": [".jpg",".jpeg",".png",".heic",".webp",".gif"],
        "photos": [".jpg",".jpeg",".png",".heic",".webp",".gif"],
        "image": [".jpg",".jpeg",".png",".heic",".webp",".gif"],
        "images": [".jpg",".jpeg",".png",".heic",".webp",".gif"],
        "picture": [".jpg",".jpeg",".png",".heic",".webp",".gif"],
        "pictures": [".jpg",".jpeg",".png",".heic",".webp",".gif"],
        "video": [".mp4",".mov",".avi",".mkv",".webm"],
        "videos": [".mp4",".mov",".avi",".mkv",".webm"],
        "audio": [".mp3",".wav",".m4a",".flac",".aac",".ogg"],
        "music": [".mp3",".wav",".m4a",".flac",".aac"],
        "zip": [".zip",".tar",".gz",".rar",".7z"],
        "archive": [".zip",".tar",".gz",".rar",".7z"],
        "code": [".py",".js",".ts",".go",".java",".c",".cpp",".html",".css"],
        "text": [".txt",".md",".log"],
        "file": None, "files": None, "everything": None, "all": None,
    }

    FOLDER_ALIASES = {
        "downloads": "Downloads", "download": "Downloads",
        "desktop": "Desktop", "documents": "Documents", "docs": "Documents",
        "pictures": "Pictures", "photos": "Pictures",
        "movies": "Movies", "videos": "Movies", "music": "Music",
        "home": "", "shared": "NexMesh-Shared", "nexmesh": "NexMesh-Shared",
    }

    def _try_file_request(self, chat_id: int, text: str) -> bool:
        """Detect natural language file requests."""
        import re
        low = text.lower().strip()
        m = re.match(
            r"(?:send|get|show|list|find|fetch|give)\s+(?:me\s+)?(?:the\s+|my\s+|all\s+)?"
            r"(\w+)\s+(?:from|in|on|at)\s+(?:my\s+)?(\w+)", low)
        if m:
            ft, fld = m.group(1).strip(), m.group(2).strip()
            if ft in self.FILE_TYPES or fld in self.FOLDER_ALIASES:
                self._smart_file_list(chat_id, ft, fld)
                return True
        m = re.match(r"(?:send|get|show|list|find|fetch)\s+(?:me\s+)?(?:the\s+|my\s+|all\s+)?(\w+)$", low)
        if m and m.group(1).strip() in self.FILE_TYPES:
            self._smart_file_list(chat_id, m.group(1).strip(), None)
            return True
        m = re.match(r"(?:what|which|any)\s+(\w+)\s+(?:do\s+i\s+have|are\s+there|are)\s+(?:in|on|at)\s+(?:my\s+)?(\w+)", low)
        if m and m.group(1).strip() in self.FILE_TYPES:
            self._smart_file_list(chat_id, m.group(1).strip(), m.group(2).strip())
            return True
        m = re.match(r"(\w+)\s+(?:in|on|from)\s+(?:my\s+)?(\w+)$", low)
        if m and m.group(1).strip() in self.FILE_TYPES and m.group(2).strip() in self.FOLDER_ALIASES:
            self._smart_file_list(chat_id, m.group(1).strip(), m.group(2).strip())
            return True
        return False

    def _smart_file_list(self, chat_id: int, file_type: str, folder: str = None):
        """Search for files and present as tappable buttons."""
        extensions = self.FILE_TYPES.get(file_type)
        folders_to_search = []
        if folder and folder in self.FOLDER_ALIASES:
            alias = self.FOLDER_ALIASES[folder]
            folders_to_search.append(Path.home() / alias if alias else Path.home())
        elif folder:
            p = Path.home() / folder
            if p.exists(): folders_to_search.append(p)
            else: folders_to_search.append(Path.home() / folder.title())
        else:
            for alias in ["Downloads","Desktop","Documents","NexMesh-Shared"]:
                p = Path.home() / alias
                if p.exists(): folders_to_search.append(p)
        found = []
        for search_dir in folders_to_search:
            if not search_dir.exists(): continue
            try:
                for f in search_dir.iterdir():
                    if f.name.startswith(".") or f.is_dir(): continue
                    if extensions is None or f.suffix.lower() in extensions:
                        size = f.stat().st_size
                        if size > 0:
                            found.append({"name":f.name,"path":str(f),"size":size,"folder":search_dir.name,"mtime":f.stat().st_mtime})
            except PermissionError: continue
        found.sort(key=lambda x: x["mtime"], reverse=True)
        if not found:
            tl = file_type if file_type not in ("file","files","everything","all") else "files"
            self._send_message(chat_id, f"\U0001f4ed No {tl} found in {folder or 'common folders'}.")
            return
        found = found[:20]
        tl = file_type.upper() if file_type not in ("file","files","everything","all") else "Files"
        fl = folder.title() if folder else "All Folders"
        lines = [f"\U0001f4c2 <b>{tl} in {fl}</b> ({len(found)} found)\n"]
        buttons = []
        for i, f in enumerate(found):
            ss = self._format_size(f["size"])
            lines.append(f"{i+1}. \U0001f4c4 {f['name']} ({ss}) — <i>{f['folder']}</i>")
            if i < 8:
                buttons.append([{"text": f"\U0001f4e4 {f['name'][:30]}", "callback_data": f"file:send:{i}"}])
        total_size = sum(f["size"] for f in found[:8])
        if len(found) > 1 and total_size < 50*1024*1024:
            buttons.append([{"text": f"\U0001f4e6 Send All ({len(found[:8])} files)", "callback_data": "file:sendall"}])
        lines.append(f"\n<i>Tap a button to receive the file.</i>")
        keyboard = {"inline_keyboard": buttons} if buttons else None
        self._pending_files = found[:8]
        self._send_message(chat_id, "\n".join(lines), reply_markup=keyboard)

    # ── Command Execution ────────────────────────────────────

    def _execute_command(self, chat_id: int, text: str):
        """Execute a command through the NexMesh gateway."""
        if not self.gateway:
            self._send_message(chat_id, "\u274c Gateway not connected.")
            return

        import re
        # Auto-detect doc requests and force PDF format
        doc_match = re.match(
            r"^(?:write|create|draft|make|generate)\s+(?:me\s+)?(?:a\s+|an\s+)?(.+?)(?:\s+in\s+(?:pdf|docx|doc|word)\s*(?:format|file)?)?$",
            text.strip(), re.I)
        is_doc_request = False
        if doc_match:
            content_desc = doc_match.group(1).strip()
            doc_kw = ["letter","resume","cv","application","report","essay","proposal","memo",
                       "email","invoice","receipt","contract","agreement","cover letter","sop",
                       "bio","profile","note","summary","plan","agenda","minutes",
                       "certificate","reference","recommendation"]
            if any(kw in content_desc.lower() for kw in doc_kw):
                is_doc_request = True
                if not re.search(r"\b(pdf|docx|doc|word)\b", text.lower()):
                    text = f"{text} in pdf format"

        if self.auth:
            router = self.gateway.router
            decision = router.route(text)
            auth_result = self.auth.check_auth(decision.reason, text)
            if auth_result["needs_confirm"]:
                self._send_message(chat_id, f"\u23f3 {auth_result['message']}")
                approved = self.auth.wait_for_auth(auth_result["request_id"], timeout=60)
                if not approved:
                    self._send_message(chat_id, "\u274c Action denied or timed out.")
                    return

        if is_doc_request:
            self._send_message(chat_id, "\U0001f4dd Generating document...")

        result = self.gateway.process_message(text, context={"skip_auth": True})
        route = result.get("route", "unknown")
        response = result.get("text", "No response")
        cost = result.get("cost", 0)
        latency = result.get("latency_ms", 0)
        route_emoji = {"edge":"\U0001f7e2","home":"\U0001f7e1","cloud":"\U0001f534"}.get(route, "\u26aa")
        cost_str = f"${cost:.4f}" if cost > 0 else "FREE"
        self._send_message(chat_id, f"{route_emoji} <b>[{route.upper()}]</b> ({cost_str}, {latency:.0f}ms)\n\n{response}")
        self._auto_send_generated_file(chat_id, response)

    def _auto_send_generated_file(self, chat_id: int, response: str):
        """Detect file paths in response and auto-send to phone."""
        import re
        patterns = [
            r"(?:PDF created|Document (?:created|saved)|Saved)[^:]*:\s*(.+\.(?:pdf|docx|doc|txt|html))",
            r"((?:/[^\s]+|~[^\s]+|/Users/[^\s]+)\.(?:pdf|docx|doc|txt|html))",
        ]
        for pattern in patterns:
            m = re.search(pattern, response)
            if m:
                file_path = m.group(1).strip()
                file_path = os.path.expanduser(file_path)
                if os.path.exists(file_path) and os.path.getsize(file_path) > 0:
                    size = os.path.getsize(file_path)
                    name = os.path.basename(file_path)
                    self._send_message(chat_id, f"\U0001f4e4 Sending <b>{name}</b> ({self._format_size(size)})...")
                    self._send_document(chat_id, file_path, f"\U0001f4c4 {name}")
                    return

    # ── Auth Confirmations (Biometric Bridge) ────────────────

    def _send_auth_confirmation(
        self, user_id: int, request_id: str, action_name: str,
        description: str, pin_required: bool
    ):
        """Send an inline keyboard confirmation to the user's phone."""
        level_emoji = "🔴" if pin_required else "🟡"
        text = (
            f"{level_emoji} <b>NexMesh Auth Request</b>\n\n"
            f"Action: <b>{action_name}</b>\n"
            f"Details: <i>{description[:200]}</i>\n"
        )
        if pin_required:
            text += "\n⚠️ This is a CRITICAL action. PIN required."

        keyboard = {
            "inline_keyboard": [
                [
                    {"text": "✅ Allow", "callback_data": f"auth:approve:{request_id}"},
                    {"text": "❌ Deny", "callback_data": f"auth:deny:{request_id}"},
                ]
            ]
        }

        self._send_message(user_id, text, reply_markup=keyboard)

    def _handle_callback(self, callback: dict):
        """Handle inline button press (auth approval/denial)."""
        callback_id = callback["id"]
        data = callback.get("data", "")
        user_id = callback["from"]["id"]

        # Verify owner
        if self.auth and not self.auth.is_owner(user_id):
            self._answer_callback(callback_id, "⛔ Unauthorized")
            return

        if data.startswith("auth:"):
            parts = data.split(":")
            if len(parts) >= 3:
                action = parts[1]  # approve or deny
                request_id = parts[2]

                approved = action == "approve"
                result = self.auth.resolve_auth(request_id, approved)

                self._answer_callback(callback_id, result["message"])

                # Update the message to show resolution
                chat_id = callback["message"]["chat"]["id"]
                message_id = callback["message"]["message_id"]
                status = "✅ APPROVED" if approved else "❌ DENIED"
                try:
                    self._api("editMessageText", {
                        "chat_id": chat_id,
                        "message_id": message_id,
                        "text": f"{callback['message']['text']}\n\n<b>→ {status}</b>",
                        "parse_mode": "HTML",
                    })
                except Exception:
                    pass

    # ── Notification Push (Mac → Phone) ──────────────────────

    def notify(self, text: str, urgent: bool = False):
        """Send a notification to the owner's phone."""
        if self.auth and self.auth.owner_telegram_id:
            prefix = "🚨" if urgent else "🔔"
            self._send_message(self.auth.owner_telegram_id, f"{prefix} {text}")

    def send_file_to_phone(self, file_path: str, caption: str = ""):
        """Send a file from Mac to the owner's phone."""
        if self.auth and self.auth.owner_telegram_id:
            self._send_document(self.auth.owner_telegram_id, file_path, caption)

    # ── Helpers ───────────────────────────────────────────────

    @staticmethod
    def _format_size(size: int) -> str:
        for unit in ["B", "KB", "MB", "GB"]:
            if size < 1024:
                return f"{size:.1f}{unit}" if unit != "B" else f"{size}{unit}"
            size /= 1024
        return f"{size:.1f}TB"
