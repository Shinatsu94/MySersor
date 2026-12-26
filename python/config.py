"""集中管理 Python 模組共用路徑與預設設定，避免各模組各自組合路徑。"""

from pathlib import Path

# 由本檔位置推算 Python 模組目錄與專案根目錄，不受啟動時工作目錄影響。
PYTHON_DIR = Path(__file__).resolve().parent
PROJECT_DIR = PYTHON_DIR.parent

# Worker API 與預設感測節點設定。
WORKER_URL = "https://dev.ainoland.com"
DEVICE_ID = "esp32s-001"

# 私密讀取金鑰位於專案根目錄的 worker 資料夾；請勿提交金鑰檔。
TOKEN_PATH = PROJECT_DIR / "worker" / "PYTHON_READ_TOKEN.key"

# 本機快取資料庫位於 python/；資料表結構沿用專案共用的 SQLite schema。
DATABASE_PATH = PYTHON_DIR / "data.db"
SCHEMA_PATH = PROJECT_DIR / "sql" / "schema_sqlite.sql"
LOGS_DIR = PYTHON_DIR / "logs"
QUERY_LOG_PATH = LOGS_DIR / "cli_queries.jsonl"

