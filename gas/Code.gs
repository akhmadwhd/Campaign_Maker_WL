/**
 * ============================================================================
 * WL Campaign & Report - Google Apps Script Web App (Strict Read-Only API)
 * ============================================================================
 *
 * PANDUAN KONFIGURASI & DEPLOYMENT:
 *
 * 1. Mengisi Script Properties (WAJIB, JANGAN HARDCODE DI DALAM KODE):
 *    - Buka editor Google Apps Script (script.google.com) yang terhubung atau
 *      proyek GAS baru.
 *    - Klik ikon gerigi "Project Settings" (Setelan Proyek) di sidebar kiri.
 *    - Gulir ke bagian "Script Properties" -> klik "Add script property".
 *    - Tambahkan 2 properti berikut:
 *        a. Property: SPREADSHEET_ID
 *           Value   : ID Google Spreadsheet target (bagian tengah URL Sheets
 *                     di antara /d/ dan /edit).
 *        b. Property: VIEW_TOKEN
 *           Value   : Token rahasia acak untuk akses baca dashboard Web UI
 *                     (buat string acak yang kuat, misal 32+ karakter).
 *    - Klik "Save script properties".
 *
 * 2. Cara Deploy sebagai Web App (Deployment Baru):
 *    - Klik tombol "Deploy" -> "New deployment" (Deployment baru).
 *    - Pada "Select type", pilih "Web app".
 *    - Isi Description (opsional), misal: "Campaign Report Read-Only API".
 *    - Execute as       : "Me" (Saya)
 *    - Who has access   : "Anyone" (Siapa saja — akses tetap dilindungi
 *                         oleh validasi parameter ?token=VIEW_TOKEN).
 *    - Klik "Deploy", lalu izinkan akses Spreadsheet saat diminta OAuth.
 *    - Salin "Web app URL" dan masukkan ke Settings Modal di Web UI bersama
 *      VIEW_TOKEN yang sama.
 *
 * 3. Cara Re-deploy Web App (Jika Memperbarui dari Fase Sebelumnya):
 *    - Tempel kode terbaru ke editor Apps Script lalu simpan (Ctrl+S).
 *    - Klik tombol "Deploy" -> "Manage deployments".
 *    - Klik ikon pensil ("Edit") pada deployment Web App aktif.
 *    - Pada dropdown "Version", pilih "New version" (WAJIB agar perubahan
 *      kode aktif pada URL Web App yang sudah ada).
 *    - Klik "Deploy" -> "Done". URL Web App tetap sama dan tidak perlu diganti.
 *
 * CATATAN KEAMANAN:
 * - Layanan ini bersifat STRICT READ-ONLY (hanya menyediakan HTTP GET doGet).
 * - Membaca tab Summary, Top_Package, Report_Cluster, Sync_Logs, & System_Config.
 * - Tidak ada endpoint penulisan data dan tidak ada akses Google Drive.
 * ============================================================================
 */

/**
 * Entry point HTTP GET untuk Web App Google Apps Script.
 * Mendukung action=ping dan action=dashboard dengan validasi VIEW_TOKEN.
 *
 * @param {GoogleAppsScript.Events.DoGet} e Event request HTTP GET
 * @return {GoogleAppsScript.Content.TextOutput} JSON response
 */
function doGet(e) {
  try {
    var props = PropertiesService.getScriptProperties();
    var spreadsheetId = String(props.getProperty('SPREADSHEET_ID') || '').trim();
    var viewToken = String(props.getProperty('VIEW_TOKEN') || '').trim();

    if (!spreadsheetId || !viewToken) {
      return jsonResponse_({
        status: 'error',
        code: 500,
        message: 'Script Properties SPREADSHEET_ID / VIEW_TOKEN belum dikonfigurasi di Google Apps Script.'
      });
    }

    var params = (e && e.parameter) ? e.parameter : {};
    var providedToken = String(params.token || '').trim();

    if (!providedToken || !constantTimeEqual_(providedToken, viewToken)) {
      return jsonResponse_({
        status: 'error',
        code: 401,
        message: 'Token akses (VIEW_TOKEN) tidak valid atau kosong.'
      });
    }

    var action = String(params.action || 'dashboard').trim().toLowerCase();
    var ss = SpreadsheetApp.openById(spreadsheetId);
    var systemConfig = readSystemConfig_(ss);

    var rawSyncLogs = readSheetAsObjects_(ss, 'Sync_Logs');
    rawSyncLogs.reverse();
    rawSyncLogs.sort(function (a, b) {
      var ta = a && a.synced_at ? String(a.synced_at) : '';
      var tb = b && b.synced_at ? String(b.synced_at) : '';
      if (ta === tb) {
        return 0;
      }
      return tb > ta ? 1 : -1;
    });
    var syncLogs = rawSyncLogs.slice(0, 50);
    var lastSync = syncLogs.length > 0 ? syncLogs[0] : null;

    if (action === 'ping') {
      return jsonResponse_({
        status: 'ok',
        service: 'WL Campaign Report GAS API',
        last_sync: lastSync,
        system_config: systemConfig
      });
    }

    if (action === 'dashboard') {
      var summary = readSheetAsObjects_(ss, 'Summary');
      var topPackage = readSheetAsObjects_(ss, 'Top_Package');
      var reportCluster = readSheetAsObjects_(ss, 'Report_Cluster');

      return jsonResponse_({
        status: 'ok',
        fetched_at: new Date().toISOString(),
        last_sync: lastSync,
        system_config: systemConfig,
        summary: summary,
        top_package: topPackage,
        report_cluster: reportCluster,
        sync_logs: syncLogs
      });
    }

    return jsonResponse_({
      status: 'error',
      code: 400,
      message: "Parameter action tidak dikenali. Gunakan 'ping' atau 'dashboard'."
    });
  } catch (err) {
    return jsonResponse_({
      status: 'error',
      code: 500,
      message: err && err.message ? err.message : String(err)
    });
  }
}

