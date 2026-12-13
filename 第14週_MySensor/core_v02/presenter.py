import time
from core_v02.cleaner import SensorCleaner
from core_v02.models import CleaningSummary
from core_v02.repository import SensorRepository


class ConsolePresenter:
    def render_summary(self, summary: CleaningSummary) -> None:
        print(f"原始筆數：{summary.raw_count}｜有效筆數：{summary.valid_count}")
        if summary.latest_reading is None:
            print("最新有效紀錄：無")
            return

        reading = summary.latest_reading
        print(
            f"最新有效紀錄：時間={reading.record_time}，"
            f"溫度={reading.temperature}°C，濕度={reading.humidity}%"
        )

    def render_stopped(self) -> None:
        print("監測已停止。")


class SensorMonitorRunner:
    def __init__(
        self,
        repository: SensorRepository,
        cleaner: SensorCleaner,
        presenter: ConsolePresenter,
        update_interval: int = 5,
    ) -> None:
        self._repository = repository
        self._cleaner = cleaner
        self._presenter = presenter
        self._update_interval = update_interval

    def run_once(self) -> CleaningSummary:
        raw_df = self._repository.load_readings()
        summary = self._cleaner.clean_and_summarize(raw_df)
        self._presenter.render_summary(summary)
        return summary

    def run(self, max_cycles: int | None = None) -> None:
        cycles = 0
        try:
            while max_cycles is None or cycles < max_cycles:
                self.run_once()
                cycles += 1
                if max_cycles is not None and cycles >= max_cycles:
                    break
                time.sleep(self._update_interval)
        except KeyboardInterrupt:
            self._presenter.render_stopped()