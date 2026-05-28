from pathlib import Path
from datetime import datetime, timezone
from typing import Optional, Dict, Tuple, List
from models import SensorReading

# Column indices in the CMAPSS space-separated format
_COL = {
    "unit_id": 0,
    "cycle": 1,
    "T30": 7,    # HPC outlet temperature (°R)
    "T50": 8,    # LPT outlet temperature (°R) — primary degradation indicator
    "Ps30": 15,  # Static pressure at HPC outlet (psia)
    "phi": 16,   # Fuel flow to Ps30 ratio
    "W32": 25,   # LPT coolant bleed
}


class StreamSimulator:
    def __init__(self, data_path: Path, engine_unit: int = 1):
        self.data_path = data_path
        self.engine_unit = engine_unit
        self.is_playing = False
        self.speed_multiplier = 1.0
        self.base_delay = 0.5  # seconds between readings at 1x speed
        self._rows: List[List[str]] = []
        self._index = 0
        self._faults: Dict[str, Tuple[float, int]] = {}  # sensor -> (magnitude, remaining)
        self._load_data()

    def _load_data(self):
        with open(self.data_path) as f:
            for line in f:
                parts = line.strip().split()
                if parts and int(parts[0]) == self.engine_unit:
                    self._rows.append(parts)

    @property
    def current_cycle(self) -> int:
        if self._index == 0:
            return 0
        idx = min(self._index - 1, len(self._rows) - 1)
        return int(self._rows[idx][1])

    @property
    def total_cycles(self) -> int:
        return len(self._rows)

    def inject_fault(self, sensor: str, magnitude: float, duration: int):
        self._faults[sensor] = (magnitude, duration)

    def active_faults(self) -> List[str]:
        return list(self._faults.keys())

    def reset(self):
        self._index = 0
        self._faults.clear()
        self.is_playing = False

    async def next_reading(self) -> Optional[SensorReading]:
        if self._index >= len(self._rows):
            return None

        parts = self._rows[self._index]
        self._index += 1

        values = {
            "unit_id": int(parts[_COL["unit_id"]]),
            "cycle": int(parts[_COL["cycle"]]),
            "T30": float(parts[_COL["T30"]]),
            "T50": float(parts[_COL["T50"]]),
            "Ps30": float(parts[_COL["Ps30"]]),
            "phi": float(parts[_COL["phi"]]),
            "W32": float(parts[_COL["W32"]]),
            "timestamp": datetime.now(timezone.utc),
        }

        # Apply injected faults and decrement counters
        to_remove = []
        for sensor, (magnitude, remaining) in self._faults.items():
            if sensor in values:
                values[sensor] = round(values[sensor] * magnitude, 4)
            remaining -= 1
            if remaining <= 0:
                to_remove.append(sensor)
            else:
                self._faults[sensor] = (magnitude, remaining)
        for s in to_remove:
            del self._faults[s]

        return SensorReading(**values)
