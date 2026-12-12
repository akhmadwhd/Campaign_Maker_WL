# Dual-Mode WL & Campaign Report Automation

Aplikasi operasional **Dual-Mode** (*Whitelist Maker* + *Always-On Campaign Report*) dengan arsitektur **Zero Hardcoded Secrets** dan **Auto-Discovery URL Colab** via Cloudflare Quick Tunnel (`cloudflared`):
- **Mode Campaign Report (Always-On):** Dashboard laporan selalu aktif 24/7 membaca tab `Summary`, `Top_Package`, `Report_Cluster`, `Sync_Logs`, dan `System_Config` dari Google Sheets melalui **Google Apps Script Read-Only API** (`gas/Code.gs`). Saat Colab menyala, Web UI otomatis mendeteksi URL tunnel terbaru dari `System_Config` dan mengecek `GET /api/health`.
- **Mode Whitelist Maker (Colab Engine):** Pembersihan MSISDN, filter regional Sulawesi, pemerataan teritori *water-filling*, kalkulator estimasi kuota *real-time*, dan unduhan output langsung dari Google Drive via **FastAPI + Cloudflare Quick Tunnel**.

---

## Struktur Direktori Utama
- `frontend/index.html` — Web UI *single-file* (Tailwind CSS CDN + Vanilla JS ES6+ dengan Adapter Pattern `ReportDataProvider` -> `GasDataProvider`).
- `gas/Code.gs` — Google Apps Script *Strict Read-Only* (`doGet(e)` dengan validasi `VIEW_TOKEN` & ekspos `system_config`).
- `backend/colab_server.py` — FastAPI server, middleware CORS + `X-API-Key`, `GET /api/health`, auto-upsert `COLAB_URL` ke tab `System_Config`, serta runner `cloudflared` untuk Google Colab.
- `backend/services/wl_service.py` — Layanan bisnis **Whitelist Maker**.
- `backend/services/report_service.py` — Layanan bisnis **Campaign Report** (*async background thread* + `gc.collect()` + pencatatan `Sync_Logs`).
- `.env.example` & `.gitignore` — Template variabel rahasia dan proteksi agar file sensitif/data lokal tidak ikut ter-push ke GitHub.

---

## Panduan Setup & Deployment

### 1. Setup & Re-Deploy Google Apps Script (`gas/Code.gs`)
1. Buka Google Spreadsheet laporan Anda, lalu masuk ke menu **Extensions → Apps Script**.
2. Hapus kode lama dan tempelkan seluruh isi `gas/Code.gs`, lalu simpan (**Ctrl+S**).
3. Pastikan **Script Properties** sudah terisi di **Project Settings (ikon roda gigi) → Script Properties**:
   - `SPREADSHEET_ID`: ID Google Spreadsheet target (bagian di antara `/d/` dan `/edit` pada URL Sheet).
   - `VIEW_TOKEN`: Token rahasia acak yang kuat untuk akses baca dashboard Web UI.
4. **Jika deployment baru:**
   - Klik **Deploy → New deployment** → pilih **Web app** → **Execute as: Me** → **Who has access: Anyone** → **Deploy** → salin **Web app URL** (`/exec`).
5. **Jika memperbarui dari versi sebelumnya (Re-deploy agar `system_config` aktif di URL yang sama):**
   - Klik **Deploy → Manage deployments**.
   - Klik ikon **pensil (Edit)** pada deployment aktif Anda.
   - Pada dropdown **Version**, pilih **New version** (jangan biarkan tetap di versi lama).
   - Klik **Deploy**. URL `/exec` tetap sama dan langsung menyertakan `system_config`.

> **Catatan Keamanan:** `gas/Code.gs` bersifat *strict read-only* (hanya `doGet`, tanpa `doPost` dan tanpa `DriveApp`) serta mewajibkan parameter `token` yang cocok dengan `VIEW_TOKEN`.

---

### 2. Setup Google Colab Secrets & Menjalankan Cloudflare Quick Tunnel (`backend/`)
Tidak perlu akun atau token Ngrok lagi — server otomatis mengunduh binary `cloudflared-linux-amd64` dan menyinkronkan URL `https://*.trycloudflare.com` ke tab `System_Config` di Google Sheets.

