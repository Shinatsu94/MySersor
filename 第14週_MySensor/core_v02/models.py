from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True)
class SensorThresholds:
    min_temperature: float = 0.0
    max_temperature: float = 60.0
    min_humidity: float = 0.0
    max_humidity: float = 100.0


@dataclass(frozen=True)
class SensorReading:
    record_time: Any
    temperature: float
    humidity: float


@dataclass(frozen=True)
class CleaningSummary:
    raw_count: int
    valid_count: int
    latest_reading: SensorReading | None