"""
NexMesh Voice Engine — Always-On Voice Control
Uses macOS 'say' for TTS (zero deps) and Whisper/SpeechRecognition for STT.

Modes:
  - always_on: Listens continuously, wakes on "Hey Nex"
  - push_to_talk: Press Enter to start listening
  - voice_chat: Speaks back every response
"""

import os
import sys
import time
import platform
import subprocess
import threading
import logging
import re
from pathlib import Path

logger = logging.getLogger("nexmesh.voice")

SYSTEM = platform.system()


# ═══════════════════════════════════════════════════════════════
# TTS — Text-to-Speech (speaks the response aloud)
# ═══════════════════════════════════════════════════════════════

class Speaker:
    """Cross-platform TTS. macOS uses built-in 'say'. Others use pyttsx3."""

    def __init__(self, config: dict = None):
        config = config or {}
        self.rate = config.get("speech_rate", 180)
        self.voice = config.get("voice", "Samantha")  # macOS default
        self.engine = None

        if SYSTEM != "Darwin":
            try:
                import pyttsx3
                self.engine = pyttsx3.init()
                self.engine.setProperty("rate", self.rate)
            except Exception:
                pass

    def speak(self, text: str):
        """Speak text aloud."""
        if not text or not text.strip():
            return

        # Clean markdown/special chars
        text = re.sub(r'[*_`#]', '', text)
        text = re.sub(r'\[(.+?)\]\(.+?\)', r'\1', text)  # markdown links
        text = text.strip()

        if not text:
            return

        if SYSTEM == "Darwin":
            self._speak_mac(text)
        elif self.engine:
            self._speak_pyttsx3(text)
        else:
            self._speak_fallback(text)

    def _speak_mac(self, text: str):
        """macOS native 'say' command — zero dependencies, always works."""
        try:
            # Escape quotes for shell
            safe = text.replace('"', '\\"').replace("'", "\\'")
            subprocess.run(
                ["say", "-v", self.voice, "-r", str(self.rate), safe],
                timeout=30,
                capture_output=True,
            )
        except subprocess.TimeoutExpired:
            pass
        except Exception as e:
            logger.error(f"TTS error: {e}")

    def _speak_pyttsx3(self, text: str):
        try:
            self.engine.say(text)
            self.engine.runAndWait()
        except Exception as e:
            logger.error(f"pyttsx3 error: {e}")

    def _speak_fallback(self, text: str):
        """Linux fallback: espeak-ng or espeak."""
        for cmd in ["espeak-ng", "espeak"]:
            try:
                subprocess.run([cmd, "-s", str(self.rate), text], timeout=15, capture_output=True)
                return
            except FileNotFoundError:
                continue
        logger.warning(f"No TTS engine. Text: {text[:50]}")

    def speak_async(self, text: str):
        """Speak in background thread so it doesn't block."""
        t = threading.Thread(target=self.speak, args=(text,), daemon=True)
        t.start()
        return t


# ═══════════════════════════════════════════════════════════════
# STT — Speech-to-Text (listens and transcribes)
# ═══════════════════════════════════════════════════════════════

