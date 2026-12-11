"""
WL Campaign Automation - Backend API Server (Google Colab + FastAPI + Ngrok)
============================================================================
Cara menjalankan di Google Colab:
1. Install dependensi pada sel pertama:
   !pip install -q fastapi uvicorn pyngrok nest_asyncio pandas openpyxl xlrd
2. Tambahkan Secret di panel kiri Colab (ikon kunci):
   - NGROK_AUTHTOKEN : Token dari dashboard.ngrok.com
   - WL_API_KEY      : (Opsional) API Key kustom; jika kosong akan dibuat otomatis
3. Jalankan script ini di sel Google Colab, lalu salin Public Ngrok URL dan
   X-API-Key ke panel konfigurasi Web UI.
"""

import csv
import io
import os
import re
import secrets
import uuid
import zipfile
from datetime import datetime
from typing import Any, Dict, List, Literal, Optional, Tuple

import pandas as pd
from fastapi import APIRouter, Depends, FastAPI, Header, HTTPException, Query
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, Response
from pydantic import BaseModel, Field

# ==============================================================================
# 1. MOUNT GOOGLE DRIVE (AMAN UNTUK COLAB & LOKAL) & KONFIGURASI DINAMIS
# ==============================================================================
try:
    from google.colab import drive as _colab_drive  # type: ignore

    _colab_drive.mount('/content/drive', force_remount=False)
except ImportError:
    _colab_drive = None
except Exception as _drive_err:
    print(f"[INFO] Mount Google Drive dilewati: {_drive_err}")


def _get_secret_or_env(key_name: str, default: Optional[str] = None) -> Optional[str]:
    """Membaca konfigurasi dari environment variable atau Google Colab Secrets."""
    env_val = os.environ.get(key_name)
    if env_val and env_val.strip():
        return env_val.strip()
    try:
        from google.colab import userdata  # type: ignore

        secret_val = userdata.get(key_name)
        if secret_val and str(secret_val).strip():
            return str(secret_val).strip()
    except Exception:
        pass
    return default


BASE_CAMPAIGN_DIR = os.environ.get(
    'BASE_CAMPAIGN_DIR',
    '/content/drive/MyDrive/Report Harian/campaign_area',
)
SUBFOLDER_NAME = 'campaign'
TARGET_REGION = 'SULAWESI'

BULAN_INDONESIA = [
    'Januari', 'Februari', 'Maret', 'April', 'Mei', 'Juni',
    'Juli', 'Agustus', 'September', 'Oktober', 'November', 'Desember'
]

# Tarif default per MSISDN
CHANNEL_TARIF_DEFAULT = {
    'WA'    : 605,
    'SMS'   : 100,
    'POPUP' : 100,
    'MMS'   : 100
}

# Pola deteksi kolom otomatis (anti-hardcode)
COLUMN_PATTERNS = {
    'msisdn'   : [r'^msisdn$', r'msisdn', r'no_?hp', r'phone', r'nomor', r'telp', r'subs'],
    'regional' : [r'^regional$', r'region', r'reg_?name'],
    'wa_flag'  : [r'^user_?wa$', r'wa_?flag', r'flag_?wa', r'is_?wa', r'whatsapp', r'\bwa\b', r'wa_?user', r'channel_campaign'],
    'teritori' : [r'^cluster$', r'cluster', r'^branch$', r'branch', r'kabupaten', r'kecamatan',
                  r'city', r'kota', r'teritori', r'territory', r'area', r'sub_?branch']
}

WA_TRUE_VALUES = {'Y', 'YES', '1', 'TRUE', 'WA', 'AKTIF', 'ACTIVE'}

VALID_EXTENSIONS = {'.csv', '.xlsx', '.xls', '.txt'}
DOWNLOAD_ALLOWED_EXTENSIONS = {'.csv', '.txt'}

# Keamanan & Manajemen Memori Sesi
API_KEY: str = _get_secret_or_env('WL_API_KEY') or secrets.token_urlsafe(24)
MAX_SESSION_CACHE = 20
SESSION_CACHE: Dict[str, Dict[str, Any]] = {}


# ==============================================================================
# 2. FUNGSI UTILITAS, FOLDER BULAN & DETEKSI FILE WL
# ==============================================================================
def sanitize_filename(name: str) -> str:
    name = name.strip().replace(' ', '_')
    name = re.sub(r'[^\w\-.]', '', name)
    return name


def parse_angka(text: Any, default: int = 0) -> int:
    clean = re.sub(r'\D', '', str(text))
    return int(clean) if clean else default


def resolve_subfolder_case_insensitive(parent_dir: str, target_sub: str) -> str:
    """Mencocokkan nama subfolder tanpa sensitif huruf besar/kecil agar tidak dobel."""
    if os.path.isdir(parent_dir):
        for item in os.listdir(parent_dir):
            full_p = os.path.join(parent_dir, item)
            if os.path.isdir(full_p) and item.lower() == target_sub.lower():
                return full_p
    return os.path.join(parent_dir, target_sub)


