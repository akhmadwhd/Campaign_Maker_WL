import os
import re
import csv
import glob
from datetime import datetime
import pandas as pd
from google.colab import drive

# ==============================================================================
# 1. KONFIGURASI DINAMIS (Base Path & Pengaturan Umum)
# ==============================================================================
drive.mount('/content/drive', force_remount=False)

BASE_CAMPAIGN_DIR = '/content/drive/MyDrive/Report Harian/campaign_area'
SUBFOLDER_NAME    = 'campaign'
TARGET_REGION     = 'SULAWESI'

BULAN_INDONESIA = [
    'Januari', 'Februari', 'Maret', 'April', 'Mei', 'Juni',
    'Juli', 'Agustus', 'September', 'Oktober', 'November', 'Desember'
]

# Tarif default per MSISDN (tetap bisa diubah cepat saat runtime)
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
    'wa_flag'  : [r'^user_?wa$', r'wa_?flag', r'flag_?wa', r'is_?wa', r'whatsapp', r'\bwa\b', r'wa_?user',r'channel_campaign'],
    'teritori' : [r'^cluster$', r'cluster', r'^branch$', r'branch', r'kabupaten', r'kecamatan',
                  r'city', r'kota', r'teritori', r'territory', r'area', r'sub_?branch']
}

WA_TRUE_VALUES = {'Y', 'YES', '1', 'TRUE', 'WA', 'AKTIF', 'ACTIVE'}


# ==============================================================================
# 2. FUNGSI UTILITAS, FOLDER BULAN & DETEKSI FILE WL
# ==============================================================================
def print_step(title):
    print(f"\n{'='*72}\n {title}\n{'='*72}")

def sanitize_filename(name):
    name = name.strip().replace(' ', '_')
    name = re.sub(r'[^\w\-.]', '', name)
    return name

def parse_angka(text, default=0):
    clean = re.sub(r'\D', '', str(text))
    return int(clean) if clean else default

def resolve_subfolder_case_insensitive(parent_dir, target_sub):
    """Mencocokkan nama subfolder tanpa sensitif huruf besar/kecil agar tidak dobel."""
    if os.path.isdir(parent_dir):
        for item in os.listdir(parent_dir):
            full_p = os.path.join(parent_dir, item)
            if os.path.isdir(full_p) and item.lower() == target_sub.lower():
                return full_p
    return os.path.join(parent_dir, target_sub)

def pilih_folder_bulan_dinamis(base_dir):
    """Memindai folder bulan secara dinamis dan mengembalikan path .../campaign/."""
    print_step("STEP 2: PILIH FOLDER BULAN (DINAMIS)")
    os.makedirs(base_dir, exist_ok=True)

    existing_dirs = [
        d for d in os.listdir(base_dir)
        if os.path.isdir(os.path.join(base_dir, d)) and not d.startswith('.')
    ]

    bulan_order = {b.lower(): i for i, b in enumerate(BULAN_INDONESIA)}
    existing_dirs.sort(key=lambda x: (bulan_order.get(x.lower(), 99), x.lower()))

    bulan_sekarang = BULAN_INDONESIA[datetime.now().month - 1]
    default_idx = None

    print(f"Base folder: {base_dir}\n")
    if existing_dirs:
        print("Folder bulan yang terdeteksi:")
        for idx, d in enumerate(existing_dirs, 1):
            tanda = ""
            if d.lower() == bulan_sekarang.lower():
                default_idx = idx
                tanda = "  <-- (Bulan berjalan)"
            print(f"  [{idx:2d}] {d}{tanda}")
    else:
        print("  [i] Belum ada folder bulan di base folder.")

    print("  [0]  Ketik / buat folder bulan baru (misal: Januari)")

    if default_idx is None and existing_dirs:
        default_idx = len(existing_dirs)

    while True:
        prompt_default = f"Enter = [{default_idx}] {existing_dirs[default_idx - 1]}" if default_idx else f"Enter = {bulan_sekarang}"
        pilihan = input(f"\nPilih nomor bulan ({prompt_default}): ").strip()

        if pilihan == '':
            bulan_terpilih = existing_dirs[default_idx - 1] if default_idx else bulan_sekarang
            break
        elif pilihan == '0':
            baru = input("  Masukkan nama folder bulan (contoh: Januari / Februari): ").strip()
            if baru:
                bulan_terpilih = baru
                break
        elif pilihan.isdigit() and 1 <= int(pilihan) <= len(existing_dirs):
            bulan_terpilih = existing_dirs[int(pilihan) - 1]
            break
        else:
            match_existing = [d for d in existing_dirs if d.lower() == pilihan.lower()]
            if match_existing:
                bulan_terpilih = match_existing[0]
                break
            elif pilihan:
                bulan_terpilih = pilihan
                break
        print("  [!] Pilihan tidak valid.")

    month_dir = os.path.join(base_dir, bulan_terpilih)
    campaign_dir = resolve_subfolder_case_insensitive(month_dir, SUBFOLDER_NAME)
    os.makedirs(campaign_dir, exist_ok=True)

    print(f"\n  [OK] Folder aktif terdeteksi & dipakai untuk input/output:")
    print(f"       {campaign_dir}")
    return bulan_terpilih, campaign_dir

