"""
NexMesh Gateway — Central Orchestrator
Connects: Mesh Coordinator + Intelligence Router + AI Agent + Voice + Dashboard
"""

import asyncio
import json
import re
import time
import logging
import platform
import subprocess
from pathlib import Path
from typing import Optional

logger = logging.getLogger("nexmesh.gateway")

BANNER = r"""
 _   _           __  __           _     
| \ | | _____  _|  \/  | ___  ___| |__  
|  \| |/ _ \ \/ / |\/| |/ _ \/ __| '_ \ 
| |\  |  __/>  <| |  | |  __/\__ \ | | |
|_| \_|\___/_/\_\_|  |_|\___||___/_| |_|

  Distributed AI Nervous System v1.0.0
  One brain. Many devices. Automatic routing.
"""


class NexMeshGateway:
    """
    The central gateway that orchestrates the entire NexMesh system.
    
    Pipeline:
    1. Query arrives (from edge node, voice, chat, Telegram, webhook)
    2. Intelligence Router decides: edge / home / cloud
    3. Edge queries → instant local response
    4. Home queries → local Ollama or system tools
    5. Cloud queries → Claude/GPT/Gemini API
    6. Response delivered back to source (speaker, chat, Telegram)
    7. Memory updated, audit logged, cost tracked
    """

    def __init__(self, config: dict):
        self.config = config
        self.running = False
        self._start_time = time.time()

        # Core systems
        from .mesh_coordinator import MeshCoordinator
        from .intelligence_router import IntelligenceRouter

        self.mesh = MeshCoordinator(config)
        self.router = IntelligenceRouter(config, coordinator=self.mesh)
        self.mesh.router = self.router  # Wire router into mesh

        # Memory (SQLite with FTS5)
        self.memory = self._init_memory()

        # AI Agent (multi-model)
        self.agent = self._init_agent()

        # Web Commander (browser automation — lazy init)
        self.web_commander = None
        self._event_loop = None

        # Auth Manager
        self.auth = self._init_auth()

        # Telegram Bot (lazy init — starts when token available)
        self.telegram = None

        # Session
        self.session_id = f"session_{int(time.time())}"
        self.history: list[dict] = []

        logger.info("NexMesh Gateway initialized")

    def _init_auth(self):
        """Initialize authentication manager."""
        try:
            from security.auth_manager import AuthManager
            return AuthManager(self.config)
        except Exception as e:
            logger.warning(f"Auth init failed: {e}")
            return None

    def _init_telegram(self):
        """Initialize Telegram bot if token is configured."""
        if self.telegram is not None:
            return
        token = self.config.get("telegram_bot_token", "")
        if not token:
            return
        try:
            from channels.telegram_bot import TelegramBot
            self.telegram = TelegramBot(token, gateway=self, auth_manager=self.auth, config=self.config)
            self.telegram.start()
        except Exception as e:
            logger.warning(f"Telegram bot init failed: {e}")
            self.telegram = None

    def _init_web_commander(self):
        """Lazy-init browser automation on first web command."""
        if self.web_commander is not None:
            return
        try:
            from integrations.web_commander import WebCommander
            self.web_commander = WebCommander(self.config, self.agent)
            logger.info("Web Commander initialized (browser will start on first use)")
        except Exception as e:
            logger.warning(f"Web Commander init failed: {e}")
            self.web_commander = None

    def _init_memory(self):
        try:
            from .memory import MeshMemory
            return MeshMemory(self.config)
        except Exception as e:
            logger.warning(f"Memory init failed: {e}")
            return None

    def _init_agent(self):
        try:
            from .agent import MeshAgent
            return MeshAgent(self.config)
        except Exception as e:
            logger.warning(f"Agent init failed: {e}")
            return None

    # ── Main Message Pipeline ────────────────────────────────────

    def process_message(
        self,
        text: str,
        source_node: str = None,
        context: dict = None,
    ) -> dict:
        """
        Process a message through the full pipeline.
        Returns: {"text": str, "route": str, "cost": float, "latency_ms": float}
        """
        start = time.time()
        context = context or {}
        text = text.strip()

        if not text:
            return {"text": "I didn't catch that.", "route": "error", "cost": 0, "latency_ms": 0}

        # Step 1: Route the query
        decision = self.router.route(text, source_node=source_node, context=context)
        logger.info(f"Route: {decision.layer.value} | Reason: {decision.reason}")

        # Step 1.5: Auth check for sensitive actions
        skip_auth = context.get("skip_auth", False)  # Telegram bot handles its own auth
        if self.auth and self.auth.enabled and not skip_auth:
            auth_result = self.auth.check_auth(decision.reason, text)
            if auth_result["needs_confirm"]:
                # If Telegram is connected, wait for phone confirmation
                if self.telegram and self.auth.owner_telegram_id:
                    approved = self.auth.wait_for_auth(auth_result["request_id"], timeout=60)
                    if not approved:
                        elapsed = (time.time() - start) * 1000
                        return {
                            "text": "Action denied or timed out. Check your phone for the confirmation.",
                            "route": decision.layer.value,
                            "cost": 0,
                            "latency_ms": elapsed,
                        }
                # If no Telegram, proceed anyway (auth is advisory without phone)

        # Step 2: Execute based on route
        response_text = ""
        try:
            if decision.layer.value == "edge":
                response_text = self._handle_edge(text, decision)
            elif decision.layer.value == "home":
                response_text = self._handle_home(text, decision)
            elif decision.layer.value == "cloud":
                response_text = self._handle_cloud(text, decision)
        except Exception as e:
            logger.error(f"Pipeline error: {e}")
            # Try fallback
            if decision.fallback_layer:
                try:
                    if decision.fallback_layer.value == "home":
                        response_text = self._handle_home(text, decision)
                    elif decision.fallback_layer.value == "cloud":
                        response_text = self._handle_cloud(text, decision)
                except Exception as e2:
                    response_text = f"Sorry, I ran into an issue: {e2}"
            else:
                response_text = f"Sorry, I ran into an issue: {e}"

        # Step 3: Save to memory
        latency = (time.time() - start) * 1000
        if self.memory:
            try:
                self.memory.save_exchange(text, response_text, self.session_id)
            except Exception:
                pass

        # Step 4: Update stats
        if hasattr(self.mesh, 'stats'):
            self.mesh.stats.total_queries_today += 1
            if decision.layer.value in ("edge", "home"):
                self.mesh.stats.queries_local += 1
            else:
                self.mesh.stats.queries_cloud += 1
                self.mesh.stats.cost_today_usd += decision.estimated_cost_usd

        return {
            "text": response_text,
            "route": decision.layer.value,
            "model": decision.model or "local",
            "complexity": decision.complexity.value,
            "cost": decision.estimated_cost_usd,
            "latency_ms": round(latency, 1),
            "reason": decision.reason,
        }

    # ── Layer Handlers ───────────────────────────────────────────

    def _handle_edge(self, text: str, decision) -> str:
        """Handle trivial queries locally — no LLM needed."""
        low = text.lower()

        # Time
        if any(w in low for w in ["time", "clock"]):
            return time.strftime("It's %I:%M %p")

        # Date
        if any(w in low for w in ["date", "day", "today"]):
            return time.strftime("Today is %A, %B %d, %Y")

        # Basic math
        import re
        math_match = re.search(r'(\d+)\s*([+\-*/])\s*(\d+)', text)
        if math_match:
            a, op, b = float(math_match.group(1)), math_match.group(2), float(math_match.group(3))
            ops = {"+": a+b, "-": a-b, "*": a*b, "/": a/b if b else 0}
            result = ops.get(op, 0)
            return str(int(result)) if result == int(result) else f"{result:.2f}"

        # Status
        if any(w in low for w in ["status", "mesh", "nodes"]):
            status = self.mesh.get_mesh_status()
            s = status["stats"]
            return (
                f"Mesh: {s['online_nodes']}/{s['total_nodes']} nodes online. "
                f"Queries today: {s['queries_today']} "
                f"({s['queries_local']} local, {s['queries_cloud']} cloud). "
                f"Cost: ${s['cost_today']:.4f}"
            )

        # Hello
        if any(w in low for w in ["hello", "hi", "hey"]):
            return f"Hey! NexMesh is running with {self.mesh.stats.online_nodes} nodes online."

        # Fallback to home
        return self._handle_home(text, decision)

    def _handle_home(self, text: str, decision) -> str:
        """Handle on desktop — local LLM (Ollama) or system tools."""
        low = text.lower()

        # System tools (no LLM needed)
        tool_response = self._try_system_tool(text)
        if tool_response:
            return tool_response

        # Web automation (browser-based actions)
        web_response = self._try_web_command(text)
        if web_response:
            return web_response

        # Local LLM via Ollama
        if self.agent and decision.model:
            self.history.append({"role": "user", "content": text})
            response = self.agent.chat(
                text,
                model=decision.model,
                history=self.history[-10:],  # Last 10 messages for context
            )
            self.history.append({"role": "assistant", "content": response})
            return response

        # Direct agent (any available model)
        if self.agent:
            return self.agent.chat(text, history=self.history[-10:])

        return "Home node: no local LLM available. Install Ollama: brew install ollama && ollama pull llama3.2"

    def _handle_cloud(self, text: str, decision) -> str:
        """Handle via cloud API — Claude/GPT/Gemini."""
        if not self.agent:
            return "No AI provider configured. Run: nexmesh setup"

        self.history.append({"role": "user", "content": text})
        response = self.agent.chat(
            text,
            model=decision.model,
            history=self.history[-20:],  # More context for complex queries
        )
        self.history.append({"role": "assistant", "content": response})
        return response

    def _try_system_tool(self, text: str) -> Optional[str]:
        """Try to handle via system tools (no LLM needed)."""
        low = text.lower().strip()

        # ── "write X in pdf/docx format" → generate actual document file ──
        content_desc, doc_fmt = self._detect_doc_request(low)
        if content_desc and doc_fmt:
            return self._generate_document(content_desc, doc_fmt)

        # ── "write X in APP" → open app, generate content, type it ──
        write_match = re.match(
            r"^(write|type|draft|compose)\s+(.+?)\s+in\s+(word|ms\s*word|notes|notepad|textedit|pages)\s*$",
            low, re.I,
        )
        if write_match:
            content_desc = write_match.group(2).strip()
            app_keyword = re.sub(r'\s+', ' ', write_match.group(3).strip().lower())
            return self._write_in_app(content_desc, app_keyword)

        # ── "open [new/blank] [document/note] in APP" → open app + new doc ──
        new_doc_match = re.match(
            r"^open\s+(?:a\s+)?(?:new|blank|empty)?\s*(?:document|doc|file|note|sheet|presentation)?\s+in\s+(.+)$",
            low, re.I,
        )
        if new_doc_match:
            app_keyword = new_doc_match.group(1).strip()
            return self._open_app_new_doc(app_keyword)

        # ── "open blank document in word" variant (different word order) ──
        new_doc_match2 = re.match(
            r"^open\s+(?:a\s+)?(?:new|blank|empty)\s+(?:document|doc|file|note|sheet|presentation)\s+(?:in\s+)?(.+)$",
            low, re.I,
        )
        if new_doc_match2:
            app_keyword = new_doc_match2.group(1).strip()
            return self._open_app_new_doc(app_keyword)

        # ── "open APP" (simple app/URL/site open) ──
        open_match = re.match(r"^open\s+(.+)$", low)
        if open_match:
            target = open_match.group(1).strip()
            return self._open_target(target)

        # ── Screenshot ──
        if any(w in low for w in ["screenshot", "screen capture", "screencapture"]):
            return self._take_screenshot()

        # ── Lock screen ──
        if "lock" in low and any(w in low for w in ["screen", "computer", "mac", "pc"]):
            return self._lock_screen()

        # ── Volume ──
        vol_match = re.search(r"(volume|vol)\s+(up|down|mute|\d+)", low)
        if vol_match:
            return self._set_volume(vol_match.group(2))

        return None

    # ── App Aliases (shared across all handlers) ──────────────

    APP_ALIASES = {
        "word": "Microsoft Word", "ms word": "Microsoft Word",
        "microsoft word": "Microsoft Word",
        "excel": "Microsoft Excel", "ms excel": "Microsoft Excel",
        "powerpoint": "Microsoft PowerPoint", "ms powerpoint": "Microsoft PowerPoint",
        "ppt": "Microsoft PowerPoint",
        "chrome": "Google Chrome", "google chrome": "Google Chrome",
        "safari": "Safari", "firefox": "Firefox",
        "vscode": "Visual Studio Code", "code": "Visual Studio Code",
        "terminal": "Terminal", "iterm": "iTerm",
        "finder": "Finder",
        "spotify": "Spotify", "slack": "Slack",
        "teams": "Microsoft Teams", "ms teams": "Microsoft Teams",
        "zoom": "zoom.us",
        "notes": "Notes", "apple notes": "Notes",
        "notepad": "TextEdit", "textedit": "TextEdit",
        "pages": "Pages", "numbers": "Numbers", "keynote": "Keynote",
        "calendar": "Calendar", "reminders": "Reminders",
        "messages": "Messages", "mail": "Mail",
        "preview": "Preview", "photos": "Photos",
        "music": "Music", "podcasts": "Podcasts",
    }

    def _resolve_app(self, keyword: str) -> str:
        """Resolve an app keyword to its actual macOS app name."""
        keyword = re.sub(r'\s+', ' ', keyword.strip().lower())
        return self.APP_ALIASES.get(keyword, keyword.title())

    # ── Open App + New Document ──────────────────────────────

    def _open_app_new_doc(self, app_keyword: str) -> str:
        """Open an app and create a new blank document."""
        app_name = self._resolve_app(app_keyword)

        if platform.system() == "Darwin":
            # Open the app first
            subprocess.Popen(["open", "-a", app_name])
            time.sleep(1.5)

            # Create new document via AppleScript
            scripts = {
                "Microsoft Word": 'tell application "Microsoft Word" to make new document',
                "Microsoft Excel": 'tell application "Microsoft Excel" to make new workbook',
                "Microsoft PowerPoint": 'tell application "Microsoft PowerPoint" to make new presentation',
                "Notes": '''tell application "Notes"
                    activate
                    tell account "iCloud"
                        make new note at folder "Notes" with properties {body:""}
                    end tell
                end tell''',
                "TextEdit": '''tell application "TextEdit"
                    activate
                    make new document
                end tell''',
                "Pages": 'tell application "Pages" to make new document',
                "Numbers": 'tell application "Numbers" to make new document',
            }

            script = scripts.get(app_name)
            if script:
                try:
                    subprocess.run(["osascript", "-e", script], timeout=5, capture_output=True)
                    return f"Opened {app_name} with a new blank document."
                except Exception as e:
                    return f"Opened {app_name}, but couldn't create new document: {e}"

            return f"Opening {app_name}..."
        else:
            subprocess.Popen(["open", "-a", app_name] if platform.system() == "Darwin" else ["xdg-open", app_keyword])
            return f"Opening {app_name}..."

    # ── Write Content In App ─────────────────────────────────

    def _write_in_app(self, content_desc: str, app_keyword: str) -> str:
        """Generate content via LLM and type it into an app."""
        app_name = self._resolve_app(app_keyword)

        # Step 1: Open the app + new document
        self._open_app_new_doc(app_keyword)
        time.sleep(2)

        # Step 2: Generate the content via LLM
        prompt = (
            f"Write a {content_desc}. "
            f"Output ONLY the content — no commentary, no markdown, no backticks. "
            f"Use plain text formatting suitable for {app_name}."
        )

        content = ""
        if self.agent:
            content = self.agent.chat(prompt, history=[])
        if not content:
            content = f"[Could not generate content for: {content_desc}]"

        # Clean LLM artifacts
        content = re.sub(r'^```\w*\n?', '', content)
        content = re.sub(r'\n?```$', '', content)
        content = content.strip()

        # Step 3: Type the content into the app via AppleScript
        if platform.system() == "Darwin":
            time.sleep(1)
            try:
                # Escape for AppleScript string
                safe = content.replace('\\', '\\\\').replace('"', '\\"').replace('\n', '\\n')

                if app_name == "Notes":
                    # Notes: set the note body directly
                    script = f'''tell application "Notes"
                        activate
                        tell account "iCloud"
                            set body of first note of folder "Notes" to "{safe}"
                        end tell
                    end tell'''
                else:
                    # Word, TextEdit, Pages: use keystroke to type
                    # First activate the app, then use System Events to type
                    script = f'''tell application "{app_name}" to activate
                    delay 0.5
                    tell application "System Events"
                        keystroke "{safe}"
                    end tell'''

                subprocess.run(["osascript", "-e", script], timeout=30, capture_output=True)
                return f"Wrote {content_desc} in {app_name}."
            except Exception as e:
                return f"Generated content but couldn't type into {app_name}: {e}"
        else:
            return f"Generated content but auto-typing not supported on {platform.system()} yet."

    # ── Open URL / App / Site ────────────────────────────────

    def _open_target(self, target: str) -> str:
        """Open a URL, app, or file. Smart parsing of 'X in browser' patterns."""
        import re
        import webbrowser

        # Known sites
        SITES = {
            "facebook": "https://facebook.com",
            "youtube": "https://youtube.com",
            "gmail": "https://mail.google.com",
            "google": "https://google.com",
            "github": "https://github.com",
            "twitter": "https://x.com",
            "reddit": "https://reddit.com",
            "whatsapp": "https://web.whatsapp.com",
            "instagram": "https://instagram.com",
            "linkedin": "https://linkedin.com",
        }

        # URL detection
        url_pattern = re.compile(r'^(https?://)?([a-z0-9-]+\.)+[a-z]{2,}', re.I)

        # Check for "X in chrome/safari/firefox" at the end
        browser = None
        bm = re.search(r"\s+in\s+(chrome|safari|firefox|edge|brave)\s*$", target, re.I)
        if bm:
            browser = bm.group(1).lower()
            target = target[:bm.start()].strip()

        # URL or domain
        if url_pattern.match(target):
            url = target if target.startswith("http") else f"https://{target}"
            if browser and platform.system() == "Darwin":
                browser_map = {
                    "chrome": "Google Chrome", "safari": "Safari",
                    "firefox": "Firefox", "edge": "Microsoft Edge",
                    "brave": "Brave Browser",
                }
                app = browser_map.get(browser, browser)
                subprocess.Popen(["open", "-a", app, url])
            else:
                webbrowser.open(url)
            return f"Opening {url}" + (f" in {browser}" if browser else "")

        # Known site keyword (with or without browser)
        site_key = target.lower().strip()
        if site_key in SITES:
            url = SITES[site_key]
            if browser and platform.system() == "Darwin":
                browser_map = {"chrome": "Google Chrome", "safari": "Safari", "firefox": "Firefox"}
                app = browser_map.get(browser, browser)
                subprocess.Popen(["open", "-a", app, url])
            else:
                webbrowser.open(url)
            return f"Opening {url}" + (f" in {browser}" if browser else "")

        # App (resolve alias)
        app_name = self._resolve_app(target)
        sys_name = platform.system()
        if sys_name == "Darwin":
            try:
                subprocess.Popen(["open", "-a", app_name])
                return f"Opening {app_name}..."
            except Exception:
                return f"Couldn't open '{target}'. Try the exact app name."
        elif sys_name == "Windows":
            subprocess.Popen(["cmd", "/c", "start", "", target], shell=True)
            return f"Opening {target}..."
        else:
            subprocess.Popen(["xdg-open", target])
            return f"Opening {target}..."

    def _take_screenshot(self) -> str:
        import datetime
        ts = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
        path = Path.home() / "Desktop" / f"nexmesh_{ts}.png"
        sys = platform.system()
        if sys == "Darwin":
            subprocess.run(["screencapture", "-x", str(path)])
        elif sys == "Linux":
            subprocess.run(["scrot", str(path)])
        elif sys == "Windows":
            try:
                import mss
                with mss.mss() as sct:
                    sct.shot(output=str(path))
            except ImportError:
                return "Install mss: pip install mss"
        return f"Screenshot saved: {path}"

    def _lock_screen(self) -> str:
        sys = platform.system()
        if sys == "Darwin":
            subprocess.run(["osascript", "-e",
                'tell application "System Events" to keystroke "q" using {control down, command down}'])
        elif sys == "Linux":
            subprocess.run(["loginctl", "lock-session"])
        elif sys == "Windows":
            subprocess.run(["rundll32.exe", "user32.dll,LockWorkStation"])
        return "Screen locked."

    def _set_volume(self, level: str) -> str:
        sys = platform.system()
        if sys == "Darwin":
            if level == "mute":
                subprocess.run(["osascript", "-e", "set volume output muted true"])
                return "Muted."
            elif level == "up":
                subprocess.run(["osascript", "-e", "set volume output volume ((output volume of (get volume settings)) + 10)"])
                return "Volume up."
            elif level == "down":
                subprocess.run(["osascript", "-e", "set volume output volume ((output volume of (get volume settings)) - 10)"])
                return "Volume down."
            else:
                subprocess.run(["osascript", "-e", f"set volume output volume {level}"])
                return f"Volume set to {level}."
        return "Volume control: platform not fully supported yet."

    # ── Web Automation ────────────────────────────────────────

    def _try_web_command(self, text: str) -> Optional[str]:
        """Try to handle as a web/browser automation command."""
        self._init_web_commander()
        if not self.web_commander:
            return None

        # Check if this is a web command
        parsed = self.web_commander.parse_command(text)
        if not parsed:
            return None

        # Execute async web command from sync context
        logger.info(f"Web command detected: {parsed['action']}")
        try:
            import asyncio
            try:
                loop = asyncio.get_running_loop()
            except RuntimeError:
                loop = None

            if loop and loop.is_running():
                # Already in an async context — create a task
                import concurrent.futures
                with concurrent.futures.ThreadPoolExecutor() as pool:
                    result = pool.submit(
                        lambda: asyncio.run(self.web_commander.execute(text))
                    ).result(timeout=60)
                return result
            else:
                # No running loop — safe to use asyncio.run
                return asyncio.run(self.web_commander.execute(text))

        except Exception as e:
            logger.error(f"Web command execution error: {e}")
            return f"Browser automation error: {e}"

    # ── Document Generation ──────────────────────────────────

    def _detect_doc_request(self, text: str):
        """Detect if the user wants to generate a document file (PDF/DOCX)."""
        # Pattern: "write X in pdf format"
        m = re.match(
            r"^(write|create|make|draft|generate|compose)\s+(.+?)\s+in\s+(pdf|docx|doc|word)\s*(format|file)?\s*$",
            text, re.I,
        )
        if m:
            fmt = m.group(3).lower()
            if fmt in ("doc", "word"):
                fmt = "docx"
            return m.group(2).strip(), fmt

        # Pattern: "write X as pdf"
        m = re.match(
            r"^(write|create|make|draft|generate|compose)\s+(.+?)\s+(as|to)\s+(a\s+)?(pdf|docx|doc)\s*$",
            text, re.I,
        )
        if m:
            fmt = m.group(5).lower()
            if fmt in ("doc",):
                fmt = "docx"
            return m.group(2).strip(), fmt

        # Pattern: "generate a pdf for/of X"
        m = re.match(
            r"^(generate|create|make)\s+(a\s+)?(pdf|docx)\s+(for|of|about)\s+(.+)$",
            text, re.I,
        )
        if m:
            return m.group(5).strip(), m.group(3).lower()

        return None, None

    def _generate_document(self, content_desc: str, fmt: str) -> str:
        """Generate actual PDF or DOCX file on Desktop."""
        import datetime

        # Step 1: Generate content via LLM
        prompt = (
            f"Write a professional {content_desc}. "
            f"Output ONLY the document content — no commentary, no markdown backticks, no code fences. "
            f"Use proper formatting with clear sections. "
            f"Include placeholder fields like [Your Name], [Date], [Company] where appropriate."
        )

        content = ""
        if self.agent:
            content = self.agent.chat(prompt, history=[])
        if not content or len(content) < 20:
            content = f"[Could not generate: {content_desc}]\n\nPlease fill in your content here."

        # Clean LLM artifacts
        content = re.sub(r'^```\w*\n?', '', content)
        content = re.sub(r'\n?```$', '', content)
        content = content.strip()

        # Step 2: Generate the file
        ts = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
        safe_name = re.sub(r'[^\w\s-]', '', content_desc)[:40].strip().replace(' ', '_')
        filename = f"nexmesh_{safe_name}_{ts}"

        desktop = Path.home() / "Desktop"
        desktop.mkdir(parents=True, exist_ok=True)

        if fmt == "pdf":
            return self._create_pdf(content, content_desc, desktop / f"{filename}.pdf")
        elif fmt == "docx":
            return self._create_docx(content, content_desc, desktop / f"{filename}.docx")
        else:
            # Plain text fallback
            path = desktop / f"{filename}.txt"
            path.write_text(content)
            return f"Document saved to {path}"

    def _create_pdf(self, content: str, title: str, path: Path) -> str:
        """Create actual PDF file. Tries multiple methods."""

        # Method 1: FPDF2 (lightweight, most reliable)
        try:
            from fpdf import FPDF

            pdf = FPDF()
            pdf.set_auto_page_break(auto=True, margin=25)
            pdf.add_page()

            # Title
            pdf.set_font("Helvetica", "B", 16)
            clean_title = title.replace("a ", "").replace("an ", "").title()
            pdf.cell(0, 12, clean_title, new_x="LMARGIN", new_y="NEXT", align="C")
            pdf.ln(8)

            # Date
            import datetime
            pdf.set_font("Helvetica", "", 10)
            pdf.cell(0, 6, f"Generated: {datetime.datetime.now().strftime('%B %d, %Y')}", 
                     new_x="LMARGIN", new_y="NEXT", align="C")
            pdf.ln(6)

            # Separator line
            pdf.set_draw_color(100, 100, 100)
            pdf.line(20, pdf.get_y(), 190, pdf.get_y())
            pdf.ln(8)

            # Body content
            pdf.set_font("Helvetica", "", 11)
            for line in content.split('\n'):
                line = line.strip()
                if not line:
                    pdf.ln(4)
                    continue

                # Detect headings (lines in ALL CAPS or starting with #)
                if line.startswith('#'):
                    line = line.lstrip('#').strip()
                    pdf.set_font("Helvetica", "B", 13)
                    pdf.ln(4)
                    pdf.cell(0, 8, line, new_x="LMARGIN", new_y="NEXT")
                    pdf.set_font("Helvetica", "", 11)
                elif line.isupper() and len(line) < 60:
                    pdf.set_font("Helvetica", "B", 12)
                    pdf.ln(4)
                    pdf.cell(0, 8, line.title(), new_x="LMARGIN", new_y="NEXT")
                    pdf.set_font("Helvetica", "", 11)
                elif line.startswith(('- ', '• ', '* ')):
                    pdf.cell(8)  # indent
                    pdf.multi_cell(0, 6, f"•  {line[2:]}")
                else:
                    # Encode safely for latin-1 (FPDF default)
                    safe_line = line.encode('latin-1', errors='replace').decode('latin-1')
                    pdf.multi_cell(0, 6, safe_line)

            pdf.output(str(path))

            # Open the PDF automatically
            if platform.system() == "Darwin":
                subprocess.Popen(["open", str(path)])
            elif platform.system() == "Windows":
                subprocess.Popen(["cmd", "/c", "start", "", str(path)], shell=True)
            elif platform.system() == "Linux":
                subprocess.Popen(["xdg-open", str(path)])

            return f"PDF created and opened: {path}"

        except ImportError:
            pass

        # Method 2: ReportLab
        try:
            from reportlab.lib.pagesizes import A4
            from reportlab.pdfgen import canvas as rl_canvas

            c = rl_canvas.Canvas(str(path), pagesize=A4)
            width, height = A4
            y = height - 50

            c.setFont("Helvetica-Bold", 16)
            c.drawCentredString(width / 2, y, title.title())
            y -= 30

            c.setFont("Helvetica", 11)
            for line in content.split('\n'):
                if y < 50:
                    c.showPage()
                    y = height - 50
                    c.setFont("Helvetica", 11)
                safe = line.encode('latin-1', errors='replace').decode('latin-1')
                c.drawString(50, y, safe[:90])
                y -= 15

            c.save()
            if platform.system() == "Darwin":
                subprocess.Popen(["open", str(path)])
            return f"PDF created and opened: {path}"
        except ImportError:
            pass

        # Method 3: macOS-specific — use cupsfilter or write HTML and convert
        if platform.system() == "Darwin":
            # Write HTML, convert to PDF via macOS built-in
            html_path = path.with_suffix('.html')
            html = f"""<!DOCTYPE html>
<html><head><meta charset="utf-8">
<style>body{{font-family:Helvetica,sans-serif;margin:40px;line-height:1.6;color:#333}}
h1{{text-align:center;border-bottom:2px solid #333;padding-bottom:10px}}
p{{margin:8px 0}}</style></head>
<body><h1>{title.title()}</h1>"""
            for line in content.split('\n'):
                if not line.strip():
                    html += "<br>"
                elif line.startswith('#'):
                    html += f"<h2>{line.lstrip('#').strip()}</h2>"
                else:
                    html += f"<p>{line}</p>"
            html += "</body></html>"
            html_path.write_text(html)

            # Convert via macOS cupsfilter or textutil
            try:
                subprocess.run([
                    "/usr/sbin/cupsfilter", str(html_path)
                ], stdout=open(str(path), 'wb'), stderr=subprocess.DEVNULL, timeout=15)
                html_path.unlink()
                subprocess.Popen(["open", str(path)])
                return f"PDF created and opened: {path}"
            except Exception:
                # Just open the HTML
                subprocess.Popen(["open", str(html_path)])
                return f"Document created (as HTML, install fpdf2 for PDF): {html_path}"

        # Final fallback — save as text
        txt_path = path.with_suffix('.txt')
        txt_path.write_text(content)
        return f"Saved as text (install fpdf2 for PDF: pip install fpdf2): {txt_path}"

    def _create_docx(self, content: str, title: str, path: Path) -> str:
        """Create actual DOCX file."""
        try:
            from docx import Document
            from docx.shared import Pt, Inches
            from docx.enum.text import WD_ALIGN_PARAGRAPH

            doc = Document()

            # Title
            t = doc.add_heading(title.title(), level=0)
            t.alignment = WD_ALIGN_PARAGRAPH.CENTER

            # Date
            import datetime
            p = doc.add_paragraph(f"Generated: {datetime.datetime.now().strftime('%B %d, %Y')}")
            p.alignment = WD_ALIGN_PARAGRAPH.CENTER

            doc.add_paragraph()  # spacer

            # Body
            for line in content.split('\n'):
                line = line.strip()
                if not line:
                    doc.add_paragraph()
                elif line.startswith('#'):
                    level = min(line.count('#'), 3)
                    doc.add_heading(line.lstrip('#').strip(), level=level)
                elif line.startswith(('- ', '• ', '* ')):
                    doc.add_paragraph(line[2:], style='List Bullet')
                else:
                    doc.add_paragraph(line)

            doc.save(str(path))

            if platform.system() == "Darwin":
                subprocess.Popen(["open", str(path)])
            return f"DOCX created and opened: {path}"

        except ImportError:
            # Fallback to text
            txt_path = path.with_suffix('.txt')
            txt_path.write_text(content)
            return f"Saved as text (install python-docx for DOCX: pip install python-docx): {txt_path}"

    # ── Chat Interface ───────────────────────────────────────────

    def run_chat(self):
        """Interactive text chat loop."""
        print(BANNER)
        print(f"  Nodes online: {self.mesh.stats.online_nodes}")
        print(f"  Ollama:       {'✅' if self.router.ollama_available else '❌'}")
        print(f"  Router:       edge → home → cloud (auto)")
        print(f"  Budget:       ${self.router.budget.daily_limit_usd:.2f}/day")
        print(f"  Auth:         {'✅ enabled' if self.auth and self.auth.enabled else '❌ disabled'}")

        # Start Telegram bot if configured
        self._init_telegram()
        if self.telegram:
            print(f"  Telegram:     ✅ connected")
        else:
            token_hint = "Run: nexmesh setup → enter Telegram bot token"
            print(f"  Telegram:     ❌ ({token_hint})")

        print()
        print("Type your message (or 'quit' to exit):\n")

        while True:
            try:
                user_input = input("You: ").strip()
                if user_input.lower() in ("quit", "exit", "bye"):
                    print("\nNex: Goodbye! Mesh shutting down.")
                    break
                if not user_input:
                    continue

                # Special commands
                if user_input.lower() == "status":
                    self._print_status()
                    continue
                if user_input.lower() == "nodes":
                    self._print_nodes()
                    continue
                if user_input.lower() == "stats":
                    self._print_stats()
                    continue

                result = self.process_message(user_input)

                # Color code the route
                route_colors = {
                    "edge": "\033[92m",   # Green (free, instant)
                    "home": "\033[93m",   # Yellow (local LLM)
                    "cloud": "\033[91m",  # Red (costs money)
                }
                color = route_colors.get(result["route"], "\033[0m")
                reset = "\033[0m"

                route_label = f"[{result['route'].upper()}]"
                cost_label = f"${result['cost']:.4f}" if result['cost'] > 0 else "free"
                latency_label = f"{result['latency_ms']:.0f}ms"

                print(f"\n{color}Nex {route_label}{reset} ({cost_label}, {latency_label}):")
                print(f"  {result['text']}\n")

            except (KeyboardInterrupt, EOFError):
                print("\n\nNex: Mesh shutting down. Goodbye!")
                break

    def _print_status(self):
        status = self.mesh.get_mesh_status()
        s = status["stats"]
        print(f"\n{'─'*50}")
        print(f"  Mesh Status")
        print(f"  Nodes:    {s['online_nodes']}/{s['total_nodes']} online")
        print(f"  Queries:  {s['queries_today']} today ({s['queries_local']} local, {s['queries_cloud']} cloud)")
        print(f"  Cost:     ${s['cost_today']:.4f}")
        print(f"  Uptime:   {s['uptime_hours']:.1f}h")
        print(f"{'─'*50}\n")

    def _print_nodes(self):
        status = self.mesh.get_mesh_status()
        print(f"\n{'─'*60}")
        print(f"  {'Name':<15} {'Type':<8} {'Location':<12} {'Status':<10}")
        print(f"  {'─'*55}")
        for n in status["nodes"]:
            status_icon = "🟢" if n["status"] == "online" else "🔴"
            print(f"  {status_icon} {n['name']:<13} {n['type']:<8} {n['location']:<12} {n['status']:<10}")
        print(f"{'─'*60}\n")

    def _print_stats(self):
        stats = self.router.get_stats()
        print(f"\n{'─'*50}")
        print(f"  Intelligence Router Stats")
        print(f"  Total queries:   {stats['total_queries']}")
        print(f"  Edge (free):     {stats['edge_queries']}")
        print(f"  Home (free):     {stats['home_queries']}")
        print(f"  Cloud (paid):    {stats['cloud_queries']}")
        print(f"  Local %:         {stats['local_percentage']}%")
        print(f"  Money saved:     ${stats['money_saved_usd']:.4f}")
        print(f"  Budget spent:    ${stats['budget_spent_usd']:.4f}")
        print(f"  Budget left:     ${stats['budget_remaining_usd']:.4f}")
        print(f"  Ollama:          {'✅' if stats['ollama_available'] else '❌'}")
        print(f"  Privacy mode:    {'🔒 ON' if stats['privacy_mode'] else '🔓 OFF'}")
        print(f"{'─'*50}\n")

    # ── Async Entry ──────────────────────────────────────────────

    async def run_async(self, host="127.0.0.1", port=7878):
        """Run the full async stack: mesh server + REST API + dashboard."""
        self.running = True

        tasks = []

        # Start mesh WebSocket server
        try:
            server = await self.mesh.start_mesh_server(host="0.0.0.0", port=7879)
            if server:
                logger.info("Mesh server started on port 7879")
        except Exception as e:
            logger.warning(f"Mesh server failed: {e}")

        # Start mDNS discovery
        try:
            await self.mesh.start_discovery()
        except Exception as e:
            logger.warning(f"mDNS discovery failed: {e}")

        # Start REST + dashboard server
        from .realtime_server import NexMeshDashboardServer
        dashboard = NexMeshDashboardServer(self)

        # Start Telegram bot
        self._init_telegram()

        await dashboard.start(host=host, port=port)
