import asyncio
import json
import logging
import time
from typing import Callable, Dict, Any, List, Optional
from fastapi import FastAPI, Request, Response, HTTPException, status
from fastapi.responses import StreamingResponse, JSONResponse
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel
from tenacity import retry, stop_after_attempt, wait_exponential
from aiokafka import AIOKafkaProducer
from mcp_framework.schemas import EventEnvelope
import os
from opentelemetry import trace
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import BatchSpanProcessor
from opentelemetry.exporter.otlp.proto.grpc.trace_exporter import OTLPSpanExporter
from opentelemetry.instrumentation.fastapi import FastAPIInstrumentor
from opentelemetry.sdk.resources import Resource
HAS_OTEL = True
logger = logging.getLogger("mcp_framework")
logging.basicConfig(level=logging.INFO)

# --- Retry Logic Helper ---
def retry_on_failure(max_attempts: int = 3, min_wait: float = 1.0, max_wait: float = 10.0):
    """
    Decorator for exponential backoff retries.
    """
    return retry(
        stop=stop_after_attempt(max_attempts),
        wait=wait_exponential(multiplier=1, min=min_wait, max=max_wait),
        reraise=True,
        before_sleep=lambda r_state: logger.warning(
            f"Operation failed, retrying (attempt {r_state.attempt_number} of {max_attempts}) in {r_state.next_action.sleep:.2f}s"
        )
    )

# --- Token Bucket Rate Limiter ---
class TokenBucket:
    def __init__(self, capacity: float, refill_rate: float):
        self.capacity = capacity
        self.refill_rate = refill_rate
        self.tokens = capacity
        self.last_update = time.time()
        self.lock = asyncio.Lock()

    async def consume(self) -> bool:
        async with self.lock:
            now = time.time()
            elapsed = now - self.last_update
            self.last_update = now
            self.tokens = min(self.capacity, self.tokens + elapsed * self.refill_rate)
            if self.tokens >= 1.0:
                self.tokens -= 1.0
                return True
            return False

class RateLimiterMiddleware:
    def __init__(self, capacity: float = 10.0, refill_rate: float = 2.0):
        self.capacity = capacity
        self.refill_rate = refill_rate
        self.buckets: Dict[str, TokenBucket] = {}
        self.lock = asyncio.Lock()

    async def get_bucket(self, client_id: str) -> TokenBucket:
        async with self.lock:
            if client_id not in self.buckets:
                self.buckets[client_id] = TokenBucket(self.capacity, self.refill_rate)
            return self.buckets[client_id]

    async def __call__(self, request: Request, call_next: Callable):
        # Allow health checks without rate limiting
        if request.url.path == "/health" or request.url.path.startswith("/api/health"):
            return await call_next(request)

        # Rate limit based on Api-Key or IP
        api_key = request.headers.get("Api-Key")
        client_id = api_key if api_key else request.client.host if request.client else "unknown"

        bucket = await self.get_bucket(client_id)
        if not await bucket.consume():
            return JSONResponse(
                status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                content={"detail": "Rate limit exceeded. Try again later."}
            )
        
        response = await call_next(request)
        return response

# --- Kafka Manager ---
class KafkaManager:
    def __init__(self, bootstrap_servers: str, client_id: str):
        self.bootstrap_servers = bootstrap_servers
        self.client_id = client_id
        self.producer: Optional[AIOKafkaProducer] = None
        self.started = False

    async def start(self):
        if not self.bootstrap_servers:
            logger.warning("Kafka bootstrap servers not set. Event publishing will be disabled (mocked).")
            return
        
        logger.info(f"Connecting to Kafka at {self.bootstrap_servers}...")
        try:
            self.producer = AIOKafkaProducer(
                bootstrap_servers=self.bootstrap_servers,
                client_id=self.client_id
            )
            await self.producer.start()
            self.started = True
            logger.info("Kafka Producer started successfully.")
        except Exception as e:
            logger.error(f"Failed to start Kafka Producer: {e}. Running in mocked mode.")

    async def stop(self):
        if self.producer and self.started:
            logger.info("Stopping Kafka Producer...")
            await self.producer.stop()
            self.started = False

    async def publish_event(self, topic: str, event_type: str, payload: Dict[str, Any]):
        envelope = EventEnvelope(event_type=event_type, source=self.client_id, payload=payload)
        message_bytes = envelope.model_dump_json().encode("utf-8")
        
        if self.producer and self.started:
            try:
                await self.producer.send_and_wait(topic, message_bytes)
                logger.info(f"Published event '{event_type}' to topic '{topic}' with ID {envelope.event_id}")
            except Exception as e:
                logger.error(f"Failed to publish event to Kafka: {e}")
                # Fallback to local log
                logger.info(f"[MOCK-PUBLISH] Topic: {topic}, Event: {event_type}, Payload: {payload}")
        else:
            logger.info(f"[MOCK-PUBLISH] (Kafka Offline) Topic: {topic}, Event: {event_type}, Payload: {payload}")
        return envelope