def pilih_file_wl_dinamis(folder):
    """Mendeteksi file dengan nama mengandung 'wl' dan mendukung pilih 1 terbaru atau multi-file."""
    print_step("STEP 3: DETEKSI & PILIH FILE WHITELIST (WL)")
    extensions = ('*.csv', '*.xlsx', '*.xls', '*.txt')
    all_files = []
    for ext in extensions:
        all_files.extend(glob.glob(os.path.join(folder, ext)))

    wl_files = [f for f in all_files if re.search(r'wl', os.path.basename(f), flags=re.IGNORECASE)]
    wl_files.sort(key=os.path.getmtime, reverse=True)
    all_files.sort(key=os.path.getmtime, reverse=True)

    active_list = wl_files
    mode_label = "File mengandung kata 'WL'"

    if not active_list:
        if not all_files:
            raise FileNotFoundError(
                f"[!] Tidak ada file (.csv/.xlsx/.xls/.txt) sama sekali di:\n    {folder}\n"
                f"    Silakan upload file WL Anda ke folder tersebut terlebih dahulu."
            )
        print(f"  [!] Tidak ada file dengan nama mengandung 'wl' di folder ini.")
        tampil_semua = input("  Tampilkan semua file (.csv/.xlsx/.txt) yang ada di folder? (Enter = Ya, 'n' = Batal): ").strip().lower()
        if tampil_semua == 'n':
            raise FileNotFoundError("Proses dibatalkan oleh pengguna.")
        active_list = all_files
        mode_label = "Semua file di folder"

    while True:
        print(f"\n{mode_label} (diurutkan dari yang terbaru):")
        for idx, fpath in enumerate(active_list, 1):
            fname = os.path.basename(fpath)
            fsize_mb = os.path.getsize(fpath) / (1024 * 1024)
            mtime = datetime.fromtimestamp(os.path.getmtime(fpath)).strftime('%Y-%m-%d %H:%M')
            tag_new = " [TERBARU]" if idx == 1 else ""
            print(f"  [{idx:2d}] {fname}  ({fsize_mb:.2f} MB | {mtime}){tag_new}")

        print("\nCara pilih:")
        print("  - Tekan Enter        : otomatis pilih [1] file terbaru")
        print("  - 1 angka (misal: 2) : pilih 1 file tersebut")
        print("  - Pisah koma (1,2,3) : gabungkan beberapa file WL terpilih")
        print("  - Ketik 'all'        : gabungkan SEMUA file WL di daftar")
        if active_list is wl_files and len(all_files) > len(wl_files):
            print("  - Ketik 'showall'    : tampilkan semua file (termasuk yang tanpa kata 'wl')")

        pilihan = input("\nPilihan Anda: ").strip().lower()

        if pilihan == '':
            selected = [active_list[0]]
            break
        elif pilihan == 'showall' and active_list is wl_files:
            active_list = all_files
            mode_label = "Semua file di folder"
            continue
        elif pilihan == 'all':
            selected = active_list
            break
        else:
            indeks = [int(x.strip()) - 1 for x in pilihan.split(',') if x.strip().isdigit()]
            valid_files = []
            for i in indeks:
                if 0 <= i < len(active_list) and active_list[i] not in valid_files:
                    valid_files.append(active_list[i])
            if valid_files:
                selected = valid_files
                break
            print("  [!] Input tidak valid, coba lagi.")

    print(f"\n  [OK] {len(selected)} file dipilih:")
    for f in selected:
        print(f"       - {os.path.basename(f)}")
    return selected

