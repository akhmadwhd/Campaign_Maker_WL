"""
Campaign Report Service - Migrasi penuh logika bisnis reference_report_script.py
dengan eksekusi asynchronous (REPORT_JOBS + threading.Lock), validasi path aman,
pencatatan tab Sync_Logs, serta pembersihan RAM (gc.collect) di blok finally.
"""

import gc
import glob
import os
import re
import threading
import uuid
import zipfile
from datetime import datetime
from typing import Any, Callable, Dict, List, Literal, Optional, Tuple

import pandas as pd
from fastapi import HTTPException
from pydantic import BaseModel

try:
    import gspread  # type: ignore
except ImportError:
    gspread = None  # type: ignore

from services import get_secret_or_env, safe_join_path

# ==============================================================================
# 1. KONFIGURASI DASAR & REFERENSI WILAYAH SULAWESI (25 CLUSTER RESMI)
# ==============================================================================
NAMA_BULAN_ID = {
    1: "Januari", 2: "Februari", 3: "Maret", 4: "April",
    5: "Mei", 6: "Juni", 7: "Juli", 8: "Agustus",
    9: "September", 10: "Oktober", 11: "November", 12: "Desember",
}

CHANNEL_UNIT_BUDGET = {
    "SMS": 100.0,
    "POPUP": 100.0,
    "WA": 605.0,
}

SYNC_LOG_COLUMNS = [
    "sync_id",
    "synced_at",
    "active_month",
    "active_year",
    "campaigns_processed",
    "total_wl_broadcast",
    "total_taker",
    "overall_tur_pct",
    "total_budget",
    "total_revenue",
    "overall_ccr_pct",
    "loc_wl",
    "loc_master",
    "loc_subs",
    "loc_unknown",
    "status",
    "notes",
]

ref_lokasi_data = [
    ("SULAWESI", "BONE", "BONE"),
    ("SULAWESI", "BONE", "BULUKUMBA"),
    ("SULAWESI", "BONE", "WAJO SOPENG"),
    ("SULAWESI", "KENDARI", "KENDARI"),
    ("SULAWESI", "KENDARI", "KOLAKA"),
    ("SULAWESI", "KENDARI", "WAKATOBI"),
    ("SULAWESI", "MAKASSAR", "BARRU MAROS"),
    ("SULAWESI", "MAKASSAR", "GOWA"),
    ("SULAWESI", "MAKASSAR", "MAKASSAR TIMUR"),
    ("SULAWESI", "MANADO", "BITUNG MINAHASA"),
    ("SULAWESI", "MANADO", "BOLAANG MONGONDOW"),
    ("SULAWESI", "MANADO", "GORONTALO"),
    ("SULAWESI", "MANADO", "KOTAMOBAGU"),
    ("SULAWESI", "MANADO", "MANADO TALAUD"),
    ("SULAWESI", "PALU", "BANGGAI"),
    ("SULAWESI", "PALU", "MOROWALI"),
    ("SULAWESI", "PALU", "PALU DONGGALA"),
    ("SULAWESI", "PALU", "PARIGI TOLI"),
    ("SULAWESI", "PARE-PARE", "LUWU PALOPO"),
    ("SULAWESI", "PARE-PARE", "MAMUJU MAJENE"),
    ("SULAWESI", "PARE-PARE", "PARE SIDRAP"),
    ("SULAWESI", "PARE-PARE", "TORAJA"),
    ("SULAWESI", "TERNATE", "HALMAHERA MOROTAI"),
    ("SULAWESI", "TERNATE", "HALMAHERA TIDORE"),
    ("SULAWESI", "TERNATE", "TERNATE"),
]

df_ref_lokasi = pd.DataFrame(ref_lokasi_data, columns=["REGION", "BRANCH", "CLUSTER"])
df_ref_lokasi["CLUSTER"] = df_ref_lokasi["CLUSTER"].str.upper().str.strip()
allowed_clusters = set(df_ref_lokasi["CLUSTER"])
cluster_to_branch = dict(zip(df_ref_lokasi["CLUSTER"], df_ref_lokasi["BRANCH"]))
cluster_to_region = dict(zip(df_ref_lokasi["CLUSTER"], df_ref_lokasi["REGION"]))

city_to_cluster_mapping = {
    "BONE": "BONE", "SINJAI": "BONE",
    "BULUKUMBA": "BULUKUMBA", "BANTAENG": "BULUKUMBA", "SELAYAR": "BULUKUMBA",
    "WAJO": "WAJO SOPENG", "SOPENG": "WAJO SOPENG", "SOPPENG": "WAJO SOPENG",
    "KENDARI": "KENDARI", "KONAWE": "KENDARI",
    "KOLAKA": "KOLAKA", "BOMBANA": "KOLAKA",
    "WAKATOBI": "WAKATOBI", "BAUBAU": "WAKATOBI", "BAU-BAU": "WAKATOBI", "BUTON": "WAKATOBI", "MUNA": "WAKATOBI",
    "MAROS": "BARRU MAROS", "BARRU": "BARRU MAROS", "PANGKEP": "BARRU MAROS", "PANGKAJENE": "BARRU MAROS",
    "GOWA": "GOWA", "TAKALAR": "GOWA", "JENEPONTO": "GOWA",
    "MAKASSAR": "MAKASSAR TIMUR", "KOTA MAKASSAR": "MAKASSAR TIMUR",
    "MANADO": "MANADO TALAUD", "TALAUD": "MANADO TALAUD", "SANGIHE": "MANADO TALAUD", "SITARO": "MANADO TALAUD",
    "BITUNG": "BITUNG MINAHASA", "MINAHASA": "BITUNG MINAHASA", "TOMOHON": "BITUNG MINAHASA",
    "BOLAANG MONGONDOW": "BOLAANG MONGONDOW", "BOLMONG": "BOLAANG MONGONDOW",
    "KOTAMOBAGU": "KOTAMOBAGU",
    "GORONTALO": "GORONTALO", "BOALEMO": "GORONTALO", "POHUWATO": "GORONTALO", "BONE BOLANGO": "GORONTALO",
    "BANGGAI": "BANGGAI", "LUWUK": "BANGGAI",
    "MOROWALI": "MOROWALI", "TOJO UNA-UNA": "MOROWALI", "POSO": "MOROWALI",
    "PALU": "PALU DONGGALA", "DONGGALA": "PALU DONGGALA", "SIGI": "PALU DONGGALA",
    "PARIGI": "PARIGI TOLI", "TOLI": "PARIGI TOLI", "TOLITOLI": "PARIGI TOLI", "BUOL": "PARIGI TOLI",
    "LUWU": "LUWU PALOPO", "PALOPO": "LUWU PALOPO",
    "MAMUJU": "MAMUJU MAJENE", "MAJENE": "MAMUJU MAJENE", "POLEWALI": "MAMUJU MAJENE", "POLMAN": "MAMUJU MAJENE", "MAMASA": "MAMUJU MAJENE", "PASANGKAYU": "MAMUJU MAJENE",
    "PARE": "PARE SIDRAP", "PAREPARE": "PARE SIDRAP", "SIDRAP": "PARE SIDRAP", "SIDENRENG": "PARE SIDRAP", "PINRANG": "PARE SIDRAP", "ENREKANG": "PARE SIDRAP",
    "TORAJA": "TORAJA",
    "HALMAHERA UTARA": "HALMAHERA MOROTAI", "HALMAHERA TIMUR": "HALMAHERA MOROTAI", "MOROTAI": "HALMAHERA MOROTAI",
    "TIDORE": "HALMAHERA TIDORE", "HALMAHERA BARAT": "HALMAHERA TIDORE", "HALMAHERA TENGAH": "HALMAHERA TIDORE", "HALMAHERA SELATAN": "HALMAHERA TIDORE", "SULA": "HALMAHERA TIDORE", "TALIABU": "HALMAHERA TIDORE",
    "TERNATE": "TERNATE",
}

SORTED_CITY_MAPPING = sorted(city_to_cluster_mapping.items(), key=lambda x: len(x[0]), reverse=True)

# State Manajemen Job Asynchronous
REPORT_JOBS: Dict[str, Dict[str, Any]] = {}
REPORT_JOBS_LOCK = threading.Lock()
REPORT_EXECUTION_LOCK = threading.Lock()
MAX_REPORT_JOBS = 20


# ==============================================================================
# 2. MODEL REQUEST (PYDANTIC)
# ==============================================================================
class ReportRunRequest(BaseModel):
    bulan: Optional[str] = None
    selection: str = "ALL"
    selected_programs: Optional[List[str]] = None
    run_output_1: bool = True
    run_output_2: bool = True
    upsert_gsheet: bool = True


# ==============================================================================
# 3. FUNGSI UTILITAS PEMETAAN, PARSING, & LOADER FILE
# ==============================================================================
def resolve_cluster(val: Any, is_city: bool = True) -> str:
    val_upper = str(val).upper().strip()
    if val_upper in ("", "NAN", "NONE", "NULL", "UNKNOWN"):
        return "UNKNOWN"
    if val_upper in allowed_clusters:
        return val_upper
    if is_city:
        for key, cluster_target in SORTED_CITY_MAPPING:
            if key in val_upper:
                return cluster_target
    for official_cluster in allowed_clusters:
        if val_upper in official_cluster or official_cluster in val_upper:
            return official_cluster
    return "UNKNOWN"


def parse_date_parts(val: Any) -> Optional[Tuple[int, int, int, str]]:
    val_str = str(val).strip()
    if val_str.upper() in ("", "NAN", "NONE", "NULL", "UNKNOWN_DATE"):
        return None
    parsed = pd.to_datetime(val_str, errors="coerce", dayfirst=True)
    if pd.notna(parsed):
        return (int(parsed.year), int(parsed.month), int(parsed.day), parsed.strftime("%Y-%m-%d"))
    return None


def extract_date_from_program(
    program_name: Any,
    default_year: Optional[int] = None,
) -> Optional[Tuple[int, int, int, str]]:
    program_str = str(program_name).lower()
    target_year = default_year if default_year else datetime.now().year
    bulan_map = {
        "jan": 1, "feb": 2, "mar": 3, "apr": 4, "mei": 5, "may": 5, "jun": 6,
        "jul": 7, "agt": 8, "aug": 8, "sep": 9, "okt": 10, "oct": 10, "nov": 11, "des": 12, "dec": 12,
    }
    patterns = [r"(\d{1,2})_([a-z]{3})", r"(\d{1,2})(?:-\d{1,2})?\s+([a-z]{3,})"]
    for pattern in patterns:
        match = re.search(pattern, program_str)
        if match:
            day = int(match.group(1))
            month_str = match.group(2)[:3]
            if month_str in bulan_map:
                month_num = bulan_map[month_str]
                return (target_year, month_num, day, f"{target_year}-{month_num:02d}-{day:02d}")
    return None