class Listener:
    """Cross-platform STT using SpeechRecognition (Google free) or Whisper."""

    def __init__(self, config: dict = None):
        config = config or {}
        self.engine = config.get("stt_engine", "auto")  # auto, google, whisper
        self.language = config.get("language", "en")
        self.recognizer = None
        self.microphone = None

        self._init_speech_recognition()

    def _init_speech_recognition(self):
        """Initialize the SpeechRecognition library."""
        try:
            import speech_recognition as sr
            self.recognizer = sr.Recognizer()
            self.recognizer.energy_threshold = 300
            self.recognizer.dynamic_energy_threshold = True
            self.recognizer.pause_threshold = 0.8

            # Test microphone
            self.microphone = sr.Microphone()
            with self.microphone as source:
                self.recognizer.adjust_for_ambient_noise(source, duration=0.5)
            logger.info("Microphone initialized")
        except ImportError:
            logger.warning("speech_recognition not installed: pip install SpeechRecognition")
            self.recognizer = None
        except OSError as e:
            logger.warning(f"Microphone not available: {e}")
            logger.warning("On macOS: System Settings → Privacy → Microphone → enable Terminal")
            self.recognizer = None

    def listen(self, timeout: float = 5.0, phrase_limit: float = 15.0) -> str:
        """Listen for speech and return transcribed text."""
        if not self.recognizer or not self.microphone:
            return self._fallback_input()

        import speech_recognition as sr

        try:
            with self.microphone as source:
                audio = self.recognizer.listen(
                    source,
                    timeout=timeout,
                    phrase_time_limit=phrase_limit,
                )

            # Transcribe
            if self.engine == "whisper":
                return self._transcribe_whisper(audio)
            else:
                return self._transcribe_google(audio)

        except sr.WaitTimeoutError:
            return ""
        except sr.UnknownValueError:
            return ""
        except Exception as e:
            logger.error(f"Listen error: {e}")
            return ""

    def _transcribe_google(self, audio) -> str:
        """Free Google Speech Recognition (online, no API key)."""
        import speech_recognition as sr
        try:
            lang_map = {"en": "en-US", "ne": "ne-NP", "hi": "hi-IN", "es": "es-ES"}
            lang = lang_map.get(self.language, "en-US")
            text = self.recognizer.recognize_google(audio, language=lang)
            return text.strip()
        except sr.UnknownValueError:
            return ""
        except sr.RequestError as e:
            logger.warning(f"Google STT unavailable: {e}. Trying Whisper...")
            return self._transcribe_whisper(audio)

    def _transcribe_whisper(self, audio) -> str:
        """Local Whisper transcription (offline, free)."""
        try:
            import speech_recognition as sr
            text = self.recognizer.recognize_whisper(
                audio,
                model="base",
                language=self.language if self.language != "en" else "english",
            )
            return text.strip()
        except Exception as e:
            logger.error(f"Whisper error: {e}")
            return ""

    def _fallback_input(self) -> str:
        """Keyboard fallback when no microphone."""
        try:
            return input("🎙️ (no mic — type instead): ").strip()
        except (EOFError, KeyboardInterrupt):
            return ""


# ═══════════════════════════════════════════════════════════════
# Wake Word Detector
# ═══════════════════════════════════════════════════════════════

class WakeWordDetector:
    """Detects 'Hey Nex' using continuous low-energy listening."""

    def __init__(self, wake_phrase: str = "hey nex", config: dict = None):
        self.wake_phrase = wake_phrase.lower()
        self.wake_variants = [
            wake_phrase.lower(),
            "hey next",    # common misheard
            "a nex",
            "hey nax",
            "hey nets",
            "hey neck",
        ]
        self.listener = Listener(config or {})

    def wait_for_wake(self) -> bool:
        """Block until wake word is detected. Returns True on detection."""
        text = self.listener.listen(timeout=3.0, phrase_limit=3.0)
        if text:
            text_lower = text.lower().strip()
            for variant in self.wake_variants:
                if variant in text_lower:
                    return True
        return False


# ═══════════════════════════════════════════════════════════════
# Voice Loop — The Full Pipeline
# ═══════════════════════════════════════════════════════════════

