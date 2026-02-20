"""
NexMesh — Intelligence Router
Automatic query routing across 3 layers:
  Layer 1 (Edge)  → Instant, free, offline
  Layer 2 (Home)  → Local LLM (Ollama), system control, medium complexity
  Layer 3 (Cloud) → Claude/GPT/Gemini, heavy reasoning, costs money

The router decides the fastest, cheapest, most private path for every query.
"""

import re
import time
import logging
from dataclasses import dataclass, field
from enum import Enum
from typing import Optional

logger = logging.getLogger("nexmesh.router")


class RouteLayer(Enum):
    EDGE = "edge"      # Handled on the $10 device itself
    HOME = "home"      # Handled on desktop/NAS with local LLM
    CLOUD = "cloud"    # Sent to cloud API (costs money)


class QueryComplexity(Enum):
    TRIVIAL = 1    # Time, date, basic facts, device control
    SIMPLE = 2     # Short answers, translations, quick math
    MEDIUM = 3     # Summaries, analysis, multi-step tasks
    COMPLEX = 4    # Long generation, research, code, reasoning
    EXPERT = 5     # Multi-model, tool chains, autonomous agents


@dataclass
class RouteDecision:
    layer: RouteLayer
    complexity: QueryComplexity
    model: Optional[str] = None
    reason: str = ""
    estimated_cost_usd: float = 0.0
    estimated_latency_ms: float = 0.0
    requires_capabilities: list[str] = field(default_factory=list)
    fallback_layer: Optional[RouteLayer] = None


@dataclass
class CostBudget:
    daily_limit_usd: float = 1.0
    spent_today_usd: float = 0.0
    last_reset: float = 0.0

    @property
    def remaining(self) -> float:
        return max(0, self.daily_limit_usd - self.spent_today_usd)

    def can_spend(self, amount: float) -> bool:
        return self.remaining >= amount

    def spend(self, amount: float):
        self.spent_today_usd += amount

    def maybe_reset(self):
        now = time.time()
        if now - self.last_reset > 86400:  # 24 hours
            self.spent_today_usd = 0.0
            self.last_reset = now


# ── Pattern Matching for Instant Routing ─────────────────────

# Queries that can ALWAYS be answered on edge (no LLM needed)
EDGE_PATTERNS = [
    # Time & Date (require question context to avoid false matches on 'day' in 'great day')
    (r"\b(what\s+)(time|date|day|month|year)\b", "time_date"),
    (r"\b(what\s+is\s+the\s+)(time|date|day|month|year)\b", "time_date"),
    (r"\b(current|today'?s?)\s*(time|date|day)\b", "time_date"),
    (r"\b(what|tell\s+me)\s+(time|day|date)\s+(is\s+it|today)\b", "time_date"),
    # Device control
    (r"\b(turn\s+)?(on|off)\s+(the\s+)?(lights?|lamps?|fans?|ac|heaters?|tvs?)\b", "smart_home"),
    (r"\b(set|change)\s+(the\s+)?(brightness|volume|temperature)\b", "smart_home"),
    (r"\bplay\s+(music|song|playlist)\b", "media_control"),
    (r"\b(pause|stop|skip|next|previous)\s*(music|song|track)?\b", "media_control"),
    # Quick facts that edge can cache
    (r"\b(weather|temperature|forecast)\s*(today|now|outside)?\b", "cached_weather"),
    # Timer / alarm
    (r"\b(set|start)\s+(a\s+)?(timer|alarm|reminder)\s", "timer"),
    (r"\b(cancel|stop|clear)\s+(the\s+)?(timer|alarm)\b", "timer"),
    # Basic math
    (r"^\s*\d[\d\s+\-*/().]+\d\s*$", "calculator"),
    (r"\b(what\s+is|calculate|compute)\s+\d", "calculator"),
    # Greetings & meta
    (r"^(hello|hi|hey|greetings|good\s+(morning|afternoon|evening))\b", "greeting"),
    (r"^(status|mesh\s+status|nodes|stats)\b", "meta_status"),
]