def clean_msisdn(series: pd.Series) -> pd.Series:
    s = series.fillna("").astype(str).str.strip()
    s = s.str.replace(r"\.0$", "", regex=True)

    sci_mask = s.str.contains(r"e\+", case=False, regex=True)
    if sci_mask.any():
        s.loc[sci_mask] = s.loc[sci_mask].apply(
            lambda v: f"{int(float(v))}" if re.match(r"^[\d\.]+e\+\d+$", v.lower()) else v
        )

    digits = s.str.replace(r"\D", "", regex=True)
    digits = digits.str.replace(r"^08", "628", regex=True)
    digits = digits.str.replace(r"^8(\d{8,})$", r"628\1", regex=True)
    return digits


def _normalize_headerless_df(df: Optional[pd.DataFrame]) -> Optional[pd.DataFrame]:
    if df is None or df.empty:
        return df
    first_col_name = str(df.columns[0]).strip()
    if first_col_name.endswith(".0"):
        first_col_name = first_col_name[:-2]
    if re.match(r"^(08|628|8)\d{7,12}$", re.sub(r"\D", "", first_col_name)):
        row_0 = pd.DataFrame([list(df.columns)], columns=range(len(df.columns)))
        df_body = df.copy()
        df_body.columns = range(len(df.columns))
        df_fixed = pd.concat([row_0, df_body], ignore_index=True)
        col_names = ["msisdn"] + [f"col_{i}" for i in range(1, len(df_fixed.columns))]
        df_fixed.columns = col_names
        return df_fixed
    return df


def detect_csv_separator(file_path: str, forced_sep: Optional[str] = None) -> str:
    if forced_sep:
        return forced_sep
    try:
        with open(file_path, "r", encoding="utf-8", errors="ignore") as f:
            sample = "".join([f.readline() for _ in range(5)])
        for candidate in ["#", "|", ";", "\t", ","]:
            if candidate in sample:
                return candidate
    except Exception:
        pass
    return ","


def load_file(
    file_path: Optional[str],
    forced_sep: Optional[str] = None,
    needed_keywords: Optional[List[str]] = None,
    log_fn: Optional[Callable[[str], None]] = None,
) -> Optional[pd.DataFrame]:
    if not file_path or not os.path.exists(str(file_path)):
        return None
    file_path = str(file_path).strip()
    lower_path = file_path.lower()

    try:
        if lower_path.endswith(".zip"):
            with zipfile.ZipFile(file_path, "r") as zf:
                valid_members = [
                    m for m in zf.namelist()
                    if not m.endswith("/")
                    and not os.path.basename(m).startswith(".")
                    and m.lower().endswith((".csv", ".xlsx", ".xls", ".txt", ".tsv"))
                ]
                if not valid_members:
                    return None
                target_member = valid_members[0]
                with zf.open(target_member) as f:
                    if target_member.lower().endswith((".xlsx", ".xls")):
                        df = pd.read_excel(f, dtype=str)
                    else:
                        df = pd.read_csv(f, sep=None, engine="python", on_bad_lines="skip", dtype=str)
                    return _normalize_headerless_df(df)

        if lower_path.endswith((".xlsx", ".xls", ".xlsb", ".ods")):
            xl = pd.ExcelFile(file_path)
            for sheet_nm in xl.sheet_names:
                df_sheet = pd.read_excel(xl, sheet_name=sheet_nm, dtype=str)
                if df_sheet is not None and not df_sheet.empty:
                    return _normalize_headerless_df(df_sheet)
            return None

        if lower_path.endswith(".parquet"):
            df = pd.read_parquet(file_path).astype(str)
            return _normalize_headerless_df(df)

        sep_detected = detect_csv_separator(file_path, forced_sep=forced_sep)

        usecols_fn = None
        if needed_keywords:
            header_preview = pd.read_csv(file_path, sep=sep_detected, nrows=2, dtype=str, low_memory=False)
            if len(header_preview.columns) > 1:
                matched_cols = [
                    col for col in header_preview.columns
                    if any(kw in str(col).strip().lower() for kw in needed_keywords)
                ]
                if matched_cols:
                    usecols_fn = matched_cols

        df = pd.read_csv(
            file_path,
            sep=sep_detected,
            dtype=str,
            usecols=usecols_fn,
            on_bad_lines="skip",
            low_memory=False,
        )
        return _normalize_headerless_df(df)

    except Exception as exc:
        if log_fn:
            log_fn(f" [ERROR] Gagal membaca {os.path.basename(file_path)}: {exc}")
        return None


def first_valid(*values: Any) -> str:
    for v in values:
        v_clean = str(v).upper().strip() if v is not None else ""
        if v_clean not in ("", "NAN", "NONE", "NULL", "UNKNOWN"):
            return v_clean
    return ""


def lookup_location_priority(
    msisdn: str,
    wl_city: str = "",
    wl_cluster: str = "",
    wl_branch: str = "",
    wl_region: str = "",
    master_city: str = "",
    master_cluster: str = "",
    master_branch: str = "",
    master_region: str = "",
    subs_loc_map: Optional[Dict[str, Tuple[str, str, str, str]]] = None,
) -> Tuple[str, str, str, str]:
    """Prioritas mutlak pencarian lokasi: 1. File WL -> 2. File Master -> 3. File subs_site."""
    loc_map = subs_loc_map or {}
    s_city, s_clus, s_branch, s_reg = loc_map.get(msisdn, ("", "", "", ""))

    raw_cluster = first_valid(wl_cluster, master_cluster, s_clus)
    raw_city = first_valid(wl_city, master_city, s_city)

    resolved_clus = resolve_cluster(raw_cluster, is_city=True)
    if resolved_clus == "UNKNOWN" and raw_city:
        resolved_clus = resolve_cluster(raw_city, is_city=True)

    final_cluster = resolved_clus if resolved_clus != "UNKNOWN" else raw_cluster
    final_city = raw_city if raw_city else final_cluster
    final_branch = first_valid(
        cluster_to_branch.get(resolved_clus, ""),
        wl_branch, master_branch, s_branch,
    )
    final_region = first_valid(
        cluster_to_region.get(resolved_clus, ""),
        wl_region, master_region, s_reg,
    )
    return final_city, final_cluster, final_branch, final_region


