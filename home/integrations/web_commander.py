"""
NexMesh Web Commander — Translates voice/text commands into browser actions.
Maps natural language → WebActions method calls.

Examples:
  "send email to john@gmail.com about the meeting" → gmail_compose(...)
  "check my emails" → gmail_read()
  "send whatsapp to Mom saying I'll be late" → whatsapp_send(...)
  "post on twitter: just shipped a new feature" → twitter_post(...)
  "search google for best restaurants in Osaka" → google_search(...)
  "play lofi hip hop on youtube" → youtube_play(...)
  "read this page" → read_page()
"""

import re
import asyncio
import logging
from typing import Optional

logger = logging.getLogger("nexmesh.web_commander")


# ── Command Patterns ─────────────────────────────────────────
# Each pattern maps to (action_name, {param_extractors})

COMMAND_PATTERNS = [
    # ── Gmail ──
    {
        "patterns": [
            r"(?:send|write|compose|draft)\s+(?:an?\s+)?email\s+to\s+(\S+@\S+)\s+(?:about|subject|regarding|with subject)\s+(.+)",
            r"(?:send|write|compose)\s+(?:an?\s+)?email\s+to\s+(\S+@\S+)\s+(?:saying|message|body)\s+(.+)",
            r"email\s+(\S+@\S+)\s+(?:about|saying)\s+(.+)",
        ],
        "action": "gmail_compose",
        "params": lambda m: {"to": m.group(1), "subject": m.group(2)[:60], "body": m.group(2)},
        "needs_ai": True,  # AI generates the email body from subject
    },
    {
        "patterns": [
            r"(?:send|write|compose|draft)\s+(?:an?\s+)?email\s+to\s+(\S+@\S+)",
        ],
        "action": "gmail_compose_interactive",
        "params": lambda m: {"to": m.group(1)},
    },
    {
        "patterns": [
            r"(?:check|read|show|open)\s+(?:my\s+)?(?:emails?|inbox|mail|gmail)",
            r"(?:what|any|do i have)\s+(?:new\s+)?(?:emails?|mail)",
        ],
        "action": "gmail_read",
        "params": lambda m: {},
    },
    {
        "patterns": [
            r"(?:search|find)\s+(?:my\s+)?(?:emails?|gmail|mail)\s+(?:for|about)\s+(.+)",
        ],
        "action": "gmail_search",
        "params": lambda m: {"query": m.group(1)},
    },

    # ── WhatsApp ──
    {
        "patterns": [
            r"(?:send|text|message)\s+(?:a\s+)?(?:whatsapp|wa)\s+(?:to|message to)\s+(.+?)\s+(?:saying|message|that)\s+(.+)",
            r"(?:send|text)\s+(.+?)\s+on\s+(?:whatsapp|wa)\s+(?:saying|message|that)\s+(.+)",
            r"(?:send|text|message)\s+(?:a\s+)?(?:message\s+)?(?:to\s+)?(.+?)\s+(?:on|via|through)\s+(?:whatsapp|wa)\s+(?:saying|message|that)\s+(.+)",
            r"(?:whatsapp|wa)\s+(.+?)\s+(?:saying|message|that)\s+(.+)",
        ],
        "action": "whatsapp_send",
        "params": lambda m: {"contact": m.group(1).strip(), "message": m.group(2).strip()},
    },
    {
        "patterns": [
            r"(?:read|check|show)\s+(?:my\s+)?(?:whatsapp|wa)\s+(?:with|from|messages?\s+from)\s+(.+)",
            r"(?:read|check|show)\s+(?:my\s+)?(?:whatsapp|wa)\s+(?:messages?\s+)?(?:with|from)\s+(.+)",
            r"(?:what did|messages?\s+from)\s+(.+?)\s+(?:say|send|write)\s+(?:on\s+)?(?:whatsapp|wa)?",
        ],
        "action": "whatsapp_read_contact",
        "params": lambda m: {"contact": m.group(1).strip()},
    },
    {
        "patterns": [
            r"(?:check|read|show|open)\s+(?:my\s+)?(?:whatsapp|wa)\s*(?:messages?|chats?)?$",
            r"(?:what|any)\s+(?:new\s+)?(?:whatsapp|wa)\s+messages?",
        ],
        "action": "whatsapp_read",
        "params": lambda m: {},
    },

    # ── Twitter / X ──
    {
        "patterns": [
            r"(?:post|tweet|publish)\s+(?:on\s+)?(?:twitter|x)[\s:]+(.+)",
            r"(?:tweet|post)\s*[:\-]\s*(.+)",
            r"(?:post|publish)\s+(?:a\s+)?tweet\s+(?:saying|about|that)\s+(.+)",
        ],
        "action": "twitter_post",
        "params": lambda m: {"text": m.group(1).strip()},
    },
    {
        "patterns": [
            r"(?:check|read|show|open)\s+(?:my\s+)?(?:twitter|x)\s*(?:feed|timeline|notifications?)?",
            r"(?:what|any)\s+(?:new\s+)?(?:on\s+)?(?:twitter|x)",
        ],
        "action": "twitter_read",
        "params": lambda m: {},
    },

    # ── LinkedIn ──
    {
        "patterns": [
            r"(?:post|publish)\s+(?:on\s+)?linkedin[\s:]+(.+)",
            r"(?:linkedin|li)\s+post\s*[:\-]\s*(.+)",
        ],
        "action": "linkedin_post",
        "params": lambda m: {"text": m.group(1).strip()},
    },
    {
        "patterns": [
            r"(?:send|message)\s+(.+?)\s+on\s+linkedin\s+(?:saying|message|that)\s+(.+)",
            r"(?:linkedin|li)\s+message\s+(.+?)\s+(?:saying|that)\s+(.+)",
        ],
        "action": "linkedin_message",
        "params": lambda m: {"contact": m.group(1).strip(), "message": m.group(2).strip()},
    },

    # ── Instagram ──
    {
        "patterns": [
            r"(?:check|read|show|open)\s+(?:my\s+)?(?:instagram|insta|ig)\s*(?:feed|stories|notifications?)?",
            r"(?:what|any)\s+(?:new\s+)?(?:on\s+)?(?:instagram|insta|ig)",
        ],
        "action": "instagram_feed",
        "params": lambda m: {},
    },

    # ── Facebook ──
    {
        "patterns": [
            r"(?:post|publish)\s+(?:on\s+)?(?:facebook|fb)[\s:]+(.+)",
            r"(?:facebook|fb)\s+post\s*[:\-]\s*(.+)",
        ],
        "action": "facebook_post",
        "params": lambda m: {"text": m.group(1).strip()},
    },
    {
        "patterns": [
            r"(?:check|read|show|open)\s+(?:my\s+)?(?:facebook|fb)\s*(?:feed|notifications?|messages?)?",
        ],
        "action": "facebook_feed",
        "params": lambda m: {},
    },

    # ── YouTube ──
    {
        "patterns": [
            r"(?:play|watch)\s+(.+?)\s+on\s+youtube",
            r"(?:youtube|yt)\s+play\s+(.+)",
            r"play\s+(.+?)\s+(?:video|song|music)",
        ],
        "action": "youtube_play",
        "params": lambda m: {"query": m.group(1).strip()},
    },
    {
        "patterns": [
            r"(?:search|find|look\s+up)\s+(.+?)\s+on\s+youtube",
            r"(?:youtube|yt)\s+search\s+(.+)",
        ],
        "action": "youtube_search",
        "params": lambda m: {"query": m.group(1).strip()},
    },

    # ── Google Search ──
    {
        "patterns": [
            r"(?:google|search|search\s+google|look\s+up)\s+(?:for\s+)?(.+)",
            r"(?:search|find)\s+(?:on\s+)?(?:google|the\s+web|internet)\s+(?:for\s+)?(.+)",
        ],
        "action": "google_search",
        "params": lambda m: {"query": m.group(1).strip()},
    },

    # ── General Web ──
    {
        "patterns": [
            r"(?:read|summarize)\s+(?:(?:this|the|that)\s+)?(?:current\s+)?(?:page|website|article|site|content)",
            r"(?:what\s+does)\s+(?:this|the)\s+(?:page|article|site)\s+(?:say|contain)",
        ],
        "action": "read_page",
        "params": lambda m: {},
    },
    {
        "patterns": [
            r"(?:read|summarize|open\s+and\s+read)\s+(https?://\S+)",
            r"(?:what\s+is|read)\s+(https?://\S+)",
        ],
        "action": "read_url",
        "params": lambda m: {"url": m.group(1)},
    },
    {
        "patterns": [
            r"(?:check|am\s+i)\s+logged\s+(?:in|into)\s+(.+)",
            r"(?:check\s+if\s+i\s+am|am\s+i)\s+logged\s+(?:in|into)\s+(.+)",
            r"login\s+status\s+(?:for\s+)?(.+)",
            r"(?:check)\s+(?:if\s+)?(?:i(?:'m|\s+am)?\s+)?logged\s+(?:in|into)\s+(.+)",
        ],
        "action": "login_status",
        "params": lambda m: {"platform": m.group(1).strip()},
    },
]


