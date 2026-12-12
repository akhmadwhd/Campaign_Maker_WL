# System Architecture & API Specification (Dual-Mode App)

## 1. Alur Data Dual-Mode
1. **Mode Always-On Report (Read-Only):**
   `Web UI (GasDataProvider)` --[HTTPS GET + ?token=VIEW_TOKEN]--> `Google Apps Script (gas/Code.gs)` --[Read-Only]--> `Google Sheets (Summary, Top_Package, Report_Cluster, Sync_Logs)`
2. **Mode Compute Engine (Whitelist Maker & Report Engine):**
   `Web UI (Browser)` --[HTTPS + X-API-Key]--> `Cloudflare Quick Tunnel (trycloudflare.com)` --> `FastAPI (backend/colab_server.py)` --> `wl_service.py / report_service.py` --> `Google Drive & Google Sheets Upsert (termasuk System_Config)`

---

## 2. Arsitektur Modular Backend (`backend/`)
- `backend/colab_server.py`: FastAPI app, `CORSMiddleware`, validasi `X-API-Key`, endpoint publik `GET /api/health`, Pydantic models, routing `/api/*`, auto-upsert `COLAB_URL` ke `System_Config`, dan runner Colab (`nest_asyncio` + `cloudflared` + `uvicorn`).
- `backend/services/wl_service.py`: Logika bisnis Whitelist Maker (`SESSION_CACHE`, `safe_join_path`, `normalisasi_msisdn`, `hitung_kuota_seimbang`, `ambil_msisdn_seimbang`, inspect, generate, single download, in-memory zip download).
- `backend/services/report_service.py`: Logika bisnis Campaign Report (`reference_report_script.py` refactored), `safe_join_path`, 25 cluster Sulawesi, prioritas lokasi `WL -> Master -> subs_site`, background job runner (`REPORT_JOBS` + `threading.Lock()`), `gc.collect()` pada `finally:`, Excel/CSV output, GSheet upsert, dan pencatatan `Sync_Logs`.

---

## 3. Spesifikasi Endpoint Whitelist Maker (Colab API)

### A. `GET /api/folders`
Memindai folder bulan di `BASE_CAMPAIGN_DIR` dan mengurutkannya sesuai `BULAN_INDONESIA`.
- **Response (200 OK):** `{"base_dir": "...", "current_month": "Desember", "folders": ["Oktober", "November", "Desember"]}`

### B. `GET /api/files?bulan={nama_bulan}&show_all={bool}`
Memindai file `.csv`, `.xlsx`, `.xls`, `.txt` di dalam subfolder `campaign` (case-insensitive). Default hanya mengembalikan file yang mengandung kata `wl`.
- **Response (200 OK):** `{"active_folder": "...", "files": [{"filename": "WL_Sulawesi_Des.csv", "size_mb": 4.25, "modified_at": "2026-12-11 10:15"}]}`

### C. `POST /api/inspect`
Membaca 1 atau lebih file, mendeteksi kolom otomatis, membersihkan MSISDN, filter regional `SULAWESI`, dan deduplikasi. Menyimpan DataFrame bersih ke `SESSION_CACHE[session_id]`.

### D. `POST /api/generate`
Menjalankan algoritma *water-filling*, menghitung biaya, dan menyimpan output `.csv`/`.txt` langsung ke Google Drive.

### E. `GET /api/download?bulan={nama_bulan}&filename={nama_file}`
Mengunduh 1 file hasil generate (`.csv`/`.txt`) dari subfolder `campaign` secara aman (`safe_join_path`).

### F. `POST /api/download-zip`
Membungkus beberapa file output menjadi arsip `.zip` *in-memory* tanpa menulis file ZIP ke Google Drive.

---

## 4. Spesifikasi Endpoint Campaign Report (Colab API)

Semua endpoint `/api/report/*` wajib header `X-API-Key`.

### A. `GET /api/report/campaigns?bulan={nama_bulan_opsional}`
Memindai folder bulan aktif (atau parameter `bulan`), menemukan file resource terbaru (`broadband_taker_*`, `voice_l4_*`, `digital_*`, `subs_site_*`), dan membaca daftar program dari `sheet1` Google Sheet.
- **Response (200 OK):**
```json
{
  "active_month": "Desember",
  "active_year": 2026,
  "available_months": ["Oktober", "November", "Desember"],
  "resource_dir": "/content/drive/MyDrive/Report Harian/campaign_area/Desember/Resource",
  "resource_files": {
    "broadband": "broadband_taker_202612.csv",
    "voice": "voice_l4_202612.csv",
    "digital": "",
    "subs_site": "subs_site_202612.csv"
  },
  "total_campaigns": 5,
  "campaigns": [
    {
      "index": 1,
      "program": "Promo_10_Des",
      "campaign_id": "CMP_001",
      "master_type": "broadband",
      "search_keyword": "Combo Sakti",
      "offer_label": "Combo Sakti",
      "date_str": "2026-12-10",
      "area": "y",
      "include_in_output_2": true
    }
  ]
}
```

