# System Architecture & API Specification

## 1. Alur Data
`Web UI (Browser)` --[HTTPS + X-API-Key]--> `Ngrok Tunnel` --> `FastAPI (Google Colab)` --> `Google Drive (/content/drive/MyDrive/Report Harian/campaign_area)`

## 2. Spesifikasi Endpoint FastAPI

### A. `GET /api/folders`
Memindai folder bulan di `BASE_CAMPAIGN_DIR` dan mengurutkannya sesuai `BULAN_INDONESIA`.
- **Response (200 OK):**
```json
{
  "base_dir": "/content/drive/MyDrive/Report Harian/campaign_area",
  "current_month": "Desember",
  "folders": ["Oktober", "November", "Desember"]
}
```

### B. `GET /api/files?bulan={nama_bulan}&show_all={bool}`
Memindai file `.csv`, `.xlsx`, `.xls`, `.txt` di dalam subfolder `campaign` (case-insensitive). Default hanya mengembalikan file yang mengandung kata `wl`.
- **Response (200 OK):**
```json
{
  "active_folder": "/content/drive/MyDrive/Report Harian/campaign_area/Desember/campaign",
  "files": [
    {
      "filename": "WL_Sulawesi_Des.csv",
      "size_mb": 4.25,
      "modified_at": "2026-12-11 10:15"
    }
  ]
}
```

### C. `POST /api/inspect`
Membaca 1 atau lebih file, mendeteksi kolom otomatis, membersihkan MSISDN, filter regional `SULAWESI`, dan deduplikasi. Menyimpan DataFrame bersih ke `SESSION_CACHE[session_id]`.
- **Request Body:**
```json
{
  "bulan": "Desember",
  "filenames": ["WL_Sulawesi_Des.csv"],
  "col_override": {
    "msisdn": null,
    "regional": null,
    "wa_flag": null,
    "teritori": null
  }
}
```
- **Response (200 OK):**
```json
{
  "session_id": "uuid-string",
  "available_columns": ["msisdn", "regional", "cluster", "user_wa"],
  "detected_mapping": {
    "msisdn": "msisdn",
    "regional": "regional",
    "wa_flag": "user_wa",
    "teritori": "cluster"
  },
  "stats": {
    "total_raw": 50000,
    "total_valid_unique": 42000,
    "wa_count": 28000,
    "non_wa_count": 14000
  },
  "territories": [
    {"name": "MAKASSAR", "total": 12000, "wa": 8000, "non_wa": 4000},
    {"name": "PALU", "total": 6000, "wa": 4000, "non_wa": 2000}
  ]
}
```

### D. `POST /api/generate`
Menjalankan algoritma *water-filling*, menghitung biaya, dan menyimpan output `.csv`/`.txt` langsung ke Google Drive.
- **Request Body:**
```json
{
  "session_id": "uuid-string",
  "campaign_name": "Promo_Natali_Sulawesi",
  "teritori_mode": "all_equal",
  "priority_territories": [],
  "shuffle": true,
  "cc_raw": "0811440011, 628123456789",
  "channel_mode": "HYBRID",
  "fallback_channel": "SMS",
  "tarif_wa": 605,
  "tarif_fallback": 100,
  "non_wa_only_for_non_wa_channel": false,
  "budget": 5000000,
  "output_format": "csv",
  "hybrid_output_option": "split"
}
```
- **Response (200 OK):**
```json
{
  "status": "success",
  "summary": {
    "campaign_name": "Promo_Natali_Sulawesi",
    "total_broadcast": 12500,
    "total_cost": 4999500,
    "remaining_budget": 500,
    "cc_count": 2
  },
  "channel_breakdown": [
    {"channel": "WA", "count": 7000, "tarif": 605, "cost": 4235000},
    {"channel": "SMS", "count": 7645, "tarif": 100, "cost": 764500}
  ],
  "territory_audit": [
    {"territory": "MAKASSAR", "pool": 12000, "selected_total": 3000}
  ],
  "saved_files": [
    {"filename": "Promo_Natali_Sulawesi_WA.csv", "rows": 7002, "path": "...", "bulan": "Desember"}
  ],
  "preview_top_10": ["62811440011", "628123456789", "..."]
}
```

### E. `GET /api/download?bulan={nama_bulan}&filename={nama_file}`
Mengunduh 1 file hasil generate (`.csv` atau `.txt`) secara langsung dari subfolder `campaign` di Google Drive dengan validasi anti-*path traversal* dan header `X-API-Key`.
- **Response (200 OK):** Binary/Text stream (`FileResponse`) dengan header `Content-Disposition: attachment; filename="..."`.

### F. `POST /api/download-zip`
Mengunduh beberapa file hasil generate sekaligus (misal pada mode `HYBRID` opsi `split` atau `both`) sebagai satu arsip `.zip` *in-memory* tanpa menulis file `.zip` baru ke Google Drive.
- **Request Body:**
```json
{
  "bulan": "Desember",
  "filenames": ["Promo_Natali_Sulawesi_WA.csv", "Promo_Natali_Sulawesi_SMS.csv"],
  "archive_name": "Promo_Natali_Sulawesi"
}
```
- **Response (200 OK):** Binary ZIP stream (`application/zip`) dengan header `Content-Disposition: attachment; filename="Promo_Natali_Sulawesi.zip"`.