/**
 * Mengembalikan respons JSON dengan MIME type application/json.
 *
 * @param {Object} payload Objek yang akan diserialisasi ke JSON
 * @return {GoogleAppsScript.Content.TextOutput}
 */
function jsonResponse_(payload) {
  return ContentService
    .createTextOutput(JSON.stringify(payload))
    .setMimeType(ContentService.MimeType.JSON);
}

/**
 * Perbandingan string dalam waktu konstan (constant-time) untuk mencegah timing attack.
 *
 * @param {string} a String pertama
 * @param {string} b String kedua
 * @return {boolean}
 */
function constantTimeEqual_(a, b) {
  if (typeof a !== 'string' || typeof b !== 'string') {
    return false;
  }
  var lenA = a.length;
  var lenB = b.length;
  var maxLen = Math.max(lenA, lenB);
  var diff = lenA ^ lenB;
  for (var i = 0; i < maxLen; i++) {
    var codeA = i < lenA ? a.charCodeAt(i) : 0;
    var codeB = i < lenB ? b.charCodeAt(i) : 0;
    diff |= (codeA ^ codeB);
  }
  return diff === 0 && maxLen > 0;
}

/**
 * Membaca seluruh isi tab Google Sheets (read-only) sebagai array objek berdasarkan header baris 1.
 * Mengembalikan array kosong [] secara aman jika tab belum ada atau belum berisi data.
 *
 * @param {GoogleAppsScript.Spreadsheet.Spreadsheet} spreadsheet Objek Spreadsheet
 * @param {string} sheetName Nama tab
 * @return {Array<Object>}
 */
function readSheetAsObjects_(spreadsheet, sheetName) {
  var sheet = spreadsheet.getSheetByName(sheetName);
  if (!sheet) {
    return [];
  }

  var lastRow = sheet.getLastRow();
  var lastCol = sheet.getLastColumn();
  if (lastRow < 2 || lastCol < 1) {
    return [];
  }

  var values = sheet.getRange(1, 1, lastRow, lastCol).getValues();
  if (!values || values.length < 2) {
    return [];
  }

  var headers = values[0].map(function (h) {
    return String(h === null || h === undefined ? '' : h).trim();
  });

  var rows = [];
  for (var r = 1; r < values.length; r++) {
    var rowArr = values[r];
    var hasContent = false;
    var obj = {};

    for (var c = 0; c < headers.length; c++) {
      var key = headers[c];
      if (!key) {
        continue;
      }
      var coerced = coerceCellValue_(rowArr[c]);
      if (coerced !== '' && coerced !== null && coerced !== undefined) {
        hasContent = true;
      }
      obj[key] = coerced;
    }

    if (hasContent) {
      rows.push(obj);
    }
  }

  return rows;
}

/**
 * Membaca tab System_Config (read-only) untuk mengambil COLAB_URL dan updated_at.
 * Mengembalikan string kosong bila tab System_Config belum tersedia.
 *
 * @param {GoogleAppsScript.Spreadsheet.Spreadsheet} spreadsheet Objek Spreadsheet
 * @return {{colab_url: string, colab_updated_at: string}}
 */
function readSystemConfig_(spreadsheet) {
  var rows = readSheetAsObjects_(spreadsheet, 'System_Config');
  var foundUrl = '';
  var foundUpdatedAt = '';

  for (var i = 0; i < rows.length; i++) {
    var row = rows[i];
    var rowKey = String(row && row.key !== undefined ? row.key : '').trim().toUpperCase();
    if (rowKey === 'COLAB_URL') {
      foundUrl = String(row.value !== undefined && row.value !== null ? row.value : '').trim();
      foundUpdatedAt = String(row.updated_at !== undefined && row.updated_at !== null ? row.updated_at : '').trim();
      break;
    }
  }

  return {
    colab_url: foundUrl,
    colab_updated_at: foundUpdatedAt
  };
}

/**
 * Mengonversi nilai sel Google Sheets ke tipe JSON yang sesuai
 * sambil mempertahankan angka/persentase sebagai number.
 *
 * @param {*} val Nilai sel mentah dari getValues()
 * @return {string|number|boolean}
 */
function coerceCellValue_(val) {
  if (val === null || val === undefined) {
    return '';
  }

  if (Object.prototype.toString.call(val) === '[object Date]') {
    var tz = Session.getScriptTimeZone() || 'Asia/Makassar';
    var hasTime = val.getHours() !== 0 || val.getMinutes() !== 0 || val.getSeconds() !== 0;
    return Utilities.formatDate(val, tz, hasTime ? 'yyyy-MM-dd HH:mm:ss' : 'yyyy-MM-dd');
  }

  if (typeof val === 'number') {
    return isFinite(val) ? val : 0;
  }

  if (typeof val === 'boolean') {
    return val;
  }

  var s = String(val).trim();
  if (s === '') {
    return '';
  }

  if (/^-?(0|[1-9]\d*)(\.\d+)?$/.test(s) && s.length <= 15) {
    var num = Number(s);
    if (isFinite(num)) {
      return num;
    }
  }

  if (/^-?(0|[1-9]\d*)(\.\d+)?%$/.test(s)) {
    var pct = Number(s.slice(0, -1));
    if (isFinite(pct)) {
      return pct;
    }
  }

  return s;
}
