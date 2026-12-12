"""
WL Campaign & Report Automation - Backend API Server (Google Colab + FastAPI + Cloudflare Tunnel)
================================================================================================
Cara menjalankan di Google Colab:
1. Install dependensi pada sel pertama:
   !pip install -q fastapi uvicorn nest_asyncio pandas openpyxl xlrd gspread google-auth
2. Tambahkan Secret di panel kiri Colab (ikon kunci):
   - SPREADSHEET_ID  : ID Google Spreadsheet untuk sumber & output Campaign Report
   - WL_API_KEY      : (Opsional) API Key kustom; jika kosong akan dibuat otomatis
3. Jalankan script ini di sel Google Colab (misal via %run backend/colab_server.py).
   Public Tunnel URL (*.trycloudflare.com) akan otomatis di-upsert ke tab System_Config
   Google Sheets untuk Auto-Discovery Web UI; salin X-API-Key ke Settings Modal.
"""

from datetime import datetime, timezone
import os
import platform
import re
import secrets
import shutil
import stat
import subprocess
import sys
import tempfile
import threading
import urllib.request
from typing import Any, Dict, List, Literal, Optional

from fastapi import APIRouter, Depends, FastAPI, Header, HTTPException, Query
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, Response

# Pastikan folder backend/ masuk sys.path agar import services.* berjalan saat %run di Colab maupun lokal
BACKEND_DIR = os.path.dirname(os.path.abspath(__file__))
if BACKEND_DIR not in sys.path:
    sys.path.insert(0, BACKEND_DIR)

from services import get_base_campaign_dir, get_secret_or_env
from services import report_service, wl_service
from services.report_service import ReportRunRequest
from services.wl_service import DownloadZipRequest, GenerateRequest, InspectRequest

# ==============================================================================
# 1. MOUNT GOOGLE DRIVE (AMAN UNTUK COLAB & LOKAL) & KONFIGURASI DINAMIS
# ==============================================================================
try:
    from google.colab import drive as _colab_drive  # type: ignore

    _colab_drive.mount("/content/drive", force_remount=False)
except ImportError:
    _colab_drive = None
except Exception as _drive_err:
    print(f"[INFO] Mount Google Drive dilewati: {_drive_err}")

BASE_CAMPAIGN_DIR: str = get_base_campaign_dir()
API_KEY: str = get_secret_or_env("WL_API_KEY") or secrets.token_urlsafe(24)


# ==============================================================================
# 2. INISIALISASI FASTAPI, CORS, & KEAMANAN X-API-KEY
# ==============================================================================
app = FastAPI(
    title="WL Campaign & Report Automation API",
    description=(
        "Backend FastAPI modular untuk otomatisasi Whitelist Campaign & "
        "Campaign Report Sulawesi di Google Colab + Google Drive."
    ),
    version="2.0.0",
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
    expose_headers=["Content-Disposition"],
)


async def verify_api_key(
    x_api_key: Optional[str] = Header(default=None, alias="X-API-Key"),
) -> str:
    if not x_api_key:
        raise HTTPException(
            status_code=401,
            detail="Header X-API-Key tidak ditemukan. Silakan isi API Key pada Settings Modal.",
        )
    if not secrets.compare_digest(x_api_key.strip(), API_KEY):
        raise HTTPException(
            status_code=403,
            detail="API Key tidak valid. Pastikan API Key sama dengan yang tercetak di Google Colab.",
        )
    return x_api_key


api_router = APIRouter(prefix="/api", dependencies=[Depends(verify_api_key)])


@app.get("/")
def health_check() -> Dict[str, str]:
    return {
        "service": "WL Campaign & Report Automation API",
        "status": "online",
    }


@app.get("/api/health")
def public_health_check() -> Dict[str, str]:
    """Endpoint liveness check publik tanpa data sensitif untuk Auto-Discovery Web UI."""
    return {
        "status": "online",
        "timestamp": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
    }


