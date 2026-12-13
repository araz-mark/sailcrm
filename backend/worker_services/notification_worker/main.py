
import asyncio
import json
import logging
from contextlib import asynccontextmanager
from typing import Dict, List, Set

import redis.asyncio as redis
from fastapi import FastAPI, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware

from backend.libs.common.config import get_config

# Setup logging
logging.basicConfig(
    level=logging.DEBUG,
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s'
)
logger = logging.getLogger("notification_worker")

config = get_config()

class ConnectionManager:
    def __init__(self):
        # Map user_id to a list of active websockets
        self.active_connections: Dict[str, List[WebSocket]] = {}

    async def connect(self, websocket: WebSocket, user_id: str):
        await websocket.accept()
        if user_id not in self.active_connections:
            self.active_connections[user_id] = []
        self.active_connections[user_id].append(websocket)
        logger.info(f"User {user_id} connected. Total tabs: {len(self.active_connections[user_id])}")

    def disconnect(self, websocket: WebSocket, user_id: str):
        if user_id in self.active_connections:
            if websocket in self.active_connections[user_id]:
                self.active_connections[user_id].remove(websocket)
            if not self.active_connections[user_id]:
                del self.active_connections[user_id]
        logger.info(f"User {user_id} disconnected.")

    async def send_personal_message(self, message: dict, user_id: str):
        if user_id in self.active_connections:
            # Broadcast to all active connections for this user
            dead_connections = []
            for connection in self.active_connections[user_id]:
                try:
                    await connection.send_json(message)
                except Exception as e:
                    logger.error(f"Error sending message to user {user_id}: {e}")
                    dead_connections.append(connection)
            
            # Cleanup dead connections
            for dead in dead_connections:
                self.disconnect(dead, user_id)

manager = ConnectionManager()
background_tasks: Set[asyncio.Task] = set()

async def redis_subscriber():
    """Background task to subscribe to Redis and broadcast messages."""
    redis_url = config.redis.redis_url
    logger.info(f"Connecting to Redis for subscriptions: {redis_url}")
    
    # Retry loop for connection
    while True:
        try:
            # Prepare connection arguments
            redis_kwargs = {
                "encoding": "utf-8",
                "decode_responses": True,
            }
            
            # Only pass SSL options if SSL is enabled
            if config.redis.ssl:
                redis_kwargs["ssl_cert_reqs"] = config.redis.ssl_cert_reqs

            client = redis.from_url(
                redis_url, 
                **redis_kwargs
            )
            async with client.pubsub() as pubsub:
                await pubsub.subscribe("notifications")
                logger.info("Subscribed to 'notifications' channel")

                async for message in pubsub.listen():
                    if message["type"] == "message":
                        try:
                            data = json.loads(message["data"])
                            target_user_id = data.get("target_user_id")
                            payload = data.get("message")
                            logger.info(f"Redis Payload: {data}")
                            
                            if target_user_id and payload:
                                logger.info(f"Broadcasting to {target_user_id}: {payload}")
                                await manager.send_personal_message(payload, target_user_id)
                        except json.JSONDecodeError:
                            logger.error(f"Invalid JSON received: {message['data']}")
                        except Exception as e:
                            logger.error(f"Error processing message: {e}")
        
        except asyncio.CancelledError:
            logger.info("Redis subscriber task cancelled")
            # Important: re-raise or break cleanly
            break
        except Exception as e:
            logger.error(f"Redis subscriber error: {e}. Reconnecting in 5s...")
            await asyncio.sleep(5)

@asynccontextmanager
async def lifespan(app: FastAPI):
    # Startup: Start Redis subscriber
    task = asyncio.create_task(redis_subscriber())
    background_tasks.add(task)
    task.add_done_callback(background_tasks.discard)
    
    yield
    
    # Shutdown: Cancel task
    task.cancel()
    try:
        await task
    except asyncio.CancelledError:
        logger.info("Redis subscriber task shutdown clean")

app = FastAPI(title="Notification Worker", lifespan=lifespan)

# CORS
origins = config.security.cors_origins
app.add_middleware(
    CORSMiddleware,
    allow_origins=origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

@app.websocket("/ws/{user_id}")
async def websocket_endpoint(websocket: WebSocket, user_id: str):
    await manager.connect(websocket, user_id)
    try:
        while True:
            # Keep the connection alive
            await websocket.receive_text()
    except WebSocketDisconnect:
        manager.disconnect(websocket, user_id)
    except Exception as e:
        logger.error(f"WebSocket connection error: {e}")
        manager.disconnect(websocket, user_id)

@app.get("/health")
async def health_check():
    return {"status": "ok"}
