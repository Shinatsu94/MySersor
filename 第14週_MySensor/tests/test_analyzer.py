import os
import unittest
import pandas as pd

from core_v02.cleaner import SensorCleaner
from core_v02.models import CleaningSummary, SensorReading, SensorThresholds
from core_v02.presenter import ConsolePresenter, SensorMonitorRunner
from core_v02.repository import SensorRepository


class TestSensorAnalyzerV02(unittest.TestCase):
    def setUp(self) -> None:
        self.sql_path = "sensor_test_data.sql"
        self.repository = SensorRepository(self.sql_path)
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
        self.assertTrue(os.path.exists(self.sql_path))
        summary = self.runner.run_once()

        self.assertIsInstance(summary, CleaningSummary)
        self.assertEqual(summary.raw_count, 50)
        self.assertEqual(summary.valid_count, 45)
        self.assertIsInstance(summary.latest_reading, SensorReading)

    def test_v01_prototype_exists_for_regression_check(self) -> None:
        self.assertTrue(os.path.exists("prototype_v01/main.py"))


if __name__ == "__main__":
    unittest.main()