# ==============================================================================
# 3. ENDPOINT WHITELIST MAKER (FASE 1)
# ==============================================================================
@api_router.get("/folders")
def get_folders() -> Dict[str, Any]:
    """Memindai folder bulan di BASE_CAMPAIGN_DIR dan mengurutkannya sesuai BULAN_INDONESIA."""
    return wl_service.list_wl_folders(BASE_CAMPAIGN_DIR)


@api_router.get("/files")
def get_files(
    bulan: str = Query(..., description="Nama folder bulan"),
    show_all: bool = Query(False, description="Tampilkan semua file tanpa filter kata 'wl'"),
) -> Dict[str, Any]:
    """Memindai file .csv, .xlsx, .xls, .txt di dalam subfolder campaign (case-insensitive)."""
    return wl_service.list_wl_files(BASE_CAMPAIGN_DIR, bulan=bulan, show_all=show_all)


@api_router.post("/inspect")
def inspect_files(req: InspectRequest) -> Dict[str, Any]:
    """Membaca 1 atau lebih file WL, deteksi kolom, normalisasi MSISDN, filter SULAWESI, dan deduplikasi."""
    return wl_service.inspect_wl_files(BASE_CAMPAIGN_DIR, req)


@api_router.post("/generate")
def generate_campaign(req: GenerateRequest) -> Dict[str, Any]:
    """Menjalankan water-filling kuota teritori, kalkulasi biaya, dan menyimpan output ke Google Drive."""
    return wl_service.generate_wl_campaign(BASE_CAMPAIGN_DIR, req)


@api_router.get("/download")
def download_generated_file(
    bulan: str = Query(..., description="Nama folder bulan asal file hasil generate"),
    filename: str = Query(..., description="Nama file hasil generate (.csv atau .txt)"),
) -> FileResponse:
    """Mengunduh satu file hasil generate (.csv / .txt) secara langsung dari Google Drive."""
    target_path, safe_name, media_type = wl_service.get_wl_download_path(
        BASE_CAMPAIGN_DIR,
        bulan=bulan,
        filename=filename,
    )
    return FileResponse(
        path=target_path,
        filename=safe_name,
        media_type=media_type,
    )


@api_router.post("/download-zip")
def download_generated_zip(req: DownloadZipRequest) -> Response:
    """Mengemas beberapa file hasil generate ke dalam ZIP in-memory tanpa menulis file .zip ke Google Drive."""
    zip_bytes, safe_zip_name = wl_service.build_wl_download_zip(BASE_CAMPAIGN_DIR, req)
    return Response(
        content=zip_bytes,
        media_type="application/zip",
        headers={
            "Content-Disposition": f'attachment; filename="{safe_zip_name}"',
        },
    )


# ==============================================================================
# 4. ENDPOINT CAMPAIGN REPORT (FASE 2 - ASYNC BACKGROUND JOB)
# ==============================================================================
@api_router.get("/report/campaigns")
def get_report_campaigns(
    bulan: Optional[str] = Query(default=None, description="Nama folder bulan opsional (default: auto-detect)"),
) -> Dict[str, Any]:
    """Memindai folder bulan aktif, resource terbaru, dan daftar program dari sheet1 Google Sheets."""
    return report_service.list_report_campaigns(BASE_CAMPAIGN_DIR, bulan=bulan)


@api_router.post("/report/run")
def run_report(req: ReportRunRequest) -> Dict[str, Any]:
    """Memulai pemrosesan Campaign Report secara asynchronous di background thread."""
    return report_service.start_report_job(BASE_CAMPAIGN_DIR, req)


@api_router.get("/report/status/{job_id}")
def get_report_status(job_id: str) -> Dict[str, Any]:
    """Mengembalikan status, progress, log eksekusi, dan ringkasan hasil job report."""
    return report_service.get_report_job_status(job_id)


@api_router.get("/report/download/{job_id}/{file_type}")
def download_report_file(
    job_id: str,
    file_type: Literal["cluster_excel", "champion_csv"],
) -> FileResponse:
    """Mengunduh file hasil report (cluster_excel atau champion_csv) secara aman."""
    target_path, safe_name, media_type = report_service.get_report_download_path(
        BASE_CAMPAIGN_DIR,
        job_id=job_id,
        file_type=file_type,
    )
    return FileResponse(
        path=target_path,
        filename=safe_name,
        media_type=media_type,
    )