# Queries that need HOME node (local LLM or system tools)
HOME_PATTERNS = [
    # ── Document generation (MUST come first — catches "write X in pdf/docx format") ──
    (r"\b(write|create|make|draft|generate|compose)\s+.+\s+in\s+(pdf|docx|doc|word)\s*(format|file)?\b", "doc_generate"),
    (r"\b(write|create|make|draft|generate|compose)\s+.+\s+(as|to)\s+(a\s+)?(pdf|docx|doc)\b", "doc_generate"),
    (r"\b(generate|create|make)\s+(a\s+)?(pdf|docx)\s+(for|of|about)\b", "doc_generate"),
    (r"\b(save|export|convert)\s+.+\s+(as|to)\s+(pdf|docx)\b", "doc_generate"),
    # ── Write content in a specific app ──
    (r"\b(write|type|draft|compose)\s+.+\s+in\s+(word|ms\s*word|notes|notepad|textedit|pages)\b", "write_in_app"),
    (r"\bopen\s+(?:a\s+)?(?:new|blank|empty)\s+(?:document|doc|file|note).+\s+(?:in\s+)?\w+", "new_doc_in_app"),
    # System control
    (r"\b(open|launch|start|close|quit|kill)\s+\w+", "app_control"),
    (r"\b(take\s+)?(a\s+)?(screenshot|screen\s*cap)", "screen_capture"),
    (r"\b(lock|unlock)\s+(the\s+)?(screen|computer|pc|mac)\b", "system"),
    (r"\b(volume|brightness)\s+(up|down|\d+)\b", "system"),
    (r"\b(mute|unmute)\b", "system"),
    # File operations
    (r"\b(find|search|locate|open)\s+(the\s+)?file\b", "file_ops"),
    (r"\b(create|make|write)\s+(a\s+)?(new\s+)?(file|folder|document)\b", "file_ops"),
    (r"\b(read|show|display)\s+(the\s+)?(contents?\s+of|file)\b", "file_ops"),
    # Browser
    (r"\b(open|go\s+to|visit|browse)\s+(https?://|www\.|[\w]+\.(com|org|net|io))\b", "browser"),
    (r"\b(open|go\s+to)\s+\w+\s+in\s+(chrome|safari|firefox|edge)\b", "browser"),
    (r"\b(search\s+for|google|look\s+up)\b", "web_search"),
    # ── Web Automation (browser actions) ──
    (r"\b(send|write|compose|draft)\s+(?:an?\s+)?email\s+to\b", "web_email"),
    (r"\b(check|read|show)\s+(?:my\s+)?(?:emails?|inbox|gmail)\b", "web_email"),
    (r"\b(search|find)\s+(?:my\s+)?(?:emails?|gmail)\s+(?:for|about)\b", "web_email"),
    (r"\b(send|text|message)\s+(?:a\s+)?(?:whatsapp|wa)\b", "web_whatsapp"),
    (r"\b(whatsapp|wa)\s+.+\s+saying\b", "web_whatsapp"),
    (r"\b(check|read|show)\s+(?:my\s+)?(?:whatsapp|wa)\b", "web_whatsapp"),
    (r"\b(post|tweet|publish)\s+(?:on\s+)?(?:twitter|x)\b", "web_twitter"),
    (r"\b(check|read|show)\s+(?:my\s+)?(?:twitter|x)\s*(?:feed|timeline)?\b", "web_twitter"),
    (r"\b(post|publish)\s+(?:on\s+)?linkedin\b", "web_linkedin"),
    (r"\b(?:send|message)\s+.+\s+on\s+linkedin\b", "web_linkedin"),
    (r"\b(play|watch)\s+.+\s+on\s+youtube\b", "web_youtube"),
    (r"\b(?:youtube|yt)\s+(?:play|search)\b", "web_youtube"),
    (r"\b(play)\s+.+\s+(?:video|song|music)\b", "web_youtube"),
    (r"\b(read|summarize)\s+(?:this|the|current)\s+(?:page|website|article)\b", "web_read"),
    (r"\b(?:check|am\s+i)\s+logged\s+(?:in|into)\b", "web_login"),
    (r"\b(?:check\s+if)\s+(?:i\s+am|i'm)\s+logged\b", "web_login"),
    # Instagram
    (r"\b(?:check|read|show|open)\s+(?:my\s+)?(?:instagram|insta|ig)\b", "web_instagram"),
    # Facebook
    (r"\b(?:post|publish)\s+(?:on\s+)?(?:facebook|fb)\b", "web_facebook"),
    (r"\b(?:check|read|show|open)\s+(?:my\s+)?(?:facebook|fb)\b", "web_facebook"),
    # Broader WhatsApp (catches 'text X on whatsapp')
    (r"\b(?:text|send|message)\s+\w+\s+(?:on|via)\s+(?:whatsapp|wa)\b", "web_whatsapp"),
    # Broader Twitter (catches 'tweet:')
    (r"\btweet\s*:", "web_twitter"),
    # Broader YouTube (catches 'search X on youtube')
    (r"\b(?:search|find)\s+.+\s+on\s+youtube\b", "web_youtube"),
    # Short text generation (Ollama can handle)
    (r"\b(translate|convert)\s+.{1,100}\s+(to|into)\s+\w+\b", "translation"),
    (r"\b(summarize|tldr|summary\s+of)\b", "summarize"),
    (r"\b(what\s+is|define|explain)\s+\w{1,30}\b", "quick_answer"),
    # Email (read only)
    (r"\b(read|check|show)\s+(my\s+)?(email|inbox|mail)\b", "email_read"),
    # Calendar
    (r"\b(what|show|list)\s+(are\s+)?(my\s+)?(meetings?|appointments?|schedule|calendar)\b", "calendar"),
]

