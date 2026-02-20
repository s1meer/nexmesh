# 🧠 NexMesh — Distributed AI Nervous System

> One brain. Many devices. Voice-controlled everything.

NexMesh is a distributed AI system that connects your phone, Mac, and cloud APIs into a single intelligent mesh. Talk to it, text it, or command it from Telegram — it routes every request to the cheapest, fastest layer automatically.

---

## 🎬 What It Does
```
┌──────────────┐     ┌──────────────┐     ┌──────────────┐
│   📱 Phone    │────▶│   🖥️ Mac     │────▶│   ☁️ Cloud    │
│  (Telegram)   │◀────│  (Home Node) │◀────│  (Gemini AI)  │
└──────────────┘     └──────────────┘     └──────────────┘
     Voice              Browser              Complex
     Files              Automation           Generation
     Auth               PDF Creation         Long Writing
```

**From your phone (Telegram), you can:**
- 🎙️ Send voice notes → transcribed and executed on Mac
- 📧 Send emails, WhatsApp messages, tweet, post on LinkedIn
- 📄 Generate PDFs (resumes, cover letters, applications) → delivered to phone
- 📁 Browse and download any file from your Mac
- 🔐 Biometric auth for sensitive actions (fingerprint to approve)
- 📸 Take Mac screenshots remotely
- 🎬 Play YouTube, search Google, open any website

---

## 🏗️ Architecture

NexMesh has three routing layers:

| Layer | Cost | Speed | Handles |
|-------|------|-------|---------|
| 🟢 **EDGE** | FREE | <10ms | Time, math, greetings, device control |
| 🟡 **HOME** | FREE | 50-500ms | App control, browser automation, PDFs, system tools |
| 🔴 **CLOUD** | ~$0.001/query | 1-5s | Complex writing, analysis, long generation |

The **Intelligence Router** analyzes every query and picks the cheapest layer that can handle it. 75% of queries stay local and free.

### Module Map (7,100+ lines across 15 modules)
```
nexmesh/
├── nexmesh.py                  # CLI entry point
├── nexdaemon.py                # 24/7 background daemon
├── home/
│   ├── core/
│   │   ├── gateway.py          # Central orchestrator (1,050 lines)
│   │   ├── intelligence_router.py  # 50+ regex patterns, auto-routing
│   │   ├── agent.py            # Multi-model AI (Ollama/Gemini/Claude/GPT)
│   │   ├── mesh_coordinator.py # Node discovery, WebSocket mesh
│   │   ├── memory.py           # SQLite + FTS5 conversation memory
│   │   ├── config.py           # Configuration loader
│   │   └── realtime_server.py  # REST API + live dashboard
│   ├── integrations/
│   │   ├── browser_engine.py   # Playwright browser controller
│   │   ├── web_actions.py      # Gmail, WhatsApp, Twitter, LinkedIn automation
│   │   └── web_commander.py    # Voice → browser action parser (29 patterns)
│   ├── channels/
│   │   └── telegram_bot.py     # Phone ↔ Mac bridge (1,000+ lines)
│   ├── security/
│   │   └── auth_manager.py     # Biometric auth, PIN, action classification
│   └── voice/
│       └── engine.py           # TTS + STT + wake word
├── edge/
│   └── cmd/nexedge/main.go     # Edge device firmware (Go)
├── dashboard/
│   └── index.html              # Real-time web dashboard
└── config.example.json
```

---

## 🚀 Setup Guide

### Prerequisites
- macOS (Apple Silicon or Intel)
- Python 3.10+
- Telegram account

### Step 1: Clone and Install
```bash
git clone https://github.com/YOUR_USERNAME/nexmesh.git
cd nexmesh
python3 -m venv venv
source venv/bin/activate
pip install aiohttp requests websockets fpdf2 playwright SpeechRecognition zeroconf psutil
playwright install chromium
```

For voice mode:
```bash
brew install portaudio && pip install PyAudio
```

### Step 2: Create Telegram Bot

1. Open **@BotFather** on Telegram
2. Send `/newbot` → name it → get the token
3. Enable biometric lock: Telegram → Settings → Privacy → Passcode Lock → Fingerprint

### Step 3: Configure
```bash
python3 nexmesh.py setup
```