def resolve_active_campaign_folder(
    base_dir: str,
    bulan: str,
    create_if_missing: bool = True,
) -> Tuple[str, str]:
    """Memvalidasi nama folder bulan dan mengembalikan (bulan_terpilih, path_campaign_dir)."""
    bulan_clean = (bulan or '').strip()
    if not bulan_clean or '..' in bulan_clean or '/' in bulan_clean or '\\' in bulan_clean:
        raise HTTPException(
            status_code=400,
            detail="Nama folder bulan tidak valid.",
        )

    if not create_if_missing:
        if not os.path.isdir(base_dir):
            raise HTTPException(
                status_code=404,
                detail=f"Base folder Google Drive tidak ditemukan ({base_dir}).",
            )
        existing_dirs = [
            d for d in os.listdir(base_dir)
            if os.path.isdir(os.path.join(base_dir, d)) and not d.startswith('.')
        ]
        match_existing = [d for d in existing_dirs if d.lower() == bulan_clean.lower()]
        if not match_existing:
            raise HTTPException(
                status_code=404,
                detail=f"Folder bulan '{bulan_clean}' tidak ditemukan di Google Drive.",
            )
        bulan_terpilih = match_existing[0]
        month_dir = os.path.join(base_dir, bulan_terpilih)
        campaign_dir = resolve_subfolder_case_insensitive(month_dir, SUBFOLDER_NAME)
        if not os.path.isdir(campaign_dir):
            raise HTTPException(
                status_code=404,
                detail=f"Folder campaign untuk bulan '{bulan_terpilih}' tidak ditemukan.",
            )
        return bulan_terpilih, campaign_dir

    try:
        os.makedirs(base_dir, exist_ok=True)
    except OSError as exc:
        raise HTTPException(
            status_code=500,
            detail=f"Gagal mengakses base folder Google Drive ({base_dir}): {exc}",
        ) from exc

    existing_dirs = [
        d for d in os.listdir(base_dir)
        if os.path.isdir(os.path.join(base_dir, d)) and not d.startswith('.')
    ]
    match_existing = [d for d in existing_dirs if d.lower() == bulan_clean.lower()]
    bulan_terpilih = match_existing[0] if match_existing else bulan_clean

    month_dir = os.path.join(base_dir, bulan_terpilih)
    campaign_dir = resolve_subfolder_case_insensitive(month_dir, SUBFOLDER_NAME)
    try:
        os.makedirs(campaign_dir, exist_ok=True)
    except OSError as exc:
        raise HTTPException(
            status_code=500,
            detail=f"Gagal menyiapkan folder campaign ({campaign_dir}): {exc}",
        ) from exc

    return bulan_terpilih, campaign_dir


def resolve_download_file_path(active_folder: str, filename: str) -> Tuple[str, str, str]:
    """Memvalidasi keamanan path file unduhan (anti-path-traversal) dan mengembalikan (real_path, safe_name, media_type)."""
    raw_name = (filename or '').strip()
    if (
        not raw_name
        or '..' in raw_name
        or '/' in raw_name
        or '\\' in raw_name
        or os.path.basename(raw_name) != raw_name
    ):
        raise HTTPException(
            status_code=400,
            detail=f"Nama file unduhan tidak valid: '{filename}'.",
        )

    ext = os.path.splitext(raw_name)[1].lower()
    if ext not in DOWNLOAD_ALLOWED_EXTENSIONS:
        raise HTTPException(
            status_code=400,
            detail=f"Ekstensi file '{ext or '(tanpa ekstensi)'}' tidak diizinkan. Hanya file output .csv atau .txt yang dapat diunduh.",
        )

    base_real = os.path.realpath(active_folder)
    target_real = os.path.realpath(os.path.join(active_folder, raw_name))

    try:
        common = os.path.commonpath([base_real, target_real])
    except ValueError as exc:
        raise HTTPException(
            status_code=400,
            detail="Lokasi file unduhan tidak valid.",
        ) from exc

    if common != base_real or target_real == base_real:
        raise HTTPException(
            status_code=400,
            detail="Akses file di luar folder campaign ditolak.",
        )

    if not os.path.isfile(target_real):
        raise HTTPException(
            status_code=404,
            detail=f"File output '{raw_name}' tidak ditemukan di folder campaign Google Drive.",
        )

    media_type = "text/csv; charset=utf-8" if ext == ".csv" else "text/plain; charset=utf-8"
    return target_real, raw_name, media_type


def deteksi_delimiter(filepath: str) -> str:
    with open(filepath, 'r', encoding='utf-8-sig', errors='ignore') as f:
        sample = ''.join([f.readline() for _ in range(10)])
    try:
        return csv.Sniffer().sniff(sample, delimiters=',;|\t').delimiter
    except Exception:
        for d in [',', ';', '|', '\t']:
            if d in sample:
                return d
        return ','


def baca_satu_file(filepath: str) -> pd.DataFrame:
    ext = os.path.splitext(filepath)[1].lower()
    if ext in ['.xlsx', '.xls']:
        xls = pd.ExcelFile(filepath)
        sheet_name = xls.sheet_names[0]
        df = pd.read_excel(filepath, sheet_name=sheet_name, dtype=str)
    else:
        sep = deteksi_delimiter(filepath)
        df = pd.read_csv(filepath, sep=sep, dtype=str, engine='python', on_bad_lines='skip')
        if df.shape[1] == 1:
            first_col = str(df.columns[0]).strip()
            if re.fullmatch(r'\+?(62|0)?8\d{7,13}', first_col):
                df = pd.read_csv(
                    filepath,
                    sep=sep,
                    header=None,
                    names=['msisdn'],
                    dtype=str,
                    engine='python',
                )

    df.columns = [str(c).strip() for c in df.columns]
    return df


def deteksi_kolom_pertama(columns: List[str], patterns: List[str]) -> Optional[str]:
    for pat in patterns:
        for col in columns:
            if re.search(pat, col, flags=re.IGNORECASE):
                return col
    return None


