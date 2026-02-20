"""
NexMesh — Mesh Coordinator
The central nervous system that manages all edge nodes, routes commands,
handles discovery, and maintains mesh health.
"""

import asyncio
import json
import time
import hashlib
import logging
from dataclasses import dataclass, field, asdict
from enum import Enum
from typing import Optional, Callable
from pathlib import Path

logger = logging.getLogger("nexmesh.coordinator")


class NodeType(Enum):
    EDGE = "edge"          # $10 RISC-V / ARM boards
    HOME = "home"          # Desktop / NAS
    CLOUD = "cloud"        # Cloud API endpoints
    MOBILE = "mobile"      # Phone nodes (future)


class NodeStatus(Enum):
    ONLINE = "online"
    OFFLINE = "offline"
    DEGRADED = "degraded"  # Partial connectivity
    BOOTING = "booting"


class NodeCapability(Enum):
    WAKE_WORD = "wake_word"
    CAMERA = "camera"
    MICROPHONE = "microphone"
    SPEAKER = "speaker"
    GPIO = "gpio"
    SCREEN = "screen"
    BROWSER = "browser"
    SHELL = "shell"
    LOCAL_LLM = "local_llm"
    FILE_SYSTEM = "file_system"
    SMART_HOME = "smart_home"
    MOTION_DETECT = "motion_detect"
    TEMPERATURE = "temperature"
    DISPLAY = "display"


@dataclass
class EdgeNode:
    """Represents a device in the mesh."""
    node_id: str
    name: str
    node_type: NodeType
    host: str
    port: int
    capabilities: list[str] = field(default_factory=list)
    location: str = ""            # "kitchen", "office", "bedroom"
    status: NodeStatus = NodeStatus.OFFLINE
    last_heartbeat: float = 0.0
    latency_ms: float = 0.0
    ram_mb: float = 0.0
    cpu_percent: float = 0.0
    uptime_seconds: float = 0.0
    firmware_version: str = ""
    websocket: object = None      # Active WS connection
    metadata: dict = field(default_factory=dict)

    def to_dict(self) -> dict:
        d = asdict(self)
        d["node_type"] = self.node_type.value
        d["status"] = self.status.value
        d.pop("websocket", None)
        return d

    @property
    def is_alive(self) -> bool:
        return (time.time() - self.last_heartbeat) < 30  # 30s timeout


@dataclass
class MeshStats:
    total_nodes: int = 0
    online_nodes: int = 0
    total_queries_today: int = 0
    queries_local: int = 0       # Handled by edge/home (free)
    queries_cloud: int = 0       # Sent to cloud (costs money)
    cost_today_usd: float = 0.0
    avg_latency_ms: float = 0.0
    uptime_hours: float = 0.0


