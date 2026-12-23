import pandas as pd
from core_v02.models import CleaningSummary, SensorReading, SensorThresholds


class SensorCleaner:
    def __init__(self, thresholds: SensorThresholds | None = None) -> None:
        self._thresholds = thresholds if thresholds is not None else SensorThresholds()

    def _filter_valid(self, df: pd.DataFrame) -> pd.DataFrame:
        expected_cols = ["record_time", "temperature", "humidity"]
        if df is None or df.empty:
            return pd.DataFrame(columns=expected_cols)

        working = df.copy()
        for col in expected_cols:
            if col not in working.columns:
                working[col] = None

        working["temperature"] = pd.to_numeric(working["temperature"], errors="coerce")
        working["humidity"] = pd.to_numeric(working["humidity"], errors="coerce")

        valid_mask = (
            working["record_time"].notna()
            & working["temperature"].notna()
            & working["humidity"].notna()
            & (working["temperature"] >= self._thresholds.min_temperature)
            & (working["temperature"] <= self._thresholds.max_temperature)
            & (working["humidity"] >= self._thresholds.min_humidity)
            & (working["humidity"] <= self._thresholds.max_humidity)
        )
        return working.loc[valid_mask, expected_cols].reset_index(drop=True)

    def clean_and_summarize(self, df: pd.DataFrame) -> CleaningSummary:
        raw_count = 0 if df is None else len(df)
        cleaned_df = self._filter_valid(df)
        valid_count = len(cleaned_df)

        latest_reading: SensorReading | None = None
        if valid_count > 0:
            last_row = cleaned_df.iloc[-1]
            latest_reading = SensorReading(
                record_time=last_row["record_time"],
                temperature=float(last_row["temperature"]),
                humidity=float(last_row["humidity"]),
            )

        return CleaningSummary(
            raw_count=raw_count,
            valid_count=valid_count,
            latest_reading=latest_reading,
        )