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
