# Execution Plan (Tasks for Antigravity Agent)

Jalankan tugas di bawah ini secara berurutan. Patuhi `.agent/rules/project-rules.md` dan `docs/ARCHITECTURE.md`.

## Phase 1: Backend Refactoring (`backend/colab_server.py`)
- [x] Buat file `backend/colab_server.py` yang siap di-copy atau di-run di Google Colab.
- [x] Pindahkan seluruh fungsi utilitas, regex deteksi kolom, normalisasi MSISDN, dan algoritma water-filling dari `reference_script.py` tanpa mengubah logikanya.
- [x] Implementasikan `FastAPI` dengan middleware CORS dan validasi header `X-API-Key`.
- [x] Implementasikan 4 endpoint: `/api/folders`, `/api/files`, `/api/inspect`, dan `/api/generate`.
- [x] Tambahkan blok runner `nest_asyncio` + `pyngrok` di bagian bawah file untuk mencetak Public URL dan API Key saat dijalankan di Colab.

## Phase 2: Frontend Web UI (`frontend/index.html`)
- [x] Buat antarmuka single-page modern menggunakan Tailwind CSS CDN dengan tema bersih (dashboard operasional).
- [x] Buat **Header Config Bar**: Input untuk `Ngrok URL` dan `API Key` dengan tombol "Test Connection" & simpan otomatis ke `localStorage`.
- [x] Buat **Step 1 (Sumber Data)**: Dropdown folder bulan, tombol refresh, checkbox multi-file WL (dengan toggle "Tampilkan Semua File"), dan tombol "Analisis File".
- [x] Buat **Step 2 (Mapping & Teritori)**: Tampilkan ringkasan pool (Total, WA, Non-WA), opsi override kolom, dan pilihan strategi teritori (`all_equal`, `priority_first`, `only_selected`) dengan checklist teritori dinamis.
- [x] Buat **Step 3 (Channel & Budget)**: Form nama campaign, nomor CC, pilihan channel (`WA`, `SMS`, `POPUP`, `MMS`, `HYBRID`), input tarif, budget, format file (`.csv`/`.txt`), dan tombol **Generate ke Google Drive**.
- [x] Buat **Panel Hasil Audit**: Tampilkan ringkasan biaya, tabel distribusi teritori, daftar file yang tersimpan di Drive, dan preview 10 baris pertama.

## Phase 3: Verifikasi
- [x] Pastikan tidak ada syntax error pada `backend/colab_server.py` dan `frontend/index.html`.
- [x] Pastikan semua nama key JSON antara `fetch()` di Frontend dan Pydantic model di Backend 100% cocok.

## Phase 4: Fitur Tambahan — Direct File Download dari Website
- [x] Tambahkan endpoint `GET /api/download` dan `POST /api/download-zip` (*in-memory* ZIP) dengan proteksi `X-API-Key` & anti-*path traversal* di `backend/colab_server.py`.
- [x] Tambahkan tombol **Download** per file dan **Download Semua (.zip)** berbasis `fetch()` + `Blob` pada Panel Hasil Audit di `frontend/index.html`.
- [x] Verifikasi integrasi *end-to-end* Frontend ↔ Backend oleh `[QA_AUDITOR]` (`[PASS]`).

## Phase 5 (Fase 2 Proyek): Dual-Mode App — Whitelist Maker + Always-On Campaign Report (GAS)
- [x] Siapkan `.gitignore`, `.env.example`, serta pembaruan `.agent/rules/project-rules.md` dan `docs/ARCHITECTURE.md` dengan prinsip Zero Hardcoded Secrets.
- [x] Buat `gas/Code.gs` (Strict Read-Only `doGet(e)` dengan `PropertiesService` & validasi `VIEW_TOKEN`).
- [x] Refactor `backend/` secara modular: `backend/services/wl_service.py`, `backend/services/report_service.py`, dan `backend/colab_server.py` (`safe_join_path`, async `REPORT_JOBS` + `threading.Lock()`, `gc.collect()`, `Sync_Logs`, serta 4 endpoint `/api/report/*`).
- [x] Upgrade `frontend/index.html`: Dual-Mode Tabs (**Campaign Report** Always-On & **Whitelist Maker**), Adapter Pattern (`ReportDataProvider` -> `GasDataProvider`), Settings Modal (`localStorage`), Dual Connection Badges, Info *Terakhir Diperbarui*, KPI Cards, Audit Lokasi, Tabel Ringkasan, dan Panel Trigger Update Colab + Polling Progress & Download.
- [x] Audit keamanan (secret scan, GAS read-only, anti-path-traversal) & audit integrasi end-to-end oleh `[QA_AUDITOR]` hingga `[PASS]`.
- [x] Finalisasi panduan operasional GAS, Colab Secrets, dan GitHub Pages di `README.md`.

## Phase 6 (Fase 3 Proyek — Incremental Update): Cloudflare Quick Tunnel, Auto-Discovery & Quality Gate
- [x] Perbarui `.env.example`, `docs/ARCHITECTURE.md`, dan `docs/TASKS.md` (hapus `NGROK_AUTHTOKEN`, tambah skema `System_Config` & `GET /api/health`).
- [x] Migrasi `backend/colab_server.py` dari `pyngrok` ke Cloudflare Quick Tunnel (`cloudflared`), tambah `GET /api/health`, serta auto-upsert `COLAB_URL` ke tab `System_Config` Google Sheets tanpa menyentuh `backend/services/*`.
- [x] Perbarui `gas/Code.gs` (Strict Read-Only) untuk membaca tab `System_Config` dan mengembalikan `system_config: { colab_url, colab_updated_at }` pada `action=ping` & `action=dashboard`.
- [x] Upgrade `frontend/index.html`: Auto-Discovery `colab_url` dari GAS, auto-ping `GET {colab_url}/api/health` (±4 detik) untuk badge `Colab: Online` / `Colab: Offline`, manual override opsional di Settings Modal, serta *UI/UX Polish & Anti-AI-Slop*.
- [x] Lulus **Skill-Based Quality Gate** oleh `[QA_AUDITOR]` pada 3 kategori: **Ponytail (`[PASS]`)**, **UI/UX Anti-Slop (`[PASS]`)**, dan **Security Audit (`[PASS]`)**.
- [x] Finalisasi checklist `docs/TASKS.md` dan perbarui `README.md` (panduan `cloudflared`, re-deploy GAS Web App, dan deploy aman dari GitHub Private Repo ke Cloudflare Pages / Vercel).