1. Buka [Google Colab](https://colab.research.google.com/), lalu klik ikon **Kunci (Secrets)** di panel kiri dan tambahkan:
   - `SPREADSHEET_ID` *(Wajib untuk Campaign Report & Auto-Discovery `System_Config`)*: ID Google Spreadsheet Anda.
   - `WL_API_KEY` *(Sangat disarankan tetap)*: API Key kustom untuk header `X-API-Key`. Jika diset tetap di Colab Secrets, Anda tidak perlu menyalin ulang API Key ke browser setiap kali Colab restart (karena URL tunnel juga sudah otomatis ditemukan lewat GAS!).
   - `OUTPUT_SPREADSHEET_ID` *(Opsional)*: Jika output berbeda dari `SPREADSHEET_ID`.
   - `CHAMPION_SPREADSHEET_ID` *(Opsional)*: Jika Output 2 Champion di-upsert ke Spreadsheet terpisah.
   - Aktifkan toggle **Notebook access** pada semua secret tersebut.
2. Pada **Sel 1** Colab, clone repositori dan install dependensi:
   ```bash
   !git clone https://github.com/<username>/<repo>.git
   !pip install -q fastapi uvicorn nest_asyncio pandas openpyxl xlrd gspread google-auth
   ```
3. Pada **Sel 2** Colab, jalankan server backend:
   ```python
   %run /content/<repo>/backend/colab_server.py
   ```
4. Setujui mount Google Drive dan autentikasi akun Google saat diminta. Server akan otomatis mencetak `Public Tunnel URL` (`https://*.trycloudflare.com`), status `System_Config Sync`, dan `X-API-Key`.

---

### 3. Deploy Aman dari GitHub Private Repo ke Cloudflare Pages / Vercel

Karena seluruh kredensial disimpan di Colab Secrets, GAS Script Properties, dan `localStorage` browser (dan `.gitignore` memblokir `.env`, `*.csv`, `*.xlsx`, serta `reference_*.py`), Anda dapat menaruh repositori sebagai **Private Repo** di GitHub dan men-deploy folder `frontend/` secara gratis tanpa harus membuka repo ke publik.

#### Opsi A: Cloudflare Pages (Gratis untuk Private Repo)
1. Push repositori Anda (sebagai **Private Repository**) ke GitHub.
2. Masuk ke [Cloudflare Dashboard](https://dash.cloudflare.com/) → **Workers & Pages → Create → Pages → Connect to Git**.
3. Pilih akun GitHub dan repositori **Private** Anda.
4. Pada pengaturan **Build settings**:
   - **Framework preset:** `None`
   - **Build command:** *(kosongkan)*
   - **Build output directory:** `frontend`
5. Klik **Save and Deploy**. Website Anda aktif di `https://<project>.pages.dev` dengan HTTPS otomatis.

#### Opsi B: Vercel (Gratis untuk Private Repo)
1. Masuk ke [vercel.com/new](https://vercel.com/new) menggunakan akun GitHub Anda.
2. Klik **Import** pada repositori **Private** Anda.
3. Pada **Root Directory**, klik **Edit** → pilih folder `frontend`.
4. Biarkan **Framework Preset** (`Other`) dan **Build Command** kosong, lalu klik **Deploy**.

#### Menghubungkan Web UI Pertama Kali
1. Buka URL website hasil deploy, lalu klik **Pengaturan Akses** di pojok kanan atas.
2. Isi **GAS Web App URL** (`/exec`) dan **VIEW_TOKEN** → klik **Tes Koneksi GAS**.
3. Isi **Colab API Key (`X-API-Key`)** yang Anda pasang di Colab Secrets.
   - Kolom **URL Colab Manual** boleh dikosongkan agar Web UI otomatis membaca `COLAB_URL` terbaru dari tab `System_Config` GAS dan memperbarui badge **`Colab: Online`** / **`Colab: Offline`** lewat `GET /api/health`.
4. Klik **Simpan Pengaturan**.
