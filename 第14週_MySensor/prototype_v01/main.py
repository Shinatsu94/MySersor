import sqlite3
import pandas as pd
import time

update_interval=5

try:
    while True:
        # 1. 讀取你的 .sql 檔，在記憶體中建立暫時資料庫
        conn = sqlite3.connect(":memory:")
        with open("sensor_test_data.sql", "r", encoding="utf-8") as f:
            sql_script = f.read().replace("INT AUTO_INCREMENT", "INTEGER")  # 轉成 SQLite 相容語法
        conn.executescript(sql_script)

        # 2. 用標準 SQL 語法撈資料（這段之後接 MySQL 不用改）
        query = "SELECT * FROM sensor_data ORDER BY record_time ASC"
        df = pd.read_sql_query(query, conn)
        conn.close()

        # 3. 清洗與輸出最新狀態
        clean_df = df.dropna(subset=["temperature", "humidity"])
        clean_df = clean_df[
            (clean_df["temperature"].between(0, 60)) &
            (clean_df["humidity"].between(0, 100))
        ]

        latest = clean_df.iloc[-1]
        print(f"原始筆數: {len(df)}，清洗後有效筆數: {len(clean_df)}")
        print(f"時間: {latest['record_time']}")
        print(f"當前溫度: {latest['temperature']}°C | 濕度: {latest['humidity']}%")

        time.sleep(update_interval)

except KeyboardInterrupt:
    print("\n已停止更新。") #ctrl+c