def deteksi_semua_kolom_teritori(columns: List[str], excluded: set) -> List[str]:
    found = []
    for col in columns:
        if col in excluded:
            continue
        for pat in COLUMN_PATTERNS['teritori']:
            if re.search(pat, col, flags=re.IGNORECASE):
                if col not in found:
                    found.append(col)
                break
    return found


def normalisasi_msisdn(val: Any) -> Optional[str]:
    if pd.isna(val):
        return None
    s = str(val).strip()
    s = re.sub(r'\.0+$', '', s)
    s = re.sub(r'\D', '', s)
    if s.startswith('08'):
        s = '62' + s[1:]
    elif s.startswith('8'):
        s = '62' + s
    if s.startswith('628') and 10 <= len(s) <= 15:
        return s
    return None


# ==============================================================================
# 3. ALGORITMA PEMERATAAN TERITORI (WATER-FILLING)
# ==============================================================================
def hitung_kuota_seimbang(stok_dict: Dict[str, int], target_kuota: int) -> Dict[str, int]:
    alokasi = {k: 0 for k in stok_dict}
    sisa = min(target_kuota, sum(stok_dict.values()))

    while sisa > 0:
        aktif = [k for k, v in stok_dict.items() if v > alokasi[k]]
        if not aktif:
            break
        jatah = sisa // len(aktif)
        if jatah == 0:
            aktif.sort(key=lambda k: (stok_dict[k] - alokasi[k], k), reverse=True)
            for k in aktif[:sisa]:
                alokasi[k] += 1
            sisa = 0
            break
        else:
            for k in aktif:
                tambahan = min(jatah, stok_dict[k] - alokasi[k])
                alokasi[k] += tambahan
                sisa -= tambahan
    return alokasi


def ambil_msisdn_seimbang(
    df_pool: pd.DataFrame,
    has_teritori: bool,
    kuota: int,
    mode_teritori: str = 'all_equal',
    priority_list: Optional[List[str]] = None,
) -> pd.DataFrame:
    if kuota <= 0 or df_pool.empty:
        return df_pool.iloc[0:0].copy()

    if not has_teritori:
        return df_pool.head(kuota).copy()

    def pick_subset(sub_df: pd.DataFrame, target_n: int) -> pd.DataFrame:
        if target_n <= 0 or sub_df.empty:
            return sub_df.iloc[0:0].copy()
        grouped = {k: g for k, g in sub_df.groupby('__teritori__', sort=True)}
        stok = {k: len(g) for k, g in grouped.items()}
        kuota_per_ter = hitung_kuota_seimbang(stok, target_n)
        parts = [grouped[k].head(n) for k, n in kuota_per_ter.items() if n > 0]
        return pd.concat(parts, ignore_index=False) if parts else sub_df.iloc[0:0].copy()

    if mode_teritori == 'priority_first' and priority_list:
        df_prio = df_pool[df_pool['__teritori__'].isin(priority_list)]
        df_other = df_pool[~df_pool['__teritori__'].isin(priority_list)]
        picked_prio = pick_subset(df_prio, kuota)
        picked_other = pick_subset(df_other, kuota - len(picked_prio))
        return pd.concat([picked_prio, picked_other], ignore_index=False)

    return pick_subset(df_pool, kuota)


# ==============================================================================
# 4. MODEL REQUEST & RESPONSE (PYDANTIC)
# ==============================================================================
class ColOverride(BaseModel):
    msisdn: Optional[str] = None
    regional: Optional[str] = None
    wa_flag: Optional[str] = None
    teritori: Optional[str] = None


class InspectRequest(BaseModel):
    bulan: str
    filenames: List[str] = Field(..., min_length=1)
    col_override: Optional[ColOverride] = None


class GenerateRequest(BaseModel):
    session_id: str
    campaign_name: str
    teritori_mode: Literal['all_equal', 'priority_first', 'only_selected'] = 'all_equal'
    priority_territories: List[str] = Field(default_factory=list)
    shuffle: bool = True
    cc_raw: str = ''
    channel_mode: Literal['WA', 'SMS', 'POPUP', 'MMS', 'HYBRID'] = 'HYBRID'
    fallback_channel: Literal['SMS', 'POPUP', 'MMS'] = 'SMS'
    tarif_wa: int = CHANNEL_TARIF_DEFAULT['WA']
    tarif_fallback: int = CHANNEL_TARIF_DEFAULT['SMS']
    non_wa_only_for_non_wa_channel: bool = False
    budget: int
    output_format: Literal['csv', 'txt'] = 'csv'
    hybrid_output_option: Literal['split', 'merge', 'both'] = 'split'


class DownloadZipRequest(BaseModel):
    bulan: str
    filenames: List[str] = Field(..., min_length=1)
    archive_name: Optional[str] = 'campaign_output'


# ==============================================================================
# 5. INISIALISASI FASTAPI, CORS, & KEAMANAN X-API-KEY
# ==============================================================================
app = FastAPI(
    title="WL Campaign Automation API",
    description="Backend FastAPI untuk otomatisasi Whitelist Campaign Sulawesi di Google Colab + Google Drive.",
    version="1.0.0",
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
            detail="Header X-API-Key tidak ditemukan. Silakan isi API Key pada panel konfigurasi.",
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
        "service": "WL Campaign Automation API",
        "status": "online",
    }


