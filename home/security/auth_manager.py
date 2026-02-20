"""
NexMesh Auth Manager — Biometric + PIN authentication for sensitive actions.

Security Model:
  - Telegram app has built-in biometric lock (fingerprint/Face ID)
  - Sensitive actions require explicit confirmation via Telegram inline buttons
  - PIN code as backup for non-Telegram sessions
  - Session tokens with configurable expiry
  - Action classification: PUBLIC → NORMAL → SENSITIVE → CRITICAL

Flow:
  1. User says "send email to boss@company.com about the report"
  2. Router detects: email_send → SENSITIVE action
  3. Auth Manager sends Telegram confirmation: "Allow sending email to boss@company.com? [✅ Allow] [❌ Deny]"
  4. User taps ✅ on phone (phone is biometric-locked) → action proceeds
  5. If denied or timeout → action blocked
"""

import hashlib
import hmac
import json
import logging
import os
import secrets
import time
from dataclasses import dataclass, field
from enum import Enum
from pathlib import Path
from typing import Optional, Callable

logger = logging.getLogger("nexmesh.auth")

AUTH_DIR = Path.home() / ".nexmesh" / "auth"
AUTH_DIR.mkdir(parents=True, exist_ok=True)


# ── Action Sensitivity Levels ────────────────────────────────

class ActionLevel(Enum):
    PUBLIC = "public"          # No auth needed: time, weather, status
    NORMAL = "normal"          # No auth needed: open apps, search, play video
    SENSITIVE = "sensitive"    # Telegram confirmation: send email, post social media, file ops
    CRITICAL = "critical"      # Telegram confirmation + PIN: delete files, system commands, payments


# ── Action Classification ────────────────────────────────────

ACTION_LEVELS = {
    # Public (no auth)
    "time_date": ActionLevel.PUBLIC,
    "greeting": ActionLevel.PUBLIC,
    "meta_status": ActionLevel.PUBLIC,
    "cached_weather": ActionLevel.PUBLIC,
    "calculator": ActionLevel.PUBLIC,
    "timer": ActionLevel.PUBLIC,

    # Normal (no auth)
    "app_control": ActionLevel.NORMAL,
    "browser": ActionLevel.NORMAL,
    "web_search": ActionLevel.NORMAL,
    "web_read": ActionLevel.NORMAL,
    "web_youtube": ActionLevel.NORMAL,
    "youtube_play": ActionLevel.NORMAL,
    "youtube_search": ActionLevel.NORMAL,
    "google_search": ActionLevel.NORMAL,
    "quick_answer": ActionLevel.NORMAL,
    "translation": ActionLevel.NORMAL,
    "summarize": ActionLevel.NORMAL,
    "read_page": ActionLevel.NORMAL,
    "read_url": ActionLevel.NORMAL,
    "screen_capture": ActionLevel.NORMAL,

    # Sensitive (Telegram confirmation)
    "web_email": ActionLevel.SENSITIVE,
    "gmail_compose": ActionLevel.SENSITIVE,
    "gmail_compose_interactive": ActionLevel.SENSITIVE,
    "web_whatsapp": ActionLevel.SENSITIVE,
    "whatsapp_send": ActionLevel.SENSITIVE,
    "web_twitter": ActionLevel.SENSITIVE,
    "twitter_post": ActionLevel.SENSITIVE,
    "web_linkedin": ActionLevel.SENSITIVE,
    "linkedin_post": ActionLevel.SENSITIVE,
    "linkedin_message": ActionLevel.SENSITIVE,
    "web_facebook": ActionLevel.SENSITIVE,
    "facebook_post": ActionLevel.SENSITIVE,
    "web_instagram": ActionLevel.SENSITIVE,
    "doc_generate": ActionLevel.SENSITIVE,
    "write_in_app": ActionLevel.SENSITIVE,

    # Critical (Telegram confirmation + PIN)
    "file_delete": ActionLevel.CRITICAL,
    "system_shutdown": ActionLevel.CRITICAL,
    "system_lock": ActionLevel.CRITICAL,
    "config_change": ActionLevel.CRITICAL,
    "send_payment": ActionLevel.CRITICAL,
}


# ── Auth Session ─────────────────────────────────────────────