# Queries that NEED cloud (complex reasoning, long generation)
CLOUD_PATTERNS = [
    # Long content generation
    (r"\b(write|draft|compose|create)\s+(a\s+)?(blog|article|essay|report|proposal|business\s+plan)\b", "long_generation"),
    (r"\b(write|generate)\s+.{0,10}\d{3,}\s*words?\b", "long_generation"),
    # Code
    (r"\b(write|create|build|implement|code|program|debug|fix)\s+.*(function|class|component|app|script|code)\b", "code_generation"),
    (r"\b(refactor|optimize|review)\s+(this|my|the)\s+code\b", "code_generation"),
    # Complex reasoning
    (r"\b(analyze|compare|evaluate|critique|assess)\s+.{50,}", "complex_reasoning"),
    (r"\b(pros\s+and\s+cons|advantages\s+and\s+disadvantages)\b", "complex_reasoning"),
    (r"\b(strategy|plan|roadmap|architecture)\s+(for|to)\b", "complex_reasoning"),
    # Research
    (r"\b(research|investigate|deep\s+dive|thorough)\b", "research"),
    # Image analysis (needs vision model)
    (r"\b(what\s+is\s+in|describe|analyze)\s+(this|the)\s+(image|photo|picture|screenshot)\b", "vision"),
    (r"\b(look\s+at|see|check)\s+(the\s+)?(fridge|room|door|screen)\b", "vision_sensor"),
]

# Token cost estimates per model (per 1K tokens)
MODEL_COSTS = {
    "claude-sonnet-4-20250514": {"input": 0.003, "output": 0.015},
    "claude-opus-4-5": {"input": 0.015, "output": 0.075},
    "gpt-4o": {"input": 0.005, "output": 0.015},
    "gpt-4o-mini": {"input": 0.00015, "output": 0.0006},
    "gemini-2.0-flash": {"input": 0.0, "output": 0.0},  # Free tier
    "ollama": {"input": 0.0, "output": 0.0},  # Local = free
}


