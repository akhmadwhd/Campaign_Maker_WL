# Project Rules: Dual-Mode WL & Campaign Report Automation

## 1. Prinsip Inti (WAJIB DIPATUHI)
- **Zero `input()` & Zero `display()` di Backend:** Semua interaksi CLI (`input()`, `print_step()`, `display()`) pada `reference_script.py` dan `reference_report_script.py` WAJIB diubah menjadi parameter HTTP Request (FastAPI) dan dikembalikan sebagai JSON Response.
- **Zero Hardcoded Secrets:** DILARANG keras menuliskan `SPREADSHEET_ID`, `API_KEY`, `VIEW_TOKEN`, `NGROK_AUTHTOKEN`, atau `GAS_URL` secara langsung di dalam kode (`backend/`, `frontend/`, `gas/`, maupun dokumentasi).
  - Backend Colab membaca rahasia dari `os.environ` atau `google.colab.userdata` (Colab Secrets), disertai `.env.example` dan `.gitignore`.
  - Google Apps Script (`gas/Code.gs`) membaca `SPREADSHEET_ID` dan `VIEW_TOKEN` dari `PropertiesService.getScriptProperties()`.
  - Frontend menyimpan `GAS_URL`, `VIEW_TOKEN`, `COLAB_URL`, dan `COLAB_API_KEY` secara dinamis di `localStorage` melalui Settings Modal.
- **Anti-Hardcode Kolom & Path:** Pertahankan seluruh pola regex `COLUMN_PATTERNS`, `WA_TRUE_VALUES`, deteksi delimiter otomatis (`csv.Sniffer` / `detect_csv_separator`), serta 25 cluster resmi Sulawesi.
- **Integritas Algoritma Fase 1 (Whitelist Maker):**
  1. `normalisasi_msisdn()` (konversi `08`/`8` -> `628`, panjang 10-15 digit).
  2. Filter regional `TARGET_REGION = 'SULAWESI'`.
  3. Deduplikasi dengan prioritas `WA = Y` dipertahankan lebih dulu (`keep='first'`).
  4. Algoritma pemerataan teritori `hitung_kuota_seimbang()` (Water-Filling) dan `ambil_msisdn_seimbang()`.
  5. Penyisipan nomor CC di baris paling atas output dan eksklusi nomor CC dari pool utama.
- **Integritas Algoritma Fase 2 (Campaign Report):**
  1. 25 cluster Sulawesi (`ref_lokasi_data`), `city_to_cluster_mapping`, dan `resolve_cluster()`.
  2. Prioritas mutlak lokasi: `1. File WL -> 2. File Master -> 3. File subs_site`.
  3. Rumus `%TUR` (`TAKER / WL * 100`) dan `%CCR` (`REVENUE / BUDGET * 100`) dengan tarif `CHANNEL_UNIT_BUDGET` (`SMS: 100`, `POPUP: 100`, `WA: 605`).
  4. Output 1 (`Hasil_MultiChannel_Cluster_Report.xlsx` + Upsert Google Sheets `Report_Cluster`, `Summary`, `Top_Package` + log ke `Sync_Logs`) dan Output 2 (`Hasil_Template_Champion.csv`).

## 2. Standar Backend (Google Colab + FastAPI Modular)
- **Arsitektur Modular:** Pisahkan kode menjadi `backend/services/wl_service.py`, `backend/services/report_service.py`, dan `backend/colab_server.py`.
- **Framework & Tunnel:** Gunakan `FastAPI`, `uvicorn`, `pyngrok`, dan `nest_asyncio` agar server dapat berjalan di dalam sel Google Colab.
- **Keamanan:**
  - Wajib menerapkan validasi header `X-API-Key` pada semua endpoint `/api/*`.
  - Aktifkan `CORSMiddleware` (`allow_origins=["*"]`, `expose_headers=["Content-Disposition"]`).
  - Wajib menggunakan `safe_join_path()` untuk mencegah *Path Traversal* keluar dari `BASE_CAMPAIGN_DIR`.
- **Manajemen Memori & Async Job:**
  - Gunakan `SESSION_CACHE` berbasis UUID `session_id` untuk Whitelist Maker.
  - Jalankan proses Report secara **asynchronous** di background thread dengan `REPORT_JOBS` + `threading.Lock()`, selalu jalankan pembersihan RAM (`gc.collect()`) di blok `finally:`, dan catat timestamp sinkronisasi ke tab `Sync_Logs` di Google Sheets setelah upsert selesai.
- **Keamanan File Output:** Jika nama file output Whitelist sudah ada di Google Drive, otomatis tambahkan suffix timestamp (`_HHMMSS`).

## 3. Standar Google Apps Script (`gas/Code.gs`)
- **Strict Read-Only:** Hanya implementasikan `doGet(e)` untuk membaca tab `Summary`, `Top_Package`, `Report_Cluster`, dan `Sync_Logs`.
- DILARANG membuat `doPost()` atau menggunakan `DriveApp` ataupun mutasi Spreadsheet.
- Wajib memvalidasi parameter `token` terhadap `VIEW_TOKEN` sebelum mengembalikan JSON.

## 4. Standar Frontend (Web UI Dual-Mode)
- **Stack:** Single-file HTML + Tailwind CSS (via CDN) + Vanilla JavaScript (ES6+), siap deploy ke GitHub Pages / Vercel / Netlify.
- **Adapter Pattern:** Gunakan `ReportDataProvider` dan implementasi `GasDataProvider` untuk layer data dashboard agar siap dimigrasi ke backend database lain (misal Supabase) tanpa mengubah komponen UI.
- **Dual-Mode & Koneksi Dinamis:**
  - Tab **Campaign Report** (Always-On via GAS + panel opsional "Update Data via Colab") dan Tab **Whitelist Maker** (via Colab).
  - Status koneksi terpisah: `Database Report (GAS)` dan `Compute Engine (Colab)`.
  - Settings / Access Modal menyimpan `GAS_URL`, `VIEW_TOKEN`, `COLAB_URL`, dan `COLAB_API_KEY` di `localStorage`.
  - Request `GET` ke Google Apps Script tidak boleh mengirim custom headers (seperti `X-API-Key`) agar tidak memicu CORS preflight yang ditolak GAS.
- **UX & Validasi:** Loading spinner/progress polling, format Rupiah (`Rp 5.000.000`) & ribuan (`10.000`), kalkulator estimasi kuota *real-time*, dan download langsung berbasis `fetch()` + `Blob`.

## 5. Gaya Kode & Bahasa
- Gunakan bahasa Indonesia untuk label UI, pesan error user-facing, dan komentar bisnis.
- Gunakan bahasa Inggris untuk penamaan variabel, fungsi API, dan struktur JSON.
