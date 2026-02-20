#!/usr/bin/env python3
"""
NexMesh — Distributed AI Nervous System
One brain. Many devices. Automatic routing.

Usage:
  nexmesh chat          Interactive text chat
  nexmesh voice         Full voice-operated mode (speak → hear)
  nexmesh voice --always-on   Hands-free "Hey Nex" wake word
  nexmesh live          Start dashboard + mesh server
  nexmesh status        Show mesh status
  nexmesh nodes         List all nodes
  nexmesh setup         Configuration wizard
  nexmesh edge-flash    Flash an edge node
"""

import sys
import os
import argparse
import json
import asyncio
from pathlib import Path

# Add home/ to path
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "home"))


def cmd_chat(args):
    """Interactive text chat with intelligence routing."""
    from core.config import load_config
    from core.gateway import NexMeshGateway
    config = load_config()
    gw = NexMeshGateway(config)
    gw.run_chat()


def cmd_voice(args):
    """Full voice-operated mode — speak commands, hear responses."""
    from core.config import load_config
    from core.gateway import NexMeshGateway
    from voice.engine import VoiceEngine
    config = load_config()

    # Set voice mode from flags
    if hasattr(args, 'always_on') and args.always_on:
        config["voice_mode"] = "always_on"
    else:
        config["voice_mode"] = "push_to_talk"

    gw = NexMeshGateway(config)
    engine = VoiceEngine(gw, config)
    engine.run()


def cmd_live(args):
    """Start the full real-time dashboard + mesh server."""
    from core.config import load_config
    from core.gateway import NexMeshGateway
    config = load_config()
    gw = NexMeshGateway(config)

    host = args.host if hasattr(args, 'host') else "127.0.0.1"
    port = args.port if hasattr(args, 'port') else config.get("dashboard_port", 7878)

    print(gw.BANNER if hasattr(gw, 'BANNER') else "")
    print(f"  Starting NexMesh Live Dashboard...")
    print(f"  Dashboard: http://{host}:{port}")
    print(f"  Mesh port: {config.get('mesh_port', 7879)}")
    print()

    import webbrowser
    webbrowser.open(f"http://{host}:{port}")

    asyncio.run(gw.run_async(host=host, port=port))


def cmd_status(args):
    """Show mesh status."""
    from core.config import load_config
    from core.gateway import NexMeshGateway
    config = load_config()
    gw = NexMeshGateway(config)
    gw._print_status()
    gw._print_nodes()
    gw._print_stats()


def cmd_setup(args):
    """Configuration wizard."""
    from core.config import load_config, save_config, DEFAULT_CONFIG
    config = load_config()

    print("\n🔧 NexMesh Setup Wizard\n")

    # User name
    name = input(f"  Your name [{config.get('user_name', '')}]: ").strip()
    if name:
        config["user_name"] = name

    # Ollama
    print("\n  📦 Ollama (FREE local AI):")
    print("     Install: brew install ollama && ollama pull llama3.2")
    ollama = input(f"  Ollama URL [{config.get('ollama_url')}]: ").strip()
    if ollama:
        config["ollama_url"] = ollama

    # API keys
    print("\n  🔑 API Keys (all optional — Ollama works without these):")
    for key_name, label, url in [
        ("gemini_api_key", "Gemini (free tier)", "https://aistudio.google.com"),
        ("anthropic_api_key", "Claude", "https://console.anthropic.com"),
        ("openai_api_key", "OpenAI", "https://platform.openai.com"),
    ]:
        current = config.get(key_name, "")
        masked = f"{current[:8]}...{current[-4:]}" if len(current) > 12 else current
        val = input(f"  {label} [{masked}] ({url}): ").strip()
        if val:
            config[key_name] = val

    # Budget
    budget = input(f"\n  Daily cloud budget USD [{config.get('daily_budget_usd', 1.0)}]: ").strip()
    if budget:
        config["daily_budget_usd"] = float(budget)

    # Privacy mode
    privacy = input(f"  Privacy mode (never send to cloud) [{'y' if config.get('privacy_mode') else 'n'}]: ").strip().lower()
    if privacy in ("y", "yes"):
        config["privacy_mode"] = True
    elif privacy in ("n", "no"):
        config["privacy_mode"] = False

    # Telegram Bot
    print("\n  📱 Telegram Bot (phone ↔ Mac bridge):")
    print("     1. Open @BotFather on Telegram")
    print("     2. Send /newbot → name it → get the token")
    current_tg = config.get("telegram_bot_token", "")
    masked_tg = f"{current_tg[:10]}...{current_tg[-5:]}" if len(current_tg) > 15 else current_tg
    tg_token = input(f"  Bot token [{masked_tg}]: ").strip()
    if tg_token:
        config["telegram_bot_token"] = tg_token

    # Security PIN
    print("\n  🔐 Security (biometric auth via Telegram):")
    print("     Sensitive actions (email, social media) require phone confirmation")
    set_pin = input(f"  Set security PIN? [{'change' if config.get('auth_pin_set') else 'y/n'}]: ").strip().lower()
    if set_pin in ("y", "yes", "change"):
        pin = input("  Enter 4+ digit PIN: ").strip()
        if len(pin) >= 4 and pin.isdigit():
            config["auth_pin"] = pin
            config["auth_pin_set"] = True
            print("  ✅ PIN set")
        else:
            print("  ⚠️ PIN must be 4+ digits. Skipped.")

    # Auth toggle
    auth_enabled = input(f"  Enable auth for sensitive actions? [{'y' if config.get('auth_enabled', True) else 'n'}]: ").strip().lower()
    if auth_enabled in ("y", "yes"):
        config["auth_enabled"] = True
    elif auth_enabled in ("n", "no"):
        config["auth_enabled"] = False

    save_config(config)

    # Set PIN via auth manager if provided
    if config.get("auth_pin"):
        try:
            from security.auth_manager import AuthManager
            auth = AuthManager(config)
            auth.set_pin(config["auth_pin"])
            del config["auth_pin"]  # Don't store raw PIN in config
            save_config(config)
        except Exception:
            pass

    print(f"\n  ✅ Config saved to ~/.nexmesh/config.json")
    if config.get("telegram_bot_token"):
        print(f"  📱 Telegram: configured — open your bot on phone after starting")
    print(f"  Run: nexmesh chat  or  nexmesh live\n")