class VoiceEngine:
    """
    Full voice pipeline:
    1. Always listening for wake word ("Hey Nex")
    2. On wake: beep + listen for command
    3. Transcribe → route through gateway → speak response
    4. Show route badge in terminal
    """

    def __init__(self, gateway, config: dict = None):
        self.gateway = gateway
        self.config = config or {}
        self.speaker = Speaker(self.config)
        self.listener = Listener(self.config)
        self.wake_detector = WakeWordDetector(
            self.config.get("wake_word", "hey nex"),
            self.config,
        )
        self.mode = self.config.get("voice_mode", "push_to_talk")  # always_on | push_to_talk
        self.running = False

    def run(self):
        """Main voice loop."""
        self.running = True

        print("""
╔══════════════════════════════════════════════╗
║       🎙️  NexMesh Voice Mode Active          ║
╠══════════════════════════════════════════════╣
║                                              ║
║  Push-to-talk: Press ENTER then speak        ║
║  Always-on:    Say "Hey Nex" (if enabled)    ║
║  Type 'quit' to exit                         ║
║  Type 'mode always' for hands-free           ║
║  Type 'mode push' for push-to-talk           ║
║                                              ║
║  Route colors:                               ║
║  🟢 EDGE = free, instant, offline            ║
║  🟡 HOME = free, local AI                    ║
║  🔴 CLOUD = paid, powerful                   ║
║                                              ║
╚══════════════════════════════════════════════╝
""")

        self.speaker.speak("NexMesh voice mode activated. I'm listening.")

        while self.running:
            try:
                if self.mode == "always_on":
                    self._always_on_loop()
                else:
                    self._push_to_talk_loop()
            except KeyboardInterrupt:
                break

        self.speaker.speak("Voice mode deactivated. Goodbye.")
        print("\n  Voice mode ended.")

    def _push_to_talk_loop(self):
        """Press Enter → listen → process → speak."""
        try:
            cmd = input("\n  Press ENTER to speak (or type a command): ").strip()
        except (EOFError, KeyboardInterrupt):
            self.running = False
            return

        # Text commands
        if cmd.lower() in ("quit", "exit", "bye"):
            self.running = False
            return
        if cmd.lower() == "mode always":
            self.mode = "always_on"
            self.speaker.speak("Switching to always-on mode. Say Hey Nex anytime.")
            print("  Switched to always-on mode.")
            return
        if cmd.lower() == "mode push":
            self.mode = "push_to_talk"
            print("  Switched to push-to-talk mode.")
            return

        # If they typed something, use it directly
        if cmd:
            self._process_and_speak(cmd)
            return

        # Otherwise, listen via microphone
        self._play_beep()
        print("  🎙️  Listening...")

        text = self.listener.listen(timeout=8.0, phrase_limit=15.0)

        if not text:
            print("  (didn't catch that)")
            return

        print(f"  Heard: \"{text}\"")
        self._process_and_speak(text)

    def _always_on_loop(self):
        """Continuous listening for wake word, then process command."""
        sys.stdout.write("\r  👂 Listening for 'Hey Nex'...   ")
        sys.stdout.flush()

        if self.wake_detector.wait_for_wake():
            self._play_beep()
            print("\n  🟢 Wake word detected! Listening for command...")
            self.speaker.speak("Yes?")

            text = self.listener.listen(timeout=8.0, phrase_limit=15.0)

            if not text:
                self.speaker.speak("I didn't catch that.")
                return

            print(f"  Heard: \"{text}\"")
            self._process_and_speak(text)

    def _process_and_speak(self, text: str):
        """Route query through gateway and speak the response."""
        # Check for voice control commands
        if text.lower() in ("stop", "shut up", "be quiet", "silence"):
            self.speaker.speak("Okay, going quiet.")
            return
        if text.lower() in ("quit", "exit", "bye", "goodbye"):
            self.running = False
            return

        # Process through gateway
        result = self.gateway.process_message(text)

        route = result.get("route", "unknown")
        response = result.get("text", "Sorry, something went wrong.")
        cost = result.get("cost", 0)
        latency = result.get("latency_ms", 0)

        # Color-coded terminal output
        colors = {"edge": "\033[92m", "home": "\033[93m", "cloud": "\033[91m"}
        reset = "\033[0m"
        color = colors.get(route, "")

        cost_str = f"${cost:.4f}" if cost > 0 else "FREE"
        print(f"\n  {color}[{route.upper()}]{reset} ({cost_str}, {latency:.0f}ms)")
        print(f"  Nex: {response}\n")

        # Speak the response
        self.speaker.speak_async(response)

    def _play_beep(self):
        """Play a short beep to indicate listening started."""
        if SYSTEM == "Darwin":
            # macOS: use afplay with system sound
            try:
                subprocess.Popen(
                    ["afplay", "/System/Library/Sounds/Tink.aiff"],
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                )
            except Exception:
                pass
        else:
            # Terminal bell
            print("\a", end="", flush=True)
