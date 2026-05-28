import asyncio
import json
import os
from collections import deque
from contextlib import asynccontextmanager
from pathlib import Path
from typing import List, Optional

from dotenv import load_dotenv
load_dotenv(dotenv_path=Path(__file__).parent.parent / ".env")

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import StreamingResponse
from fastapi.staticfiles import StaticFiles

from models import AssetStatus, ControlCommand, InjectFaultRequest, ConfigRequest
from simulator import StreamSimulator
from analyzer import analyze_window
from workorders import WorkOrderStore

BASE_DIR = Path(__file__).parent
DATA_DIR = BASE_DIR / ".." / "data"
FRONTEND_DIR = BASE_DIR / ".." / "frontend"

WINDOW_SIZE = 30
ANALYSIS_INTERVAL = 20  # trigger analysis every N cycles
T50_SPIKE_THRESHOLD = 1445.0   # ~3% above typical late-life value
T30_SPIKE_THRESHOLD = 1618.0   # clearly above noise floor

# --- Global mutable state (single-process, single-engine demo) ---
simulator: StreamSimulator = None
work_orders: WorkOrderStore = None
window_buffer: deque = None
sse_queues: List[asyncio.Queue] = []
stream_task: Optional[asyncio.Task] = None
is_analyzing: bool = False
last_analysis_cycle: int = 0
health_status: str = "NOMINAL"
anomaly_count: int = 0
last_commentary: Optional[dict] = None
api_key_override: Optional[str] = None


@asynccontextmanager
async def lifespan(app: FastAPI):
    global simulator, work_orders, window_buffer
    simulator = StreamSimulator(DATA_DIR / "train_FD001.txt")
    work_orders = WorkOrderStore()
    window_buffer = deque(maxlen=WINDOW_SIZE)
    yield


app = FastAPI(title="Digital Twin Anomaly Monitor", lifespan=lifespan)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)


async def broadcast(event: dict):
    payload = "data: " + json.dumps(event, default=str) + "\n\n"
    dead = []
    for q in sse_queues:
        try:
            q.put_nowait(payload)
        except asyncio.QueueFull:
            dead.append(q)
    for q in dead:
        if q in sse_queues:
            sse_queues.remove(q)


async def run_analysis():
    global is_analyzing, health_status, anomaly_count, last_commentary, api_key_override
    if is_analyzing or len(window_buffer) < 10:
        return
    is_analyzing = True
    await broadcast({"type": "analyzing", "data": {}})
    try:
        window = list(window_buffer)
        work_order = await analyze_window(window, api_key=api_key_override)
        if not work_order:
            return

        last_commentary = {
            "anomaly_type": work_order.anomaly_type,
            "severity": work_order.severity,
            "reasoning": work_order.reasoning,
            "rul_estimate": work_order.rul_estimate,
            "cycle": work_order.cycle,
        }

        # Update health status
        if work_order.anomaly_type == "nominal" and work_order.severity == "LOW":
            if health_status == "NOMINAL":
                pass  # stay nominal
        elif work_order.severity in ("HIGH", "CRITICAL"):
            health_status = "CRITICAL"
        elif work_order.severity == "MEDIUM":
            if health_status != "CRITICAL":
                health_status = "WARNING"

        # Only store non-nominal work orders
        if work_order.anomaly_type != "nominal":
            work_orders.add(work_order)
            anomaly_count += 1

        await broadcast({
            "type": "analysis",
            "data": work_order.model_dump(mode="json"),
        })
    finally:
        is_analyzing = False


async def stream_loop():
    global last_analysis_cycle
    while simulator.is_playing:
        reading = await simulator.next_reading()
        if reading is None:
            simulator.is_playing = False
            await broadcast({"type": "complete", "data": {"message": "Engine run complete — all 192 cycles streamed."}})
            break

        window_buffer.append(reading)

        await broadcast({
            "type": "reading",
            "data": {
                "cycle": reading.cycle,
                "T30": reading.T30,
                "T50": reading.T50,
                "Ps30": reading.Ps30,
                "phi": reading.phi,
                "W32": reading.W32,
                "health": health_status,
                "injected_sensors": simulator.active_faults(),
                "timestamp": reading.timestamp.isoformat(),
            },
        })

        # Trigger analysis: periodic or threshold-based
        cycles_since = reading.cycle - last_analysis_cycle
        threshold_hit = reading.T50 > T50_SPIKE_THRESHOLD or reading.T30 > T30_SPIKE_THRESHOLD
        if not is_analyzing and (cycles_since >= ANALYSIS_INTERVAL or threshold_hit):
            last_analysis_cycle = reading.cycle
            asyncio.create_task(run_analysis())

        await asyncio.sleep(simulator.base_delay / simulator.speed_multiplier)