def deteksi_delimiter(filepath):
    with open(filepath, 'r', encoding='utf-8-sig', errors='ignore') as f:
        sample = ''.join([f.readline() for _ in range(10)])
    try:
        return csv.Sniffer().sniff(sample, delimiters=',;|\t').delimiter
    except Exception:
        for d in [',', ';', '|', '\t']:
            if d in sample:
                return d
        return ','

def baca_satu_file(filepath):
    ext = os.path.splitext(filepath)[1].lower()
    fname = os.path.basename(filepath)

    if ext in ['.xlsx', '.xls']:
        xls = pd.ExcelFile(filepath)
        sheet_name = xls.sheet_names[0]
        if len(xls.sheet_names) > 1:
            print(f"\n  File '{fname}' memiliki {len(xls.sheet_names)} sheet:")
            for i, s in enumerate(xls.sheet_names, 1):
                print(f"    [{i}] {s}")
            ps = input("  Pilih nomor sheet (Enter = sheet pertama): ").strip()
            if ps.isdigit() and 1 <= int(ps) <= len(xls.sheet_names):
                sheet_name = xls.sheet_names[int(ps) - 1]
        df = pd.read_excel(filepath, sheet_name=sheet_name, dtype=str)
    else:
        sep = deteksi_delimiter(filepath)
        df = pd.read_csv(filepath, sep=sep, dtype=str, engine='python', on_bad_lines='skip')
        if df.shape[1] == 1:
            first_col = str(df.columns[0]).strip()
            if re.fullmatch(r'\+?(62|0)?8\d{7,13}', first_col):
                df = pd.read_csv(filepath, sep=sep, header=None, names=['msisdn'], dtype=str, engine='python')
                print(f"  [i] '{fname}' tanpa header -> otomatis diberi nama kolom 'msisdn'.")

    df.columns = [str(c).strip() for c in df.columns]
    print(f"  [OK] '{fname}' dimuat: {len(df):,} baris | {len(df.columns)} kolom.")
    return df

def deteksi_kolom_pertama(columns, patterns):
    for pat in patterns:
        for col in columns:
            if re.search(pat, col, flags=re.IGNORECASE):
                return col
    return None

def deteksi_semua_kolom_teritori(columns, excluded):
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

