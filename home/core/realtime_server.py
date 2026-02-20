"""NexMesh Real-Time Dashboard Server — aiohttp WebSocket + REST + static files."""

import asyncio
import json
import time
import logging
import os
from pathlib import Path

logger = logging.getLogger("nexmesh.dashboard")


class NexMeshDashboardServer:
    def __init__(self, gateway):
        self.gateway = gateway
        self.ws_clients = set()

    async def start(self, host="127.0.0.1", port=7878):
        try:
            from aiohttp import web
        except ImportError:
            logger.error("aiohttp not installed: pip install aiohttp")
            return

        app = web.Application()
        app.router.add_get("/ws", self.ws_handler)
        app.router.add_post("/api/chat", self.api_chat)
        app.router.add_get("/api/status", self.api_status)
        app.router.add_get("/api/nodes", self.api_nodes)
        app.router.add_get("/api/stats", self.api_stats)
        app.router.add_get("/", self.serve_dashboard)
        app.router.add_get("/{path:.*}", self.serve_static)

        runner = web.AppRunner(app)
        await runner.setup()
        site = web.TCPSite(runner, host, port)
        await site.start()

        print(f"\n  🌐 Dashboard: http://{host}:{port}")
        print(f"  📡 WebSocket: ws://{host}:{port}/ws")
        print(f"  🔌 REST API:  http://{host}:{port}/api/chat\n")

        # Broadcast loop
        while True:
            await asyncio.sleep(2)
            await self.broadcast_status()

    async def ws_handler(self, request):
        from aiohttp import web, WSMsgType
        ws = web.WebSocketResponse()
        await ws.prepare(request)
        self.ws_clients.add(ws)
        try:
            async for msg in ws:
                if msg.type == WSMsgType.TEXT:
                    data = json.loads(msg.data)
                    if data.get("type") == "chat":
                        result = self.gateway.process_message(data.get("text", ""))
                        await ws.send_json({"type": "response", **result})
                    elif data.get("type") == "command":
                        result = self.gateway.process_message(data.get("text", ""))
                        await ws.send_json({"type": "command_result", **result})
        finally:
            self.ws_clients.discard(ws)
        return ws

    async def broadcast_status(self):
        if not self.ws_clients:
            return
        status = self.gateway.mesh.get_mesh_status()
        router_stats = self.gateway.router.get_stats()
        payload = json.dumps({
            "type": "status_update",
            "mesh": status,
            "router": router_stats,
            "timestamp": time.time(),
        })
        dead = set()
        for ws in self.ws_clients:
            try:
                await ws.send_str(payload)
            except Exception:
                dead.add(ws)
        self.ws_clients -= dead

    async def api_chat(self, request):
        from aiohttp import web
        body = await request.json()
        result = self.gateway.process_message(body.get("text", ""))
        return web.json_response(result)

    async def api_status(self, request):
        from aiohttp import web
        return web.json_response(self.gateway.mesh.get_mesh_status())

    async def api_nodes(self, request):
        from aiohttp import web
        return web.json_response(self.gateway.mesh.get_mesh_status()["nodes"])

    async def api_stats(self, request):
        from aiohttp import web
        return web.json_response(self.gateway.router.get_stats())

    async def serve_dashboard(self, request):
        from aiohttp import web
        dashboard_path = Path(__file__).parent.parent.parent / "dashboard" / "index.html"
        if dashboard_path.exists():
            return web.FileResponse(dashboard_path)
        return web.Response(text="Dashboard not found", status=404)

    async def serve_static(self, request):
        from aiohttp import web
        path = request.match_info["path"]
        static_dir = Path(__file__).parent.parent.parent / "dashboard"
        file_path = static_dir / path
        if file_path.exists() and file_path.is_file():
            return web.FileResponse(file_path)
        return web.Response(text="Not found", status=404)