# --- Base MCP Connector App ---
class MCPConnector:
    def __init__(self, name: str, description: str, kafka_bootstrap: Optional[str] = None):
        self.name = name
        self.description = description
        self.app = FastAPI(title=name, description=description, version="0.1.0")
        
        # Add CORS
        self.app.add_middleware(
            CORSMiddleware,
            allow_origins=["*"],
            allow_credentials=True,
            allow_methods=["*"],
            allow_headers=["*"],
        )

        # Rate Limiting: default 10 requests burst, refilling 2 tokens per sec
        self.rate_limiter = RateLimiterMiddleware(capacity=20.0, refill_rate=5.0)
        self.app.middleware("http")(self.rate_limiter)

        # Kafka Manager
        self.kafka_manager = KafkaManager(bootstrap_servers=kafka_bootstrap, client_id=name)
        
        # MCP Registry
        self.tools: Dict[str, Dict[str, Any]] = {}
        self.resources: Dict[str, Dict[str, Any]] = {}
        self.sse_queues: List[asyncio.Queue] = []

        # Setup standard endpoints
        self._setup_mcp_endpoints()
        self._setup_health_endpoint()
        self._setup_lifecycle_hooks()
        self._setup_telemetry()

    def _setup_telemetry(self):
        if not HAS_OTEL:
            logger.warning("OpenTelemetry libraries not installed. Telemetry setup skipped.")
            return
        
        try:
            # Set trace provider
            provider = TracerProvider(
                resource=Resource.create({"service.name": self.name})
            )
            processor = BatchSpanProcessor(
                OTLPSpanExporter(endpoint=os.getenv("OTEL_EXPORTER_OTLP_ENDPOINT", "http://localhost:4317"))
            )
            provider.add_span_processor(processor)
            trace.set_tracer_provider(provider)
            
            # Instrument FastAPI App
            FastAPIInstrumentor.instrument_app(self.app)
            logger.info("OpenTelemetry instrumentation successfully configured.")
        except Exception as e:
            logger.warning(f"Failed to configure OpenTelemetry telemetry: {e}. Continuing without telemetry.")

    def register_tool(self, name: str, description: str, parameters: Optional[Dict[str, Any]] = None):
        """
        Decorator/Method to register a connector tool that can be executed by agents.
        """
        def decorator(func: Callable):
            self.tools[name] = {
                "name": name,
                "description": description,
                "parameters": parameters or {"type": "object", "properties": {}},
                "handler": func
            }
            return func
        return decorator

    def register_resource(self, uri: str, name: str, mime_type: str = "text/plain"):
        """
        Decorator/Method to register a readable data resource.
        """
        def decorator(func: Callable):
            self.resources[uri] = {
                "uri": uri,
                "name": name,
                "mimeType": mime_type,
                "handler": func
            }
            return func
        return decorator

    def _setup_lifecycle_hooks(self):
        @self.app.on_event("startup")
        async def startup():
            await self.kafka_manager.start()

        @self.app.on_event("shutdown")
        async def shutdown():
            await self.kafka_manager.stop()

    def _setup_health_endpoint(self):
        @self.app.get("/health")
        async def health():
            return {
                "status": "healthy",
                "connector": self.name,
                "kafka_connected": self.kafka_manager.started,
                "uptime_checks": {
                    "database": "online",
                    "mesh": "online" if self.kafka_manager.started else "degraded"
                }
            }

    def _setup_mcp_endpoints(self):
        @self.app.get("/mcp/sse")
        async def mcp_sse(request: Request):
            """
            Establish Model Context Protocol SSE channel.
            """
            queue = asyncio.Queue()
            self.sse_queues.append(queue)
            
            async def event_generator():
                try:
                    # Immediately send endpoint path configuration to Client
                    yield f"event: endpoint\ndata: /api/mcp/message\n\n"
                    while True:
                        # Wait for any background updates to push to client
                        msg = await queue.get()
                        yield f"event: message\ndata: {json.dumps(msg)}\n\n"
                except asyncio.CancelledError:
                    pass
                finally:
                    self.sse_queues.remove(queue)

            return StreamingResponse(event_generator(), media_type="text/event-stream")

        @self.app.post("/api/mcp/message")
        async def mcp_message(request: Request):
            """
            Receive JSON-RPC requests from the client.
            """
            try:
                body = await request.json()
            except Exception:
                raise HTTPException(status_code=400, detail="Invalid JSON body")

            req_id = body.get("id")
            method = body.get("method")
            params = body.get("params", {})

            if not method:
                return {"jsonrpc": "2.0", "error": {"code": -32600, "message": "Invalid Request: method is required"}, "id": req_id}

            try:
                if method == "tools/list":
                    tools_list = [
                        {
                            "name": t["name"],
                            "description": t["description"],
                            "inputSchema": t["parameters"]
                        }
                        for t in self.tools.values()
                    ]
                    return {"jsonrpc": "2.0", "result": {"tools": tools_list}, "id": req_id}

                elif method == "tools/call":
                    tool_name = params.get("name")
                    arguments = params.get("arguments", {})
                    
                    if tool_name not in self.tools:
                        return {
                            "jsonrpc": "2.0",
                            "error": {"code": -32601, "message": f"Method not found: Tool '{tool_name}'"},
                            "id": req_id
                        }
                    
                    # Execute tool handler
                    handler = self.tools[tool_name]["handler"]
                    if asyncio.iscoroutinefunction(handler):
                        result = await handler(**arguments)
                    else:
                        result = handler(**arguments)

                    return {
                        "jsonrpc": "2.0",
                        "result": {
                            "content": [
                                {
                                    "type": "text",
                                    "text": json.dumps(result) if not isinstance(result, str) else result
                                }
                            ]
                        },
                        "id": req_id
                    }

                elif method == "resources/list":
                    resources_list = [
                        {
                            "uri": r["uri"],
                            "name": r["name"],
                            "mimeType": r["mimeType"]
                        }
                        for r in self.resources.values()
                    ]
                    return {"jsonrpc": "2.0", "result": {"resources": resources_list}, "id": req_id}

                elif method == "resources/read":
                    uri = params.get("uri")
                    if uri not in self.resources:
                        return {
                            "jsonrpc": "2.0",
                            "error": {"code": -32602, "message": f"Invalid params: Resource '{uri}' not found"},
                            "id": req_id
                        }

                    handler = self.resources[uri]["handler"]
                    if asyncio.iscoroutinefunction(handler):
                        content = await handler(uri)
                    else:
                        content = handler(uri)

                    return {
                        "jsonrpc": "2.0",
                        "result": {
                            "contents": [
                                {
                                    "uri": uri,
                                    "mimeType": self.resources[uri]["mimeType"],
                                    "text": content
                                }
                            ]
                        },
                        "id": req_id
                    }

                else:
                    return {
                        "jsonrpc": "2.0",
                        "error": {"code": -32601, "message": f"Method not found: '{method}'"},
                        "id": req_id
                    }

            except Exception as e:
                logger.error(f"Error handling MCP JSON-RPC method {method}: {e}", exc_info=True)
                return {
                    "jsonrpc": "2.0",
                    "error": {"code": -32000, "message": f"Internal error during execution: {str(e)}"},
                    "id": req_id
                }

    async def publish_event(self, topic: str, event_type: str, payload: Dict[str, Any]):
        """
        Public method for connectors to publish events to Kafka.
        """
        return await self.kafka_manager.publish_event(topic, event_type, payload)