# ==============================================================================
# 6. ENDPOINT API UTAMA
# ==============================================================================
@api_router.get("/folders")
def get_folders() -> Dict[str, Any]:
    """Memindai folder bulan di BASE_CAMPAIGN_DIR dan mengurutkannya sesuai BULAN_INDONESIA."""
    try:
        os.makedirs(BASE_CAMPAIGN_DIR, exist_ok=True)
        existing_dirs = [
            d for d in os.listdir(BASE_CAMPAIGN_DIR)
            if os.path.isdir(os.path.join(BASE_CAMPAIGN_DIR, d)) and not d.startswith('.')
        ]
    except OSError as exc:
        raise HTTPException(
            status_code=500,
            detail=f"Gagal memindai direktori Google Drive ({BASE_CAMPAIGN_DIR}): {exc}",
        ) from exc

    bulan_order = {b.lower(): i for i, b in enumerate(BULAN_INDONESIA)}
    existing_dirs.sort(key=lambda x: (bulan_order.get(x.lower(), 99), x.lower()))
    bulan_sekarang = BULAN_INDONESIA[datetime.now().month - 1]

    return {
        "base_dir": BASE_CAMPAIGN_DIR,
        "current_month": bulan_sekarang,
        "folders": existing_dirs,
    }


@api_router.get("/files")
def get_files(
    bulan: str = Query(..., description="Nama folder bulan"),
    show_all: bool = Query(False, description="Tampilkan semua file tanpa filter kata 'wl'"),
) -> Dict[str, Any]:
    """Memindai file .csv, .xlsx, .xls, .txt di dalam subfolder campaign (case-insensitive)."""
    _, active_folder = resolve_active_campaign_folder(BASE_CAMPAIGN_DIR, bulan)

    all_files: List[str] = []
    for item in os.listdir(active_folder):
        full_p = os.path.join(active_folder, item)
        if os.path.isfile(full_p):
            ext = os.path.splitext(item)[1].lower()
            if ext in VALID_EXTENSIONS:
                all_files.append(full_p)

    all_files.sort(key=os.path.getmtime, reverse=True)

    if show_all:
        selected_list = all_files
    else:
        selected_list = [
            f for f in all_files
            if re.search(r'wl', os.path.basename(f), flags=re.IGNORECASE)
        ]

    files_response = []
    for fpath in selected_list:
        fname = os.path.basename(fpath)
        fsize_mb = round(os.path.getsize(fpath) / (1024 * 1024), 2)
        mtime = datetime.fromtimestamp(os.path.getmtime(fpath)).strftime('%Y-%m-%d %H:%M')
        files_response.append({
            "filename": fname,
            "size_mb": fsize_mb,
            "modified_at": mtime,
        })

    return {
        "active_folder": active_folder,
        "files": files_response,
    }


def _build_mapping_for_dataframe(
    cols: List[str],
    override: Optional[ColOverride],
    reference_map: Optional[Dict[str, Optional[str]]] = None,
    available_union: Optional[List[str]] = None,
    filename_label: str = "",
) -> Dict[str, Optional[str]]:
    """Menentukan mapping kolom dengan prioritas col_override -> reference_map -> auto-regex."""
    mapping: Dict[str, Optional[str]] = {}
    none_sentinels = {"__none__", "(tidak ada)", "none"}

    for key in ('msisdn', 'regional', 'wa_flag'):
        ov_val = getattr(override, key, None) if override else None
        ov_clean = ov_val.strip() if isinstance(ov_val, str) else ""

        if ov_clean:
            if ov_clean.lower() in none_sentinels:
                if key == 'msisdn':
                    raise HTTPException(
                        status_code=400,
                        detail="Kolom MSISDN bersifat wajib dan tidak boleh dikosongkan.",
                    )
                mapping[key] = None
            elif ov_clean in cols:
                mapping[key] = ov_clean
            elif available_union and ov_clean in available_union:
                mapping[key] = deteksi_kolom_pertama(cols, COLUMN_PATTERNS[key])
            else:
                raise HTTPException(
                    status_code=400,
                    detail=f"Kolom override '{ov_clean}' untuk '{key}' tidak ditemukan pada file '{filename_label}'.",
                )
        elif reference_map and reference_map.get(key) in cols:
            mapping[key] = reference_map[key]
        else:
            mapping[key] = deteksi_kolom_pertama(cols, COLUMN_PATTERNS[key])

    excluded = {v for v in mapping.values() if v}
    kandidat_teritori = deteksi_semua_kolom_teritori(cols, excluded)

    ov_ter = getattr(override, 'teritori', None) if override else None
    ov_ter_clean = ov_ter.strip() if isinstance(ov_ter, str) else ""

    if ov_ter_clean:
        if ov_ter_clean.lower() in none_sentinels:
            mapping['teritori'] = None
        elif ov_ter_clean in cols:
            mapping['teritori'] = ov_ter_clean
        elif available_union and ov_ter_clean in available_union:
            mapping['teritori'] = kandidat_teritori[0] if kandidat_teritori else None
        else:
            raise HTTPException(
                status_code=400,
                detail=f"Kolom override '{ov_ter_clean}' untuk 'teritori' tidak ditemukan pada file '{filename_label}'.",
            )
    elif reference_map and reference_map.get('teritori') in cols and reference_map.get('teritori') not in excluded:
        mapping['teritori'] = reference_map['teritori']
    else:
        mapping['teritori'] = kandidat_teritori[0] if kandidat_teritori else None

    if mapping['msisdn'] is None:
        raise HTTPException(
            status_code=400,
            detail=(
                f"Kolom MSISDN tidak terdeteksi otomatis pada file '{filename_label}'. "
                f"Kolom tersedia: {', '.join(cols)}. Silakan pilih kolom MSISDN melalui override kolom."
            ),
        )

    return mapping