def konfirmasi_mapping_kolom(df, label_file=""):
    cols = list(df.columns)
    mapping = {
        'msisdn'   : deteksi_kolom_pertama(cols, COLUMN_PATTERNS['msisdn']),
        'regional' : deteksi_kolom_pertama(cols, COLUMN_PATTERNS['regional']),
        'wa_flag'  : deteksi_kolom_pertama(cols, COLUMN_PATTERNS['wa_flag']),
    }
    excluded = {v for v in mapping.values() if v}
    kandidat_teritori = deteksi_semua_kolom_teritori(cols, excluded)
    mapping['teritori'] = kandidat_teritori[0] if kandidat_teritori else None

    judul = f"STEP 4: DETEKSI KOLOM OTOMATIS {label_file}".strip()
    print_step(judul)
    print(f"Kolom tersedia: {cols}\n")
    print(f"  - MSISDN (Wajib)         : {mapping['msisdn'] or '(TIDAK DITEMUKAN)'}")
    print(f"  - Regional               : {mapping['regional'] or '(Tidak ada)'}")
    print(f"  - Flag WA (Y/N)          : {mapping['wa_flag'] or '(Tidak ada)'}")
    print(f"  - Level Teritori Utama   : {mapping['teritori'] or '(Tidak ada)'}")
    if len(kandidat_teritori) > 1:
        print(f"    (Kandidat teritori lain: {kandidat_teritori[1:]})")

    ubah = input("\nMapping kolom sudah sesuai? (Enter = Ya, 'n' = Ubah/pilih level teritori lain): ").strip().lower()
    if ubah == 'n' or mapping['msisdn'] is None:
        print("\nIndeks kolom:")
        for i, c in enumerate(cols, 1):
            print(f"  [{i}] {c}")
        print("  [0] Tidak ada / Lewati")

        prompts = [
            ('msisdn',   'MSISDN (Wajib)'),
            ('regional', 'Regional'),
            ('wa_flag',  'Flag WA (Y/N)'),
            ('teritori', 'Level Teritori (Cluster/Branch/Kab/Kec)')
        ]
        for key, label in prompts:
            while True:
                inp = input(f"  Pilih nomor untuk {label} (Enter = '{mapping[key]}'): ").strip()
                if inp == '' and (key != 'msisdn' or mapping[key] is not None):
                    break
                if inp == '0' and key != 'msisdn':
                    mapping[key] = None
                    break
                if inp.isdigit() and 1 <= int(inp) <= len(cols):
                    mapping[key] = cols[int(inp) - 1]
                    break
                print("  [!] Input tidak valid.")
    return mapping

def baca_dan_gabung_files(selected_files):
    """Membaca 1 atau banyak file WL dan menyelaraskan skema kolomnya secara otomatis."""
    print("\n[...] Memuat file terpilih...")
    dfs_raw = [(os.path.basename(fp), baca_satu_file(fp)) for fp in selected_files]

    first_name, first_df = dfs_raw[0]
    first_map = konfirmasi_mapping_kolom(first_df, f"({first_name})" if len(dfs_raw) > 1 else "")

    def ekstrak_standar(df_in, col_map):
        out = pd.DataFrame()
        out['__msisdn_raw__']   = df_in[col_map['msisdn']] if col_map['msisdn'] else None
        out['__regional_raw__'] = df_in[col_map['regional']] if col_map['regional'] else None
        out['__wa_raw__']       = df_in[col_map['wa_flag']] if col_map['wa_flag'] else None
        out['__teritori_raw__'] = df_in[col_map['teritori']] if col_map['teritori'] else None
        return out

    standar_list = [ekstrak_standar(first_df, first_map)]
    meta_flags = {
        'has_regional' : first_map['regional'] is not None,
        'has_wa'       : first_map['wa_flag'] is not None,
        'teritori_name': first_map['teritori']
    }

    for fname, df_next in dfs_raw[1:]:
        cols_next = list(df_next.columns)
        next_map = {}
        for k in ('msisdn', 'regional', 'wa_flag', 'teritori'):
            ref_col = first_map[k]
            if ref_col and ref_col in cols_next:
                next_map[k] = ref_col
            else:
                next_map[k] = deteksi_kolom_pertama(cols_next, COLUMN_PATTERNS[k])

        if next_map['msisdn'] is None:
            print(f"  [!] Kolom MSISDN tidak otomatis terdeteksi di '{fname}', perlu konfirmasi manual:")
            next_map = konfirmasi_mapping_kolom(df_next, f"({fname})")
        else:
            print(f"  [OK] Mapping otomatis '{fname}': MSISDN={next_map['msisdn']}, "
                  f"Reg={next_map['regional']}, WA={next_map['wa_flag']}, Teritori={next_map['teritori']}")

        meta_flags['has_regional'] = meta_flags['has_regional'] or (next_map['regional'] is not None)
        meta_flags['has_wa'] = meta_flags['has_wa'] or (next_map['wa_flag'] is not None)
        if not meta_flags['teritori_name'] and next_map['teritori']:
            meta_flags['teritori_name'] = next_map['teritori']

        standar_list.append(ekstrak_standar(df_next, next_map))

    df_gabungan = pd.concat(standar_list, ignore_index=True)
    if len(dfs_raw) > 1:
        print(f"\n  [OK] Total gabungan {len(dfs_raw)} file: {len(df_gabungan):,} baris mentah.")
    return df_gabungan, meta_flags