Enter: Gemini API key (free at https://aistudio.google.com), Telegram bot token, Security PIN

### Step 4: Install Ollama (Free Local AI)
```bash
brew install ollama
ollama serve &
ollama pull llama3.2
```

### Step 5: Start
```bash
python3 nexmesh.py chat
```

Open your bot on Telegram → tap **Start** → you're connected!

---

## 📱 Telegram Bot Commands

### Generate Documents (AI writes PDF → sends to phone)
```
write a resume
write a leave application
create a cover letter
draft a resignation letter
write a business proposal
generate an invoice
create a meeting agenda
```

### Access Files on Mac
```
send me pdfs from downloads
get my photos from desktop
send me all docs from documents
/pdfs downloads
/photos desktop
/find pdf downloads
/get ~/Desktop/report.pdf
/desktop  /documents  /downloads
/screenshot
```

### Web Automation
```
send email to john@gmail.com about the meeting
check my emails
send whatsapp to Mom saying I'll be late
post on twitter: hello world
post on linkedin: excited about our launch
play lofi on youtube
google best restaurants in Osaka
```

### System Control
```
open chrome
take a screenshot
volume up / volume down
what time is it
status
```

### Upload Files to Mac
Just send any file/photo in the Telegram chat → saves to `~/NexMesh-Shared/`

---

## 🖥️ Mac Terminal Modes
```bash
python3 nexmesh.py chat     # Interactive text chat
python3 nexmesh.py voice    # Voice mode (press Enter to speak)
python3 nexmesh.py live     # Dashboard at http://127.0.0.1:7878
python3 nexmesh.py status   # Mesh status
python3 nexmesh.py setup    # Reconfigure
```

### Voice Mode
```bash
python3 nexmesh.py voice
# Press Enter → speak → NexMesh responds
# Type "mode always" for hands-free with "Hey Nex" wake word
```

---

## 🔐 Security Model

Every action is classified by sensitivity:

| Level | Examples | Auth Required |
|-------|---------|---------------|
| 🟢 **PUBLIC** | Time, weather, greetings | None |
| 🟡 **NORMAL** | Open apps, search, YouTube | None |
| 🟠 **SENSITIVE** | Send email, post social media, create docs | Telegram tap ✅ |
| 🔴 **CRITICAL** | Delete files, system shutdown | Telegram ✅ + PIN |

**Flow:**
1. You say "send email to boss"
2. NexMesh → SENSITIVE action detected
3. Phone buzzes: `[✅ Allow] [❌ Deny]`
4. Unlock Telegram with fingerprint → tap ✅
5. Email sends

Telegram's biometric lock = fingerprint auth without a custom app.

---

## �� 24/7 Daemon Mode

Keep the bot alive even when Mac sleeps (on power):
```bash
python3 nexdaemon.py install     # Auto-start on login
python3 nexdaemon.py status      # Check if running
python3 nexdaemon.py stop        # Stop
python3 nexdaemon.py uninstall   # Remove auto-start
```

Uses macOS `caffeinate` to prevent sleep + LaunchAgent for persistence.

---

## 🌐 Browser Automation

Playwright controls a real Chromium browser. Log in once — sessions persist forever.

| Platform | Read | Post/Send | First Login |
|----------|------|-----------|-------------|
| Gmail | ✅ Inbox, search | ✅ Compose + send | Manual (once) |
| WhatsApp Web | ✅ Chats | ✅ Send messages | QR scan (once) |
| Twitter/X | ✅ Timeline | ✅ Tweet | Manual (once) |
| LinkedIn | ✅ Feed | ✅ Post + DM | Manual (once) |
| Instagram | ✅ Feed | ❌ (mobile only) | Manual (once) |
| Facebook | ✅ Feed | ✅ Post | Manual (once) |
| YouTube | ✅ Search | ✅ Play | Not needed |
| Google | ✅ Search + AI summary | — | Not needed |

---

## ⚙️ How Routing Works
```
Input: "send email to john@gmail.com about meeting"
  ↓
Router: 50+ regex patterns → matches "web_email" → HOME layer
  ↓
Auth: SENSITIVE → Telegram confirmation sent → user taps ✅
  ↓
WebCommander: parses → gmail_compose(to="john@gmail.com", subject="meeting")
  ↓
Agent: AI generates professional email body
  ↓
BrowserEngine: Opens Gmail → fills fields → clicks Send
  ↓
Result: "Email sent" → shown on Telegram + Mac terminal
```

---

## 🛠️ Tech Stack

| Component | Technology |
|-----------|-----------|
| Core | Python 3.10+ |
| Edge Firmware | Go |
| Browser Automation | Playwright + Chromium |
| Phone Bridge | Telegram Bot API (long polling) |
| Local AI | Ollama (llama3.2) |
| Cloud AI | Google Gemini / Claude / GPT |
| PDF Generation | fpdf2 |
| Voice | SpeechRecognition + macOS `say` |
| Memory | SQLite + FTS5 |
| Mesh Network | WebSocket + mDNS/Zeroconf |
| Dashboard | Vanilla HTML/JS + Server-Sent Events |

---

## 📝 License

MIT

---

## 🗺️ Roadmap

- [ ] Flutter mobile companion app (native biometrics)
- [ ] macOS Accessibility API for full UI control
- [ ] Android ADB bridge (control phone from Mac)
- [ ] Multi-user support with role-based access
- [ ] Plugin system for custom skills
- [ ] End-to-end encryption for mesh traffic
- [ ] Raspberry Pi edge node support
