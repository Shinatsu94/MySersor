/*
 * MySensor Cloudflare Worker
 *
 * GET  /health
 * POST /api/readings  Authorization: Bearer <DEVICE_WRITE_TOKEN>
 * GET  /api/readings  Authorization: Bearer <PYTHON_READ_TOKEN>
 * D1 binding: DB
 */

// 下列 const 是固定設定值（const 表示程式執行時不會重新指定它）。
// MAX_BATCH_SIZE 目前依 README 暫估為 500；請依韌體實測的 RTC 緩衝容量調整。
const MAX_BATCH_SIZE = 500;
// 單次 HTTP JSON 請求最多 128 KiB，避免意外接收過大的內容。
const MAX_BODY_BYTES = 128 * 1024;
// timestamp_unix 使用 32 位元無號整數可表示的最大值，單位是 Unix 秒。
const MAX_TIMESTAMP_UNIX = 0xffffffff;
// GET 查詢未指定 limit 時，每頁預設回傳 100 筆。
const DEFAULT_PAGE_SIZE = 100;
// GET 查詢最多允許每頁回傳 500 筆。
const MAX_PAGE_SIZE = 500;

// 把 JavaScript 物件轉成 JSON HTTP 回應。
// status 是 HTTP 狀態碼，預設 200 代表成功；錯誤回應會傳入 400、401 等狀態。
function jsonResponse(body, status = 200) {
  return new Response(JSON.stringify(body), {
    status,
    headers: {
      "content-type": "application/json; charset=utf-8",
      "cache-control": "no-store",
    },
  });
}

// 比較兩個字串是否相同。這裡用逐位比較，避免比對到一半就提早停止。
// 這個函式主要用於比較請求提供的 token 與 Cloudflare Secret。
function constantTimeEqual(left, right) {
  const encoder = new TextEncoder();
  const a = encoder.encode(left);
  const b = encoder.encode(right);
  let difference = a.length ^ b.length;
  for (let i = 0; i < Math.max(a.length, b.length); i += 1) {
    difference |= (a[i] ?? 0) ^ (b[i] ?? 0);
  }
  return difference === 0;
}

// 檢查 HTTP Authorization 標頭是否符合「Bearer <token>」格式，且 token 正確。
function hasBearerToken(request, secret) {
  if (typeof secret !== "string" || secret.length === 0) return false;
  return constantTimeEqual(
    request.headers.get("authorization") ?? "",
    `Bearer ${secret}`,
  );
}

// 讀取 POST 請求的 JSON 主體，並先檢查 Content-Type 和大小。
// async 表示這個函式會處理非同步工作；await 會等 HTTP 主體讀取完成。
// 回傳 { payload: ... } 代表成功；{ error, status } 代表失敗。
async function readJsonBody(request) {
  const contentType = request.headers.get("content-type") ?? "";
  if (!contentType.toLowerCase().includes("application/json")) {
    return { error: "請使用 application/json 傳送資料。", status: 415 };
  }

  const contentLength = Number(request.headers.get("content-length"));
  if (Number.isFinite(contentLength) && contentLength > MAX_BODY_BYTES) {
    return { error: "請求內容超過大小限制。", status: 413 };
  }

  try {
    const raw = await request.text();
    if (new TextEncoder().encode(raw).byteLength > MAX_BODY_BYTES) {
      return { error: "請求內容超過大小限制。", status: 413 };
    }
    return { payload: JSON.parse(raw) };
  } catch {
    return { error: "請求主體不是有效的 JSON。", status: 400 };
  }
}

// 驗證裝置送來的資料結構與數值範圍。
// 驗證完整個批次後才會進資料庫，避免先寫入部分資料才發現後面有錯。
function validatePayload(payload) {
  if (!payload || typeof payload !== "object" || Array.isArray(payload)) {
    return { error: "JSON 主體必須是物件。" };
  }

  // 從 JSON 物件取出 device_id 和 readings；deviceId 是程式內部使用的變數名稱。
  const { device_id: deviceId, readings } = payload;
  if (typeof deviceId !== "string" || deviceId.trim().length === 0 || deviceId.length > 64) {
    return { error: "device_id 必須是 1 至 64 字元的非空字串。" };
  }
  if (!Array.isArray(readings) || readings.length === 0) {
    return { error: "readings 必須是非空陣列。" };
  }
  if (readings.length > MAX_BATCH_SIZE) {
    return { error: `單次最多只能上傳 ${MAX_BATCH_SIZE} 筆讀值。` };
  }

  // 建立新陣列，保存檢查通過、準備寫入 D1 的讀值。
  const normalized = [];
  for (let i = 0; i < readings.length; i += 1) {
    const reading = readings[i];
    if (!reading || typeof reading !== "object" || Array.isArray(reading)) {
      return { error: `readings[${i}] 必須是物件。` };
    }
    // API 使用實際單位：攝氏度與百分比，不再使用「乘以 100 的整數」格式。
    const timestampUnix = reading.timestamp_unix;
    const temperatureC = reading.temperature_c;
    const humidityPct = reading.relative_humidity_pct;
    if (!Number.isSafeInteger(timestampUnix) || timestampUnix < 0 || timestampUnix > MAX_TIMESTAMP_UNIX) {
      return { error: `readings[${i}].timestamp_unix 必須是 0 至 ${MAX_TIMESTAMP_UNIX} 的整數秒。` };
    }
    if (typeof temperatureC !== "number" || !Number.isFinite(temperatureC) || temperatureC < -327.68 || temperatureC > 327.67) {
      return { error: `readings[${i}].temperature_c 必須是 -327.68 至 327.67 的有限數值。` };
    }
    if (typeof humidityPct !== "number" || !Number.isFinite(humidityPct) || humidityPct < 0 || humidityPct > 100) {
      return { error: `readings[${i}].relative_humidity_pct 必須是 0 至 100 的有限數值。` };
    }
    normalized.push({ timestampUnix, temperatureC, humidityPct });
  }
  return { deviceId, readings: normalized };
}

