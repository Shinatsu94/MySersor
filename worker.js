/*
 * MySensor 溫溼度資料接收 Worker
 *
 * API：POST /api/readings
 * 驗證：Authorization: Bearer <API_TOKEN>
 * D1 binding：DB
 *
 * 請求 JSON 範例：
 * {
 *   "device_id": "esp32c3-001",
 *   "readings": [
 *     { "timestamp": 1730000000, "temp_x100": 2531, "hum_x100": 6142 }
 *   ]
 * }
 *
 * timestamp_unix 也可用來代替 timestamp。
 * 溫度與濕度以百分之一為單位傳送，例如 2531 代表 25.31°C，6142 代表 61.42%。
 */

// 韌體的 RTC 記憶體最多保留 300 筆，因此 API 也限制單次最多接收 300 筆。
const MAX_BATCH_SIZE = 300;

// 限制 HTTP 請求主體大小，避免意外或過大的請求佔用 Worker 記憶體。
const MAX_BODY_BYTES = 128 * 1024;

// 對應 schema 中 INT UNSIGNED 可儲存的最大 Unix 秒數。
const MAX_TIMESTAMP_UNIX = 0xffffffff;

// 統一回傳 JSON 格式，並設定正確的 Content-Type。
function jsonResponse(body, status = 200) {
  return new Response(JSON.stringify(body), {
    status,
    headers: { "content-type": "application/json; charset=utf-8" },
  });
}

// 比較授權字串時固定逐位檢查，避免在發現第一個不符字元時就提早結束。
function constantTimeEqual(left, right) {
  const encoder = new TextEncoder();
  const leftBytes = encoder.encode(left);
  const rightBytes = encoder.encode(right);
  let difference = leftBytes.length ^ rightBytes.length;
  const length = Math.max(leftBytes.length, rightBytes.length);

  for (let index = 0; index < length; index += 1) {
    difference |= (leftBytes[index] ?? 0) ^ (rightBytes[index] ?? 0);
  }

  return difference === 0;
}

// 檢查請求資料，並把裝置使用的緊湊整數欄位轉成資料庫欄位格式。
// 驗證在寫入資料庫前一次完成，確保批次中有錯誤資料時不會先寫入部分資料。
function validatePayload(payload) {
  // JSON 最外層必須是物件，不能是陣列、字串或 null。
  if (!payload || typeof payload !== "object" || Array.isArray(payload)) {
    return { error: "JSON 主體必須是物件。" };
  }

  // 節點 ID 必須符合 sensor_nodes.device_id 的型別與長度限制。
  const { device_id: deviceId, readings } = payload;
  if (
    typeof deviceId !== "string" ||
    deviceId.trim().length === 0 ||
    deviceId.length > 64
  ) {
    return { error: "device_id 必須是 1 至 64 字元的非空字串。" };
  }

  // 每次請求至少要包含一筆讀值，且不能超過緩衝區容量。
  if (!Array.isArray(readings) || readings.length === 0) {
    return { error: "readings 必須是非空陣列。" };
  }

  if (readings.length > MAX_BATCH_SIZE) {
    return { error: `單次最多只能上傳 ${MAX_BATCH_SIZE} 筆讀值。` };
  }

  // 逐筆驗證記錄，並將欄位整理成後續 INSERT 所需的格式。
  const normalizedReadings = [];
  for (let index = 0; index < readings.length; index += 1) {
    const reading = readings[index];
    if (!reading || typeof reading !== "object" || Array.isArray(reading)) {
      return { error: `readings[${index}] 必須是物件。` };
    }

    // 相容 SensorRecord 草稿中的 timestamp 命名；新 API 可使用 timestamp_unix。
    const timestampUnix = reading.timestamp_unix ?? reading.timestamp;
    const { temp_x100: temperatureX100, hum_x100: humidityX100 } = reading;

    // 時間必須是整數秒，範圍與 SQLite/MySQL schema 的 unsigned 32-bit 欄位一致。
    if (
      !Number.isSafeInteger(timestampUnix) ||
      timestampUnix < 0 ||
      timestampUnix > MAX_TIMESTAMP_UNIX
    ) {
      return { error: `readings[${index}].timestamp_unix 必須是 0 至 4294967295 的整數秒。` };
    }

    // 草稿的 SensorRecord 使用 int16_t 儲存攝氏溫度乘以 100。
    // 資料庫欄位則保存換算後的攝氏溫度，例如 2531 會轉成 25.31。
    if (
      !Number.isInteger(temperatureX100) ||
      temperatureX100 < -32768 ||
      temperatureX100 > 32767
    ) {
      return { error: `readings[${index}].temp_x100 必須是 -32768 至 32767 的整數。` };
    }

    // 濕度以百分之一百分比傳送，並限制在實際濕度範圍 0% 至 100%。
    if (
      !Number.isInteger(humidityX100) ||
      humidityX100 < 0 ||
      humidityX100 > 10000
    ) {
      return { error: `readings[${index}].hum_x100 必須是 0 至 10000 的整數。` };
    }

    // 除以 100 後，temperatureC 和 humidityPct 會直接寫入資料庫 REAL/DECIMAL 欄位。
    normalizedReadings.push({
      timestampUnix,
      temperatureC: temperatureX100 / 100,
      humidityPct: humidityX100 / 100,
    });
  }

  return { deviceId, readings: normalizedReadings };
}