app.include_router(api_router)


# ==============================================================================
# 5. CLOUDFLARE QUICK TUNNEL, AUTO-SYNC SYSTEM_CONFIG & RUNNER GOOGLE COLAB
# ==============================================================================
CLOUDFLARED_DOWNLOAD_URL = (
    "https://github.com/cloudflare/cloudflared/releases/latest/download/cloudflared-linux-amd64"
)
_CLOUDFLARED_PROC: Optional[Any] = None


def ensure_cloudflared_binary() -> str:
    """Memastikan binary cloudflared tersedia di PATH atau mengunduhnya ke direktori temp (Linux x86_64/amd64)."""
    existing_bin = shutil.which("cloudflared")
    if existing_bin:
        return existing_bin

    is_linux = platform.system().lower() == "linux"
    is_amd64 = platform.machine().lower() in ("x86_64", "amd64")
    if not (is_linux and is_amd64):
        raise RuntimeError(
            "Binary 'cloudflared' tidak ditemukan di PATH dan auto-download hanya mendukung Linux x86_64/amd64."
        )

    bin_path = os.path.join(tempfile.gettempdir(), "cloudflared-linux-amd64")
    if not os.path.isfile(bin_path) or os.path.getsize(bin_path) == 0:
        tmp_path = f"{bin_path}.tmp"
        with urllib.request.urlopen(CLOUDFLARED_DOWNLOAD_URL, timeout=60) as resp, open(tmp_path, "wb") as out_f:
            shutil.copyfileobj(resp, out_f)
        os.replace(tmp_path, bin_path)

    os.chmod(bin_path, os.stat(bin_path).st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
    return bin_path


def start_cloudflared_tunnel(port: int) -> str:
    """Menjalankan Cloudflare Quick Tunnel dan mengembalikan URL publik https://*.trycloudflare.com."""
    global _CLOUDFLARED_PROC

    if _CLOUDFLARED_PROC is not None and _CLOUDFLARED_PROC.poll() is None:
        try:
            _CLOUDFLARED_PROC.terminate()
            _CLOUDFLARED_PROC.wait(timeout=3)
        except Exception:
            try:
                _CLOUDFLARED_PROC.kill()
            except Exception:
                pass

    bin_path = ensure_cloudflared_binary()
    proc = subprocess.Popen(
        [bin_path, "tunnel", "--url", f"http://localhost:{port}", "--no-autoupdate"],
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        bufsize=1,
    )
    _CLOUDFLARED_PROC = proc

    tunnel_re = re.compile(r"https://[a-zA-Z0-9-]+\.trycloudflare\.com")
    found_url: Dict[str, Optional[str]] = {"url": None}
    ready_event = threading.Event()

    def _drain_tunnel_output() -> None:
        if proc.stdout is None:
            return
        try:
            for line in iter(proc.stdout.readline, ""):
                if not ready_event.is_set():
                    match = tunnel_re.search(line)
                    if match:
                        candidate = match.group(0).rstrip("/")
                        if candidate.lower() != "https://api.trycloudflare.com":
                            found_url["url"] = candidate
                            ready_event.set()
        finally:
            try:
                proc.stdout.close()
            except Exception:
                pass

    reader_thread = threading.Thread(target=_drain_tunnel_output, daemon=True)
    reader_thread.start()

    ready_event.wait(timeout=25.0)
    if not found_url["url"]:
        raise RuntimeError(
            "Timeout menunggu URL publik Cloudflare Quick Tunnel (*.trycloudflare.com)."
        )
    return found_url["url"].rstrip("/")


def upsert_system_config_colab_url(public_url: str) -> bool:
    """Menyimpan COLAB_URL terbaru ke tab System_Config Google Sheets untuk Auto-Discovery Web UI."""
    spreadsheet_id = get_secret_or_env("OUTPUT_SPREADSHEET_ID") or get_secret_or_env("SPREADSHEET_ID")
    if not spreadsheet_id:
        print("[INFO] SPREADSHEET_ID belum diatur -> lewati auto-sync COLAB_URL ke System_Config.")
        return False

    try:
        import gspread  # type: ignore

        gc_client = report_service.get_gspread_client()
        spreadsheet = gc_client.open_by_key(spreadsheet_id)
        try:
            ws = spreadsheet.worksheet("System_Config")
            existing_values = ws.get_all_values()
        except gspread.WorksheetNotFound:
            ws = spreadsheet.add_worksheet(title="System_Config", rows=10, cols=3)
            existing_values = []

        rows_out: List[List[str]] = []
        if existing_values and len(existing_values) > 1:
            for row in existing_values[1:]:
                key_val = str(row[0]).strip() if len(row) > 0 else ""
                if not key_val or key_val.upper() == "COLAB_URL":
                    continue
                rows_out.append([
                    key_val,
                    str(row[1]) if len(row) > 1 else "",
                    str(row[2]) if len(row) > 2 else "",
                ])

        now_utc = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        rows_out.append(["COLAB_URL", public_url.rstrip("/"), now_utc])

        payload = [["key", "value", "updated_at"]] + rows_out
        ws.clear()
        ws.update(range_name="A1", values=payload, value_input_option="RAW")
        return True
    except Exception as exc:
        print(f"[PERINGATAN] Gagal auto-sync COLAB_URL ke tab System_Config ({exc}).")
        return False


def start_colab_server(port: int = 8000) -> None:
    """Menjalankan server FastAPI dan membuka tunnel HTTPS publik melalui Cloudflare Quick Tunnel."""
    import asyncio
    import nest_asyncio
    import uvicorn

    public_url = f"http://127.0.0.1:{port}"
    disable_tunnel = os.environ.get("DISABLE_TUNNEL", "").strip().lower() in ("1", "true", "yes")
    tunnel_active = False
    system_config_synced = False

    if not disable_tunnel:
        try:
            public_url = start_cloudflared_tunnel(port)
            tunnel_active = True
        except Exception as exc:
            print(
                f"[PERINGATAN] Cloudflare Quick Tunnel gagal dijalankan ({exc}). "
                "Server tetap aktif secara lokal."
            )

    if tunnel_active:
        system_config_synced = upsert_system_config_colab_url(public_url)

    spreadsheet_detected = bool(get_secret_or_env("OUTPUT_SPREADSHEET_ID") or get_secret_or_env("SPREADSHEET_ID"))
    sync_status_text = (
        "TERSIMPAN (COLAB_URL -> tab System_Config)"
        if system_config_synced
        else "DILEWATI / GAGAL (isi COLAB_URL manual jika diperlukan)"
    )

    print("\n" + "=" * 74)
    print(" WL CAMPAIGN & REPORT AUTOMATION BACKEND SIAP DIGUNAKAN")
    print("=" * 74)
    print(f" Base Drive Dir     : {BASE_CAMPAIGN_DIR}")
    print(f" SPREADSHEET_ID     : {'TERDETEKSI (env/Colab Secrets)' if spreadsheet_detected else 'BELUM DIATUR (wajib untuk Campaign Report)'}")
    print(f" Public Tunnel URL  : {public_url}")
    print(f" System_Config Sync : {sync_status_text}")
    print(f" X-API-Key          : {API_KEY}")
    print("=" * 74)
    print(" Salin 'Public Tunnel URL' dan 'X-API-Key' di atas ke Settings Modal Web UI.\n")

    config = uvicorn.Config(app=app, host="0.0.0.0", port=port, log_level="info")
    server = uvicorn.Server(config)

    try:
        loop = asyncio.get_running_loop()
    except RuntimeError:
        loop = None

    if loop and loop.is_running():
        nest_asyncio.apply(loop)
        loop.run_until_complete(server.serve())
    else:
        asyncio.run(server.serve())


if __name__ == "__main__":
    start_colab_server(port=int(os.environ.get("PORT", "8000")))