def cmd_nodes(args):
    """List mesh nodes."""
    from core.config import load_config
    from core.gateway import NexMeshGateway
    config = load_config()
    gw = NexMeshGateway(config)
    gw._print_nodes()


def cmd_edge_flash(args):
    """Instructions to flash an edge node."""
    print("""
🔧 Flash an Edge Node

1. Get a board:
   - LicheeRV Nano ($10): https://aliexpress.com/item/1005006519668532.html
   - NanoKVM ($30): https://aliexpress.com/item/1005007369816019.html
   - Raspberry Pi Zero W ($15)

2. Flash the edge binary:
   # For RISC-V (LicheeRV):
   cd edge/
   GOOS=linux GOARCH=riscv64 go build -o nexedge ./cmd/nexedge/
   scp nexedge root@<board-ip>:~/

   # For ARM (RPi Zero):
   cd edge/
   GOOS=linux GOARCH=arm64 go build -o nexedge ./cmd/nexedge/
   scp nexedge pi@<board-ip>:~/

3. Configure the edge node:
   ssh root@<board-ip>
   ./nexedge --setup
   # Edit ~/.nexmesh/edge.json — set location, name
   ./nexedge --name "kitchen" --location "kitchen"

4. The edge node auto-discovers the home node via mDNS.
   No manual IP configuration needed.
""")


def main():
    parser = argparse.ArgumentParser(
        description="NexMesh — Distributed AI Nervous System",
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    sub = parser.add_subparsers(dest="command")

    sub.add_parser("chat", help="Interactive text chat")

    voice_p = sub.add_parser("voice", help="Voice-operated mode")
    voice_p.add_argument("--always-on", action="store_true", help="Always listening (say 'Hey Nex')")

    live_p = sub.add_parser("live", help="Start dashboard + mesh server")
    live_p.add_argument("--host", default="127.0.0.1")
    live_p.add_argument("--port", type=int, default=7878)

    sub.add_parser("status", help="Show mesh status")
    sub.add_parser("nodes", help="List all nodes")
    sub.add_parser("setup", help="Configuration wizard")
    sub.add_parser("edge-flash", help="Flash an edge node")

    args = parser.parse_args()

    commands = {
        "chat": cmd_chat,
        "voice": cmd_voice,
        "live": cmd_live,
        "status": cmd_status,
        "nodes": cmd_nodes,
        "setup": cmd_setup,
        "edge-flash": cmd_edge_flash,
    }

    if args.command in commands:
        commands[args.command](args)
    else:
        parser.print_help()
        print("\n  Quick start: nexmesh setup → nexmesh chat")


if __name__ == "__main__":
    main()