@api_router.post("/inspect")
def inspect_files(req: InspectRequest) -> Dict[str, Any]:
    """Membaca 1 atau lebih file WL, deteksi kolom, normalisasi MSISDN, filter SULAWESI, dan deduplikasi."""
    bulan_terpilih, active_folder = resolve_active_campaign_folder(BASE_CAMPAIGN_DIR, req.bulan)

    if not req.filenames:
        raise HTTPException(status_code=400, detail="Pilih minimal 1 file WL untuk dianalisis.")

    selected_paths: List[str] = []
    for fname in req.filenames:
        clean_name = os.path.basename(fname.strip())
        if not clean_name or clean_name != fname.strip() or '..' in clean_name:
            raise HTTPException(status_code=400, detail=f"Nama file tidak valid: '{fname}'.")
        full_p = os.path.join(active_folder, clean_name)
        if not os.path.isfile(full_p):
            raise HTTPException(
                status_code=404,
                detail=f"File '{clean_name}' tidak ditemukan di folder '{active_folder}'.",
            )
        if full_p not in selected_paths:
            selected_paths.append(full_p)

    try:
        dfs_raw: List[Tuple[str, pd.DataFrame]] = [
            (os.path.basename(fp), baca_satu_file(fp)) for fp in selected_paths
        ]
    except Exception as exc:
        raise HTTPException(
            status_code=400,
            detail=f"Gagal membaca file sumber data: {exc}",
        ) from exc

    available_columns = list(
        dict.fromkeys(col for _, df_item in dfs_raw for col in df_item.columns)
    )

    first_name, first_df = dfs_raw[0]
    first_map = _build_mapping_for_dataframe(
        cols=list(first_df.columns),
        override=req.col_override,
        reference_map=None,
        available_union=available_columns,
        filename_label=first_name,
    )

    def ekstrak_standar(df_in: pd.DataFrame, col_map: Dict[str, Optional[str]]) -> pd.DataFrame:
        out = pd.DataFrame(index=df_in.index)
        out['__msisdn_raw__'] = df_in[col_map['msisdn']] if col_map['msisdn'] else None
        out['__regional_raw__'] = df_in[col_map['regional']] if col_map['regional'] else None
        out['__wa_raw__'] = df_in[col_map['wa_flag']] if col_map['wa_flag'] else None
        out['__teritori_raw__'] = df_in[col_map['teritori']] if col_map['teritori'] else None
        return out

    standar_list = [ekstrak_standar(first_df, first_map)]
    has_regional = first_map['regional'] is not None
    has_wa_col = first_map['wa_flag'] is not None
    teritori_name = first_map['teritori']

    for fname, df_next in dfs_raw[1:]:
        next_map = _build_mapping_for_dataframe(
            cols=list(df_next.columns),
            override=req.col_override,
            reference_map=first_map,
            available_union=available_columns,
            filename_label=fname,
        )
        has_regional = has_regional or (next_map['regional'] is not None)
        has_wa_col = has_wa_col or (next_map['wa_flag'] is not None)
        if not teritori_name and next_map['teritori']:
            teritori_name = next_map['teritori']
        standar_list.append(ekstrak_standar(df_next, next_map))

    df = pd.concat(standar_list, ignore_index=True)
    total_raw = int(len(df))
    has_teritori = teritori_name is not None

    # Normalisasi MSISDN
    df['__msisdn_clean__'] = df['__msisdn_raw__'].apply(normalisasi_msisdn)
    df = df.dropna(subset=['__msisdn_clean__']).copy()
    if df.empty:
        raise HTTPException(
            status_code=400,
            detail="Tidak ditemukan nomor MSISDN valid (awalan 628/08/8 dengan panjang 10-15 digit).",
        )

    # Filter Regional SULAWESI
    if has_regional:
        mask_reg = df['__regional_raw__'].astype(str).str.upper().str.contains(TARGET_REGION, na=False)
        df = df[mask_reg].copy()
        if df.empty:
            raise HTTPException(
                status_code=400,
                detail=f"Data kosong setelah filter Regional '{TARGET_REGION}'. Periksa isi data atau mapping kolom Regional.",
            )

    # Normalisasi Teritori & Flag WA
    if has_teritori:
        df['__teritori__'] = df['__teritori_raw__'].fillna('UNKNOWN').astype(str).str.strip()
        df.loc[df['__teritori__'] == '', '__teritori__'] = 'UNKNOWN'

    if has_wa_col:
        df['__is_wa__'] = df['__wa_raw__'].astype(str).str.strip().str.upper().isin(WA_TRUE_VALUES)
    else:
        df['__is_wa__'] = False

    # Deduplikasi dengan prioritas WA = Y dipertahankan lebih dulu
    df = df.sort_values(by='__is_wa__', ascending=False)
    df = df.drop_duplicates(subset=['__msisdn_clean__'], keep='first').copy()

    # Hapus kolom mentah sementara agar pemakaian RAM Google Colab tetap hemat
    raw_cols_to_drop = [
        c for c in ('__msisdn_raw__', '__regional_raw__', '__wa_raw__', '__teritori_raw__')
        if c in df.columns
    ]
    df.drop(columns=raw_cols_to_drop, inplace=True)

    total_valid_unique = int(len(df))
    wa_count = int(df['__is_wa__'].sum())
    non_wa_count = total_valid_unique - wa_count

    territories_out: List[Dict[str, Any]] = []
    if has_teritori:
        grp = (
            df.groupby('__teritori__')['__is_wa__']
            .agg(total='count', wa='sum')
            .reset_index()
        )
        grp['wa'] = grp['wa'].astype(int)
        grp['non_wa'] = grp['total'] - grp['wa']
        grp = grp.sort_values(by=['total', '__teritori__'], ascending=[False, True])
        for row in grp.itertuples(index=False):
            territories_out.append({
                "name": str(row[0]),
                "total": int(row.total),
                "wa": int(row.wa),
                "non_wa": int(row.non_wa),
            })

    # Simpan ke SESSION_CACHE dengan batas FIFO agar memori Colab tidak penuh
    while len(SESSION_CACHE) >= MAX_SESSION_CACHE:
        oldest_key = next(iter(SESSION_CACHE))
        SESSION_CACHE.pop(oldest_key, None)

    session_id = str(uuid.uuid4())
    detected_mapping = {
        "msisdn": first_map['msisdn'],
        "regional": first_map['regional'],
        "wa_flag": first_map['wa_flag'],
        "teritori": teritori_name,
    }
    SESSION_CACHE[session_id] = {
        "df": df,
        "bulan": bulan_terpilih,
        "active_folder": active_folder,
        "has_regional": has_regional,
        "has_wa_col": has_wa_col,
        "has_teritori": has_teritori,
        "teritori_name": teritori_name,
        "detected_mapping": detected_mapping,
        "created_at": datetime.now().isoformat(),
    }

    return {
        "session_id": session_id,
        "available_columns": available_columns,
        "detected_mapping": detected_mapping,
        "stats": {
            "total_raw": total_raw,
            "total_valid_unique": total_valid_unique,
            "wa_count": wa_count,
            "non_wa_count": non_wa_count,
        },
        "territories": territories_out,
    }