# --- Endpoints ---

@app.get("/stream")
async def stream_endpoint(request: Request):
    queue: asyncio.Queue = asyncio.Queue(maxsize=200)
    sse_queues.append(queue)

    async def generator():
        try:
            yield 'data: {"type":"connected"}\n\n'
            while True:
                if await request.is_disconnected():
                    break
                try:
                    data = await asyncio.wait_for(queue.get(), timeout=25.0)
                    yield data
                except asyncio.TimeoutError:
                    yield ": keepalive\n\n"
        finally:
            if queue in sse_queues:
                sse_queues.remove(queue)

    return StreamingResponse(
        generator(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


@app.get("/status")
async def get_status():
    return AssetStatus(
        asset_id="ENG-042",
        current_cycle=simulator.current_cycle,
        total_cycles=simulator.total_cycles,
        health=health_status,
        last_analysis_cycle=last_analysis_cycle,
        anomaly_count=anomaly_count,
        is_streaming=simulator.is_playing,
        speed_multiplier=simulator.speed_multiplier,
    )


@app.get("/workorders")
async def get_workorders():
    return {"work_orders": [wo.model_dump(mode="json") for wo in work_orders.non_nominal()]}


@app.post("/control")
async def control(cmd: ControlCommand):
    global stream_task, health_status, anomaly_count, last_analysis_cycle, last_commentary

    if cmd.action == "play":
        if not simulator.is_playing:
            simulator.is_playing = True
            stream_task = asyncio.create_task(stream_loop())

    elif cmd.action == "pause":
        simulator.is_playing = False

    elif cmd.action == "reset":
        simulator.is_playing = False
        if stream_task and not stream_task.done():
            stream_task.cancel()
        simulator.reset()
        work_orders.clear()
        window_buffer.clear()
        health_status = "NOMINAL"
        anomaly_count = 0
        last_analysis_cycle = 0
        last_commentary = None
        await broadcast({"type": "reset", "data": {}})

    elif cmd.action == "speed":
        simulator.speed_multiplier = max(0.5, min(50.0, cmd.speed_multiplier or 1.0))

    return {"status": "ok", "action": cmd.action}


@app.post("/analyze")
async def analyze_now():
    asyncio.create_task(run_analysis())
    return {"status": "analysis triggered"}


@app.post("/config")
async def set_config(req: ConfigRequest):
    global api_key_override
    if not req.api_key.startswith("sk-ant-"):
        from fastapi import HTTPException
        raise HTTPException(status_code=400, detail="Invalid key format. Anthropic keys start with 'sk-ant-'.")
    api_key_override = req.api_key
    return {"status": "ok", "key_set": True}


@app.delete("/config")
async def clear_config():
    global api_key_override
    api_key_override = None
    return {"status": "ok", "key_set": False}


@app.get("/config")
async def get_config():
    return {"key_set": api_key_override is not None}


@app.post("/inject-fault")
async def inject_fault(req: InjectFaultRequest):
    valid_sensors = {"T30", "T50", "Ps30", "phi", "W32"}
    if req.sensor not in valid_sensors:
        from fastapi import HTTPException
        raise HTTPException(status_code=400, detail=f"Unknown sensor. Choose from: {valid_sensors}")
    simulator.inject_fault(req.sensor, req.magnitude, req.duration_cycles)
    return {"status": "fault injected", "sensor": req.sensor, "magnitude": req.magnitude, "duration": req.duration_cycles}


# Serve frontend last so API routes take priority
app.mount("/", StaticFiles(directory=str(FRONTEND_DIR), html=True), name="frontend")
