# Project Rules: WL Campaign Automation (Colab + Drive + Web UI)

## 1. Prinsip Inti (WAJIB DIPATUHI)
- **Zero `input()` di Backend:** Semua interaksi CLI (`input()`, `print_step()`) pada script asli WAJIB diubah menjadi parameter HTTP Request (FastAPI) dan dikembalikan sebagai JSON Response.
- **Anti-Hardcode:** Jangan pernah men-hardcode nama kolom CSV/Excel, nama folder bulan, atau daftar teritori. Pertahankan seluruh pola regex `COLUMN_PATTERNS`, `WA_TRUE_VALUES`, dan deteksi delimiter otomatis (`csv.Sniffer`).
- **Integritas Algoritma:** DILARANG mengubah logika bisnis berikut:
  1. `normalisasi_msisdn()` (konversi `08`/`8` -> `628`, panjang 10-15 digit).
  2. Filter regional `TARGET_REGION = 'SULAWESI'`.
  3. Deduplikasi dengan prioritas `WA = Y` dipertahankan lebih dulu (`keep='first'`).
  4. Algoritma pemerataan teritori `hitung_kuota_seimbang()` (Water-Filling) dan `ambil_msisdn_seimbang()`.
  5. Penyisipan nomor CC di baris paling atas output dan ekslusi nomor CC dari pool utama.

## 2. Standar Backend (Google Colab + FastAPI)
- **Framework:** Gunakan `FastAPI`, `uvicorn`, `pyngrok`, dan `nest_asyncio` agar server dapat berjalan di dalam sel Google Colab.
- **Keamanan:**
  - Wajib menerapkan validasi header `X-API-Key` pada semua endpoint `/api/*`.
  - Aktifkan `CORSMiddleware` (`allow_origins=["*"]`) agar Frontend yang di-hosting terpisah dapat mengakses URL Ngrok.
- **Manajemen Memori:** Gunakan in-memory cache (`SESSION_CACHE` dengan `session_id` berbasis UUID) untuk menyimpan DataFrame hasil `/api/inspect` agar `/api/generate` tidak membaca ulang file besar dari Google Drive.
- **Keamanan File Output:** Jika nama file output sudah ada di Google Drive, otomatis tambahkan suffix timestamp (`_HHMMSS`) daripada memblokir eksekusi dengan konfirmasi manual.

## 3. Standar Frontend (Web UI)
- **Stack:** Single-file HTML + Tailwind CSS (via CDN) + Vanilla JavaScript (ES6+) agar ringan, tanpa build step rumit, dan siap deploy ke Vercel/Netlify/GitHub Pages.
- **Koneksi Dinamis:** Sediakan panel konfigurasi (tersimpan di `localStorage`) untuk mengisi **Backend URL (Ngrok)** dan **API Key** secara dinamis dari browser tanpa perlu mengedit kode HTML saat runtime Colab restart.
- **UX & Validasi:**
  - Tampilkan loading spinner saat memproses file besar.
  - Format angka Rupiah (`Rp 5.000.000`) dan jumlah MSISDN (`10.000`) secara otomatis di UI.
  - Sediakan kalkulator estimasi kuota *real-time* sebelum tombol Generate ditekan.

## 4. Gaya Kode & Bahasa
- Gunakan bahasa Indonesia untuk label UI, pesan error user-facing, dan komentar bisnis.
- Gunakan bahasa Inggris untuk penamaan variabel, fungsi API, dan struktur JSON.