@api_router.post("/generate")
def generate_campaign(req: GenerateRequest) -> Dict[str, Any]:
    """Menjalankan water-filling kuota teritori, kalkulasi biaya, dan menyimpan output ke Google Drive."""
    session = SESSION_CACHE.get(req.session_id)
    if session is None:
        raise HTTPException(
            status_code=404,
            detail="Sesi analisis tidak ditemukan atau sudah kedaluwarsa. Silakan klik Analisis File kembali.",
        )

    campaign_name = sanitize_filename(req.campaign_name)
    if not campaign_name:
        raise HTTPException(
            status_code=400,
            detail="Nama campaign tidak boleh kosong.",
        )

    # Salin DataFrame dari cache agar sesi tetap utuh untuk eksekusi ulang
    df: pd.DataFrame = session["df"].copy()
    bulan_session: str = str(session["bulan"])
    active_folder: str = session["active_folder"]
    has_wa_col: bool = session["has_wa_col"]
    has_teritori: bool = session["has_teritori"]

    mode_teritori = 'all_equal'
    priority_list: List[str] = []

    if has_teritori:
        existing_territories = set(df['__teritori__'].unique())
        valid_selected_ter = [t for t in req.priority_territories if t in existing_territories]

        if req.teritori_mode in ('priority_first', 'only_selected'):
            if not valid_selected_ter:
                raise HTTPException(
                    status_code=400,
                    detail="Pilih minimal 1 teritori yang valid untuk strategi distribusi teritori terpilih.",
                )
            if req.teritori_mode == 'priority_first':
                mode_teritori = 'priority_first'
                priority_list = valid_selected_ter
            else:
                mode_teritori = 'only_selected'
                df = df[df['__teritori__'].isin(valid_selected_ter)].copy()

    if req.shuffle:
        df = df.sample(frac=1, random_state=42).reset_index(drop=True)

    # Normalisasi Nomor CC & eksklusi dari pool utama
    cc_list: List[str] = []
    if req.cc_raw and req.cc_raw.strip():
        for raw_cc in re.split(r'[,\s;]+', req.cc_raw.strip()):
            if not raw_cc:
                continue
            norm_cc = normalisasi_msisdn(raw_cc)
            if norm_cc and norm_cc not in cc_list:
                cc_list.append(norm_cc)
        if cc_list:
            df = df[~df['__msisdn_clean__'].isin(cc_list)].copy()

    if df.empty:
        raise HTTPException(
            status_code=400,
            detail="Pool MSISDN kosong setelah filter teritori dan eksklusi nomor CC.",
        )

    results_per_channel: Dict[str, Tuple[pd.DataFrame, int]] = {}

    if req.channel_mode == 'HYBRID':
        fallback_ch = req.fallback_channel
        tarif_wa = int(req.tarif_wa)
        tarif_fb = int(req.tarif_fallback)

        if tarif_wa <= 0 or tarif_fb <= 0:
            raise HTTPException(status_code=400, detail="Tarif WA dan tarif fallback harus lebih dari Rp 0.")

        min_budget = min(tarif_wa, tarif_fb)
        if req.budget < min_budget:
            raise HTTPException(
                status_code=400,
                detail=f"Budget minimal untuk mode Hybrid adalah Rp {min_budget:,}.",
            )

        sel_wa = ambil_msisdn_seimbang(
            df[df['__is_wa__']].copy(),
            has_teritori,
            req.budget // tarif_wa,
            mode_teritori,
            priority_list,
        )
        sisa_setelah_wa = req.budget - (len(sel_wa) * tarif_wa)
        sel_fb = ambil_msisdn_seimbang(
            df[~df['__is_wa__']].copy(),
            has_teritori,
            sisa_setelah_wa // tarif_fb,
            mode_teritori,
            priority_list,
        )

        results_per_channel['WA'] = (sel_wa, tarif_wa)
        results_per_channel[fallback_ch] = (sel_fb, tarif_fb)
    else:
        tarif_ch = int(req.tarif_wa) if req.channel_mode == 'WA' else int(req.tarif_fallback)
        if tarif_ch <= 0:
            raise HTTPException(
                status_code=400,
                detail=f"Tarif untuk channel {req.channel_mode} harus lebih dari Rp 0.",
            )
        if req.budget < tarif_ch:
            raise HTTPException(
                status_code=400,
                detail=f"Budget minimal untuk channel {req.channel_mode} adalah Rp {tarif_ch:,}.",
            )

        if req.channel_mode == 'WA':
            pool_ch = df[df['__is_wa__']].copy() if has_wa_col else df.copy()
        else:
            if has_wa_col and req.non_wa_only_for_non_wa_channel:
                pool_ch = df[~df['__is_wa__']].copy()
            else:
                pool_ch = df.copy()

        sel_ch = ambil_msisdn_seimbang(
            pool_ch,
            has_teritori,
            req.budget // tarif_ch,
            mode_teritori,
            priority_list,
        )
        results_per_channel[req.channel_mode] = (sel_ch, tarif_ch)

    total_broadcast = 0
    total_cost = 0
    channel_breakdown: List[Dict[str, Any]] = []

    for ch_name, (df_sel, tarif) in results_per_channel.items():
        cnt = int(len(df_sel))
        biaya_ch = cnt * tarif
        total_broadcast += cnt
        total_cost += biaya_ch
        channel_breakdown.append({
            "channel": ch_name,
            "count": cnt,
            "tarif": tarif,
            "cost": biaya_ch,
        })

    if total_broadcast == 0:
        raise HTTPException(
            status_code=400,
            detail="Tidak ada MSISDN yang terpilih dari pool untuk kombinasi channel, kuota, dan budget ini.",
        )

    # Audit distribusi teritori
    territory_audit: List[Dict[str, Any]] = []
    if has_teritori:
        audit_df = pd.DataFrame({'Pool_Total': df['__teritori__'].value_counts()})
        if priority_list:
            audit_df['Status'] = audit_df.index.map(
                lambda x: 'PRIORITAS' if x in priority_list else 'Lainnya'
            )
        for ch_name, (df_sel, _) in results_per_channel.items():
            audit_df[f'Terpilih_{ch_name}'] = df_sel['__teritori__'].value_counts()
        audit_df = audit_df.fillna(0)
        for col_name in audit_df.columns:
            if col_name != 'Status':
                audit_df[col_name] = audit_df[col_name].astype(int)
        ch_cols = [f'Terpilih_{ch}' for ch in results_per_channel.keys()]
        audit_df['Total_Terpilih'] = audit_df[ch_cols].sum(axis=1)
        sort_cols = ['Status', 'Total_Terpilih'] if 'Status' in audit_df.columns else ['Total_Terpilih']
        audit_df = audit_df.sort_values(by=sort_cols, ascending=[False] * len(sort_cols))

        for ter_name, row in audit_df.iterrows():
            territory_audit.append({
                "territory": str(ter_name),
                "pool": int(row['Pool_Total']),
                "selected_total": int(row['Total_Terpilih']),
            })

    # Simpan file output ke Google Drive (auto-timestamp jika nama file sudah ada)
    os.makedirs(active_folder, exist_ok=True)
    ext_out = '.txt' if req.output_format == 'txt' else '.csv'
    saved_files: List[Dict[str, Any]] = []

    def simpan_output(msisdn_list: List[str], nama_tanpa_ext: str) -> pd.DataFrame:
        out_df = pd.DataFrame({'msisdn': cc_list + msisdn_list})
        fpath = os.path.join(active_folder, f"{nama_tanpa_ext}{ext_out}")

        if os.path.exists(fpath):
            ts = datetime.now().strftime('%H%M%S')
            fpath = os.path.join(active_folder, f"{nama_tanpa_ext}_{ts}{ext_out}")
            counter = 1
            while os.path.exists(fpath):
                fpath = os.path.join(active_folder, f"{nama_tanpa_ext}_{ts}_{counter}{ext_out}")
                counter += 1

        out_df.to_csv(fpath, index=False)
        saved_files.append({
            "filename": os.path.basename(fpath),
            "rows": int(len(out_df)),
            "path": fpath,
            "bulan": bulan_session,
        })
        return out_df

    preview_df = pd.DataFrame({'msisdn': []})

    try:
        if req.channel_mode == 'HYBRID':
            if req.hybrid_output_option in ('merge', 'both'):
                all_msisdn: List[str] = []
                for _, (df_sel, _) in results_per_channel.items():
                    all_msisdn.extend(df_sel['__msisdn_clean__'].tolist())
                preview_df = simpan_output(all_msisdn, campaign_name)

            if req.hybrid_output_option in ('split', 'both'):
                for ch_name, (df_sel, _) in results_per_channel.items():
                    if len(df_sel) > 0:
                        out_ch_df = simpan_output(
                            df_sel['__msisdn_clean__'].tolist(),
                            f"{campaign_name}_{ch_name}",
                        )
                        if preview_df.empty:
                            preview_df = out_ch_df
        else:
            df_sel, _ = results_per_channel[req.channel_mode]
            preview_df = simpan_output(df_sel['__msisdn_clean__'].tolist(), campaign_name)
    except OSError as exc:
        raise HTTPException(
            status_code=500,
            detail=f"Gagal menyimpan file output ke Google Drive ({active_folder}): {exc}",
        ) from exc

    preview_top_10 = preview_df['msisdn'].head(10).astype(str).tolist()

    return {
        "status": "success",
        "summary": {
            "campaign_name": campaign_name,
            "total_broadcast": total_broadcast,
            "total_cost": total_cost,
            "remaining_budget": int(req.budget - total_cost),
            "cc_count": len(cc_list),
        },
        "channel_breakdown": channel_breakdown,
        "territory_audit": territory_audit,
        "saved_files": saved_files,
        "preview_top_10": preview_top_10,
    }


