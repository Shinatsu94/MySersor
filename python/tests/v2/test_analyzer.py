import sys
import unittest
from pathlib import Path

import pandas as pd

# 測試檔位於 python/tests/v2；將 python/ 加入模組搜尋路徑，
# 讓 core_v02 與測試資料定位不依賴從哪個工作目錄啟動。
PYTHON_DIR = Path(__file__).resolve().parents[2]
if str(PYTHON_DIR) not in sys.path:
    sys.path.insert(0, str(PYTHON_DIR))

from core_v02.cleaner import SensorCleaner
from core_v02.models import CleaningSummary, SensorReading, SensorThresholds
from core_v02.presenter import ConsolePresenter, SensorMonitorRunner
from core_v02.repository import SensorRepository


class TestSensorAnalyzerV02(unittest.TestCase):
    def setUp(self) -> None:
        self.sql_path = PYTHON_DIR / "sensor_test_data.sql"
        self.repository = SensorRepository(str(self.sql_path))
        self.cleaner = SensorCleaner(SensorThresholds())
        self.presenter = ConsolePresenter()
        self.runner = SensorMonitorRunner(
            repository=self.repository,
            cleaner=self.cleaner,
            presenter=self.presenter,
            update_interval=1,
        )

    def test_clean_and_summarize_removes_anomalies_and_nulls(self) -> None:
        raw_df = self.repository.load_readings()
        summary = self.cleaner.clean_and_summarize(raw_df)

        self.assertEqual(summary.raw_count, 50)
        self.assertEqual(summary.valid_count, 45)
        self.assertIsNotNone(summary.latest_reading)
        assert summary.latest_reading is not None
        self.assertGreaterEqual(summary.latest_reading.temperature, 0.0)
        self.assertLessEqual(summary.latest_reading.temperature, 60.0)
        self.assertGreaterEqual(summary.latest_reading.humidity, 0.0)
        self.assertLessEqual(summary.latest_reading.humidity, 100.0)

    def test_latest_reading_matches_expected_value(self) -> None:
        raw_df = self.repository.load_readings()
        summary = self.cleaner.clean_and_summarize(raw_df)

        self.assertIsNotNone(summary.latest_reading)
        assert summary.latest_reading is not None
        self.assertAlmostEqual(summary.latest_reading.temperature, 23.1, places=1)
        self.assertAlmostEqual(summary.latest_reading.humidity, 53.1, places=1)

    def test_empty_dataframe_handling(self) -> None:
        empty_df = pd.DataFrame(columns=["record_time", "temperature", "humidity"])
        summary = self.cleaner.clean_and_summarize(empty_df)

        self.assertEqual(summary.raw_count, 0)
        self.assertEqual(summary.valid_count, 0)
        self.assertIsNone(summary.latest_reading)

    def test_runner_once_and_regression_baseline(self) -> None:
        self.assertTrue(self.sql_path.exists())
        summary = self.runner.run_once()

        self.assertIsInstance(summary, CleaningSummary)
        self.assertEqual(summary.raw_count, 50)
        self.assertEqual(summary.valid_count, 45)
        self.assertIsInstance(summary.latest_reading, SensorReading)

    def test_v2_cli_entrypoint_exists(self) -> None:
        """確認目前仍保留 v2 CLI，供舊版功能與測試定位。"""
        self.assertTrue((PYTHON_DIR / "cli_ui_v2.py").is_file())


if __name__ == "__main__":
    unittest.main()