class IntelligenceRouter:
    """
    Routes every query to the optimal processing layer.
    
    Priority order:
    1. Edge (free, instant, offline) — if pattern matches trivial
    2. Home (free, local LLM) — if Ollama can handle it
    3. Cloud (costs money) — only when necessary
    
    Also considers:
    - Budget remaining today
    - Required capabilities (camera, screen, etc.)
    - Network connectivity
    - User preferences (privacy mode, speed vs quality)
    """

    def __init__(self, config: dict, coordinator=None):
        self.config = config
        self.coordinator = coordinator
        self.budget = CostBudget(
            daily_limit_usd=config.get("daily_budget_usd", 1.0),
            last_reset=time.time(),
        )
        self.stats = {
            "edge": 0, "home": 0, "cloud": 0,
            "total": 0, "saved_usd": 0.0,
        }
        self.privacy_mode = config.get("privacy_mode", False)
        self.prefer_local = config.get("prefer_local", True)
        self.ollama_available = False
        self._check_ollama()

    def _check_ollama(self):
        """Check if Ollama is running locally."""
        try:
            import requests
            r = requests.get(
                self.config.get("ollama_url", "http://localhost:11434") + "/api/tags",
                timeout=2,
            )
            if r.status_code == 200:
                models = [m["name"] for m in r.json().get("models", [])]
                self.ollama_available = len(models) > 0
                self.ollama_models = models
                logger.info(f"Ollama available with models: {models}")
            else:
                self.ollama_available = False
        except Exception:
            self.ollama_available = False

    def route(self, query: str, source_node: str = None, context: dict = None) -> RouteDecision:
        """Decide where to route a query."""
        context = context or {}
        self.budget.maybe_reset()
        self.stats["total"] += 1

        query_lower = query.lower().strip()

        # Step 1: Check for edge-handleable patterns
        edge_match = self._match_patterns(query_lower, EDGE_PATTERNS)
        if edge_match:
            self.stats["edge"] += 1
            return RouteDecision(
                layer=RouteLayer.EDGE,
                complexity=QueryComplexity.TRIVIAL,
                reason=f"Matched edge pattern: {edge_match}",
                estimated_cost_usd=0.0,
                estimated_latency_ms=10,
                fallback_layer=RouteLayer.HOME,
            )

        # Step 2: Check for cloud-required patterns
        cloud_match = self._match_patterns(query_lower, CLOUD_PATTERNS)

        # Step 3: Check for home-handleable patterns
        home_match = self._match_patterns(query_lower, HOME_PATTERNS)

        # Step 4: Check required capabilities
        required_caps = self._detect_required_capabilities(query_lower, source_node)

        # Step 5: Determine complexity
        complexity = self._estimate_complexity(query_lower, cloud_match, home_match)

        # Step 6: Privacy mode — never route to cloud
        if self.privacy_mode:
            if self.ollama_available:
                self.stats["home"] += 1
                return RouteDecision(
                    layer=RouteLayer.HOME,
                    complexity=complexity,
                    model=self.config.get("ollama_model", "llama3.2"),
                    reason="Privacy mode: all queries stay local",
                    estimated_cost_usd=0.0,
                    requires_capabilities=required_caps,
                )
            else:
                self.stats["edge"] += 1
                return RouteDecision(
                    layer=RouteLayer.EDGE,
                    complexity=complexity,
                    reason="Privacy mode + no local LLM: limited response",
                    estimated_cost_usd=0.0,
                )

        # Step 7: Budget check — if budget exhausted, force local
        if not self.budget.can_spend(0.001) and cloud_match:
            if self.ollama_available:
                self.stats["home"] += 1
                return RouteDecision(
                    layer=RouteLayer.HOME,
                    complexity=complexity,
                    model=self.config.get("ollama_model", "llama3.2"),
                    reason=f"Budget exhausted (${self.budget.spent_today_usd:.3f}/${self.budget.daily_limit_usd:.2f}), using local LLM",
                    estimated_cost_usd=0.0,
                    fallback_layer=None,
                    requires_capabilities=required_caps,
                )

        # Step 8: Route based on complexity + availability
        if cloud_match and complexity.value >= QueryComplexity.COMPLEX.value:
            # Needs cloud
            model = self._select_cloud_model(complexity)
            cost = self._estimate_cost(model, query_lower)
            self.budget.spend(cost)
            self.stats["cloud"] += 1
            return RouteDecision(
                layer=RouteLayer.CLOUD,
                complexity=complexity,
                model=model,
                reason=f"Complex query: {cloud_match}",
                estimated_cost_usd=cost,
                estimated_latency_ms=2000,
                fallback_layer=RouteLayer.HOME if self.ollama_available else None,
                requires_capabilities=required_caps,
            )

        if home_match or (self.ollama_available and self.prefer_local):
            # Home can handle it
            model = self.config.get("ollama_model", "llama3.2") if not home_match else None
            self.stats["home"] += 1
            # Track savings
            cloud_cost = self._estimate_cost("gpt-4o-mini", query_lower)
            self.stats["saved_usd"] += cloud_cost
            return RouteDecision(
                layer=RouteLayer.HOME,
                complexity=complexity,
                model=model,
                reason=f"Home handler: {home_match or 'local LLM preferred'}",
                estimated_cost_usd=0.0,
                estimated_latency_ms=500 if model else 100,
                fallback_layer=RouteLayer.CLOUD,
                requires_capabilities=required_caps,
            )

        # Step 9: Default — use cheapest cloud model
        model = self._select_cloud_model(complexity)
        cost = self._estimate_cost(model, query_lower)
        self.budget.spend(cost)
        self.stats["cloud"] += 1
        return RouteDecision(
            layer=RouteLayer.CLOUD,
            complexity=complexity,
            model=model,
            reason="Default: routed to cloud",
            estimated_cost_usd=cost,
            estimated_latency_ms=1500,
            fallback_layer=RouteLayer.HOME if self.ollama_available else None,
            requires_capabilities=required_caps,
        )

    # ── Helpers ──────────────────────────────────────────────────

    def _match_patterns(self, text: str, patterns: list) -> Optional[str]:
        for pattern, label in patterns:
            if re.search(pattern, text, re.IGNORECASE):
                return label
        return None

    def _estimate_complexity(self, text: str, cloud_match, home_match) -> QueryComplexity:
        word_count = len(text.split())
        if cloud_match:
            if word_count > 50 or "research" in text or "analyze" in text:
                return QueryComplexity.EXPERT
            return QueryComplexity.COMPLEX
        if home_match:
            if word_count > 30:
                return QueryComplexity.MEDIUM
            return QueryComplexity.SIMPLE
        if word_count <= 5:
            return QueryComplexity.TRIVIAL
        if word_count <= 15:
            return QueryComplexity.SIMPLE
        if word_count <= 40:
            return QueryComplexity.MEDIUM
        return QueryComplexity.COMPLEX

    def _detect_required_capabilities(self, text: str, source_node: str = None) -> list:
        caps = []
        if re.search(r"\b(camera|photo|picture|fridge|door|see|look)\b", text):
            caps.append("camera")
        if re.search(r"\b(screen|screenshot|display)\b", text):
            caps.append("screen")
        if re.search(r"\b(file|folder|document|download)\b", text):
            caps.append("file_system")
        if re.search(r"\b(light|lamp|fan|ac|thermostat|tv|heater)\b", text):
            caps.append("smart_home")
        if re.search(r"\b(play|pause|music|song|volume)\b", text):
            caps.append("speaker")
        if re.search(r"\b(browse|chrome|safari|website|url)\b", text):
            caps.append("browser")
        return caps

    def _select_cloud_model(self, complexity: QueryComplexity) -> str:
        """Pick the cheapest model that can handle the complexity."""
        config_model = self.config.get("cloud_model", "")

        # User specified a model — use it
        if config_model:
            return config_model

        # Auto-select based on complexity + budget
        if complexity.value <= QueryComplexity.SIMPLE.value:
            return "gpt-4o-mini"  # Cheapest
        if complexity.value <= QueryComplexity.MEDIUM.value:
            if self.budget.remaining > 0.1:
                return "claude-sonnet-4-20250514"
            return "gpt-4o-mini"
        if complexity.value >= QueryComplexity.EXPERT.value:
            if self.budget.remaining > 0.5:
                return "claude-opus-4-5"
            return "claude-sonnet-4-20250514"
        return "claude-sonnet-4-20250514"

    def _estimate_cost(self, model: str, text: str) -> float:
        """Rough cost estimate for a query."""
        costs = MODEL_COSTS.get(model, {"input": 0.003, "output": 0.015})
        input_tokens = len(text.split()) * 1.3  # rough estimate
        output_tokens = input_tokens * 2  # assume 2x response
        cost = (input_tokens / 1000 * costs["input"]) + (output_tokens / 1000 * costs["output"])
        return round(cost, 6)

    def get_stats(self) -> dict:
        total = max(self.stats["total"], 1)
        return {
            "total_queries": self.stats["total"],
            "edge_queries": self.stats["edge"],
            "home_queries": self.stats["home"],
            "cloud_queries": self.stats["cloud"],
            "local_percentage": round((self.stats["edge"] + self.stats["home"]) / total * 100, 1),
            "money_saved_usd": round(self.stats["saved_usd"], 4),
            "budget_spent_usd": round(self.budget.spent_today_usd, 4),
            "budget_remaining_usd": round(self.budget.remaining, 4),
            "ollama_available": self.ollama_available,
            "privacy_mode": self.privacy_mode,
        }

    async def route_async(self, query: str, source_node: str = None, context: dict = None) -> dict:
        """Async wrapper for route() — called by mesh coordinator."""
        decision = self.route(query, source_node, context)
        return {
            "layer": decision.layer.value,
            "model": decision.model,
            "complexity": decision.complexity.value,
            "reason": decision.reason,
            "cost": decision.estimated_cost_usd,
            "capabilities": decision.requires_capabilities,
        }