@api_router.get("/download")
def download_generated_file(
    bulan: str = Query(..., description="Nama folder bulan asal file hasil generate"),
    filename: str = Query(..., description="Nama file hasil generate (.csv atau .txt)"),
) -> FileResponse:
    """Mengunduh satu file hasil generate (.csv / .txt) secara langsung dari Google Drive."""
    _, active_folder = resolve_active_campaign_folder(
        BASE_CAMPAIGN_DIR,
        bulan,
        create_if_missing=False,
    )
    target_path, safe_name, media_type = resolve_download_file_path(active_folder, filename)
    return FileResponse(
        path=target_path,
        filename=safe_name,
        media_type=media_type,
    )


@api_router.post("/download-zip")
def download_generated_zip(req: DownloadZipRequest) -> Response:
    """Mengemas beberapa file hasil generate ke dalam ZIP in-memory tanpa menulis file .zip ke Google Drive."""
    if not req.filenames:
        raise HTTPException(
            status_code=400,
            detail="Pilih minimal 1 file untuk diunduh dalam format ZIP.",
        )

    _, active_folder = resolve_active_campaign_folder(
        BASE_CAMPAIGN_DIR,
        req.bulan,
        create_if_missing=False,
    )

    validated_files: List[Tuple[str, str]] = []
    seen_names = set()
    for fname in req.filenames:
        target_path, safe_name, _ = resolve_download_file_path(active_folder, fname)
        if safe_name not in seen_names:
            seen_names.add(safe_name)
            validated_files.append((target_path, safe_name))

    if not validated_files:
        raise HTTPException(
            status_code=400,
            detail="Tidak ada file valid yang dapat dikemas ke dalam ZIP.",
        )

    raw_archive = (req.archive_name or "campaign_output").strip()
    clean_archive = sanitize_filename(raw_archive) or "campaign_output"
    if clean_archive.lower().endswith(".zip"):
        stem = clean_archive[:-4]
        safe_zip_name = f"{stem}.zip" if stem else "campaign_output.zip"
    else:
        safe_zip_name = f"{clean_archive}.zip"

    zip_buffer = io.BytesIO()
    try:
        with zipfile.ZipFile(zip_buffer, mode="w", compression=zipfile.ZIP_DEFLATED) as zf:
            for target_path, arc_name in validated_files:
                zf.write(target_path, arcname=arc_name)
    except OSError as exc:
        raise HTTPException(
            status_code=500,
            detail=f"Gagal membaca file output saat membuat arsip ZIP: {exc}",
        ) from exc

    zip_bytes = zip_buffer.getvalue()
    return Response(
        content=zip_bytes,
        media_type="application/zip",
        headers={
            "Content-Disposition": f'attachment; filename="{safe_zip_name}"',
        },
    )