class MeshCoordinator:
    """
    Central coordinator for the NexMesh distributed AI system.
    
    Manages:
    - Node discovery (mDNS + manual registration)
    - WebSocket connections to all edge nodes
    - Health monitoring (heartbeats, latency)
    - Command routing (which node handles what)
    - Mesh-wide event broadcasting
    """

    def __init__(self, config: dict):
        self.config = config
        self.nodes: dict[str, EdgeNode] = {}
        self.listeners: list[Callable] = []
        self.stats = MeshStats()
        self._start_time = time.time()
        self._running = False
        self._tasks: list[asyncio.Task] = []

        # Register self as home node
        self._register_home_node()

        # Load persisted nodes
        self._load_nodes()

        logger.info(f"MeshCoordinator initialized with {len(self.nodes)} known nodes")

    def _register_home_node(self):
        """Register this machine as the home node."""
        import platform
        import socket
        home = EdgeNode(
            node_id=self._generate_id(socket.gethostname()),
            name=socket.gethostname(),
            node_type=NodeType.HOME,
            host="127.0.0.1",
            port=self.config.get("mesh_port", 7879),
            capabilities=[
                NodeCapability.SHELL.value,
                NodeCapability.BROWSER.value,
                NodeCapability.SCREEN.value,
                NodeCapability.FILE_SYSTEM.value,
                NodeCapability.LOCAL_LLM.value,
                NodeCapability.SPEAKER.value,
                NodeCapability.MICROPHONE.value,
            ],
            location="home",
            status=NodeStatus.ONLINE,
            last_heartbeat=time.time(),
            firmware_version="5.0",
            metadata={
                "os": platform.system(),
                "arch": platform.machine(),
                "python": platform.python_version(),
            },
        )
        self.nodes[home.node_id] = home
        self.home_node_id = home.node_id

    def _generate_id(self, seed: str) -> str:
        return hashlib.sha256(seed.encode()).hexdigest()[:12]

    # ── Node Management ─────────────────────────────────────────

    def register_node(self, node_data: dict) -> EdgeNode:
        """Register a new edge node (from mDNS discovery or manual)."""
        node_id = node_data.get("node_id") or self._generate_id(
            f"{node_data['host']}:{node_data['port']}"
        )
        node = EdgeNode(
            node_id=node_id,
            name=node_data.get("name", f"edge-{node_id[:6]}"),
            node_type=NodeType(node_data.get("node_type", "edge")),
            host=node_data["host"],
            port=node_data.get("port", 7880),
            capabilities=node_data.get("capabilities", []),
            location=node_data.get("location", "unknown"),
            status=NodeStatus.ONLINE,
            last_heartbeat=time.time(),
            firmware_version=node_data.get("firmware_version", ""),
            metadata=node_data.get("metadata", {}),
        )
        self.nodes[node_id] = node
        self._save_nodes()
        self._broadcast_event("node_joined", node.to_dict())
        logger.info(f"Node registered: {node.name} ({node.node_id}) at {node.host}:{node.port}")
        return node

    def remove_node(self, node_id: str) -> bool:
        if node_id in self.nodes and node_id != self.home_node_id:
            node = self.nodes.pop(node_id)
            self._save_nodes()
            self._broadcast_event("node_removed", node.to_dict())
            return True
        return False

    def get_node(self, node_id: str) -> Optional[EdgeNode]:
        return self.nodes.get(node_id)

    def get_nodes_by_capability(self, capability: str) -> list[EdgeNode]:
        """Find all online nodes that have a specific capability."""
        return [
            n for n in self.nodes.values()
            if n.is_alive and capability in n.capabilities
        ]

    def get_nodes_by_location(self, location: str) -> list[EdgeNode]:
        return [
            n for n in self.nodes.values()
            if n.location.lower() == location.lower() and n.is_alive
        ]

    def get_nearest_speaker(self, source_node_id: str) -> Optional[EdgeNode]:
        """Find the nearest node with a speaker to the source node."""
        source = self.nodes.get(source_node_id)
        if not source:
            return None
        # Same location first
        same_loc = [
            n for n in self.nodes.values()
            if n.location == source.location
            and NodeCapability.SPEAKER.value in n.capabilities
            and n.is_alive
        ]
        if same_loc:
            return same_loc[0]
        # Any speaker
        speakers = self.get_nodes_by_capability(NodeCapability.SPEAKER.value)
        return speakers[0] if speakers else None

    # ── Heartbeat & Health ───────────────────────────────────────

    def process_heartbeat(self, node_id: str, data: dict):
        """Process a heartbeat from an edge node."""
        node = self.nodes.get(node_id)
        if not node:
            return
        node.last_heartbeat = time.time()
        node.status = NodeStatus.ONLINE
        node.ram_mb = data.get("ram_mb", 0)
        node.cpu_percent = data.get("cpu_percent", 0)
        node.uptime_seconds = data.get("uptime_seconds", 0)
        node.latency_ms = data.get("latency_ms", 0)

    def check_health(self) -> dict:
        """Check mesh health and mark dead nodes."""
        results = {"healthy": [], "degraded": [], "dead": []}
        for node in self.nodes.values():
            if node.node_id == self.home_node_id:
                node.status = NodeStatus.ONLINE
                results["healthy"].append(node.name)
                continue
            if not node.is_alive:
                if node.status != NodeStatus.OFFLINE:
                    node.status = NodeStatus.OFFLINE
                    self._broadcast_event("node_offline", node.to_dict())
                results["dead"].append(node.name)
            elif node.latency_ms > 500:
                node.status = NodeStatus.DEGRADED
                results["degraded"].append(node.name)
            else:
                node.status = NodeStatus.ONLINE
                results["healthy"].append(node.name)

        self.stats.total_nodes = len(self.nodes)
        self.stats.online_nodes = len(results["healthy"]) + len(results["degraded"])
        self.stats.uptime_hours = (time.time() - self._start_time) / 3600
        return results

    # ── mDNS Discovery ───────────────────────────────────────────

    async def start_discovery(self):
        """Start mDNS service discovery for edge nodes."""
        try:
            from zeroconf import Zeroconf, ServiceBrowser

            class NexMeshListener:
                def __init__(self, coordinator):
                    self.coordinator = coordinator

                def add_service(self, zc, type_, name):
                    info = zc.get_service_info(type_, name)
                    if info:
                        import socket
                        host = socket.inet_ntoa(info.addresses[0]) if info.addresses else None
                        if host:
                            props = {
                                k.decode(): v.decode() if isinstance(v, bytes) else v
                                for k, v in info.properties.items()
                            }
                            self.coordinator.register_node({
                                "host": host,
                                "port": info.port,
                                "name": props.get("name", name),
                                "node_type": props.get("type", "edge"),
                                "capabilities": json.loads(props.get("caps", "[]")),
                                "location": props.get("location", "unknown"),
                                "firmware_version": props.get("version", ""),
                            })

                def remove_service(self, zc, type_, name):
                    pass

                def update_service(self, zc, type_, name):
                    pass

            zc = Zeroconf()
            browser = ServiceBrowser(zc, "_nexmesh._tcp.local.", NexMeshListener(self))
            logger.info("mDNS discovery started — listening for edge nodes")
            return zc, browser
        except ImportError:
            logger.warning("zeroconf not installed — mDNS discovery disabled (pip install zeroconf)")
            return None, None

    # ── WebSocket Mesh Server ────────────────────────────────────

    async def start_mesh_server(self, host: str = "0.0.0.0", port: int = 7879):
        """Start WebSocket server for edge node connections."""
        try:
            import websockets
        except ImportError:
            logger.warning("websockets not installed — mesh server disabled")
            return

        async def handle_connection(websocket, path=""):
            node_id = None
            try:
                async for message in websocket:
                    data = json.loads(message)
                    msg_type = data.get("type")

                    if msg_type == "register":
                        node = self.register_node(data.get("node", {}))
                        node.websocket = websocket
                        node_id = node.node_id
                        await websocket.send(json.dumps({
                            "type": "registered",
                            "node_id": node.node_id,
                            "mesh_config": self._get_mesh_config(),
                        }))

                    elif msg_type == "heartbeat":
                        nid = data.get("node_id", node_id)
                        if nid:
                            self.process_heartbeat(nid, data.get("stats", {}))

                    elif msg_type == "query":
                        # Edge node received a voice command, route it
                        result = await self._handle_edge_query(
                            node_id=data.get("source_node"),
                            query=data.get("text", ""),
                            context=data.get("context", {}),
                        )
                        await websocket.send(json.dumps({
                            "type": "response",
                            "request_id": data.get("request_id"),
                            "text": result.get("text", ""),
                            "action": result.get("action"),
                            "route": result.get("route", "home"),
                        }))

                    elif msg_type == "sensor_data":
                        await self._handle_sensor_data(
                            node_id=data.get("node_id", node_id),
                            sensor_type=data.get("sensor"),
                            value=data.get("value"),
                        )

                    elif msg_type == "event":
                        self._broadcast_event(
                            data.get("event_name", "unknown"),
                            data.get("payload", {}),
                        )

            except Exception as e:
                logger.error(f"WebSocket error from {node_id}: {e}")
            finally:
                if node_id and node_id in self.nodes:
                    self.nodes[node_id].status = NodeStatus.OFFLINE
                    self.nodes[node_id].websocket = None
                    self._broadcast_event("node_disconnected", {"node_id": node_id})

        server = await websockets.serve(handle_connection, host, port)
        logger.info(f"Mesh WebSocket server running on ws://{host}:{port}")
        self._running = True
        return server

    async def _handle_edge_query(self, node_id: str, query: str, context: dict) -> dict:
        """Route a query from an edge node through the intelligence router."""
        # This will be connected to the IntelligenceRouter
        if hasattr(self, 'router') and self.router:
            result = await self.router.route(query, source_node=node_id, context=context)
            return result
        return {"text": "Mesh router not initialized", "route": "error"}

    async def _handle_sensor_data(self, node_id: str, sensor_type: str, value):
        """Process sensor data from edge nodes (motion, temperature, etc.)."""
        self._broadcast_event("sensor_update", {
            "node_id": node_id,
            "sensor": sensor_type,
            "value": value,
            "timestamp": time.time(),
        })
        # Trigger proactive actions based on sensor data
        if sensor_type == "motion" and value:
            node = self.nodes.get(node_id)
            location = node.location if node else "unknown"
            logger.info(f"Motion detected at {location}")

    # ── Send Command to Edge Node ────────────────────────────────

    async def send_to_node(self, node_id: str, command: dict) -> Optional[dict]:
        """Send a command to a specific edge node."""
        node = self.nodes.get(node_id)
        if not node or not node.websocket:
            return None
        try:
            await node.websocket.send(json.dumps(command))
            response = await asyncio.wait_for(node.websocket.recv(), timeout=10)
            return json.loads(response)
        except Exception as e:
            logger.error(f"Failed to send to {node_id}: {e}")
            return None

    async def broadcast_to_all(self, command: dict):
        """Broadcast a command to all online edge nodes."""
        tasks = []
        for node in self.nodes.values():
            if node.websocket and node.is_alive:
                tasks.append(self.send_to_node(node.node_id, command))
        if tasks:
            await asyncio.gather(*tasks, return_exceptions=True)

    async def speak_at_location(self, location: str, text: str):
        """Make the speaker at a specific location speak."""
        nodes = self.get_nodes_by_location(location)
        for node in nodes:
            if NodeCapability.SPEAKER.value in node.capabilities:
                await self.send_to_node(node.node_id, {
                    "type": "speak",
                    "text": text,
                })
                return True
        # Fallback: speak on home node
        return False

    async def capture_at_location(self, location: str) -> Optional[bytes]:
        """Capture camera image at a specific location."""
        nodes = self.get_nodes_by_location(location)
        for node in nodes:
            if NodeCapability.CAMERA.value in node.capabilities:
                result = await self.send_to_node(node.node_id, {
                    "type": "camera_capture",
                })
                if result:
                    return result.get("image_b64")
        return None

    # ── Persistence ──────────────────────────────────────────────

    def _save_nodes(self):
        path = Path.home() / ".nexmesh" / "nodes.json"
        path.parent.mkdir(parents=True, exist_ok=True)
        data = {}
        for nid, node in self.nodes.items():
            if node.node_type != NodeType.HOME:  # Don't persist home node
                data[nid] = node.to_dict()
        path.write_text(json.dumps(data, indent=2))

    def _load_nodes(self):
        path = Path.home() / ".nexmesh" / "nodes.json"
        if path.exists():
            try:
                data = json.loads(path.read_text())
                for nid, ndata in data.items():
                    ndata["node_type"] = ndata.get("node_type", "edge")
                    node = EdgeNode(
                        node_id=nid,
                        name=ndata.get("name", ""),
                        node_type=NodeType(ndata["node_type"]),
                        host=ndata.get("host", ""),
                        port=ndata.get("port", 7880),
                        capabilities=ndata.get("capabilities", []),
                        location=ndata.get("location", ""),
                        status=NodeStatus.OFFLINE,
                        firmware_version=ndata.get("firmware_version", ""),
                        metadata=ndata.get("metadata", {}),
                    )
                    self.nodes[nid] = node
            except Exception as e:
                logger.error(f"Failed to load nodes: {e}")

    def _get_mesh_config(self) -> dict:
        return {
            "heartbeat_interval": self.config.get("heartbeat_interval", 10),
            "home_node_id": self.home_node_id,
            "mesh_version": "1.0.0",
        }

    # ── Events ───────────────────────────────────────────────────

    def on_event(self, callback: Callable):
        self.listeners.append(callback)

    def _broadcast_event(self, event_name: str, payload: dict):
        for listener in self.listeners:
            try:
                listener(event_name, payload)
            except Exception as e:
                logger.error(f"Event listener error: {e}")

    # ── Mesh Summary ─────────────────────────────────────────────

    def get_mesh_status(self) -> dict:
        self.check_health()
        nodes_info = []
        for n in self.nodes.values():
            nodes_info.append({
                "id": n.node_id,
                "name": n.name,
                "type": n.node_type.value,
                "location": n.location,
                "status": n.status.value,
                "capabilities": n.capabilities,
                "latency_ms": round(n.latency_ms, 1),
                "ram_mb": round(n.ram_mb, 1),
                "cpu_percent": round(n.cpu_percent, 1),
                "last_seen": round(time.time() - n.last_heartbeat, 1) if n.last_heartbeat else None,
            })
        return {
            "stats": {
                "total_nodes": self.stats.total_nodes,
                "online_nodes": self.stats.online_nodes,
                "queries_today": self.stats.total_queries_today,
                "queries_local": self.stats.queries_local,
                "queries_cloud": self.stats.queries_cloud,
                "cost_today": round(self.stats.cost_today_usd, 4),
                "uptime_hours": round(self.stats.uptime_hours, 2),
            },
            "nodes": nodes_info,
        }