class WebCommander:
    """
    Parses voice commands and executes browser automation actions.
    Integrates with the NexMesh gateway pipeline.
    """

    def __init__(self, config: dict = None, agent=None):
        self.config = config or {}
        self.agent = agent
        self.browser = None
        self.actions = None
        self._started = False

    async def ensure_started(self):
        """Lazy-init browser on first use."""
        if self._started:
            return
        from .browser_engine import BrowserEngine
        from .web_actions import WebActions

        self.browser = BrowserEngine(self.config)
        await self.browser.start()
        self.actions = WebActions(self.browser, self.agent)
        self._started = True

    def parse_command(self, text: str) -> Optional[dict]:
        """Parse a voice command into an action + params."""
        text_clean = text.lower().strip()
        text_clean = re.sub(r'^(hey nex|nex|please|can you|could you)\s*[,:]?\s*', '', text_clean)

        for cmd in COMMAND_PATTERNS:
            for pattern in cmd["patterns"]:
                m = re.search(pattern, text_clean, re.I)
                if m:
                    try:
                        params = cmd["params"](m)
                        return {
                            "action": cmd["action"],
                            "params": params,
                            "needs_ai": cmd.get("needs_ai", False),
                            "raw_text": text,
                        }
                    except Exception:
                        continue
        return None

    async def execute(self, text: str) -> Optional[str]:
        """Parse and execute a web command. Returns result or None if not a web command."""
        parsed = self.parse_command(text)
        if not parsed:
            return None

        await self.ensure_started()

        action = parsed["action"]
        params = parsed["params"]
        logger.info(f"Web action: {action} | Params: {params}")

        try:
            # ── Gmail ──
            if action == "gmail_compose":
                # If needs_ai, generate proper email body from subject
                if parsed.get("needs_ai") and self.agent:
                    body = self.agent.chat(
                        f"Write a professional email body for this subject: {params['subject']}. "
                        f"Keep it concise (3-5 sentences). Output ONLY the email text, no subject line.",
                        history=[],
                    )
                    params["body"] = body
                return await self.actions.gmail_compose(
                    params["to"], params.get("subject", ""), params.get("body", ""),
                )

            elif action == "gmail_compose_interactive":
                return (
                    f"Composing email to {params['to']}. "
                    f"What should the subject and message be? "
                    f"Say: 'subject [your subject] message [your message]'"
                )

            elif action == "gmail_read":
                return await self.actions.gmail_read()

            elif action == "gmail_search":
                return await self.actions.gmail_search(params["query"])

            # ── WhatsApp ──
            elif action == "whatsapp_send":
                return await self.actions.whatsapp_send(params["contact"], params["message"])

            elif action == "whatsapp_read":
                return await self.actions.whatsapp_read()

            elif action == "whatsapp_read_contact":
                return await self.actions.whatsapp_read(params["contact"])

            # ── Twitter ──
            elif action == "twitter_post":
                return await self.actions.twitter_post(params["text"])

            elif action == "twitter_read":
                return await self.actions.twitter_read()

            # ── LinkedIn ──
            elif action == "linkedin_post":
                return await self.actions.linkedin_post(params["text"])

            elif action == "linkedin_message":
                return await self.actions.linkedin_message(params["contact"], params["message"])

            # ── Instagram ──
            elif action == "instagram_feed":
                return await self.actions.instagram_feed()

            # ── Facebook ──
            elif action == "facebook_post":
                return await self.actions.facebook_post(params["text"])

            elif action == "facebook_feed":
                return await self.actions.facebook_feed()

            # ── YouTube ──
            elif action == "youtube_play":
                return await self.actions.youtube_play(params["query"])

            elif action == "youtube_search":
                return await self.actions.youtube_search(params["query"])

            # ── Google ──
            elif action == "google_search":
                return await self.actions.google_search(params["query"])

            # ── General ──
            elif action == "read_page":
                return await self.actions.read_page()

            elif action == "read_url":
                return await self.actions.read_page(params["url"])

            elif action == "login_status":
                return await self.actions.login_status(params["platform"])

            return f"Unknown web action: {action}"

        except Exception as e:
            logger.error(f"Web command error: {e}")
            return f"Browser action failed: {e}"

    async def stop(self):
        """Shut down browser."""
        if self.browser:
            await self.browser.stop()
            self._started = False