app.include_router(api_router)


# ==============================================================================
# 7. RUNNER GOOGLE COLAB (NEST_ASYNCIO + PYNGROK + UVICORN)
# ==============================================================================
def start_colab_server(port: int = 8000) -> None:
    """Menjalankan server FastAPI dan membuka tunnel HTTPS publik melalui Ngrok."""
    import asyncio
    import nest_asyncio
    import uvicorn

    public_url = f"http://127.0.0.1:{port}"
    disable_ngrok = os.environ.get("DISABLE_NGROK", "").strip().lower() in ("1", "true", "yes")

    if not disable_ngrok:
        try:
            from pyngrok import ngrok  # type: ignore

            ngrok_token = _get_secret_or_env("NGROK_AUTHTOKEN")
            if ngrok_token:
                ngrok.set_auth_token(ngrok_token)
            else:
                print(
                    "[PERINGATAN] NGROK_AUTHTOKEN belum diatur di Colab Secrets / environment variable.\n"
                    "             Silakan tambahkan NGROK_AUTHTOKEN agar tunnel Ngrok berjalan stabil."
                )

            ngrok.kill()
            tunnel = ngrok.connect(port, "http")
            public_url = tunnel.public_url
            if public_url.startswith("http://"):
                public_url = public_url.replace("http://", "https://", 1)
        except Exception as exc:
            print(f"[PERINGATAN] Tunnel Ngrok gagal dijalankan ({exc}). Server tetap aktif secara lokal.")

    print("\n" + "=" * 74)
    print(" WL CAMPAIGN AUTOMATION BACKEND SIAP DIGUNAKAN")
    print("=" * 74)
    print(f" Base Drive Dir   : {BASE_CAMPAIGN_DIR}")
    print(f" Public Ngrok URL : {public_url}")
    print(f" X-API-Key        : {API_KEY}")
    print("=" * 74)
    print(" Salin 'Public Ngrok URL' dan 'X-API-Key' di atas ke Web UI Dashboard.\n")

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