// 讀取 GET 查詢參數中的 Unix 時間。未提供時保持 undefined；格式錯誤則回傳 error。
function optionalUnixParam(params, name) {
  if (!params.has(name)) return { value: undefined };
  const raw = params.get(name);
  if (!/^\d+$/.test(raw)) return { error: `${name} 必須是非負整數 Unix 秒。` };
  const value = Number(raw);
  if (!Number.isSafeInteger(value) || value > MAX_TIMESTAMP_UNIX) {
    return { error: `${name} 超出可接受的 Unix 秒範圍。` };
  }
  return { value };
}

export default {
  // Cloudflare 收到每個 HTTP 請求時會呼叫 fetch(request, env)。
  // request 是使用者的請求；env 是 Cloudflare 提供的設定，例如 DB binding 和 secrets。
  async fetch(request, env) {
    // URL 物件讓程式可以讀取路徑（pathname）和 ? 後面的查詢參數（searchParams）。
    const url = new URL(request.url);
    const { pathname, searchParams } = url;

    if (pathname === "/health" && request.method === "GET") {
      return jsonResponse({ ok: true });
    }
    // 這份 Worker 只提供 /health 和 /api/readings；其他網址都回 404。
    if (pathname !== "/api/readings") {
      return jsonResponse({ error: "找不到此 API 路徑。" }, 404);
    }

    if (request.method === "POST") {
      // env.DB 必須是 Cloudflare D1 綁定，env.DEVICE_WRITE_TOKEN 必須是 Worker Secret。
      // 若缺少設定就回 500，避免 API 在設定不完整時誤以為已可使用。
      if (!env.DB || !env.DEVICE_WRITE_TOKEN) {
        console.error("Missing D1 binding or DEVICE_WRITE_TOKEN secret.");
        return jsonResponse({ error: "Worker 尚未完成資料庫或裝置寫入金鑰設定。" }, 500);
      }
      if (!hasBearerToken(request, env.DEVICE_WRITE_TOKEN)) {
        return jsonResponse({ error: "未授權。" }, 401);
      }

      // 先讀取 JSON，再驗證欄位。return 會立刻結束這次請求並回傳錯誤。
      const parsed = await readJsonBody(request);
      if (parsed.error) return jsonResponse({ error: parsed.error }, parsed.status);
      const validated = validatePayload(parsed.payload);
      if (validated.error) return jsonResponse({ error: validated.error }, 400);

      try {
        // prepare 建立固定 SQL；?1 是參數位置，bind() 將裝置 ID 安全地填入查詢。
        // first() 只取第一筆結果；沒有符合的節點時會得到 null。
        const node = await env.DB
          .prepare("SELECT device_id, is_active FROM sensor_nodes WHERE device_id = ?1")
          .bind(validated.deviceId)
          .first();
        if (!node) return jsonResponse({ error: "此 device_id 尚未登錄於 sensor_nodes。" }, 404);
        if (node.is_active !== 1) return jsonResponse({ error: "此 device_id 已停用，不能上傳資料。" }, 403);

        // INSERT 新增讀值；若唯一鍵（裝置 ID + 時間戳）已存在，則更新溫濕度。
        // 資料庫會自行產生 reading_id、measured_at_utc 和 received_at，因此不在欄位清單內。
        const insert = env.DB.prepare(
          `INSERT INTO sensor_readings
             (device_id, timestamp_unix, temperature_c, relative_humidity_pct)
           VALUES (?1, ?2, ?3, ?4)
           ON CONFLICT (device_id, timestamp_unix) DO UPDATE SET
             temperature_c = excluded.temperature_c,
             relative_humidity_pct = excluded.relative_humidity_pct`,
        );
        // map() 對陣列每筆讀值執行一次，產生一組已填入參數的 SQL 指令。
        const statements = validated.readings.map((reading) =>
          insert.bind(validated.deviceId, reading.timestampUnix, reading.temperatureC, reading.humidityPct),
        );
        // batch() 將整批 SQL 送給 D1；await 等資料庫完成後再檢查結果。
        const results = await env.DB.batch(statements);
        if (results.some((result) => !result.success)) {
          console.error("D1 batch returned an unsuccessful result.");
          return jsonResponse({ error: "資料批次寫入失敗。" }, 500);
        }
        return jsonResponse({
          ok: true,
          device_id: validated.deviceId,
          accepted_readings: validated.readings.length,
        });
      } catch (error) {
        console.error("Failed to write sensor readings to D1:", error);
        return jsonResponse({ error: "資料庫寫入失敗。" }, 500);
      }
    }

    if (request.method === "GET") {
      // GET 使用另一組 token，避免 Python 的讀取憑證可用來寫入資料。
      if (!env.DB || !env.PYTHON_READ_TOKEN) {
        console.error("Missing D1 binding or PYTHON_READ_TOKEN secret.");
        return jsonResponse({ error: "Worker 尚未完成資料庫或 Python 讀取金鑰設定。" }, 500);
      }
      if (!hasBearerToken(request, env.PYTHON_READ_TOKEN)) {
        return jsonResponse({ error: "未授權。" }, 401);
      }

      // URL 查詢參數都是文字；時間與分頁值會在下方轉成數字並驗證。
      const deviceId = searchParams.get("device_id") ?? undefined;
      if (deviceId !== undefined && (deviceId.trim().length === 0 || deviceId.length > 64)) {
        return jsonResponse({ error: "device_id 必須是 1 至 64 字元的非空字串。" }, 400);
      }
      const start = optionalUnixParam(searchParams, "start_unix");
      const end = optionalUnixParam(searchParams, "end_unix");
      if (start.error) return jsonResponse({ error: start.error }, 400);
      if (end.error) return jsonResponse({ error: end.error }, 400);
      if (start.value !== undefined && end.value !== undefined && start.value >= end.value) {
        return jsonResponse({ error: "start_unix 必須小於 end_unix。" }, 400);
      }

      const rawLimit = searchParams.get("limit");
      const limit = rawLimit === null ? DEFAULT_PAGE_SIZE : Number(rawLimit);
      const rawPage = searchParams.get("page");
      const page = rawPage === null ? 1 : Number(rawPage);
      if (!Number.isInteger(limit) || limit < 1 || limit > MAX_PAGE_SIZE) {
        return jsonResponse({ error: `limit 必須是 1 至 ${MAX_PAGE_SIZE} 的整數。` }, 400);
      }
      if (!Number.isSafeInteger(page) || page < 1 || (page - 1) * limit > 0x7fffffff) {
        return jsonResponse({ error: "page 必須是有效的正整數。" }, 400);
      }

      try {
        // 逐項建立 SQL 條件。values 會透過 bind() 綁定，不會直接拼接使用者輸入。
        const conditions = [];
        const values = [];
        if (deviceId !== undefined) {
          conditions.push("r.device_id = ?");
          values.push(deviceId);
        }
        if (start.value !== undefined) {
          conditions.push("r.timestamp_unix >= ?");
          values.push(start.value);
        }
        if (end.value !== undefined) {
          conditions.push("r.timestamp_unix < ?");
          values.push(end.value);
        }
        // 沒有任何篩選條件時不加 WHERE；有條件時以 AND 串接固定欄位的條件。
        const where = conditions.length ? `WHERE ${conditions.join(" AND ")}` : "";
        // LIMIT 限制回傳筆數，OFFSET 跳過前面頁面的資料。
        // 多查一筆（limit + 1）是為了知道後面是否還有資料，並設定 has_more。
        // 節點名稱直接由雲端 sensor_nodes 取得，避免 Python 維護另一份預設名稱。
        const rows = await env.DB.prepare(
          `SELECT r.device_id, n.name AS node_name, r.timestamp_unix,
                  r.measured_at_utc, r.temperature_c, r.relative_humidity_pct,
                  r.received_at
           FROM sensor_readings AS r
           JOIN sensor_nodes AS n ON n.device_id = r.device_id
           ${where}
           ORDER BY r.timestamp_unix ASC, r.device_id ASC
           LIMIT ? OFFSET ?`,
        ).bind(...values, limit + 1, (page - 1) * limit).all();
        // D1 回傳的 rows.results 是查詢結果陣列；多出來的一筆只用來判斷是否有下一頁。
        const hasMore = rows.results.length > limit;
        const readings = rows.results.slice(0, limit);
        return jsonResponse({
          ok: true,
          page,
          limit,
          has_more: hasMore,
          next_page: hasMore ? page + 1 : null,
          readings,
        });
      } catch (error) {
        console.error("Failed to read sensor readings from D1:", error);
        return jsonResponse({ error: "資料庫查詢失敗。" }, 500);
      }
    }

    // 路徑正確但使用了不支援的 HTTP 方法時，回傳 405 Method Not Allowed。
    return jsonResponse({ error: "此 API 僅接受 GET 或 POST。" }, 405);
  },
};