### B. `POST /api/report/run`
Memulai proses pembuatan report secara asynchronous pada background thread.
- **Request Body:**
```json
{
  "bulan": null,
  "selection": "ALL",
  "selected_programs": null,
  "run_output_1": true,
  "run_output_2": true,
  "upsert_gsheet": true
}
```
- **Response (200 OK):**
```json
{
  "job_id": "uuid-string",
  "status": "queued",
  "message": "Job report dimulai di background."
}
```

### C. `GET /api/report/status/{job_id}`
Melakukan polling status, progress, log eksekusi, dan ringkasan hasil job report.
- **Response (200 OK):**
```json
{
  "job_id": "uuid-string",
  "status": "completed",
  "progress_pct": 100,
  "current_step": "Selesai",
  "logs": ["[AUTO-DETECT] ..."],
  "started_at": "2026-12-12 12:00:00",
  "finished_at": "2026-12-12 12:01:12",
  "error": null,
  "result": {
    "active_month": "Desember",
    "active_year": 2026,
    "campaigns_processed": 5,
    "kpis": {
      "total_wl_broadcast": 120000,
      "total_taker": 3400,
      "overall_tur_pct": 2.83,
      "total_budget": 18500000,
      "total_revenue": 45200000,
      "overall_ccr_pct": 244.32
    },
    "location_audit": {"wl": 110000, "master": 6000, "subs": 3500, "unknown": 500},
    "channel_summary": [],
    "program_summary": [],
    "top_packages": [],
    "champion_summary": {
      "total_rows": 45000,
      "unique_msisdn": 42000,
      "mapped_cluster": 44500,
      "mapped_pct": 98.89,
      "breakdown": []
    },
    "upserted_to_gsheet": true,
    "synced_at": "2026-12-12 12:01:10",
    "downloads": {
      "cluster_excel": true,
      "champion_csv": true
    }
  }
}
```

### D. `GET /api/report/download/{job_id}/{file_type}`
Mengunduh file output job report (`file_type` bernilai `"cluster_excel"` atau `"champion_csv"`) menggunakan `safe_join_path` dan `FileResponse`.

### E. `GET /api/health` (Public Liveness Check — Tanpa Data Sensitif)
Endpoint ringan untuk Auto-Discovery status server Colab dari Web UI (dipanggil dengan timeout singkat ±4 detik tanpa membocorkan rahasia).
- **Response (200 OK):**
```json
{
  "status": "online",
  "timestamp": "2026-12-12T04:30:00Z"
}
```

---

## 5. Spesifikasi Google Apps Script Read-Only (`gas/Code.gs`)
Hanya menyediakan `doGet(e)` dengan parameter query `token` (wajib cocok dengan Script Property `VIEW_TOKEN`) dan `action` (`"ping"` | `"dashboard"`).

### A. `GET ?action=ping&token={VIEW_TOKEN}`
- **Response (200 OK):**
```json
{
  "status": "ok",
  "service": "WL Campaign Report GAS API",
  "last_sync": {
    "sync_id": "...",
    "synced_at": "2026-12-12 12:01:10",
    "active_month": "Desember",
    "active_year": 2026,
    "campaigns_processed": 5,
    "total_wl_broadcast": 120000,
    "total_taker": 3400,
    "overall_tur_pct": 2.83,
    "total_budget": 18500000,
    "total_revenue": 45200000,
    "overall_ccr_pct": 244.32,
    "loc_wl": 110000,
    "loc_master": 6000,
    "loc_subs": 3500,
    "loc_unknown": 500,
    "status": "SUCCESS",
    "notes": "..."
  },
  "system_config": {
    "colab_url": "https://example-tunnel.trycloudflare.com",
    "colab_updated_at": "2026-12-12T04:30:00Z"
  }
}
```

### B. `GET ?action=dashboard&token={VIEW_TOKEN}`
Membaca tab `Summary`, `Top_Package`, `Report_Cluster`, `Sync_Logs` (terurut terbaru di indeks 0, dibatasi 50 log terakhir), serta `System_Config` (`system_config`).
- **Response (200 OK):**
```json
{
  "status": "ok",
  "fetched_at": "2026-12-12T04:05:00.000Z",
  "last_sync": { ... },
  "system_config": {
    "colab_url": "https://example-tunnel.trycloudflare.com",
    "colab_updated_at": "2026-12-12T04:30:00Z"
  },
  "summary": [ ... ],
  "top_package": [ ... ],
  "report_cluster": [ ... ],
  "sync_logs": [ ... ]
}
```

### C. Tab `Sync_Logs` Google Sheets
Kolom wajib: `['sync_id', 'synced_at', 'active_month', 'active_year', 'campaigns_processed', 'total_wl_broadcast', 'total_taker', 'overall_tur_pct', 'total_budget', 'total_revenue', 'overall_ccr_pct', 'loc_wl', 'loc_master', 'loc_subs', 'loc_unknown', 'status', 'notes']`.

### D. Tab `System_Config` Google Sheets
Menyimpan konfigurasi runtime ringan seperti URL Cloudflare Quick Tunnel aktif agar Web UI dapat melakukan Auto-Discovery secara otomatis.
- Kolom wajib: `['key', 'value', 'updated_at']`
- Key yang di-upsert otomatis saat startup Colab: `key = 'COLAB_URL'`, `value = 'https://<subdomain>.trycloudflare.com'`, `updated_at = '<ISO-8601 UTC>'`.
