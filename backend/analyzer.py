import uuid
from datetime import datetime, timezone
from anthropic import AsyncAnthropic
from models import SensorReading, WorkOrder, AnomalyType, Severity

_default_client = AsyncAnthropic()

ASSET_CONTEXT = """You are an AI health monitor for ENG-042, a turbofan engine modeled from NASA CMAPSS data (FD001 — single fault mode: HPC Degradation).

Sensor baselines for this engine (healthy start-of-life values):
- T30 (HPC outlet temperature, °R): 1583–1598 nominal. Rises with HPC thermal degradation.
- T50 (LPT outlet temperature, °R): 1393–1412 at engine start. **PRIMARY degradation indicator** — rises ~0.14°R/cycle on normal wear curve. Acceleration of this trend signals active HPC fouling.
- Ps30 (static pressure at HPC outlet, psia): 47.0–47.8 nominal. Modest upward drift expected.
- phi (fuel flow / Ps30 ratio): 520–523 nominal. Slight decrease expected as efficiency changes.
- W32 (LPT coolant bleed): 22.96–23.50 nominal. Slow decreasing trend expected.

Fault mode context:
- This dataset simulates HPC (High-Pressure Compressor) degradation. The engine runs 192 cycles to failure.
- Normal degradation: gradual T50 rise, subtle T30 rise, slow sensor drift. RUL estimate based on cycle position.
- Thermal event: T50 or T30 rising faster than 0.5°R/cycle over the window.
- Sudden fault: any sensor >5% outside its baseline range — suggests injected anomaly or component failure.
- Sensor fault: one sensor is implausible given the others are consistent.

RUL guidance: engine fails at cycle 192. If at cycle 100 with normal degradation, estimate ~90 cycles remaining. Adjust for trend acceleration."""

WORK_ORDER_TOOL = {
    "name": "generate_work_order",
    "description": "Output a structured maintenance assessment for the turbofan engine",
    "input_schema": {
        "type": "object",
        "properties": {
            "anomaly_type": {
                "type": "string",
                "enum": ["thermal_event", "mechanical_degradation", "sudden_fault", "sensor_fault", "normal_degradation", "nominal"],
                "description": "Classification of the detected condition",
            },
            "severity": {
                "type": "string",
                "enum": ["LOW", "MEDIUM", "HIGH", "CRITICAL"],
                "description": "LOW=monitor, MEDIUM=schedule maintenance, HIGH=urgent action, CRITICAL=immediate shutdown risk",
            },
            "affected_sensors": {
                "type": "array",
                "items": {"type": "string"},
                "description": "Sensor names showing anomalous readings",
            },
            "rul_estimate": {
                "type": "string",
                "description": "Estimated remaining useful life, e.g. '80–100 cycles' or 'healthy, RUL not constrained'",
            },
            "recommended_action": {
                "type": "string",
                "description": "Specific actionable maintenance recommendation",
            },
            "confidence": {
                "type": "number",
                "minimum": 0,
                "maximum": 1,
                "description": "Confidence in this assessment (0.0–1.0)",
            },
            "reasoning": {
                "type": "string",
                "description": "Technical reasoning: what patterns in the data led to this conclusion",
            },
        },
        "required": ["anomaly_type", "severity", "affected_sensors", "rul_estimate", "recommended_action", "confidence", "reasoning"],
    },
}


def _format_window(window: list[SensorReading]) -> str:
    lines = ["cycle,T30,T50,Ps30,phi,W32"]
    for r in window:
        lines.append(f"{r.cycle},{r.T30:.2f},{r.T50:.2f},{r.Ps30:.2f},{r.phi:.2f},{r.W32:.2f}")
    return "\n".join(lines)


async def analyze_window(window: list[SensorReading], asset_id: str = "ENG-042", api_key: str | None = None) -> WorkOrder | None:
    if len(window) < 5:
        return None

    current = window[-1]
    first = window[0]
    t50_delta = current.T50 - first.T50
    t30_delta = current.T30 - first.T30
    t50_rate = t50_delta / max(len(window) - 1, 1)

    # Detect potential sudden fault for context
    t50_pct_change = abs(t50_delta / first.T50) * 100 if first.T50 > 0 else 0

    prompt = f"""{ASSET_CONTEXT}

=== Current sensor window ({len(window)} cycles) ===
{_format_window(window)}

=== Window statistics ===
- T50 change: {t50_delta:+.2f}°R over {len(window)} cycles ({t50_rate:+.3f}°R/cycle)
- T30 change: {t30_delta:+.2f}°R over {len(window)} cycles
- T50 % change from window start: {t50_pct_change:.2f}%
- Current cycle position: {current.cycle} / 192

Analyze and call generate_work_order with your assessment."""

    client = AsyncAnthropic(api_key=api_key) if api_key else _default_client
    response = await client.messages.create(
        model="claude-sonnet-4-6",
        max_tokens=1024,
        tools=[WORK_ORDER_TOOL],
        messages=[{"role": "user", "content": prompt}],
    )

    tool_input = None
    for block in response.content:
        if block.type == "tool_use" and block.name == "generate_work_order":
            tool_input = block.input
            break

    if not tool_input:
        return None

    return WorkOrder(
        id=str(uuid.uuid4())[:8],
        asset_id=asset_id,
        timestamp=datetime.now(timezone.utc),
        anomaly_type=AnomalyType(tool_input.get("anomaly_type", "nominal")),
        severity=Severity(tool_input.get("severity", "LOW")),
        affected_sensors=tool_input.get("affected_sensors", []),
        rul_estimate=tool_input.get("rul_estimate", "unknown"),
        recommended_action=tool_input.get("recommended_action", "Continue monitoring."),
        confidence=float(tool_input.get("confidence", 0.5)),
        reasoning=tool_input.get("reasoning", ""),
        cycle=current.cycle,
    )
