"""提供感測資料篩選、舒適度提示與歷史統計功能。"""

from __future__ import annotations

import pandas as pd

from core_v3.models import SensorThresholds


def filter_valid_readings(
    frame: pd.DataFrame, thresholds: SensorThresholds
) -> pd.DataFrame:
    """回傳符合溫濕度門檻的資料副本。

    缺少必要欄位或數值無法轉換的資料不列入有效資料；空資料框會原樣複製回傳。
    """
    if frame.empty:
        return frame.copy()
    required = {"temperature_c", "relative_humidity_pct"}
    if not required.issubset(frame.columns):
        return frame.iloc[0:0].copy()
    valid = (
        pd.to_numeric(frame["temperature_c"], errors="coerce").between(
            thresholds.min_temperature, thresholds.max_temperature
        )
        & pd.to_numeric(frame["relative_humidity_pct"], errors="coerce").between(
            thresholds.min_humidity, thresholds.max_humidity
        )
    )
    return frame.loc[valid].copy()


def evaluate_comfort(temperature_c: float, humidity_pct: float) -> str:
    """依目前固定的溫度與濕度界線組合成人可讀的環境提示。"""
    if temperature_c >= 28.0:
        temperature_note = "偏熱（建議開啟冷氣或通風）"
    elif temperature_c <= 18.0:
        temperature_note = "偏涼（建議注意保暖）"
    else:
        temperature_note = "溫度舒適"

    if humidity_pct >= 75.0:
        humidity_note = "偏潮濕（建議除濕）"
    elif humidity_pct <= 40.0:
        humidity_note = "偏乾燥"
    else:
        humidity_note = "濕度適中"
    return f"{temperature_note}｜{humidity_note}"


def build_history_tables(
    frame: pd.DataFrame,
) -> tuple[dict[str, float], pd.DataFrame, pd.DataFrame]:
    """計算整體摘要、UTC+8 單日平均表與週一至週日的單週平均表。

    原始 `measured_at_utc` 保持 UTC；只有分組欄位轉成台灣時間。
    回傳值依序為整體統計字典、每日統計 DataFrame、每週統計 DataFrame。
    """
    if frame.empty:
        empty = pd.DataFrame(columns=["筆數", "平均溫度", "平均濕度"])
        return {}, empty, empty.copy()

    result = frame.copy()
    # 先將資料庫 UTC 時間明確解析，再轉成台灣時間供日期分組使用。
    utc_times = pd.to_datetime(result["measured_at_utc"], utc=True)
    taipei_times = utc_times.dt.tz_convert("Asia/Taipei")
    result["date_tw"] = taipei_times.dt.strftime("%Y-%m-%d")
    result["week_tw"] = taipei_times.dt.tz_localize(None).dt.to_period("W").astype(str)

    summary = {
        "count": int(len(result)),
        "temperature_mean": float(result["temperature_c"].mean()),
        "temperature_min": float(result["temperature_c"].min()),
        "temperature_max": float(result["temperature_c"].max()),
        "humidity_mean": float(result["relative_humidity_pct"].mean()),
        "humidity_min": float(result["relative_humidity_pct"].min()),
        "humidity_max": float(result["relative_humidity_pct"].max()),
    }

    def aggregate(group_column: str) -> pd.DataFrame:
        """依指定的日期或週區間欄位彙整筆數及溫濕度平均值。"""
        return (
            result.groupby(group_column, as_index=False)
            .agg(
                筆數=("temperature_c", "count"),
                平均溫度=("temperature_c", "mean"),
                平均濕度=("relative_humidity_pct", "mean"),
            )
            .round(2)
        )

    return summary, aggregate("date_tw"), aggregate("week_tw")