def normalisasi_msisdn(val):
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
def hitung_kuota_seimbang(stok_dict, target_kuota):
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

def ambil_msisdn_seimbang(df_pool, has_teritori, kuota, mode_teritori='all_equal', priority_list=None):
    if kuota <= 0 or df_pool.empty:
        return df_pool.iloc[0:0].copy()

    if not has_teritori:
        return df_pool.head(kuota).copy()

    def pick_subset(sub_df, target_n):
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
# 4. PIPELINE UTAMA WL CAMPAIGN
# ==============================================================================
def jalankan_pipeline_wl():
    print_step("STEP 1: INPUT NAMA CAMPAIGN")
    while True:
        raw_campaign_name = input("Masukkan Nama Campaign (akan dipakai sebagai nama file output): ").strip()
        campaign_name = sanitize_filename(raw_campaign_name)
        if campaign_name:
            break
        print("  [!] Nama campaign tidak boleh kosong.")
    print(f"  [OK] Nama file output ditetapkan: {campaign_name}")

    bulan_terpilih, active_folder = pilih_folder_bulan_dinamis(BASE_CAMPAIGN_DIR)
    selected_files = pilih_file_wl_dinamis(active_folder)

    df, meta = baca_dan_gabung_files(selected_files)
    has_regional  = meta['has_regional']
    has_wa_col    = meta['has_wa']
    teritori_name = meta['teritori_name']
    has_teritori  = teritori_name is not None

    print_step("STEP 5: CLEANING DATA & FILTER REGIONAL")
    total_awal = len(df)
    df['__msisdn_clean__'] = df['__msisdn_raw__'].apply(normalisasi_msisdn)
    df = df.dropna(subset=['__msisdn_clean__']).copy()
    print(f"  [OK] Validasi MSISDN : {total_awal:,} -> {len(df):,} baris valid.")

    if has_regional:
        sebelum_reg = len(df)
        mask_reg = df['__regional_raw__'].astype(str).str.upper().str.contains(TARGET_REGION, na=False)
        df = df[mask_reg].copy()
        print(f"  [OK] Filter Regional '{TARGET_REGION}': {sebelum_reg:,} -> {len(df):,} baris.")
        if df.empty:
            print(f"  [!] Data kosong setelah filter Regional {TARGET_REGION}. Proses dihentikan.")
            return

    if has_teritori:
        df['__teritori__'] = df['__teritori_raw__'].fillna('UNKNOWN').astype(str).str.strip()
        df.loc[df['__teritori__'] == '', '__teritori__'] = 'UNKNOWN'

    if has_wa_col:
        df['__is_wa__'] = df['__wa_raw__'].astype(str).str.strip().str.upper().isin(WA_TRUE_VALUES)
    else:
        df['__is_wa__'] = False

    df = df.sort_values(by='__is_wa__', ascending=False)
    sebelum_dedup = len(df)
    df = df.drop_duplicates(subset=['__msisdn_clean__'], keep='first').copy()
    print(f"  [OK] Deduplikasi MSISDN : {sebelum_dedup:,} -> {len(df):,} nomor unik.")

    mode_teritori = 'all_equal'
    priority_list = []

    if has_teritori:
        print_step(f"STEP 6: STRATEGI TERITORI (Kolom: '{teritori_name}')")
        ter_counts = df['__teritori__'].value_counts()
        daftar_teritori = list(ter_counts.index)

        print(f"Ditemukan {len(daftar_teritori)} teritori unik:")
        for idx, t_name in enumerate(daftar_teritori, 1):
            sub_t = df[df['__teritori__'] == t_name]
            info_wa = f" | WA: {sub_t['__is_wa__'].sum():,}, Non-WA: {(~sub_t['__is_wa__']).sum():,}" if has_wa_col else ""
            print(f"  [{idx:2d}] {t_name:<25} : {len(sub_t):>8,} MSISDN{info_wa}")

        print("\nStrategi distribusi teritori:")
        print("  [1] Semua Teritori Seimbang (dibagi rata otomatis)")
        print("  [2] Prioritaskan Teritori Tertentu dulu (seimbang), lalu sisa budget ke teritori lain")
        print("  [3] Filter KHUSUS Teritori Terpilih saja (seimbang antar teritori terpilih)")

        pilih_mode = input("\nPilih strategi (1/2/3, Enter = [1]): ").strip()
        if pilih_mode in ('2', '3'):
            pilih_idx = input("Masukkan nomor teritori (pisahkan koma, misal: 1,2,5): ").strip()
            indeks = [int(x.strip()) - 1 for x in pilih_idx.split(',') if x.strip().isdigit()]
            terpilih = [daftar_teritori[i] for i in indeks if 0 <= i < len(daftar_teritori)]
            if terpilih:
                if pilih_mode == '2':
                    mode_teritori = 'priority_first'
                    priority_list = terpilih
                    print(f"  [OK] Teritori Prioritas ({len(priority_list)}): {', '.join(priority_list)}")
                else:
                    mode_teritori = 'only_selected'
                    df = df[df['__teritori__'].isin(terpilih)].copy()
                    print(f"  [OK] Filter khusus ({len(terpilih)} teritori): {', '.join(terpilih)} -> {len(df):,} MSISDN.")
            else:
                print("  [i] Tidak ada nomor valid -> kembali ke mode [1] Semua Seimbang.")

        acak = input("Acak urutan MSISDN per teritori agar sampling adil? (Enter = Ya, 'n' = Urutan asli): ").strip().lower()
        if acak != 'n':
            df = df.sample(frac=1, random_state=42).reset_index(drop=True)
            print("  [OK] Urutan MSISDN diacak (seed=42).")

    print_step("STEP 7: INPUT NOMOR CC, CHANNEL & BUDGET")
    cc_input = input("Masukkan nomor CC (pisahkan koma jika >1, Enter jika tanpa CC): ").strip()
    cc_list = []
    if cc_input:
        for raw_cc in re.split(r'[,\s;]+', cc_input):
            norm_cc = normalisasi_msisdn(raw_cc)
            if norm_cc and norm_cc not in cc_list:
                cc_list.append(norm_cc)
            elif raw_cc:
                print(f"  [!] Nomor CC '{raw_cc}' tidak valid dan dilewati.")
        df = df[~df['__msisdn_clean__'].isin(cc_list)].copy()
        print(f"  [OK] Nomor CC terdaftar ({len(cc_list)} nomor): {cc_list}")

    jml_total = len(df)
    jml_wa = int(df['__is_wa__'].sum())
    jml_non_wa = jml_total - jml_wa

    print(f"\nPool WL Siap Pakai (setelah filter & exclude CC):")
    print(f"  - Total Pool Unik : {jml_total:,} MSISDN")
    if has_wa_col:
        print(f"  - Flag WA = Y     : {jml_wa:,} MSISDN")
        print(f"  - Flag WA = N     : {jml_non_wa:,} MSISDN")

    print("\nPilih Request Channel Campaign:")
    print(f"  [1] WA Only         (default Rp {CHANNEL_TARIF_DEFAULT['WA']:,}/MSISDN)")
    print(f"  [2] SMS Only        (default Rp {CHANNEL_TARIF_DEFAULT['SMS']:,}/MSISDN)")
    print(f"  [3] Pop-up Only     (default Rp {CHANNEL_TARIF_DEFAULT['POPUP']:,}/MSISDN)")
    print(f"  [4] MMS Only        (default Rp {CHANNEL_TARIF_DEFAULT['MMS']:,}/MSISDN)")
    print(f"  [5] Keseluruhan / Hybrid (Prioritas WA -> Sisa Budget ke SMS/Pop-up/MMS)")

    mode_map = {'1': 'WA', '2': 'SMS', '3': 'POPUP', '4': 'MMS', '5': 'HYBRID'}
    while True:
        ch_inp = input("\nPilih mode channel (1-5): ").strip()
        if ch_inp in mode_map:
            channel_mode = mode_map[ch_inp]
            break
        print("  [!] Pilih angka 1 sampai 5.")

    results_per_channel = {}

    if channel_mode == 'HYBRID':
        fb_choice = input("Channel fallback untuk Non-WA (N)? [1] SMS  [2] POPUP  [3] MMS (Enter = SMS): ").strip()
        fallback_ch = {'2': 'POPUP', '3': 'MMS'}.get(fb_choice, 'SMS')

        tarif_wa = parse_angka(input(f"Tarif WA/MSISDN (Enter = Rp {CHANNEL_TARIF_DEFAULT['WA']}): "), CHANNEL_TARIF_DEFAULT['WA'])
        tarif_fb = parse_angka(input(f"Tarif {fallback_ch}/MSISDN (Enter = Rp {CHANNEL_TARIF_DEFAULT[fallback_ch]}): "), CHANNEL_TARIF_DEFAULT[fallback_ch])

        est_penuh = (jml_wa * tarif_wa) + (jml_non_wa * tarif_fb)
        print(f"  [i] Estimasi biaya FULL WL: Rp {est_penuh:,}")

        budget = parse_angka(input("\nMasukkan Budget Campaign (Rp, contoh 5.000.000): "))
        while budget < min(tarif_wa, tarif_fb):
            budget = parse_angka(input(f"  [!] Budget minimal Rp {min(tarif_wa, tarif_fb):,}. Masukkan lagi: "))

        sel_wa = ambil_msisdn_seimbang(df[df['__is_wa__']].copy(), has_teritori, budget // tarif_wa, mode_teritori, priority_list)
        sisa_setelah_wa = budget - (len(sel_wa) * tarif_wa)
        sel_fb = ambil_msisdn_seimbang(df[~df['__is_wa__']].copy(), has_teritori, sisa_setelah_wa // tarif_fb, mode_teritori, priority_list)

        results_per_channel['WA'] = (sel_wa, tarif_wa)
        results_per_channel[fallback_ch] = (sel_fb, tarif_fb)

    else:
        default_t = CHANNEL_TARIF_DEFAULT[channel_mode]
        tarif_ch = parse_angka(input(f"Tarif {channel_mode}/MSISDN (Enter = Rp {default_t}): "), default_t)

        if channel_mode == 'WA':
            pool_ch = df[df['__is_wa__']].copy() if has_wa_col else df.copy()
        else:
            if has_wa_col:
                print(f"\nPool untuk {channel_mode}: [1] Semua MSISDN ({jml_total:,}) | [2] Khusus Non-WA ({jml_non_wa:,})")
                sub_p = input("Pilih pool (Enter = [1] Semua): ").strip()
                pool_ch = df[~df['__is_wa__']].copy() if sub_p == '2' else df.copy()
            else:
                pool_ch = df.copy()

        print(f"  [i] Estimasi biaya FULL pool {channel_mode}: Rp {len(pool_ch) * tarif_ch:,}")

        budget = parse_angka(input("\nMasukkan Budget Campaign (Rp, contoh 5.000.000): "))
        while budget < tarif_ch:
            budget = parse_angka(input(f"  [!] Budget minimal Rp {tarif_ch:,}. Masukkan lagi: "))

        sel_ch = ambil_msisdn_seimbang(pool_ch, has_teritori, budget // tarif_ch, mode_teritori, priority_list)
        results_per_channel[channel_mode] = (sel_ch, tarif_ch)

    print_step("STEP 8: RINGKASAN AUDIT & GENERATE FILE OUTPUT")
    total_terpilih = 0
    total_biaya = 0

    for ch_name, (df_sel, tarif) in results_per_channel.items():
        biaya_ch = len(df_sel) * tarif
        total_terpilih += len(df_sel)
        total_biaya += biaya_ch
        print(f"  - Channel {ch_name:<6} : {len(df_sel):>9,} MSISDN  (@ Rp {tarif:,} = Rp {biaya_ch:>12,})")

    print(f"  {'-'*62}")
    print(f"  - Nama Campaign  : {campaign_name}")
    print(f"  - Folder Bulan   : {bulan_terpilih} ({active_folder})")
    print(f"  - Nomor CC       : {len(cc_list):>9,} nomor (di baris paling atas)")
    print(f"  - Total Broadcast: {total_terpilih:>9,} MSISDN")
    print(f"  - Total Biaya    : Rp {total_biaya:>12,}  (Sisa Budget: Rp {budget - total_biaya:,})")

    if has_teritori and total_terpilih > 0:
        print(f"\n  Distribusi Hasil per '{teritori_name}':")
        audit_df = pd.DataFrame({'Pool_Total': df['__teritori__'].value_counts()})
        if priority_list:
            audit_df['Status'] = audit_df.index.map(lambda x: 'PRIORITAS' if x in priority_list else 'Lainnya')
        for ch_name, (df_sel, _) in results_per_channel.items():
            audit_df[f'Terpilih_{ch_name}'] = df_sel['__teritori__'].value_counts()
        audit_df = audit_df.fillna(0)
        for c in audit_df.columns:
            if c != 'Status':
                audit_df[c] = audit_df[c].astype(int)
        ch_cols = [f'Terpilih_{ch}' for ch in results_per_channel.keys()]
        audit_df['Total_Terpilih'] = audit_df[ch_cols].sum(axis=1)
        sort_cols = ['Status', 'Total_Terpilih'] if 'Status' in audit_df.columns else ['Total_Terpilih']
        audit_df = audit_df.sort_values(by=sort_cols, ascending=[False]*len(sort_cols))
        print(audit_df.to_string())

    fmt = input("\nFormat file output? [1] .csv  [2] .txt (Enter = .csv): ").strip()
    ext_out = '.txt' if fmt == '2' else '.csv'

    saved_files = []

    def simpan_output(msisdn_list, nama_tanpa_ext):
        out_df = pd.DataFrame({'msisdn': cc_list + msisdn_list})
        fpath = os.path.join(active_folder, f"{nama_tanpa_ext}{ext_out}")

        if os.path.exists(fpath):
            timpa = input(f"  [!] File '{os.path.basename(fpath)}' sudah ada. Timpa? (y = Timpa / Enter = Tambah jam): ").strip().lower()
            if timpa != 'y':
                ts = datetime.now().strftime('%H%M%S')
                fpath = os.path.join(active_folder, f"{nama_tanpa_ext}_{ts}{ext_out}")

        out_df.to_csv(fpath, index=False)
        saved_files.append((fpath, len(out_df)))
        return out_df

    if channel_mode == 'HYBRID':
        print("\nOpsi output untuk mode Keseluruhan (Hybrid):")
        print(f"  [1] Gabung 1 file       ({campaign_name}{ext_out})")
        print(f"  [2] Pisah per channel   ({campaign_name}_WA{ext_out} & {campaign_name}_<FALLBACK>{ext_out})")
        print(f"  [3] Generate KEDUANYA")
        opsi_out = input("Pilih opsi output (1/2/3, Enter = [2]): ").strip() or '2'

        if opsi_out in ('1', '3'):
            all_msisdn = []
            for _, (df_sel, _) in results_per_channel.items():
                all_msisdn.extend(df_sel['__msisdn_clean__'].tolist())
            preview_df = simpan_output(all_msisdn, campaign_name)

        if opsi_out in ('2', '3'):
            for ch_name, (df_sel, _) in results_per_channel.items():
                if len(df_sel) > 0:
                    preview_df = simpan_output(
                        df_sel['__msisdn_clean__'].tolist(),
                        f"{campaign_name}_{ch_name}"
                    )
    else:
        df_sel, _ = results_per_channel[channel_mode]
        preview_df = simpan_output(df_sel['__msisdn_clean__'].tolist(), campaign_name)

    print(f"\n[SUKSES] File tersimpan di folder terdeteksi ({active_folder}):")
    for fpath, nrows in saved_files:
        print(f"  -> {os.path.basename(fpath)}  ({nrows:,} baris termasuk CC)")
        print(f"     Path penuh: {fpath}")

    if saved_files:
        print("\nPreview 10 baris pertama output:")
        print(preview_df.head(10).to_string(index=False))

if __name__ == '__main__':
    jalankan_pipeline_wl()
