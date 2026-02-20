"""
NexMesh Agent — Multi-Model AI with Auto-Routing
Supports: Ollama (local), Claude, GPT, Gemini
Automatically selects the cheapest available model.
"""

import json
import logging
import time
from typing import Optional

logger = logging.getLogger("nexmesh.agent")

SYSTEM_PROMPT = """You are Nex, a distributed AI assistant running on NexMesh.
You help the user with tasks by routing to the right device in the mesh.
You are concise, helpful, and aware of your distributed nature.
When you don't know something, say so. Don't make things up.
Current time: {time}
"""


class MeshAgent:
    def __init__(self, config: dict):
        self.config = config
        self.clients = {}
        self._init_clients()

    def _init_clients(self):
        """Initialize available AI clients."""
        # Ollama (local, free)
        ollama_url = self.config.get("ollama_url", "http://localhost:11434")
        try:
            import requests
            r = requests.get(f"{ollama_url}/api/tags", timeout=2)
            if r.status_code == 200:
                self.clients["ollama"] = {"url": ollama_url, "type": "ollama"}
                logger.info("Ollama client initialized")
        except Exception:
            pass

        # Claude
        if self.config.get("anthropic_api_key"):
            self.clients["claude"] = {"key": self.config["anthropic_api_key"], "type": "claude"}
            logger.info("Claude client initialized")

        # OpenAI
        if self.config.get("openai_api_key"):
            self.clients["openai"] = {"key": self.config["openai_api_key"], "type": "openai"}
            logger.info("OpenAI client initialized")

        # Gemini
        if self.config.get("gemini_api_key"):
            self.clients["gemini"] = {"key": self.config["gemini_api_key"], "type": "gemini"}
            logger.info("Gemini client initialized")

        if not self.clients:
            logger.warning("No AI clients available! Configure API keys or install Ollama.")

    def chat(self, text: str, model: str = None, history: list = None) -> str:
        """Send a chat message to the best available model."""
        history = history or []
        system = SYSTEM_PROMPT.format(time=time.strftime("%Y-%m-%d %H:%M"))

        # Determine which client to use
        if model and "ollama" in model.lower():
            return self._chat_ollama(text, model, system, history)
        if model and "claude" in model.lower():
            return self._chat_claude(text, model, system, history)
        if model and "gpt" in model.lower():
            return self._chat_openai(text, model, system, history)
        if model and "gemini" in model.lower():
            return self._chat_gemini(text, model, system, history)

        # Auto-select: prefer local → free → paid
        if "ollama" in self.clients:
            return self._chat_ollama(
                text,
                self.config.get("ollama_model", "llama3.2"),
                system, history,
            )
        if "gemini" in self.clients:
            return self._chat_gemini(text, "gemini-2.0-flash", system, history)
        if "claude" in self.clients:
            return self._chat_claude(text, "claude-sonnet-4-20250514", system, history)
        if "openai" in self.clients:
            return self._chat_openai(text, "gpt-4o-mini", system, history)

        return "No AI model available. Install Ollama (free) or add an API key."

    def _chat_ollama(self, text: str, model: str, system: str, history: list) -> str:
        import requests
        url = self.clients["ollama"]["url"]
        messages = [{"role": "system", "content": system}]
        messages.extend(history[-10:])
        messages.append({"role": "user", "content": text})

        try:
            r = requests.post(f"{url}/api/chat", json={
                "model": model.replace("ollama/", ""),
                "messages": messages,
                "stream": False,
            }, timeout=120)
            if r.status_code == 200:
                return r.json().get("message", {}).get("content", "No response from Ollama")
            return f"Ollama error: {r.status_code}"
        except Exception as e:
            return f"Ollama connection failed: {e}"

    def _chat_claude(self, text: str, model: str, system: str, history: list) -> str:
        try:
            import anthropic
            client = anthropic.Anthropic(api_key=self.clients["claude"]["key"])
            messages = []
            for h in history[-10:]:
                messages.append({"role": h["role"], "content": h["content"]})
            messages.append({"role": "user", "content": text})

            response = client.messages.create(
                model=model,
                max_tokens=4096,
                system=system,
                messages=messages,
            )
            return response.content[0].text
        except Exception as e:
            return f"Claude error: {e}"

    def _chat_openai(self, text: str, model: str, system: str, history: list) -> str:
        try:
            from openai import OpenAI
            client = OpenAI(api_key=self.clients["openai"]["key"])
            messages = [{"role": "system", "content": system}]
            messages.extend(history[-10:])
            messages.append({"role": "user", "content": text})

            response = client.chat.completions.create(
                model=model,
                messages=messages,
                max_tokens=4096,
            )
            return response.choices[0].message.content
        except Exception as e:
            return f"OpenAI error: {e}"

    def _chat_gemini(self, text: str, model: str, system: str, history: list) -> str:
        try:
            from google import genai
            client = genai.Client(api_key=self.clients["gemini"]["key"])
            contents = [{"role": "user", "parts": [{"text": system + "\n\n" + text}]}]

            response = client.models.generate_content(
                model=model,
                contents=contents,
            )
            return response.text
        except ImportError:
            try:
                import google.generativeai as old_genai
                old_genai.configure(api_key=self.clients["gemini"]["key"])
                m = old_genai.GenerativeModel(model)
                response = m.generate_content(text)
                return response.text
            except Exception as e:
                return f"Gemini error: {e}"
        except Exception as e:
            return f"Gemini error: {e}"
