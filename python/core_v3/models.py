"""定義 v3 核心模組共用的資料模型。"""

from dataclasses import dataclass


@dataclass(frozen=True)
class SensorThresholds:
    """感測資料合理範圍；建立後不可原地修改，需建立新物件更新門檻。"""

    # 溫度範圍，單位為攝氏度。
    min_temperature: float = 0.0
    max_temperature: float = 60.0

    # 相對濕度範圍，單位為百分比。
    min_humidity: float = 0.0
    max_humidity: float = 100.0

