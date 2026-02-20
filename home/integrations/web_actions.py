"""
NexMesh Web Actions — Voice-driven browser automation.
Each action is a self-contained workflow that the voice engine can trigger.

Supported:
  - Gmail: compose, read, reply, search
  - WhatsApp Web: send message, read chats
  - Twitter/X: post tweet, read timeline
  - Instagram: view feed (posting requires mobile)
  - LinkedIn: send message, check notifications
  - Google Search: search and summarize results
  - YouTube: search, play video
  - Any website: navigate, read, interact
"""

import asyncio
import re
import time
import logging
from typing import Optional
from pathlib import Path

logger = logging.getLogger("nexmesh.web_actions")


class WebActions:
    """
    High-level browser automation actions.
    Each method is a complete workflow triggered by voice.
    """

    def __init__(self, browser_engine, agent=None):
        self.browser = browser_engine
        self.agent = agent  # For AI-powered content generation and page analysis

    # ═════════════════════════════════════════════════════════
    # GMAIL
    # ═════════════════════════════════════════════════════════

    async def gmail_compose(self, to: str, subject: str, body: str) -> str:
        """Compose and send an email via Gmail."""
        try:
            await self.browser.goto("https://mail.google.com")
            await self.browser.wait_seconds(2)

            # Check if logged in
            url = await self.browser.get_url()
            if "accounts.google.com" in url:
                return "Not logged into Gmail. Please log in first: say 'open gmail' and sign in manually."

            # Click Compose
            composed = await self.browser.click('[gh="cm"]')  # Gmail compose button
            if not composed:
                composed = await self.browser.click("Compose")
            if not composed:
                # Try the + button
                composed = await self.browser.click('[data-tooltip="Compose"]')
            if not composed:
                return "Couldn't find the Compose button. Gmail may have updated its UI."

            await self.browser.wait_seconds(1.5)

            # Fill To field
            await self.browser.fill('input[name="to"], [aria-label="To recipients"]', to)
            await self.browser.wait_seconds(0.3)

            # Fill Subject
            await self.browser.fill('input[name="subjectbox"], [aria-label="Subject"]', subject)
            await self.browser.wait_seconds(0.3)

            # Fill Body
            await self.browser.click('[aria-label="Message Body"], [role="textbox"]')
            await self.browser.page.keyboard.type(body, delay=10)
            await self.browser.wait_seconds(0.5)

            # Click Send
            sent = await self.browser.click('[aria-label*="Send"], [data-tooltip*="Send"]')
            if not sent:
                sent = await self.browser.click('div[role="button"]:has-text("Send")')

            if sent:
                await self.browser.wait_seconds(1)
                return f"Email sent to {to} with subject '{subject}'."
            else:
                return f"Email composed but couldn't auto-send. Please click Send manually."

        except Exception as e:
            return f"Gmail error: {e}"

    async def gmail_read(self, count: int = 5) -> str:
        """Read latest emails from Gmail inbox."""
        try:
            await self.browser.goto("https://mail.google.com/mail/u/0/#inbox")
            await self.browser.wait_seconds(3)

            url = await self.browser.get_url()
            if "accounts.google.com" in url:
                return "Not logged into Gmail. Say 'open gmail' and sign in first."

            # Extract email subjects and senders
            emails = await self.browser.page.evaluate(f"""() => {{
                const rows = document.querySelectorAll('tr.zA');
                const results = [];
                for (let i = 0; i < Math.min(rows.length, {count}); i++) {{
                    const sender = rows[i].querySelector('.yW span')?.getAttribute('name') ||
                                   rows[i].querySelector('.yW')?.innerText || 'Unknown';
                    const subject = rows[i].querySelector('.y6 span:first-child')?.innerText || 
                                    rows[i].querySelector('.bog')?.innerText || 'No subject';
                    const snippet = rows[i].querySelector('.y2')?.innerText || '';
                    const unread = rows[i].classList.contains('zE');
                    results.push({{sender, subject, snippet: snippet.substring(0, 80), unread}});
                }}
                return results;
            }}""")

            if not emails:
                return "Couldn't read inbox. Gmail may need a manual refresh."

            lines = [f"📧 Inbox ({len(emails)} latest):"]
            for i, e in enumerate(emails, 1):
                marker = "🔵" if e.get("unread") else "⚪"
                lines.append(f"  {marker} {i}. From: {e['sender']}")
                lines.append(f"     Subject: {e['subject']}")
                if e.get("snippet"):
                    lines.append(f"     Preview: {e['snippet']}")

            return "\n".join(lines)

        except Exception as e:
            return f"Gmail read error: {e}"

    async def gmail_search(self, query: str) -> str:
        """Search Gmail."""
        try:
            await self.browser.goto(f"https://mail.google.com/mail/u/0/#search/{query}")
            await self.browser.wait_seconds(3)
            return await self.gmail_read(5)
        except Exception as e:
            return f"Gmail search error: {e}"

    # ═════════════════════════════════════════════════════════
    # WHATSAPP WEB
    # ═════════════════════════════════════════════════════════

    async def whatsapp_send(self, contact: str, message: str) -> str:
        """Send a WhatsApp message via WhatsApp Web."""
        try:
            await self.browser.goto("https://web.whatsapp.com")
            await self.browser.wait_seconds(3)

            # Check if QR code is showing (not logged in)
            qr_visible = await self.browser.is_element_visible('[data-ref]')  # QR canvas
            if qr_visible:
                return "WhatsApp Web needs QR code scan. Open your WhatsApp app → Settings → Linked Devices → Link a Device, then scan the QR code on screen."

            # Search for contact
            search = await self.browser.click('[data-icon="search"]')
            if not search:
                search = await self.browser.click('[contenteditable="true"]')
            
            await self.browser.wait_seconds(0.5)
            await self.browser.page.keyboard.type(contact, delay=50)
            await self.browser.wait_seconds(2)

            # Click the first matching contact
            clicked = await self.browser.click(f'span[title*="{contact}" i]')
            if not clicked:
                # Try clicking the first search result
                clicked = await self.browser.click('[data-testid="cell-frame-container"]')
            
            if not clicked:
                return f"Couldn't find contact '{contact}' on WhatsApp."

            await self.browser.wait_seconds(1)

            # Type message in chat box
            chat_input = self.browser.page.locator(
                '[data-testid="conversation-compose-box-input"], '
                'footer [contenteditable="true"]'
            ).first
            await chat_input.click()
            await self.browser.page.keyboard.type(message, delay=20)
            await self.browser.wait_seconds(0.3)

            # Send
            await self.browser.press_key("Enter")
            await self.browser.wait_seconds(1)

            return f"WhatsApp message sent to {contact}: \"{message[:50]}{'...' if len(message) > 50 else ''}\""

        except Exception as e:
            return f"WhatsApp error: {e}"

    async def whatsapp_read(self, contact: str = None) -> str:
        """Read latest WhatsApp messages."""
        try:
            await self.browser.goto("https://web.whatsapp.com")
            await self.browser.wait_seconds(3)

            if contact:
                # Search and open specific contact
                await self.browser.click('[data-icon="search"]')
                await self.browser.wait_seconds(0.5)
                await self.browser.page.keyboard.type(contact, delay=50)
                await self.browser.wait_seconds(2)
                await self.browser.click(f'span[title*="{contact}" i]')
                await self.browser.wait_seconds(1)

                # Read messages
                messages = await self.browser.page.evaluate("""() => {
                    const msgs = document.querySelectorAll('[data-testid="msg-container"]');
                    const results = [];
                    const recent = Array.from(msgs).slice(-10);
                    for (const msg of recent) {
                        const text = msg.querySelector('.selectable-text')?.innerText || '';
                        const incoming = msg.classList.contains('message-in');
                        if (text) results.push({text: text.substring(0, 200), incoming});
                    }
                    return results;
                }""")

                lines = [f"💬 Chat with {contact} (last {len(messages)} messages):"]
                for m in messages:
                    who = contact if m.get("incoming") else "You"
                    lines.append(f"  {who}: {m['text']}")
                return "\n".join(lines)

            else:
                # List recent chats
                chats = await self.browser.page.evaluate("""() => {
                    const panels = document.querySelectorAll('[data-testid="cell-frame-container"]');
                    const results = [];
                    for (let i = 0; i < Math.min(panels.length, 8); i++) {
                        const name = panels[i].querySelector('[data-testid="cell-frame-title"] span')?.title || '';
                        const last = panels[i].querySelector('[data-testid="last-msg-status"]')?.innerText || '';
                        if (name) results.push({name, last: last.substring(0, 60)});
                    }
                    return results;
                }""")

                lines = ["💬 Recent WhatsApp chats:"]
                for c in chats:
                    lines.append(f"  • {c['name']}: {c['last']}")
                return "\n".join(lines)

        except Exception as e:
            return f"WhatsApp read error: {e}"

    # ═════════════════════════════════════════════════════════
    # TWITTER / X
    # ═════════════════════════════════════════════════════════

    async def twitter_post(self, text: str) -> str:
        """Post a tweet on X/Twitter."""
        try:
            await self.browser.goto("https://x.com/compose/post")
            await self.browser.wait_seconds(2)

            url = await self.browser.get_url()
            if "login" in url.lower():
                return "Not logged into X/Twitter. Say 'open twitter' and sign in first."

            # Type into compose box
            compose = self.browser.page.locator(
                '[data-testid="tweetTextarea_0"], '
                '[role="textbox"][data-testid]'
            ).first
            await compose.click()
            await self.browser.page.keyboard.type(text, delay=20)
            await self.browser.wait_seconds(0.5)

            # Click Post button
            posted = await self.browser.click('[data-testid="tweetButton"]')
            if not posted:
                posted = await self.browser.click('Post')

            if posted:
                await self.browser.wait_seconds(2)
                return f"Tweet posted: \"{text[:80]}{'...' if len(text) > 80 else ''}\""
            else:
                return "Tweet composed but couldn't click Post. Please post manually."

        except Exception as e:
            return f"Twitter error: {e}"

    async def twitter_read(self, count: int = 5) -> str:
        """Read latest tweets from timeline."""
        try:
            await self.browser.goto("https://x.com/home")
            await self.browser.wait_seconds(3)

            tweets = await self.browser.page.evaluate(f"""() => {{
                const articles = document.querySelectorAll('article[data-testid="tweet"]');
                const results = [];
                for (let i = 0; i < Math.min(articles.length, {count}); i++) {{
                    const user = articles[i].querySelector('[data-testid="User-Name"] a')?.innerText || '';
                    const text = articles[i].querySelector('[data-testid="tweetText"]')?.innerText || '';
                    if (text) results.push({{user: user.substring(0, 30), text: text.substring(0, 200)}});
                }}
                return results;
            }}""")

            lines = [f"🐦 Timeline ({len(tweets)} tweets):"]
            for i, t in enumerate(tweets, 1):
                lines.append(f"  {i}. {t['user']}: {t['text']}")
            return "\n".join(lines) if tweets else "Couldn't read timeline. You may need to log in."

        except Exception as e:
            return f"Twitter read error: {e}"

    # ═════════════════════════════════════════════════════════
    # LINKEDIN
    # ═════════════════════════════════════════════════════════

    async def linkedin_post(self, text: str) -> str:
        """Create a LinkedIn post."""
        try:
            await self.browser.goto("https://www.linkedin.com/feed/")
            await self.browser.wait_seconds(2)

            url = await self.browser.get_url()
            if "login" in url.lower() or "checkpoint" in url.lower():
                return "Not logged into LinkedIn. Say 'open linkedin' and sign in first."

            # Click "Start a post"
            clicked = await self.browser.click('button:has-text("Start a post")')
            if not clicked:
                clicked = await self.browser.click('[data-test="share-box-feed__open"]')
            await self.browser.wait_seconds(1.5)

            # Type in the post editor
            editor = self.browser.page.locator('[role="textbox"], .ql-editor').first
            await editor.click()
            await self.browser.page.keyboard.type(text, delay=15)
            await self.browser.wait_seconds(0.5)

            # Click Post
            posted = await self.browser.click('button:has-text("Post")')
            if posted:
                await self.browser.wait_seconds(2)
                return f"LinkedIn post published: \"{text[:80]}...\""
            return "Post composed but couldn't auto-publish. Please click Post."

        except Exception as e:
            return f"LinkedIn error: {e}"

    async def linkedin_message(self, contact: str, message: str) -> str:
        """Send a LinkedIn message."""
        try:
            await self.browser.goto("https://www.linkedin.com/messaging/")
            await self.browser.wait_seconds(2)

            # Search for contact
            search = self.browser.page.locator('input[placeholder*="Search messages"]').first
            await search.fill(contact)
            await self.browser.wait_seconds(2)

            # Click matching conversation
            await self.browser.click(f'span:has-text("{contact}")')
            await self.browser.wait_seconds(1)

            # Type message
            msg_box = self.browser.page.locator('[role="textbox"]').last
            await msg_box.click()
            await self.browser.page.keyboard.type(message, delay=20)
            await self.browser.press_key("Enter")
            await self.browser.wait_seconds(1)

            return f"LinkedIn message sent to {contact}."

        except Exception as e:
            return f"LinkedIn message error: {e}"

    # ═════════════════════════════════════════════════════════
    # INSTAGRAM
    # ═════════════════════════════════════════════════════════

    async def instagram_feed(self) -> str:
        """Open Instagram and read recent feed."""
        try:
            await self.browser.goto("https://www.instagram.com/")
            await self.browser.wait_seconds(3)

            url = await self.browser.get_url()
            if "login" in url.lower() or "accounts" in url.lower():
                return "Not logged into Instagram. Say 'open instagram' and sign in first."

            posts = await self.browser.page.evaluate("""() => {
                const articles = document.querySelectorAll('article');
                const results = [];
                for (let i = 0; i < Math.min(articles.length, 5); i++) {
                    const user = articles[i].querySelector('a[role="link"] span')?.innerText || '';
                    const caption = articles[i].querySelector('span[dir="auto"]')?.innerText || '';
                    const likes = articles[i].querySelector('section span')?.innerText || '';
                    if (user) results.push({user, caption: caption.substring(0, 150), likes});
                }
                return results;
            }""")

            if not posts:
                return "Instagram feed loaded. Couldn't extract posts — try scrolling in the browser."

            lines = ["📸 Instagram Feed:"]
            for i, p in enumerate(posts, 1):
                lines.append(f"  {i}. @{p['user']}: {p['caption']}")
                if p.get('likes'):
                    lines.append(f"     ❤️ {p['likes']}")
            return "\n".join(lines)

        except Exception as e:
            return f"Instagram error: {e}"

    # ═════════════════════════════════════════════════════════
    # FACEBOOK
    # ═════════════════════════════════════════════════════════

    async def facebook_post(self, text: str) -> str:
        """Create a Facebook post."""
        try:
            await self.browser.goto("https://www.facebook.com/")
            await self.browser.wait_seconds(2)

            url = await self.browser.get_url()
            if "login" in url.lower():
                return "Not logged into Facebook. Say 'open facebook' and sign in first."

            # Click "What's on your mind?"
            clicked = await self.browser.click('[aria-label*="on your mind"]')
            if not clicked:
                clicked = await self.browser.click('[data-testid="status-attachment-mentions-input"]')
            if not clicked:
                clicked = await self.browser.click('span:has-text("What\'s on your mind")')
            await self.browser.wait_seconds(1.5)

            # Type the post
            editor = self.browser.page.locator(
                '[contenteditable="true"][role="textbox"], '
                '[data-testid="status-attachment-mentions-input"]'
            ).first
            await editor.click()
            await self.browser.page.keyboard.type(text, delay=15)
            await self.browser.wait_seconds(0.5)

            # Click Post
            posted = await self.browser.click('[aria-label="Post"]')
            if not posted:
                posted = await self.browser.click('div[role="button"]:has-text("Post")')

            if posted:
                await self.browser.wait_seconds(2)
                return f"Facebook post published: \"{text[:80]}...\""
            return "Post composed but couldn't auto-publish. Click Post manually."

        except Exception as e:
            return f"Facebook post error: {e}"

    async def facebook_feed(self) -> str:
        """Read Facebook feed/notifications."""
        try:
            await self.browser.goto("https://www.facebook.com/")
            await self.browser.wait_seconds(3)

            url = await self.browser.get_url()
            if "login" in url.lower():
                return "Not logged into Facebook. Say 'open facebook' and sign in first."

            # Try to get notification count
            notif = await self.browser.page.evaluate("""() => {
                const badge = document.querySelector('[aria-label*="Notifications"] span');
                return badge ? badge.innerText : '0';
            }""")

            posts = await self.browser.page.evaluate("""() => {
                const feeds = document.querySelectorAll('[data-testid="Keycommand_wrapper"] > div > div');
                const results = [];
                for (let i = 0; i < Math.min(feeds.length, 5); i++) {
                    const text = feeds[i].innerText?.substring(0, 200) || '';
                    if (text.length > 20) results.push({text});
                }
                return results;
            }""")

            lines = [f"📘 Facebook — {notif} new notifications"]
            if posts:
                lines.append("Recent feed:")
                for i, p in enumerate(posts[:3], 1):
                    lines.append(f"  {i}. {p['text'][:120]}")
            else:
                lines.append("Feed loaded in browser. Content extraction limited — check browser window.")

            return "\n".join(lines)

        except Exception as e:
            return f"Facebook error: {e}"

    # ═════════════════════════════════════════════════════════
    # GOOGLE SEARCH
    # ═════════════════════════════════════════════════════════

    async def google_search(self, query: str, summarize: bool = True) -> str:
        """Search Google and optionally summarize results with AI."""
        try:
            await self.browser.goto(f"https://www.google.com/search?q={query}")
            await self.browser.wait_seconds(2)

            # Extract search results
            results = await self.browser.page.evaluate("""() => {
                const items = document.querySelectorAll('#search .g');
                const results = [];
                for (let i = 0; i < Math.min(items.length, 5); i++) {
                    const title = items[i].querySelector('h3')?.innerText || '';
                    const snippet = items[i].querySelector('.VwiC3b')?.innerText || '';
                    const link = items[i].querySelector('a')?.href || '';
                    if (title) results.push({title, snippet: snippet.substring(0, 150), link});
                }
                return results;
            }""")

            if not results:
                return f"No results found for '{query}'."

            lines = [f"🔍 Search results for '{query}':"]
            for i, r in enumerate(results, 1):
                lines.append(f"  {i}. {r['title']}")
                lines.append(f"     {r['snippet']}")

            text = "\n".join(lines)

            # Optionally summarize with AI
            if summarize and self.agent:
                summary = self.agent.chat(
                    f"Summarize these search results in 2-3 sentences:\n{text}",
                    history=[],
                )
                return f"Search: {query}\n\n{summary}\n\n(Based on {len(results)} results)"

            return text

        except Exception as e:
            return f"Google search error: {e}"

    # ═════════════════════════════════════════════════════════
    # YOUTUBE
    # ═════════════════════════════════════════════════════════

    async def youtube_search(self, query: str) -> str:
        """Search YouTube and return top results."""
        try:
            await self.browser.goto(f"https://www.youtube.com/results?search_query={query}")
            await self.browser.wait_seconds(3)

            videos = await self.browser.page.evaluate("""() => {
                const items = document.querySelectorAll('ytd-video-renderer');
                const results = [];
                for (let i = 0; i < Math.min(items.length, 5); i++) {
                    const title = items[i].querySelector('#video-title')?.innerText || '';
                    const channel = items[i].querySelector('.ytd-channel-name a')?.innerText || '';
                    const views = items[i].querySelector('.inline-metadata-item')?.innerText || '';
                    const href = items[i].querySelector('#video-title')?.href || '';
                    if (title) results.push({title, channel, views, href});
                }
                return results;
            }""")

            lines = [f"🎬 YouTube results for '{query}':"]
            for i, v in enumerate(videos, 1):
                lines.append(f"  {i}. {v['title']}")
                lines.append(f"     {v['channel']} · {v['views']}")

            return "\n".join(lines) if videos else f"No YouTube results for '{query}'."

        except Exception as e:
            return f"YouTube error: {e}"

    async def youtube_play(self, query: str) -> str:
        """Search YouTube and play the first result."""
        try:
            await self.browser.goto(f"https://www.youtube.com/results?search_query={query}")
            await self.browser.wait_seconds(3)

            # Click first video
            await self.browser.click('ytd-video-renderer #video-title')
            await self.browser.wait_seconds(2)

            title = await self.browser.get_title()
            return f"Now playing on YouTube: {title}"

        except Exception as e:
            return f"YouTube play error: {e}"

    # ═════════════════════════════════════════════════════════
    # GENERAL WEB TASKS
    # ═════════════════════════════════════════════════════════

    async def read_page(self, url: str = None) -> str:
        """Read and summarize the current or specified page."""
        try:
            if url:
                await self.browser.goto(url)
                await self.browser.wait_seconds(2)

            text = await self.browser.get_page_text(max_length=4000)
            title = await self.browser.get_title()

            if self.agent:
                summary = self.agent.chat(
                    f"Summarize this webpage content in 3-5 bullet points:\n\nTitle: {title}\n\nContent:\n{text[:3000]}",
                    history=[],
                )
                return f"📄 {title}\n\n{summary}"

            return f"📄 {title}\n\n{text[:1000]}..."

        except Exception as e:
            return f"Page read error: {e}"

    async def fill_form(self, fields: dict) -> str:
        """Fill a web form with given field values."""
        try:
            filled = 0
            for selector, value in fields.items():
                if await self.browser.fill(selector, value):
                    filled += 1
                elif await self.browser.type_text(selector, value):
                    filled += 1
            return f"Filled {filled}/{len(fields)} form fields."
        except Exception as e:
            return f"Form fill error: {e}"

    async def download_file(self, url: str) -> str:
        """Download a file from a URL."""
        try:
            async with self.browser.page.expect_download() as dl_info:
                await self.browser.goto(url)
            download = await dl_info.value
            path = str(Path.home() / "Downloads" / "nexmesh" / download.suggested_filename)
            await download.save_as(path)
            return f"Downloaded: {path}"
        except Exception as e:
            return f"Download error: {e}"

    # ═════════════════════════════════════════════════════════
    # LOGIN HELPER
    # ═════════════════════════════════════════════════════════

    async def login_status(self, platform: str) -> str:
        """Check if logged into a platform."""
        urls = {
            "gmail": "https://mail.google.com",
            "google": "https://myaccount.google.com",
            "whatsapp": "https://web.whatsapp.com",
            "twitter": "https://x.com/home",
            "linkedin": "https://www.linkedin.com/feed/",
            "instagram": "https://www.instagram.com",
            "facebook": "https://www.facebook.com",
        }
        url = urls.get(platform.lower())
        if not url:
            return f"Unknown platform: {platform}"

        await self.browser.goto(url)
        await self.browser.wait_seconds(3)
        current_url = await self.browser.get_url()

        if "login" in current_url.lower() or "signin" in current_url.lower() or "accounts.google" in current_url:
            return f"Not logged into {platform}. Opening login page — please sign in manually."
        return f"Logged into {platform} ✅"
