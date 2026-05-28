from pydantic import BaseModel
from typing import Optional, List
from datetime import datetime
from enum import Enum


class AnomalyType(str, Enum):
    thermal_event = "thermal_event"
    mechanical_degradation = "mechanical_degradation"
    sudden_fault = "sudden_fault"
    sensor_fault = "sensor_fault"
    normal_degradation = "normal_degradation"
    nominal = "nominal"


class Severity(str, Enum):
    LOW = "LOW"
    MEDIUM = "MEDIUM"
    HIGH = "HIGH"
    CRITICAL = "CRITICAL"


class SensorReading(BaseModel):
    unit_id: int
    cycle: int
    T30: float
    T50: float
    Ps30: float
    phi: float
    W32: float
    timestamp: datetime


class WorkOrder(BaseModel):
    id: str
    asset_id: str
    timestamp: datetime
    anomaly_type: AnomalyType
    severity: Severity
    affected_sensors: List[str]
    rul_estimate: str
    recommended_action: str
    confidence: float
    reasoning: str
    cycle: int


class AssetStatus(BaseModel):
    asset_id: str
    current_cycle: int
    total_cycles: int
    health: str
    last_analysis_cycle: int
    anomaly_count: int
    is_streaming: bool
    speed_multiplier: float


class ControlCommand(BaseModel):
    action: str
    speed_multiplier: Optional[float] = 1.0


class InjectFaultRequest(BaseModel):
    sensor: str
    magnitude: float = 1.07
    duration_cycles: int = 5


class ConfigRequest(BaseModel):
    api_key: str
