"""NexMesh Config — loads and manages configuration."""

import json
import logging
from pathlib import Path

logger = logging.getLogger("nexmesh.config")

DEFAULT_CONFIG = {
    "mesh_port": 7879,
    "dashboard_port": 7878,
    "daily_budget_usd": 1.0,
    "prefer_local": True,
    "privacy_mode": False,
    "ollama_url": "http://localhost:11434",
    "ollama_model": "llama3.2",
    "anthropic_api_key": "",
    "openai_api_key": "",
    "gemini_api_key": "",
    "cloud_model": "",
    "language": "en",
    "user_name": "",
    "heartbeat_interval": 10,
}


def load_config() -> dict:
    path = Path.home() / ".nexmesh" / "config.json"
    config = dict(DEFAULT_CONFIG)
    if path.exists():
        try:
            user_config = json.loads(path.read_text())
            config.update(user_config)
        except Exception as e:
            logger.error(f"Config load error: {e}")
    return config


def save_config(config: dict):
    path = Path.home() / ".nexmesh" / "config.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(config, indent=2))
    logger.info(f"Config saved to {path}")