// Cloudflare Workers Module 格式的入口；每個 HTTP 請求都由 fetch 處理。
export default {
  async fetch(request, env) {
    const url = new URL(request.url);

    // 簡易存活檢查，不連線資料庫，也不需要授權金鑰。
    if (url.pathname === "/health" && request.method === "GET") {
      return jsonResponse({ ok: true });
    }

    // 只公開感測資料寫入路徑，其他路徑回傳 404。
    if (url.pathname !== "/api/readings") {
      return jsonResponse({ error: "找不到此 API 路徑。" }, 404);
    }

    // 寫入 API 僅接受 POST 請求。
    if (request.method !== "POST") {
      return jsonResponse({ error: "此 API 僅接受 POST。" }, 405);
    }

    // DB 是 Wrangler 設定中的 D1 binding；API_TOKEN 應以 Worker Secret 設定。
    // API_TOKEN 未設定時直接拒絕服務，避免部署時意外成為未授權的公開寫入端點。
    if (!env.DB || !env.API_TOKEN) {
      console.error("Missing required DB binding or API_TOKEN secret.");
      return jsonResponse({ error: "Worker 尚未完成資料庫或 API 金鑰設定。" }, 500);
    }

    // 裝置每次 POST 都必須在 Authorization 標頭提供 Bearer token。
    const authorization = request.headers.get("authorization") ?? "";
    const expectedAuthorization = `Bearer ${env.API_TOKEN}`;
    if (!constantTimeEqual(authorization, expectedAuthorization)) {
      return jsonResponse({ error: "未授權。" }, 401);
    }

    // 若請求提供 Content-Length，可先快速拒絕超大請求；讀取後還會再檢查實際大小。
    const contentLength = Number(request.headers.get("content-length"));
    if (Number.isFinite(contentLength) && contentLength > MAX_BODY_BYTES) {
      return jsonResponse({ error: "請求內容超過大小限制。" }, 413);
    }

    // API 接受 JSON 格式，方便韌體以批次陣列上傳讀值。
    const contentType = request.headers.get("content-type") ?? "";
    if (!contentType.toLowerCase().includes("application/json")) {
      return jsonResponse({ error: "請使用 application/json 傳送資料。" }, 415);
    }

    let rawBody;
    let payload;
    try {
      // 讀取並解析 JSON；第二次大小檢查涵蓋未提供 Content-Length 的請求。
      rawBody = await request.text();
      if (new TextEncoder().encode(rawBody).byteLength > MAX_BODY_BYTES) {
        return jsonResponse({ error: "請求內容超過大小限制。" }, 413);
      }
      payload = JSON.parse(rawBody);
    } catch {
      return jsonResponse({ error: "請求主體不是有效的 JSON。" }, 400);
    }

    // 驗證整批資料。若任一筆欄位格式錯誤，整個請求會在觸及資料庫前被拒絕。
    const validated = validatePayload(payload);
    if (validated.error) {
      return jsonResponse({ error: validated.error }, 400);
    }

    try {
      // 先確認節點已登錄。外鍵也會保護資料，但先查詢可回傳較清楚的 404 錯誤。
      const node = await env.DB
        .prepare("SELECT device_id FROM sensor_nodes WHERE device_id = ?1")
        .bind(validated.deviceId)
        .first();

      if (!node) {
        return jsonResponse({ error: "此 device_id 尚未登錄於 sensor_nodes。" }, 404);
      }

      // prepared statement 以 ?1 到 ?4 綁定資料，避免把裝置輸入直接串接進 SQL。
      // measured_at_utc 是資料庫產生欄位，received_at 與 reading_id 由資料庫自動提供，
      // 所以 INSERT 欄位清單中刻意不包含這三欄。
      const insertReading = env.DB.prepare(
        `INSERT INTO sensor_readings
           (device_id, timestamp_unix, temperature_c, relative_humidity_pct)
         VALUES (?1, ?2, ?3, ?4)
         ON CONFLICT (device_id, timestamp_unix) DO UPDATE SET
           temperature_c = excluded.temperature_c,
           relative_humidity_pct = excluded.relative_humidity_pct`,
      );

      // 每筆讀值產生一個已綁定參數的 INSERT/UPSERT statement。
      // 相同 device_id 和 timestamp_unix 再次上傳時，更新溫度與濕度而不新增重複列。
      const statements = validated.readings.map((reading) =>
        insertReading.bind(
          validated.deviceId,
          reading.timestampUnix,
          reading.temperatureC,
          reading.humidityPct,
        ),
      );

      // D1 batch 將整批 SQL 一次送到資料庫；任一筆失敗時，D1 會回滾整個批次。
      const results = await env.DB.batch(statements);
      if (results.some((result) => !result.success)) {
        console.error("D1 batch returned an unsuccessful result.");
        return jsonResponse({ error: "資料批次寫入失敗。" }, 500);
      }

      // accepted_readings 表示成功處理的筆數，包含新增與因重送而更新的資料。
      return jsonResponse({
        ok: true,
        device_id: validated.deviceId,
        accepted_readings: validated.readings.length,
      });
    } catch (error) {
      // 詳細錯誤只寫入 Worker 日誌，對裝置回傳一般錯誤訊息，避免洩漏資料庫細節。
      console.error("Failed to write sensor readings to D1:", error);
      return jsonResponse({ error: "資料庫寫入失敗。" }, 500);
    }
  },
};