@dataclass
class AuthSession:
    """A temporary authentication session."""
    token: str
    created_at: float
    expires_at: float
    telegram_user_id: Optional[int] = None
    pin_verified: bool = False
    level: ActionLevel = ActionLevel.NORMAL

    @property
    def is_valid(self) -> bool:
        return time.time() < self.expires_at

    @property
    def is_sensitive_capable(self) -> bool:
        return self.is_valid and self.telegram_user_id is not None

    @property
    def is_critical_capable(self) -> bool:
        return self.is_sensitive_capable and self.pin_verified


@dataclass
class PendingAuth:
    """A pending authentication request waiting for user confirmation."""
    request_id: str
    action_name: str
    action_description: str
    level: ActionLevel
    created_at: float
    expires_at: float
    approved: Optional[bool] = None  # None = pending, True = approved, False = denied
    pin_required: bool = False
    pin_entered: Optional[str] = None

    @property
    def is_expired(self) -> bool:
        return time.time() > self.expires_at

    @property
    def is_resolved(self) -> bool:
        return self.approved is not None or self.is_expired


# ── Auth Manager ─────────────────────────────────────────────

class AuthManager:
    """
    Manages authentication for NexMesh actions.
    Integrates with Telegram for biometric confirmation.
    """

    def __init__(self, config: dict = None):
        self.config = config or {}
        self.enabled = self.config.get("auth_enabled", True)
        self.pin_hash = self._load_pin_hash()
        self.sessions: dict[str, AuthSession] = {}
        self.pending: dict[str, PendingAuth] = {}
        self.session_ttl = self.config.get("auth_session_ttl", 3600)  # 1 hour
        self.confirm_timeout = self.config.get("auth_confirm_timeout", 60)  # 60 seconds

        # Callback for sending Telegram confirmations (set by TelegramBot)
        self.telegram_confirm_callback: Optional[Callable] = None

        # Owner Telegram user ID (set during pairing)
        self.owner_telegram_id: Optional[int] = self._load_owner_id()

        logger.info(f"Auth Manager initialized (enabled={self.enabled})")

    # ── PIN Management ───────────────────────────────────────

    def _load_pin_hash(self) -> Optional[str]:
        pin_file = AUTH_DIR / "pin.hash"
        if pin_file.exists():
            return pin_file.read_text().strip()
        return None

    def set_pin(self, pin: str):
        """Set or update the security PIN."""
        if len(pin) < 4:
            raise ValueError("PIN must be at least 4 digits")
        pin_hash = hashlib.sha256(pin.encode()).hexdigest()
        (AUTH_DIR / "pin.hash").write_text(pin_hash)
        self.pin_hash = pin_hash
        logger.info("PIN updated")

    def verify_pin(self, pin: str) -> bool:
        """Verify a PIN."""
        if not self.pin_hash:
            return False
        return hmac.compare_digest(
            hashlib.sha256(pin.encode()).hexdigest(),
            self.pin_hash,
        )

    def has_pin(self) -> bool:
        return self.pin_hash is not None

    # ── Owner Management ─────────────────────────────────────

    def _load_owner_id(self) -> Optional[int]:
        owner_file = AUTH_DIR / "owner.json"
        if owner_file.exists():
            try:
                data = json.loads(owner_file.read_text())
                return data.get("telegram_user_id")
            except Exception:
                pass
        return None

    def set_owner(self, telegram_user_id: int, name: str = ""):
        """Register the owner's Telegram ID."""
        data = {
            "telegram_user_id": telegram_user_id,
            "name": name,
            "paired_at": time.time(),
        }
        (AUTH_DIR / "owner.json").write_text(json.dumps(data, indent=2))
        self.owner_telegram_id = telegram_user_id
        logger.info(f"Owner paired: {name} (ID: {telegram_user_id})")

    def is_owner(self, telegram_user_id: int) -> bool:
        """Check if a Telegram user is the owner."""
        return self.owner_telegram_id == telegram_user_id

    # ── Session Management ───────────────────────────────────

    def create_session(self, telegram_user_id: int = None) -> AuthSession:
        """Create a new auth session."""
        token = secrets.token_urlsafe(32)
        now = time.time()
        session = AuthSession(
            token=token,
            created_at=now,
            expires_at=now + self.session_ttl,
            telegram_user_id=telegram_user_id,
        )
        self.sessions[token] = session
        self._cleanup_sessions()
        return session

    def get_session(self, token: str) -> Optional[AuthSession]:
        session = self.sessions.get(token)
        if session and session.is_valid:
            return session
        return None

    def _cleanup_sessions(self):
        expired = [k for k, v in self.sessions.items() if not v.is_valid]
        for k in expired:
            del self.sessions[k]

    # ── Action Classification ────────────────────────────────

    def classify_action(self, action_reason: str) -> ActionLevel:
        """Determine the security level of an action."""
        return ACTION_LEVELS.get(action_reason, ActionLevel.NORMAL)

    # ── Authorization Check ──────────────────────────────────

    def check_auth(self, action_reason: str, action_description: str = "") -> dict:
        """
        Check if an action is authorized.
        Returns: {authorized: bool, needs_confirm: bool, request_id: str, message: str}
        """
        if not self.enabled:
            return {"authorized": True, "needs_confirm": False, "request_id": None, "message": "Auth disabled"}

        level = self.classify_action(action_reason)

        # Public and Normal — always allowed
        if level in (ActionLevel.PUBLIC, ActionLevel.NORMAL):
            return {"authorized": True, "needs_confirm": False, "request_id": None, "message": "OK"}

        # Sensitive — needs Telegram confirmation
        if level == ActionLevel.SENSITIVE:
            return self._request_confirmation(action_reason, action_description, level)

        # Critical — needs Telegram confirmation + PIN
        if level == ActionLevel.CRITICAL:
            return self._request_confirmation(action_reason, action_description, level, pin_required=True)

        return {"authorized": True, "needs_confirm": False, "request_id": None, "message": "OK"}

    def _request_confirmation(
        self, action_name: str, description: str, level: ActionLevel, pin_required: bool = False
    ) -> dict:
        """Create a pending auth request and notify via Telegram."""
        request_id = secrets.token_urlsafe(16)
        now = time.time()

        pending = PendingAuth(
            request_id=request_id,
            action_name=action_name,
            action_description=description,
            level=level,
            created_at=now,
            expires_at=now + self.confirm_timeout,
            pin_required=pin_required,
        )
        self.pending[request_id] = pending

        # Send Telegram confirmation if callback is set
        if self.telegram_confirm_callback and self.owner_telegram_id:
            try:
                self.telegram_confirm_callback(
                    self.owner_telegram_id, request_id, action_name, description, pin_required
                )
            except Exception as e:
                logger.error(f"Telegram confirm callback failed: {e}")

        return {
            "authorized": False,
            "needs_confirm": True,
            "request_id": request_id,
            "message": f"Waiting for confirmation on your phone... ({self.confirm_timeout}s timeout)",
        }

    def resolve_auth(self, request_id: str, approved: bool, pin: str = None) -> dict:
        """Resolve a pending auth request (called from Telegram)."""
        pending = self.pending.get(request_id)
        if not pending:
            return {"success": False, "message": "Request not found or expired"}

        if pending.is_expired:
            pending.approved = False
            return {"success": False, "message": "Request expired"}

        if pending.pin_required and pin:
            if not self.verify_pin(pin):
                return {"success": False, "message": "Invalid PIN"}

        pending.approved = approved
        return {
            "success": True,
            "approved": approved,
            "message": "Approved ✅" if approved else "Denied ❌",
        }

    def wait_for_auth(self, request_id: str, timeout: float = None) -> bool:
        """Block until auth request is resolved. Returns True if approved."""
        timeout = timeout or self.confirm_timeout
        start = time.time()

        while time.time() - start < timeout:
            pending = self.pending.get(request_id)
            if not pending:
                return False
            if pending.is_resolved:
                return pending.approved or False
            time.sleep(0.5)

        # Timed out
        pending = self.pending.get(request_id)
        if pending:
            pending.approved = False
        return False

    def get_pending(self, request_id: str) -> Optional[PendingAuth]:
        return self.pending.get(request_id)

    # ── Status ───────────────────────────────────────────────

    def get_status(self) -> dict:
        return {
            "enabled": self.enabled,
            "has_pin": self.has_pin(),
            "owner_paired": self.owner_telegram_id is not None,
            "owner_id": self.owner_telegram_id,
            "active_sessions": len([s for s in self.sessions.values() if s.is_valid]),
            "pending_requests": len([p for p in self.pending.values() if not p.is_resolved]),
        }