def parse_campaign_selection(raw_choice: str, candidates: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    choice = (raw_choice or "").strip()
    if not choice or choice.upper() == "ALL":
        return candidates
    if choice.upper() in ("0", "BATAL", "EXIT", "QUIT"):
        return []

    selected_indices: List[int] = []
    tokens = [t.strip() for t in choice.split(",") if t.strip()]
    is_numeric_mode = bool(tokens) and all(re.match(r"^\d+(-\d+)?$", t) for t in tokens)

    if is_numeric_mode:
        for token in tokens:
            if "-" in token:
                start_s, end_s = token.split("-", 1)
                start_i, end_i = int(start_s), int(end_s)
                if start_i > end_i:
                    start_i, end_i = end_i, start_i
                for num in range(start_i, end_i + 1):
                    if 1 <= num <= len(candidates) and (num - 1) not in selected_indices:
                        selected_indices.append(num - 1)
            else:
                num = int(token)
                if 1 <= num <= len(candidates) and (num - 1) not in selected_indices:
                    selected_indices.append(num - 1)
        return [candidates[i] for i in selected_indices]

    kw = choice.lower()
    return [
        item for item in candidates
        if kw in item["program"].lower() or kw in item["search_keyword"].lower()
    ]


# ==============================================================================
# 4. KEAMANAN PATH, FOLDER BULAN & AUTENTIKASI GOOGLE SHEETS (LAZY)
# ==============================================================================
def _resolve_subfolder_ci(parent_dir: str, target_sub: str) -> str:
    if os.path.isdir(parent_dir):
        for item in os.listdir(parent_dir):
            try:
                full_p = safe_join_path(parent_dir, item)
            except ValueError:
                continue
            if os.path.isdir(full_p) and item.lower() == target_sub.lower():
                return full_p
    return safe_join_path(parent_dir, target_sub)


def list_available_months(root_dir: str) -> List[str]:
    if not os.path.isdir(root_dir):
        return []
    bulan_order = {name.lower(): idx for idx, name in NAMA_BULAN_ID.items()}
    dirs = [
        d for d in os.listdir(root_dir)
        if os.path.isdir(os.path.join(root_dir, d)) and not d.startswith(".")
    ]
    dirs.sort(key=lambda x: (bulan_order.get(x.lower(), 99), x.lower()))
    return dirs


def resolve_active_month_folder(
    root_dir: str,
    bulan: Optional[str] = None,
    log_fn: Optional[Callable[[str], None]] = None,
) -> Tuple[str, int, str, str]:
    """Menentukan folder bulan aktif (override parameter `bulan` atau auto-detect 12 bulan mundur)."""
    if not os.path.isdir(root_dir):
        raise FileNotFoundError(f"Root folder campaign tidak ditemukan: {root_dir}")

    now = datetime.now()
    curr_month = now.month
    curr_year = now.year
    curr_month_name = NAMA_BULAN_ID[curr_month]
    bulan_num_map = {name.lower(): num for num, name in NAMA_BULAN_ID.items()}

    existing_dirs = [
        d for d in os.listdir(root_dir)
        if os.path.isdir(os.path.join(root_dir, d)) and not d.startswith(".")
    ]
    dir_lookup = {d.lower(): d for d in existing_dirs}

    bulan_clean = (bulan or "").strip()
    if bulan_clean:
        if (
            ".." in bulan_clean
            or "/" in bulan_clean
            or "\\" in bulan_clean
            or "\x00" in bulan_clean
        ):
            raise ValueError("Nama folder bulan tidak valid.")

        matched_dir = dir_lookup.get(bulan_clean.lower())
        if not matched_dir:
            raise FileNotFoundError(f"Folder bulan '{bulan_clean}' tidak ditemukan di: {root_dir}")

        candidate_base = safe_join_path(root_dir, matched_dir)
        candidate_res = _resolve_subfolder_ci(candidate_base, "Resource")
        m_num = bulan_num_map.get(matched_dir.lower(), curr_month)
        m_year = curr_year - 1 if m_num > curr_month else curr_year

        if log_fn:
            log_fn(f"[FOLDER BULAN] Menggunakan bulan pilihan: '{matched_dir}' ({m_year}).")
        return matched_dir, m_year, candidate_base, candidate_res

    for offset in range(12):
        m_num = ((curr_month - 1 - offset) % 12) + 1
        m_year = curr_year - 1 if (offset > 0 and m_num > curr_month) else curr_year
        m_name = NAMA_BULAN_ID[m_num]
        actual_dir = dir_lookup.get(m_name.lower(), m_name)

        try:
            candidate_base = safe_join_path(root_dir, actual_dir)
            candidate_res = _resolve_subfolder_ci(candidate_base, "Resource")
        except ValueError:
            continue

        if os.path.isdir(candidate_base) and os.path.isdir(candidate_res):
            has_files = any(
                os.path.isfile(os.path.join(candidate_res, f))
                for f in os.listdir(candidate_res)
            )
            if has_files:
                if log_fn:
                    if offset > 0:
                        log_fn(
                            f"[AUTO-DETECT] Folder '{curr_month_name}' (atau subfolder Resource-nya) "
                            f"belum dibuat/kosong -> otomatis mengolah folder '{actual_dir}'."
                        )
                    else:
                        log_fn(f"[AUTO-DETECT] Folder bulan berjalan '{actual_dir}' ditemukan dan siap diproses.")
                return actual_dir, m_year, candidate_base, candidate_res

    for offset in range(12):
        m_num = ((curr_month - 1 - offset) % 12) + 1
        m_year = curr_year - 1 if (offset > 0 and m_num > curr_month) else curr_year
        m_name = NAMA_BULAN_ID[m_num]
        actual_dir = dir_lookup.get(m_name.lower(), m_name)

        try:
            candidate_base = safe_join_path(root_dir, actual_dir)
            candidate_res = _resolve_subfolder_ci(candidate_base, "Resource")
        except ValueError:
            continue

        if os.path.isdir(candidate_base):
            if log_fn:
                log_fn(f"[AUTO-DETECT] Menggunakan folder '{actual_dir}' (folder Resource belum berisi file).")
            return actual_dir, m_year, candidate_base, candidate_res

    raise FileNotFoundError(f"Tidak ditemukan folder bulan yang valid di: {root_dir}")


def get_latest_file(
    directory: str,
    prefix_pattern: str,
    root_dir: Optional[str] = None,
    log_fn: Optional[Callable[[str], None]] = None,
) -> str:
    if not directory or not os.path.isdir(directory):
        return ""

    matched_files: List[str] = []
    for ext in ("csv", "xlsx", "xls", "txt", "zip"):
        search_pattern = os.path.join(directory, f"{prefix_pattern}.{ext}")
        for fpath in glob.glob(search_pattern):
            try:
                base_check = root_dir or directory
                rel_p = os.path.relpath(os.path.realpath(fpath), os.path.realpath(base_check))
                safe_p = safe_join_path(base_check, rel_p)
                if os.path.isfile(safe_p):
                    matched_files.append(safe_p)
            except ValueError:
                continue

    if not matched_files:
        if log_fn:
            log_fn(f" [WARNING] File tidak ditemukan untuk pola: {prefix_pattern}.*")
        return ""

    latest_file = max(matched_files, key=os.path.getmtime)
    if log_fn:
        log_fn(f" [AUTO-DISCOVERY] {prefix_pattern}.* -> {os.path.basename(latest_file)}")
    return latest_file


def resolve_sheet_file_path(
    root_dir: str,
    raw_path: str,
    log_fn: Optional[Callable[[str], None]] = None,
) -> str:
    """Memvalidasi path dari Google Sheet agar tidak keluar dari BASE_CAMPAIGN_DIR."""
    cleaned = str(raw_path or "").replace("\n", "").replace("\r", "").strip()
    if not cleaned:
        return ""
    if "\x00" in cleaned:
        if log_fn:
            log_fn(f" [WARNING] Path tidak valid (null byte) ditolak: {cleaned}")
        return ""

    root_real = os.path.realpath(root_dir)
    if os.path.isabs(cleaned) or cleaned.startswith(("/", "\\")):
        target_real = os.path.realpath(cleaned)
        try:
            common = os.path.commonpath([root_real, target_real])
        except ValueError:
            common = ""
        if common != root_real or target_real == root_real:
            if log_fn:
                log_fn(f" [WARNING] Akses path di luar direktori campaign ditolak: {cleaned}")
            return ""
        rel_path = os.path.relpath(target_real, root_real)
        try:
            return safe_join_path(root_dir, rel_path)
        except ValueError:
            if log_fn:
                log_fn(f" [WARNING] Akses path di luar direktori campaign ditolak: {cleaned}")
            return ""

    try:
        return safe_join_path(root_dir, cleaned)
    except ValueError:
        if log_fn:
            log_fn(f" [WARNING] Akses path traversal dari Sheet ditolak: {cleaned}")
        return ""


def get_gspread_client() -> Any:
    """Lazy initialization untuk gspread client (aman untuk Colab & lokal)."""
    if gspread is None:
        raise RuntimeError("Library 'gspread' belum terpasang di environment Python.")

    creds_file = get_secret_or_env("GOOGLE_APPLICATION_CREDENTIALS")
    if creds_file and os.path.isfile(creds_file):
        return gspread.service_account(filename=creds_file)

    try:
        from google.colab import auth as colab_auth  # type: ignore
        from google.auth import default as google_auth_default  # type: ignore

        colab_auth.authenticate_user()
        creds, _ = google_auth_default()
        return gspread.authorize(creds)
    except ImportError:
        pass

    default_sa = os.path.expanduser("~/.config/gspread/service_account.json")
    if os.path.isfile(default_sa):
        return gspread.service_account(filename=default_sa)

    try:
        from google.auth import default as google_auth_default  # type: ignore

        creds, _ = google_auth_default()
        return gspread.authorize(creds)
    except Exception as exc:
        raise RuntimeError(
            "Gagal autentikasi Google Sheets. Jalankan di Google Colab atau atur GOOGLE_APPLICATION_CREDENTIALS."
        ) from exc


def _get_required_spreadsheet_id() -> str:
    spreadsheet_id = get_secret_or_env("SPREADSHEET_ID")
    if not spreadsheet_id:
        raise RuntimeError(
            "Secret atau environment variable 'SPREADSHEET_ID' belum diatur. "
            "Silakan tambahkan SPREADSHEET_ID di Colab Secrets atau .env."
        )
    return spreadsheet_id


def _load_campaigns_from_sheet(
    gc_client: Any,
    spreadsheet_id: str,
    active_year: int,
) -> List[Dict[str, Any]]:
    spreadsheet = gc_client.open_by_key(spreadsheet_id)
    sheet = spreadsheet.sheet1

    raw_data = sheet.get_all_values()
    if not raw_data:
        raise ValueError("Google Sheet kosong!")

    headers = raw_data[0]
    clean_headers = [str(h).replace("\n", " ").replace("\r", "").strip().lower() for h in headers]
    df_config = pd.DataFrame(raw_data[1:], columns=clean_headers)

    col_prog = next((c for c in clean_headers if "program" in c), None)
    col_no = next((c for c in clean_headers if c == "no"), None)
    col_area = next((c for c in clean_headers if c == "area"), None)
    if not col_area:
        col_area = next((c for c in clean_headers if "area" in c), None)
    col_pkg = next((c for c in clean_headers if "package" in c), None)
    col_l4_voice = next((c for c in clean_headers if "voice" in c), None)
    col_l4_digital = next((c for c in clean_headers if "digital" in c), None)
    col_offer = next((c for c in clean_headers if "offer" in c), None)
    col_eksekusi = next((c for c in clean_headers if "eksekusi" in c), None)
    col_camp_id = next((c for c in clean_headers if "campaign_id" in c or "id_iklan" in c), None)
    col_date = next((c for c in clean_headers if any(k in c for k in ["tgl", "tanggal", "date"])), None)
    col_wl = next((c for c in clean_headers if c == "wl"), None)
    col_popup = next((c for c in clean_headers if "pop" in c), None)
    col_wa = next((c for c in clean_headers if c == "wa"), None)
    col_sms = next((c for c in clean_headers if c == "sms"), None)
    col_mms = next((c for c in clean_headers if c == "mms"), None)

    valid_campaigns: List[Dict[str, Any]] = []
    for _, row in df_config.iterrows():
        program = str(row[col_prog]).strip() if col_prog else ""
        if not program:
            program = str(row[col_no]).strip() if col_no else ""
        if not program or program.lower() == "nan":
            continue

        pkg_category = str(row[col_pkg]).replace("\n", " ").strip() if col_pkg else ""
        l4_voice_val = str(row[col_l4_voice]).replace("\n", " ").strip() if col_l4_voice else ""
        l4_digital_val = str(row[col_l4_digital]).replace("\n", " ").strip() if col_l4_digital else ""

        if l4_voice_val != "":
            master_type_key = "voice"
            search_keyword = l4_voice_val
        elif l4_digital_val != "":
            master_type_key = "digital"
            search_keyword = l4_digital_val
        elif pkg_category != "":
            master_type_key = "broadband"
            search_keyword = pkg_category
        else:
            continue

        area_val = str(row[col_area]).strip().lower() if col_area else ""
        include_in_output_2 = (area_val == "y") if col_area else True
        offer_custom = str(row[col_offer]).replace("\n", " ").strip() if col_offer else ""
        eksekusi_val = str(row[col_eksekusi]).strip() if col_eksekusi and str(row[col_eksekusi]).strip() else "REGIONAL"
        campaign_id_val = str(row[col_camp_id]).strip() if col_camp_id and str(row[col_camp_id]).strip() else program
        raw_date_val = str(row[col_date]).strip() if col_date else ""
        date_parts = (
            parse_date_parts(raw_date_val)
            if raw_date_val
            else extract_date_from_program(program, default_year=active_year)
        )

        valid_campaigns.append({
            "program": program,
            "master_type_key": master_type_key,
            "search_keyword": search_keyword,
            "offer_label": offer_custom if offer_custom else search_keyword,
            "penawaran_label": search_keyword,
            "eksekusi_val": eksekusi_val,
            "campaign_id_val": campaign_id_val,
            "date_parts": date_parts,
            "area_val": area_val,
            "include_in_output_2": include_in_output_2,
            "wl_path": str(row[col_wl]).replace("\n", "").strip() if col_wl else "",
            "channel_paths": {
                "POPUP": str(row[col_popup]).replace("\n", "").strip() if col_popup else "",
                "WA": str(row[col_wa]).replace("\n", "").strip() if col_wa else "",
                "SMS": str(row[col_sms]).replace("\n", "").strip() if col_sms else "",
                "MMS": str(row[col_mms]).replace("\n", "").strip() if col_mms else "",
            },
        })

    if not valid_campaigns:
        raise ValueError("Tidak ada campaign valid yang ditemukan di Google Sheet!")

    return valid_campaigns


def upsert_to_gsheet(
    spreadsheet_obj: Any,
    sheet_name: str,
    df_new: Optional[pd.DataFrame],
    key_col: str = "id_iklan",
    log_fn: Optional[Callable[[str], None]] = None,
) -> bool:
    if df_new is None or df_new.empty:
        if log_fn:
            log_fn(f" [SKIP] Data kosong untuk tab '{sheet_name}'.")
        return True

    df_incoming = df_new.copy()
    df_incoming = df_incoming.replace([float("inf"), -float("inf")], 0).fillna("")

    try:
        try:
            ws = spreadsheet_obj.worksheet(sheet_name)
            existing_values = ws.get_all_values()
        except gspread.WorksheetNotFound:
            ws = None
            existing_values = []

        if existing_values and len(existing_values) > 1:
            existing_headers = existing_values[0]
            df_existing = pd.DataFrame(existing_values[1:], columns=existing_headers)

            if key_col in df_existing.columns and key_col in df_incoming.columns:
                incoming_keys = set(df_incoming[key_col].astype(str).str.strip())
                df_existing = df_existing[
                    ~df_existing[key_col].astype(str).str.strip().isin(incoming_keys)
                ]

            df_combined = pd.concat([df_existing, df_incoming], ignore_index=True)
            ordered_cols = list(df_incoming.columns) + [
                c for c in df_existing.columns if c not in df_incoming.columns
            ]
            df_combined = df_combined[ordered_cols]
        else:
            df_combined = df_incoming

        df_combined = df_combined.replace([float("inf"), -float("inf")], 0).fillna("")

        total_rows = len(df_combined) + 1
        total_cols = len(df_combined.columns)

        if ws is None:
            ws = spreadsheet_obj.add_worksheet(
                title=sheet_name,
                rows=max(total_rows, 2),
                cols=max(total_cols, 1),
            )
        else:
            ws.resize(rows=max(total_rows, 2), cols=max(total_cols, 1))

        payload = [df_combined.columns.tolist()] + df_combined.values.tolist()
        ws.clear()
        ws.update(range_name="A1", values=payload, value_input_option="USER_ENTERED")
        if log_fn:
            log_fn(f" -> Tab '{sheet_name}' berhasil di-upsert. Total baris: {len(df_combined):,}")
        return True

    except gspread.exceptions.APIError as api_err:
        if log_fn:
            log_fn(f" [WARNING] Gagal upsert tab '{sheet_name}' ke Google Sheets: {api_err}")
        return False


def append_sync_log(
    spreadsheet_obj: Any,
    sync_record: Dict[str, Any],
    log_fn: Optional[Callable[[str], None]] = None,
) -> bool:
    """Menambahkan 1 baris metadata sinkronisasi ke tab Sync_Logs di Google Sheets."""
    try:
        try:
            ws = spreadsheet_obj.worksheet("Sync_Logs")
        except gspread.WorksheetNotFound:
            ws = spreadsheet_obj.add_worksheet(
                title="Sync_Logs",
                rows=100,
                cols=len(SYNC_LOG_COLUMNS),
            )
            ws.update(range_name="A1", values=[SYNC_LOG_COLUMNS], value_input_option="USER_ENTERED")

        first_row = ws.row_values(1)
        if not first_row or [str(c).strip() for c in first_row] != SYNC_LOG_COLUMNS:
            if not first_row:
                ws.update(range_name="A1", values=[SYNC_LOG_COLUMNS], value_input_option="USER_ENTERED")

        row_values = [sync_record.get(col, "") for col in SYNC_LOG_COLUMNS]
        ws.append_row(row_values, value_input_option="USER_ENTERED")
        if log_fn:
            log_fn(f" -> Log sinkronisasi dicatat ke tab 'Sync_Logs' (sync_id={sync_record.get('sync_id')}).")
        return True
    except gspread.exceptions.APIError as api_err:
        if log_fn:
            log_fn(f" [WARNING] Gagal menulis tab 'Sync_Logs': {api_err}")
        return False


# ==============================================================================
# 5. ENDPOINT HANDLERS: CAMPAIGN LIST, ASYNC RUNNER, STATUS & DOWNLOAD
# ==============================================================================
def list_report_campaigns(root_dir: str, bulan: Optional[str] = None) -> Dict[str, Any]:
    """Memindai folder bulan, resource terbaru, dan daftar program dari Google Sheet."""
    try:
        active_month, active_year, _, resource_dir = resolve_active_month_folder(root_dir, bulan=bulan)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc

    available_months = list_available_months(root_dir)
    if os.path.isdir(resource_dir):
        bb_path = get_latest_file(resource_dir, "broadband_taker_*", root_dir=root_dir)
        voice_path = get_latest_file(resource_dir, "voice_l4_*", root_dir=root_dir)
        digital_path = get_latest_file(resource_dir, "digital_*", root_dir=root_dir)
        subs_path = get_latest_file(resource_dir, "subs_site_*", root_dir=root_dir)
    else:
        bb_path = voice_path = digital_path = subs_path = ""

    try:
        spreadsheet_id = _get_required_spreadsheet_id()
        gc_client = get_gspread_client()
        valid_campaigns = _load_campaigns_from_sheet(gc_client, spreadsheet_id, active_year)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except RuntimeError as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(
            status_code=500,
            detail=f"Gagal membaca daftar campaign dari Google Sheets: {exc}",
        ) from exc

    campaigns_out = [
        {
            "index": idx,
            "program": c["program"],
            "campaign_id": c["campaign_id_val"],
            "master_type": c["master_type_key"],
            "search_keyword": c["search_keyword"],
            "offer_label": c["offer_label"],
            "date_str": c["date_parts"][3] if c["date_parts"] else "SKIP",
            "area": c["area_val"] or "-",
            "include_in_output_2": c["include_in_output_2"],
        }
        for idx, c in enumerate(valid_campaigns, start=1)
    ]

    return {
        "active_month": active_month,
        "active_year": active_year,
        "available_months": available_months,
        "resource_dir": resource_dir,
        "resource_files": {
            "broadband": os.path.basename(bb_path) if bb_path else "",
            "voice": os.path.basename(voice_path) if voice_path else "",
            "digital": os.path.basename(digital_path) if digital_path else "",
            "subs_site": os.path.basename(subs_path) if subs_path else "",
        },
        "total_campaigns": len(campaigns_out),
        "campaigns": campaigns_out,
    }


def _df_to_clean_records(df: Optional[pd.DataFrame]) -> List[Dict[str, Any]]:
    if df is None or df.empty:
        return []
    clean_df = df.replace([float("inf"), -float("inf")], 0).fillna("")
    records = clean_df.to_dict(orient="records")
    out: List[Dict[str, Any]] = []
    for rec in records:
        clean_rec: Dict[str, Any] = {}
        for k, v in rec.items():
            if hasattr(v, "item"):
                v = v.item()
            clean_rec[str(k)] = v
        out.append(clean_rec)
    return out


def _update_job(
    job_id: str,
    *,
    status: Optional[str] = None,
    progress_pct: Optional[int] = None,
    current_step: Optional[str] = None,
    log_msg: Optional[str] = None,
    started_at: Optional[str] = None,
    finished_at: Optional[str] = None,
    error: Optional[str] = None,
    result: Optional[Dict[str, Any]] = None,
    output_paths: Optional[Dict[str, Optional[str]]] = None,
) -> None:
    with REPORT_JOBS_LOCK:
        job = REPORT_JOBS.get(job_id)
        if not job:
            return
        if status is not None:
            job["status"] = status
        if progress_pct is not None:
            job["progress_pct"] = progress_pct
        if current_step is not None:
            job["current_step"] = current_step
        if log_msg is not None:
            job["logs"].append(log_msg)
        if started_at is not None:
            job["started_at"] = started_at
        if finished_at is not None:
            job["finished_at"] = finished_at
        if error is not None:
            job["error"] = error
        if result is not None:
            job["result"] = result
        if output_paths is not None:
            job["output_paths"] = output_paths


def _run_report_worker(job_id: str, root_dir: str, req: ReportRunRequest) -> None:
    def log(msg: str) -> None:
        _update_job(job_id, log_msg=msg)

    master_cache: Dict[str, Optional[pd.DataFrame]] = {}
    subs_loc_map: Dict[str, Tuple[str, str, str, str]] = {}
    df_active_master = None
    df_wl = None
    df_wl_valid = None
    df_t_prog = None
    df_final_report = pd.DataFrame()
    df_result = pd.DataFrame()
    df_summary = pd.DataFrame()
    df_channel_summary = pd.DataFrame()
    df_top_package = pd.DataFrame()
    df_champion_output = pd.DataFrame()
    df_champion_summary = pd.DataFrame()

    _update_job(job_id, current_step="Menunggu giliran eksekusi...")
    with REPORT_EXECUTION_LOCK:
        _update_job(
            job_id,
            status="running",
            progress_pct=5,
            current_step="Memeriksa folder bulan & konfigurasi Google Sheet...",
            started_at=datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        )
        try:
            spreadsheet_id = _get_required_spreadsheet_id()
            output_spreadsheet_id = get_secret_or_env("OUTPUT_SPREADSHEET_ID") or spreadsheet_id
            champion_spreadsheet_id = get_secret_or_env("CHAMPION_SPREADSHEET_ID")

            active_month, active_year, base_campaign_dir, resource_dir = resolve_active_month_folder(
                root_dir,
                bulan=req.bulan,
                log_fn=log,
            )

            output_cluster_excel = safe_join_path(
                base_campaign_dir,
                "Hasil_MultiChannel_Cluster_Report.xlsx",
            )
            output_champion_csv = safe_join_path(
                base_campaign_dir,
                "Hasil_Template_Champion.csv",
            )

            _update_job(job_id, progress_pct=12, current_step="Membaca daftar program dari Google Sheet...")
            gc_client = get_gspread_client()
            valid_campaigns = _load_campaigns_from_sheet(gc_client, spreadsheet_id, active_year)

            if req.selected_programs:
                wanted = {p.strip().lower() for p in req.selected_programs if p and p.strip()}
                selected_campaigns = [
                    c for c in valid_campaigns
                    if c["program"].lower() in wanted or c["campaign_id_val"].lower() in wanted
                ]
            else:
                selected_campaigns = parse_campaign_selection(req.selection, valid_campaigns)

            if not selected_campaigns:
                raise ValueError("Tidak ada campaign yang cocok atau terpilih untuk diproses.")

            log(f"[INFO] Memproses {len(selected_campaigns)} campaign di folder '{active_month} {active_year}'.")

            if not os.path.isdir(resource_dir):
                raise FileNotFoundError(f"Folder Resource tidak ditemukan: {resource_dir}")

            _update_job(job_id, progress_pct=18, current_step="Memindai file master & cadangan subs_site...")
            needed_types = {c["master_type_key"] for c in selected_campaigns}
            master_paths = {
                "broadband": get_latest_file(resource_dir, "broadband_taker_*", root_dir=root_dir, log_fn=log) if "broadband" in needed_types else "",
                "voice": get_latest_file(resource_dir, "voice_l4_*", root_dir=root_dir, log_fn=log) if "voice" in needed_types else "",
                "digital": get_latest_file(resource_dir, "digital_*", root_dir=root_dir, log_fn=log) if "digital" in needed_types else "",
            }
            path_subs_site = get_latest_file(resource_dir, "subs_site_*", root_dir=root_dir, log_fn=log)

            if path_subs_site and os.path.exists(path_subs_site):
                log(" [INFO] Memuat referensi cadangan 'subs_site'...")
                df_subs = load_file(
                    path_subs_site,
                    needed_keywords=[
                        "msisdn", "phone", "nomor", "subs",
                        "city", "kabupaten", "kota", "cluster", "clustr", "branch", "region",
                    ],
                    log_fn=log,
                )
                if df_subs is not None and not df_subs.empty:
                    df_subs.columns = [str(c).strip().lower() for c in df_subs.columns]
                    s_id_col = next(
                        (c for c in df_subs.columns if any(k in c for k in ["msisdn", "phone", "nomor", "subs"])),
                        df_subs.columns[0],
                    )
                    df_subs["clean_msisdn"] = clean_msisdn(df_subs[s_id_col])
                    df_subs = df_subs[df_subs["clean_msisdn"] != ""].copy()

                    city_col = next((c for c in ["city", "kabupaten", "kota"] if c in df_subs.columns), None)
                    cluster_col = next((c for c in ["cluster_sales", "cluster", "clustr"] if c in df_subs.columns), None)
                    branch_col = next((c for c in ["branch"] if c in df_subs.columns), None)
                    region_col = next((c for c in ["region"] if c in df_subs.columns), None)

                    df_subs_dedup = df_subs.drop_duplicates(subset=["clean_msisdn"], keep="last")
                    c_arr = df_subs_dedup[city_col].fillna("").astype(str).str.upper().str.strip().tolist() if city_col else [""] * len(df_subs_dedup)
                    cl_arr = df_subs_dedup[cluster_col].fillna("").astype(str).str.upper().str.strip().tolist() if cluster_col else [""] * len(df_subs_dedup)
                    b_arr = df_subs_dedup[branch_col].fillna("").astype(str).str.upper().str.strip().tolist() if branch_col else [""] * len(df_subs_dedup)
                    r_arr = df_subs_dedup[region_col].fillna("").astype(str).str.upper().str.strip().tolist() if region_col else [""] * len(df_subs_dedup)

                    subs_loc_map = dict(zip(df_subs_dedup["clean_msisdn"], zip(c_arr, cl_arr, b_arr, r_arr)))
                    log(f" -> Cadangan subs_site siap ({len(subs_loc_map):,} MSISDN).")
                    del df_subs, df_subs_dedup, c_arr, cl_arr, b_arr, r_arr
                    gc.collect()

            results: List[Dict[str, Any]] = []
            top_package_records: List[Dict[str, Any]] = []
            champion_records: List[Dict[str, Any]] = []
            channels_list = ["POPUP", "WA", "SMS"]
            loc_audit_total = {"wl": 0, "master": 0, "subs": 0, "unknown": 0}
            total_campaigns = len(selected_campaigns)

            for seq_idx, camp in enumerate(selected_campaigns, start=1):
                pct = 25 + int((seq_idx - 1) / max(total_campaigns, 1) * 50)
                program = camp["program"]
                master_type_key = camp["master_type_key"]
                active_master_path = master_paths.get(master_type_key, "")
                search_keyword = camp["search_keyword"]
                offer_label = camp["offer_label"]
                penawaran_label = camp["penawaran_label"]
                eksekusi_val = camp["eksekusi_val"]
                campaign_id_val = camp["campaign_id_val"]
                date_parts = camp["date_parts"]
                area_val = camp["area_val"]
                include_in_output_2 = req.run_output_2 and camp["include_in_output_2"]

                _update_job(
                    job_id,
                    progress_pct=pct,
                    current_step=f"Memproses campaign [{seq_idx}/{total_campaigns}]: {program}",
                )
                log(
                    f"--- [{seq_idx}/{total_campaigns}] Program: {program} | "
                    f"Tgl: {date_parts[3] if date_parts else 'SKIP'} | Area Out2: {area_val.upper() or '-'} ---"
                )

                if master_type_key not in master_cache:
                    if active_master_path and os.path.exists(active_master_path):
                        log(f" [INFO] Memuat file master {master_type_key.upper()}...")
                        try:
                            sep_val = "#" if master_type_key == "broadband" else None
                            df_master = load_file(active_master_path, forced_sep=sep_val, log_fn=log)
                            if df_master is None or df_master.empty:
                                raise ValueError("File master kosong atau gagal dibaca.")

                            df_master.columns = [str(c).strip().lower() for c in df_master.columns]
                            m_id_col = next(
                                (c for c in df_master.columns if any(k in c for k in ["msisdn", "phone", "nomor", "subs"])),
                                df_master.columns[0],
                            )
                            df_master["clean_msisdn"] = clean_msisdn(df_master[m_id_col])

                            m_city_col = next((c for c in df_master.columns if "city" in c or "kabupaten" in c or "kota" in c), None)
                            m_clus_col = next((c for c in df_master.columns if "cluster" in c or "clustr" in c), None)
                            m_branch_col = next((c for c in df_master.columns if "branch" in c), None)
                            m_region_col = next((c for c in df_master.columns if "region" in c), None)

                            df_master["raw_city"] = df_master[m_city_col].fillna("").astype(str).str.upper().str.strip() if m_city_col else ""
                            df_master["raw_cluster"] = df_master[m_clus_col].fillna("").astype(str).str.upper().str.strip() if m_clus_col else ""
                            df_master["raw_branch"] = df_master[m_branch_col].fillna("").astype(str).str.upper().str.strip() if m_branch_col else ""
                            df_master["raw_region"] = df_master[m_region_col].fillna("").astype(str).str.upper().str.strip() if m_region_col else ""

                            df_master["master_resolved_cluster"] = "UNKNOWN"
                            if m_clus_col:
                                df_master["master_resolved_cluster"] = df_master["raw_cluster"].apply(
                                    lambda x: resolve_cluster(x, is_city=True)
                                )
                            mask_m_city = (df_master["master_resolved_cluster"] == "UNKNOWN") & (df_master["raw_city"] != "")
                            if mask_m_city.any():
                                df_master.loc[mask_m_city, "master_resolved_cluster"] = df_master.loc[
                                    mask_m_city, "raw_city"
                                ].apply(lambda x: resolve_cluster(x, is_city=True))

                            rev_col = next(
                                (c for c in df_master.columns if "revenue" in c or "rev" in c or "harga" in c or "clm_revenue" in c),
                                None,
                            )
                            df_master["revenue_val"] = pd.to_numeric(df_master[rev_col], errors="coerce").fillna(0) if rev_col else 0.0

                            master_cache[master_type_key] = df_master
                            log(f" -> Master {master_type_key.upper()} dimuat ({len(df_master):,} baris).")
                        except Exception as exc:
                            log(f" [ERROR] Gagal memuat master {master_type_key}: {exc}")
                            master_cache[master_type_key] = None
                    else:
                        master_cache[master_type_key] = None

                df_active_master = master_cache.get(master_type_key)
                if df_active_master is None and req.run_output_1:
                    log(f" [WARNING] Master {master_type_key.upper()} tidak tersedia, skip Output 1.")
                    continue

                if df_active_master is not None:
                    master_map = df_active_master.drop_duplicates(subset=["clean_msisdn"]).set_index("clean_msisdn")
                    master_city_map = master_map["raw_city"].to_dict()
                    master_cluster_map = master_map["raw_cluster"].to_dict()
                    master_branch_map = master_map["raw_branch"].to_dict()
                    master_region_map = master_map["raw_region"].to_dict()
                    master_resolved_map = master_map["master_resolved_cluster"].to_dict()
                    del master_map
                else:
                    master_city_map, master_cluster_map, master_branch_map, master_region_map, master_resolved_map = {}, {}, {}, {}, {}

                wl_path_safe = resolve_sheet_file_path(root_dir, camp["wl_path"], log_fn=log)
                df_wl = load_file(wl_path_safe, log_fn=log) if wl_path_safe else None
                wl_all_msisdn = set()
                wl_city_map, wl_cluster_map, wl_branch_map, wl_region_map = {}, {}, {}, {}

                if df_wl is not None and len(df_wl) > 0:
                    df_wl.columns = [str(c).strip().lower() for c in df_wl.columns]
                    wl_id_col = next(
                        (c for c in df_wl.columns if any(k in c for k in ["msisdn", "phone", "nomor", "no_hp", "subs"])),
                        df_wl.columns[0],
                    )
                    df_wl["clean_msisdn"] = clean_msisdn(df_wl[wl_id_col])
                    df_wl = df_wl[df_wl["clean_msisdn"] != ""].copy()
                    wl_all_msisdn = set(df_wl["clean_msisdn"])

                    w_city_col = next((c for c in df_wl.columns if "city" in c or "kabupaten" in c or "kota" in c), None)
                    w_clus_col = next((c for c in df_wl.columns if "cluster" in c or "clustr" in c), None)
                    w_branch_col = next((c for c in df_wl.columns if "branch" in c), None)
                    w_region_col = next((c for c in df_wl.columns if "region" in c), None)

                    df_wl_dedup = df_wl.drop_duplicates(subset=["clean_msisdn"], keep="first")
                    if w_city_col:
                        wl_city_map = dict(zip(df_wl_dedup["clean_msisdn"], df_wl_dedup[w_city_col].fillna("").astype(str).str.upper().str.strip()))
                    if w_clus_col:
                        wl_cluster_map = dict(zip(df_wl_dedup["clean_msisdn"], df_wl_dedup[w_clus_col].fillna("").astype(str).str.upper().str.strip()))
                    if w_branch_col:
                        wl_branch_map = dict(zip(df_wl_dedup["clean_msisdn"], df_wl_dedup[w_branch_col].fillna("").astype(str).str.upper().str.strip()))
                    if w_region_col:
                        wl_region_map = dict(zip(df_wl_dedup["clean_msisdn"], df_wl_dedup[w_region_col].fillna("").astype(str).str.upper().str.strip()))
                    del df_wl_dedup

                channel_sets_cache: Dict[str, set] = {}
                for ch_key, raw_ch_path in camp["channel_paths"].items():
                    if not req.run_output_1 and not include_in_output_2:
                        channel_sets_cache[ch_key] = set()
                        continue
                    ch_set = set()
                    ch_path_safe = resolve_sheet_file_path(root_dir, raw_ch_path, log_fn=log)
                    if ch_path_safe and os.path.exists(ch_path_safe):
                        df_ch = load_file(ch_path_safe, log_fn=log)
                        if df_ch is not None and len(df_ch) > 0:
                            df_ch.columns = [str(c).strip().lower() for c in df_ch.columns]
                            ch_id_col = next(
                                (c for c in df_ch.columns if any(k in c for k in ["msisdn", "phone", "nomor", "no_hp", "subs"])),
                                df_ch.columns[0],
                            )
                            ch_set = set(clean_msisdn(df_ch[ch_id_col])) - {""}
                            del df_ch
                    channel_sets_cache[ch_key] = ch_set

                # OUTPUT 2: DETAIL MSISDN TANPA TAKER (PRIORITAS: WL -> MASTER -> SUBS_SITE)
                if include_in_output_2:
                    champion_channel_mapping = [
                        ("WA", "WA"),
                        ("SMS", "SMS"),
                        ("POPUP", "POP UP"),
                        ("MMS", "MMS"),
                    ]
                    has_champion_channels = any(len(channel_sets_cache.get(k, set())) > 0 for k, _ in champion_channel_mapping)
                    added_champ = 0

                    if has_champion_channels:
                        for ch_key, ch_label in champion_channel_mapping:
                            ch_set = channel_sets_cache.get(ch_key, set())
                            if not ch_set:
                                continue
                            target_msisdns = (
                                sorted(ch_set.intersection(wl_all_msisdn))
                                if (wl_all_msisdn and ch_set.intersection(wl_all_msisdn))
                                else sorted(ch_set)
                            )
                            for msisdn in target_msisdns:
                                city_val, cluster_val, branch_val, region_val = lookup_location_priority(
                                    msisdn,
                                    wl_city=wl_city_map.get(msisdn, ""),
                                    wl_cluster=wl_cluster_map.get(msisdn, ""),
                                    wl_branch=wl_branch_map.get(msisdn, ""),
                                    wl_region=wl_region_map.get(msisdn, ""),
                                    master_city=master_city_map.get(msisdn, ""),
                                    master_cluster=master_cluster_map.get(msisdn, ""),
                                    master_branch=master_branch_map.get(msisdn, ""),
                                    master_region=master_region_map.get(msisdn, ""),
                                    subs_loc_map=subs_loc_map,
                                )
                                champion_records.append({
                                    "tahun": date_parts[0] if date_parts else "",
                                    "bulan": date_parts[1] if date_parts else "",
                                    "tanggal": date_parts[2] if date_parts else "",
                                    "city": city_val,
                                    "cluster": cluster_val,
                                    "branch": branch_val,
                                    "region": region_val,
                                    "msisdn_pelanggan": msisdn,
                                    "offer": offer_label,
                                    "penawaran_paket": penawaran_label,
                                    "eksekusi_di": eksekusi_val,
                                    "campaign_id": campaign_id_val,
                                    "channel": ch_label,
                                })
                                added_champ += 1
                    elif wl_all_msisdn:
                        for msisdn in sorted(wl_all_msisdn):
                            city_val, cluster_val, branch_val, region_val = lookup_location_priority(
                                msisdn,
                                wl_city=wl_city_map.get(msisdn, ""),
                                wl_cluster=wl_cluster_map.get(msisdn, ""),
                                wl_branch=wl_branch_map.get(msisdn, ""),
                                wl_region=wl_region_map.get(msisdn, ""),
                                master_city=master_city_map.get(msisdn, ""),
                                master_cluster=master_cluster_map.get(msisdn, ""),
                                master_branch=master_branch_map.get(msisdn, ""),
                                master_region=master_region_map.get(msisdn, ""),
                                subs_loc_map=subs_loc_map,
                            )
                            champion_records.append({
                                "tahun": date_parts[0] if date_parts else "",
                                "bulan": date_parts[1] if date_parts else "",
                                "tanggal": date_parts[2] if date_parts else "",
                                "city": city_val,
                                "cluster": cluster_val,
                                "branch": branch_val,
                                "region": region_val,
                                "msisdn_pelanggan": msisdn,
                                "offer": offer_label,
                                "penawaran_paket": penawaran_label,
                                "eksekusi_di": eksekusi_val,
                                "campaign_id": campaign_id_val,
                                "channel": "WL",
                            })
                            added_champ += 1
                    log(f" -> Output 2 (Champion): +{added_champ:,} baris MSISDN.")
                elif req.run_output_2:
                    log(f" -> Output 2 dilewati (area = '{area_val.upper() or 'KOSONG'}').")

                if not req.run_output_1:
                    gc.collect()
                    continue

                # OUTPUT 1: REKAPITULASI PER CLUSTER (PRIORITAS: WL -> MASTER -> SUBS_SITE)
                if df_wl is None or df_wl.empty:
                    log(" [WARNING] Data WL kosong / tidak ditemukan, skip Output 1.")
                    continue

                wl_clus_col = next((c for c in df_wl.columns if "cluster" in c or "clustr" in c), None)
                wl_city_col = next((c for c in df_wl.columns if "city" in c or "kabupaten" in c or "kota" in c), None)

                df_wl["CLUSTER_RAW"] = "UNKNOWN"
                if wl_clus_col:
                    df_wl["CLUSTER_RAW"] = df_wl[wl_clus_col].apply(lambda x: resolve_cluster(x, is_city=True))

                mask_unk_wl_city = df_wl["CLUSTER_RAW"] == "UNKNOWN"
                if mask_unk_wl_city.any() and wl_city_col:
                    df_wl.loc[mask_unk_wl_city, "CLUSTER_RAW"] = df_wl.loc[
                        mask_unk_wl_city, wl_city_col
                    ].apply(lambda x: resolve_cluster(x, is_city=True))

                from_wl_cnt = int((df_wl["CLUSTER_RAW"] != "UNKNOWN").sum())

                mask_unk_1 = df_wl["CLUSTER_RAW"] == "UNKNOWN"
                if mask_unk_1.any() and master_resolved_map:
                    fallback_from_master = df_wl.loc[mask_unk_1, "clean_msisdn"].map(master_resolved_map)
                    df_wl.loc[mask_unk_1, "CLUSTER_RAW"] = fallback_from_master.fillna("UNKNOWN")

                from_master_cnt = int((df_wl["CLUSTER_RAW"] != "UNKNOWN").sum()) - from_wl_cnt

                mask_unk_2 = df_wl["CLUSTER_RAW"] == "UNKNOWN"
                if mask_unk_2.any() and subs_loc_map:
                    fallback_from_subs = df_wl.loc[mask_unk_2, "clean_msisdn"].map(
                        lambda m: subs_loc_map.get(m, ("", "", "", ""))[1] or subs_loc_map.get(m, ("", "", "", ""))[0]
                    )
                    df_wl.loc[mask_unk_2, "CLUSTER_RAW"] = fallback_from_subs.apply(
                        lambda x: resolve_cluster(x, is_city=True)
                    )

                from_subs_cnt = int((df_wl["CLUSTER_RAW"] != "UNKNOWN").sum()) - from_wl_cnt - from_master_cnt
                unknown_cnt = int((df_wl["CLUSTER_RAW"] == "UNKNOWN").sum())

                loc_audit_total["wl"] += from_wl_cnt
                loc_audit_total["master"] += from_master_cnt
                loc_audit_total["subs"] += from_subs_cnt
                loc_audit_total["unknown"] += unknown_cnt

                log(
                    f" -> Mapping Lokasi WL ({len(df_wl):,} baris): "
                    f"WL={from_wl_cnt:,} | Master={from_master_cnt:,} | subs_site={from_subs_cnt:,} | Unknown={unknown_cnt:,}"
                )

                df_wl_valid = df_wl[df_wl["CLUSTER_RAW"].isin(allowed_clusters)].copy()
                if df_wl_valid.empty:
                    log(" [WARNING] Tidak ada data WL yang cocok dengan 25 cluster resmi.")
                    continue

                df_wl_valid["CLUSTER"] = df_wl_valid["CLUSTER_RAW"]
                df_wl_valid["BRANCH"] = df_wl_valid["CLUSTER"].map(cluster_to_branch)
                df_wl_valid["REGION"] = df_wl_valid["CLUSTER"].map(cluster_to_region)

                wl_valid_msisdn = set(df_wl_valid["clean_msisdn"])
                df_t_prog = df_active_master[df_active_master["clean_msisdn"].isin(wl_valid_msisdn)].copy()

                if search_keyword and str(search_keyword).strip() != "":
                    tokens = [
                        t.strip() for t in str(search_keyword).replace("%", "").lower().split()
                        if len(t.strip()) > 1
                    ]
                    if tokens:
                        pattern = "".join([f"(?=.*{re.escape(token)})" for token in tokens]) + ".*"
                        if master_type_key == "broadband":
                            cols_to_check = [
                                c for c in ["package_category", "package_service", "package_type", "package_group"]
                                if c in df_t_prog.columns
                            ]
                            if cols_to_check:
                                combined_text = df_t_prog[cols_to_check[0]].fillna("").astype(str)
                                for col in cols_to_check[1:]:
                                    combined_text = combined_text + " " + df_t_prog[col].fillna("").astype(str)
                                combined_text = combined_text.str.lower()
                                df_t_prog = df_t_prog[combined_text.str.contains(pattern, regex=True, na=False)]
                        else:
                            target_group_col = "l4" if master_type_key == "voice" else "package_category"
                            actual_group_col = next(
                                (c for c in df_t_prog.columns if target_group_col in c or "package" in c),
                                df_t_prog.columns[0],
                            )
                            df_t_prog = df_t_prog[
                                df_t_prog[actual_group_col].fillna("").astype(str).str.lower().str.contains(
                                    pattern, regex=True, na=False
                                )
                            ]

                log(f" -> Taker valid ditemukan ({master_type_key.upper()}): {len(df_t_prog):,} transaksi.")

                if not df_t_prog.empty:
                    if master_type_key == "broadband":
                        target_col = "package_category" if "package_category" in df_t_prog.columns else "package_service"
                    elif master_type_key == "voice":
                        target_col = "l4" if "l4" in df_t_prog.columns else "package_name"
                    else:
                        target_col = next(
                            (c for c in ["package_name", "l4", "package_category"] if c in df_t_prog.columns),
                            "package_name",
                        )

                    actual_group_col = target_col if target_col in df_t_prog.columns else df_t_prog.columns[0]
                    pkg_summary = df_t_prog.groupby(actual_group_col).agg(
                        total_taker=("clean_msisdn", "nunique"),
                        total_revenue=("revenue_val", "sum"),
                    ).reset_index()

                    for _, pkg_row in pkg_summary.iterrows():
                        top_package_records.append({
                            "id_iklan": program,
                            "Program Campaign": program,
                            "Master Type": master_type_key.upper(),
                            "Package/L4 Category": pkg_row[actual_group_col],
                            "Total Taker (Orang)": int(pkg_row["total_taker"]),
                            "Total Revenue": float(pkg_row["total_revenue"]),
                        })

                tgl_campaign_str = date_parts[3] if date_parts else "UNKNOWN_DATE"

                for _, ref_row in df_ref_lokasi.iterrows():
                    reg_val = ref_row["REGION"]
                    branch_val = ref_row["BRANCH"]
                    cluster_val = ref_row["CLUSTER"]

                    df_wl_cluster = df_wl_valid[df_wl_valid["CLUSTER"] == cluster_val]
                    wl_cluster_set = set(df_wl_cluster["clean_msisdn"])
                    wl_all_count = len(wl_cluster_set)

                    df_t_cluster = (
                        df_t_prog[df_t_prog["clean_msisdn"].isin(wl_cluster_set)]
                        if wl_all_count > 0
                        else pd.DataFrame()
                    )
                    taker_all_count = int(df_t_cluster["clean_msisdn"].nunique()) if not df_t_cluster.empty else 0
                    rev_all_val = float(df_t_cluster["revenue_val"].sum()) if not df_t_cluster.empty else 0.0

                    for channel_name in channels_list:
                        wl_bc_count = 0
                        taker_bc_count = 0
                        rev_bc_val = 0.0
                        ch_msisdn_set = channel_sets_cache.get(channel_name, set())

                        if wl_all_count > 0 and len(ch_msisdn_set) > 0:
                            bc_set = wl_cluster_set.intersection(ch_msisdn_set)
                            wl_bc_count = len(bc_set)

                            if wl_bc_count > 0 and not df_t_cluster.empty:
                                df_t_bc = df_t_cluster[df_t_cluster["clean_msisdn"].isin(bc_set)]
                                taker_bc_count = int(df_t_bc["clean_msisdn"].nunique())
                                rev_bc_val = float(df_t_bc["revenue_val"].sum())

                        unit_cost = CHANNEL_UNIT_BUDGET.get(channel_name, 0.0)
                        budget_val = wl_bc_count * unit_cost

                        results.append({
                            "PROGRAM": program,
                            "id_iklan": program,
                            "Offer": search_keyword,
                            "tgl_campaign": tgl_campaign_str,
                            "REGION": reg_val,
                            "BRANCH": branch_val,
                            "Cluster": cluster_val,
                            "Channel": channel_name,
                            "WL_ALL": wl_all_count,
                            "TAKER_ALL": taker_all_count,
                            "REVENUE_ALL": rev_all_val,
                            "WL": wl_bc_count,
                            "TAKER": taker_bc_count,
                            "REVENUE": rev_bc_val,
                            "BUDGET": budget_val,
                            "PORTO": "",
                            "SEGMENT": "",
                        })

                gc.collect()

            master_cache.clear()
            subs_loc_map.clear()
            gc.collect()

            upserted_to_gsheet = False
            synced_at_str: Optional[str] = None
            cluster_excel_saved = False
            champion_csv_saved = False

            tot_wl = 0
            tot_taker = 0
            tot_budget = 0.0
            tot_rev = 0.0
            overall_tur = 0.0
            overall_ccr = 0.0

            # PENYIMPANAN OUTPUT 1 (EXCEL & GOOGLE SHEETS + SYNC_LOGS)
            if req.run_output_1:
                _update_job(job_id, progress_pct=80, current_step="Menyusun & menyimpan Output 1 (Cluster Excel)...")
                expected_cols = [
                    "PROGRAM", "id_iklan", "Offer", "tgl_campaign", "REGION", "BRANCH", "Cluster", "Channel",
                    "WL_ALL", "TAKER_ALL", "REVENUE_ALL", "WL", "TAKER", "REVENUE", "BUDGET", "PORTO", "SEGMENT",
                ]
                df_result = pd.DataFrame(results) if results else pd.DataFrame(columns=expected_cols)

                if not df_result.empty:
                    df_result["%TUR"] = (
                        (df_result["TAKER"] / df_result["WL"] * 100)
                        .fillna(0)
                        .replace([float("inf"), -float("inf")], 0)
                    )
                    df_result["%CCR"] = (
                        (df_result["REVENUE"] / df_result["BUDGET"] * 100)
                        .fillna(0)
                        .replace([float("inf"), -float("inf")], 0)
                    )
                else:
                    df_result["%TUR"] = 0.0
                    df_result["%CCR"] = 0.0

                final_cols = [
                    "id_iklan", "REGION", "BRANCH", "Cluster", "Channel", "Offer",
                    "tgl_campaign", "WL", "TAKER", "%TUR", "BUDGET", "REVENUE", "%CCR",
                    "PORTO", "SEGMENT", "PROGRAM", "WL_ALL", "TAKER_ALL", "REVENUE_ALL",
                ]
                df_final_report = df_result[final_cols]

                if not df_final_report.empty:
                    df_summary = df_final_report.groupby(["id_iklan", "PROGRAM", "Channel"]).agg(
                        Total_WL_All=("WL_ALL", "sum"),
                        Total_Taker_All=("TAKER_ALL", "sum"),
                        Total_Revenue_All=("REVENUE_ALL", "sum"),
                        Total_WL_Channel=("WL", "sum"),
                        Total_Taker_Channel=("TAKER", "sum"),
                        Total_Budget=("BUDGET", "sum"),
                        Total_Revenue=("REVENUE", "sum"),
                    ).reset_index()
                    df_summary["Conversion_Rate_%"] = (
                        (df_summary["Total_Taker_Channel"] / df_summary["Total_WL_Channel"] * 100)
                        .fillna(0)
                        .replace([float("inf"), -float("inf")], 0)
                        .round(2)
                    )
                    df_summary["CCR_%"] = (
                        (df_summary["Total_Revenue"] / df_summary["Total_Budget"] * 100)
                        .fillna(0)
                        .replace([float("inf"), -float("inf")], 0)
                        .round(2)
                    )
                    df_summary = df_summary.sort_values(by=["PROGRAM", "Total_Revenue"], ascending=[True, False])

                    df_channel_summary = df_final_report.groupby("Channel").agg(
                        Total_WL=("WL", "sum"),
                        Total_Taker=("TAKER", "sum"),
                        Total_Budget=("BUDGET", "sum"),
                        Total_Revenue=("REVENUE", "sum"),
                    ).reset_index()
                    df_channel_summary["TUR_%"] = (
                        (df_channel_summary["Total_Taker"] / df_channel_summary["Total_WL"] * 100)
                        .fillna(0)
                        .replace([float("inf"), -float("inf")], 0)
                        .round(2)
                    )
                    df_channel_summary["CCR_%"] = (
                        (df_channel_summary["Total_Revenue"] / df_channel_summary["Total_Budget"] * 100)
                        .fillna(0)
                        .replace([float("inf"), -float("inf")], 0)
                        .round(2)
                    )
                else:
                    df_summary = pd.DataFrame(
                        columns=[
                            "id_iklan", "PROGRAM", "Channel", "Total_WL_All", "Total_Taker_All",
                            "Total_Revenue_All", "Total_WL_Channel", "Total_Taker_Channel",
                            "Total_Budget", "Total_Revenue", "Conversion_Rate_%", "CCR_%",
                        ]
                    )

                df_top_package = pd.DataFrame(top_package_records)
                if not df_top_package.empty:
                    df_top_package = df_top_package.sort_values(
                        by=["Program Campaign", "Total Revenue"],
                        ascending=[True, False],
                    )
                else:
                    df_top_package = pd.DataFrame(
                        columns=[
                            "id_iklan", "Program Campaign", "Master Type",
                            "Package/L4 Category", "Total Taker (Orang)", "Total Revenue",
                        ]
                    )

                log(f"[OUTPUT 1] Menyimpan laporan cluster ke Excel: {output_cluster_excel}...")
                with pd.ExcelWriter(output_cluster_excel, engine="openpyxl") as writer:
                    df_final_report.to_excel(writer, sheet_name="Report_Cluster", index=False)
                    df_summary.to_excel(writer, sheet_name="Summary", index=False)
                    df_top_package.to_excel(writer, sheet_name="Top_Package", index=False)
                cluster_excel_saved = True

                tot_wl = int(df_summary["Total_WL_Channel"].sum()) if not df_summary.empty else 0
                tot_taker = int(df_summary["Total_Taker_Channel"].sum()) if not df_summary.empty else 0
                tot_budget = float(df_summary["Total_Budget"].sum()) if not df_summary.empty else 0.0
                tot_rev = float(df_summary["Total_Revenue"].sum()) if not df_summary.empty else 0.0
                overall_tur = (tot_taker / tot_wl * 100) if tot_wl > 0 else 0.0
                overall_ccr = (tot_rev / tot_budget * 100) if tot_budget > 0 else 0.0

                if req.upsert_gsheet:
                    _update_job(job_id, progress_pct=86, current_step="Upsert Output 1 ke Google Sheets & Sync_Logs...")
                    log("Menulis Output 1 ke Google Sheets (Mode Upsert)...")
                    out_ss = gc_client.open_by_key(output_spreadsheet_id)
                    ok_cluster = upsert_to_gsheet(out_ss, "Report_Cluster", df_final_report, key_col="id_iklan", log_fn=log)
                    ok_summary = upsert_to_gsheet(out_ss, "Summary", df_summary, key_col="id_iklan", log_fn=log)
                    ok_pkg = upsert_to_gsheet(out_ss, "Top_Package", df_top_package, key_col="id_iklan", log_fn=log)

                    synced_at_str = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
                    sync_status = "SUCCESS" if (ok_cluster and ok_summary and ok_pkg) else "PARTIAL"
                    sync_record = {
                        "sync_id": str(uuid.uuid4())[:8],
                        "synced_at": synced_at_str,
                        "active_month": active_month,
                        "active_year": active_year,
                        "campaigns_processed": len(selected_campaigns),
                        "total_wl_broadcast": tot_wl,
                        "total_taker": tot_taker,
                        "overall_tur_pct": round(overall_tur, 2),
                        "total_budget": round(tot_budget, 2),
                        "total_revenue": round(tot_rev, 2),
                        "overall_ccr_pct": round(overall_ccr, 2),
                        "loc_wl": loc_audit_total["wl"],
                        "loc_master": loc_audit_total["master"],
                        "loc_subs": loc_audit_total["subs"],
                        "loc_unknown": loc_audit_total["unknown"],
                        "status": sync_status,
                        "notes": f"Processed {len(selected_campaigns)} campaigns ({active_month} {active_year})",
                    }
                    append_sync_log(out_ss, sync_record, log_fn=log)
                    upserted_to_gsheet = ok_cluster and ok_summary and ok_pkg

            # PENYIMPANAN OUTPUT 2 (CSV DELIMITER KOMA)
            tot_champ = 0
            uniq_champ = 0
            filled_clus = 0
            pct_filled = 0.0

            if req.run_output_2:
                _update_job(job_id, progress_pct=93, current_step="Menyusun & menyimpan Output 2 (Champion CSV)...")
                champion_cols = [
                    "tahun", "bulan", "tanggal", "city", "cluster", "branch", "region",
                    "msisdn_pelanggan", "offer", "penawaran_paket", "eksekusi_di", "campaign_id", "channel",
                ]
                df_champion_output = pd.DataFrame(champion_records, columns=champion_cols)

                log(f"[OUTPUT 2] Menyimpan {len(df_champion_output):,} baris detail MSISDN ke CSV: {output_champion_csv}...")
                df_champion_output.to_csv(output_champion_csv, sep=",", index=False, encoding="utf-8")
                champion_csv_saved = True

                if not df_champion_output.empty:
                    df_champion_summary = df_champion_output.groupby(["campaign_id", "channel"]).agg(
                        Total_MSISDN=("msisdn_pelanggan", "count"),
                        Unique_MSISDN=("msisdn_pelanggan", "nunique"),
                        Terisi_Cluster=("cluster", lambda s: (s.astype(str).str.strip() != "").sum()),
                        Kosong_Cluster=("cluster", lambda s: (s.astype(str).str.strip() == "").sum()),
                    ).reset_index()

                    tot_champ = int(len(df_champion_output))
                    uniq_champ = int(df_champion_output["msisdn_pelanggan"].nunique())
                    filled_clus = int((df_champion_output["cluster"].astype(str).str.strip() != "").sum())
                    pct_filled = (filled_clus / tot_champ * 100) if tot_champ > 0 else 0.0

                if champion_spreadsheet_id:
                    champ_ss = gc_client.open_by_key(champion_spreadsheet_id)
                    upsert_to_gsheet(champ_ss, "Template_Champion", df_champion_output, key_col="campaign_id", log_fn=log)

            result_payload = {
                "active_month": active_month,
                "active_year": active_year,
                "campaigns_processed": len(selected_campaigns),
                "kpis": {
                    "total_wl_broadcast": tot_wl,
                    "total_taker": tot_taker,
                    "overall_tur_pct": round(overall_tur, 2),
                    "total_budget": round(tot_budget, 2),
                    "total_revenue": round(tot_rev, 2),
                    "overall_ccr_pct": round(overall_ccr, 2),
                },
                "location_audit": dict(loc_audit_total),
                "channel_summary": _df_to_clean_records(df_channel_summary),
                "program_summary": _df_to_clean_records(df_summary),
                "top_packages": _df_to_clean_records(df_top_package.head(20) if not df_top_package.empty else df_top_package),
                "champion_summary": {
                    "total_rows": tot_champ,
                    "unique_msisdn": uniq_champ,
                    "mapped_cluster": filled_clus,
                    "mapped_pct": round(pct_filled, 2),
                    "breakdown": _df_to_clean_records(df_champion_summary),
                },
                "upserted_to_gsheet": upserted_to_gsheet,
                "synced_at": synced_at_str,
                "downloads": {
                    "cluster_excel": cluster_excel_saved,
                    "champion_csv": champion_csv_saved,
                },
            }

            _update_job(
                job_id,
                status="completed",
                progress_pct=100,
                current_step="Selesai",
                finished_at=datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                result=result_payload,
                output_paths={
                    "cluster_excel": output_cluster_excel if cluster_excel_saved else None,
                    "champion_csv": output_champion_csv if champion_csv_saved else None,
                },
            )
            log("[SUKSES] Proses Campaign Report selesai.")

        except Exception as exc:
            log(f"[ERROR] {exc}")
            _update_job(
                job_id,
                status="failed",
                current_step="Gagal",
                finished_at=datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                error=str(exc),
            )
        finally:
            master_cache.clear()
            subs_loc_map.clear()
            df_active_master = None
            df_wl = None
            df_wl_valid = None
            df_t_prog = None
            df_final_report = None
            df_result = None
            df_summary = None
            df_channel_summary = None
            df_top_package = None
            df_champion_output = None
            df_champion_summary = None
            gc.collect()


def start_report_job(root_dir: str, req: ReportRunRequest) -> Dict[str, Any]:
    """Memulai job Campaign Report secara asynchronous pada background thread."""
    if not req.run_output_1 and not req.run_output_2:
        raise HTTPException(
            status_code=400,
            detail="Pilih minimal 1 output (Output 1 Cluster Report atau Output 2 Champion CSV).",
        )

    if req.bulan is not None and req.bulan.strip():
        b_clean = req.bulan.strip()
        if ".." in b_clean or "/" in b_clean or "\\" in b_clean or "\x00" in b_clean:
            raise HTTPException(status_code=400, detail="Nama folder bulan tidak valid.")

    job_id = str(uuid.uuid4())
    with REPORT_JOBS_LOCK:
        while len(REPORT_JOBS) >= MAX_REPORT_JOBS:
            evict_key = next(
                (k for k, v in REPORT_JOBS.items() if v.get("status") in ("completed", "failed")),
                None,
            )
            if evict_key is None:
                evict_key = next(iter(REPORT_JOBS))
            REPORT_JOBS.pop(evict_key, None)

        REPORT_JOBS[job_id] = {
            "job_id": job_id,
            "status": "queued",
            "progress_pct": 0,
            "current_step": "Menunggu antrian eksekusi...",
            "logs": [],
            "started_at": None,
            "finished_at": None,
            "error": None,
            "result": None,
            "output_paths": {
                "cluster_excel": None,
                "champion_csv": None,
            },
        }

    worker = threading.Thread(
        target=_run_report_worker,
        args=(job_id, root_dir, req),
        daemon=True,
    )
    worker.start()

    return {
        "job_id": job_id,
        "status": "queued",
        "message": "Job report dimulai di background.",
    }


def get_report_job_status(job_id: str) -> Dict[str, Any]:
    """Mengembalikan status, progress, log, dan ringkasan hasil job report."""
    with REPORT_JOBS_LOCK:
        job = REPORT_JOBS.get(job_id)
        if not job:
            raise HTTPException(
                status_code=404,
                detail=f"Job report '{job_id}' tidak ditemukan.",
            )
        return {
            "job_id": job["job_id"],
            "status": job["status"],
            "progress_pct": job["progress_pct"],
            "current_step": job["current_step"],
            "logs": list(job["logs"]),
            "started_at": job["started_at"],
            "finished_at": job["finished_at"],
            "error": job["error"],
            "result": job["result"],
        }


def get_report_download_path(
    root_dir: str,
    job_id: str,
    file_type: Literal["cluster_excel", "champion_csv"],
) -> Tuple[str, str, str]:
    """Memvalidasi keamanan path file hasil report via safe_join_path dan mengembalikan (path, filename, media_type)."""
    with REPORT_JOBS_LOCK:
        job = REPORT_JOBS.get(job_id)
        if not job:
            raise HTTPException(
                status_code=404,
                detail=f"Job report '{job_id}' tidak ditemukan.",
            )
        if job["status"] != "completed":
            raise HTTPException(
                status_code=400,
                detail="Job report belum selesai diproses.",
            )
        raw_path = (job.get("output_paths") or {}).get(file_type)

    if not raw_path:
        raise HTTPException(
            status_code=404,
            detail=f"File output '{file_type}' tidak tersedia untuk job ini.",
        )

    root_real = os.path.realpath(root_dir)
    target_real = os.path.realpath(raw_path)
    try:
        rel_path = os.path.relpath(target_real, root_real)
        safe_path = safe_join_path(root_dir, rel_path)
    except ValueError as exc:
        raise HTTPException(
            status_code=400,
            detail="Akses file output di luar direktori dasar ditolak.",
        ) from exc

    if not os.path.isfile(safe_path):
        raise HTTPException(
            status_code=404,
            detail="File output tidak ditemukan di Google Drive.",
        )

    if file_type == "cluster_excel":
        return (
            safe_path,
            "Hasil_MultiChannel_Cluster_Report.xlsx",
            "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        )

    return (
        safe_path,
        "Hasil_Template_Champion.csv",
        "text/csv; charset=utf-8",
    )
