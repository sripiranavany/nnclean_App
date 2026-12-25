/**
 * Receives the daily report ("Tagesrapport") from the Android app and writes it into this Google Sheet.
 * Setup: see README.md in this folder. This file is public and contains NO secret: setup() creates the
 * access key and keeps it in the Script Properties of your own copy.
 *
 * The next line limits the script to this one spreadsheet instead of all your Google Sheets. Keep it.
 * @OnlyCurrentDoc
 */
var TAB = 'Tagesrapport';
var HEADER = ['No', 'Datum', 'Tätigkeit', 'Rechnungsbeleg / Rechnungsbetrag', 'Barzahlung', 'Mitarbeit (Std)', 'ID'];
var FORMATS = ['0', 'dd.mm.yyyy', 'General', 'General', '#,##0.00', '0.00', 'General'];
var LIST_DAYS = 31; // how far back the app can read; keeps a leaked key from exposing older entries
var ID_COL = 7; // hidden; lets the app retry after a lost connection without creating a second row

/** Run once in the editor. Prints the key to paste into the app. */
function setup() {
  sheet_();
  var props = PropertiesService.getScriptProperties();
  if (!props.getProperty('KEY')) props.setProperty('KEY', newKey_());
  Logger.log('Zugangsschlüssel für die App: ' + props.getProperty('KEY'));
}

/** Run if a phone is lost or the key was seen by someone else. The old key stops working at once. */
function rotateKey() {
  PropertiesService.getScriptProperties().setProperty('KEY', newKey_());
  setup();
}

function doPost(e) {
  try {
    var req = JSON.parse(e.postData.contents);
    if (!authorized_(req.key)) return json_({ ok: false, error: 'unauthorized' });
    if (req.action === 'ping') return json_({ ok: true });
    if (req.action === 'list') return json_({ ok: true, entries: list_() });
    if (req.action !== 'save' || !valid_(req.entry)) return json_({ ok: false, error: 'invalid' });
    return json_({ ok: true, no: save_(req.entry) });
  } catch (err) {
    return json_({ ok: false, error: 'server' }); // no details to the outside
  }
}

function authorized_(key) {
  var expected = PropertiesService.getScriptProperties().getProperty('KEY');
  return !!expected && typeof key === 'string' && key === expected;
}

function valid_(x) {
  function amount(v, max) { return v === null || (typeof v === 'number' && v >= 0 && v <= max); }
  function text(v, min, max) { return typeof v === 'string' && v.length >= min && v.length <= max; }
  return !!x && text(x.id, 36, 36) && /^[0-9a-f-]+$/.test(x.id) &&
    typeof x.date === 'string' && /^\d{4}-\d{2}-\d{2}$/.test(x.date) &&
    text(x.work, 1, 1000) &&
    (amount(x.invoice, 9999999.99) || text(x.invoice, 1, 200)) &&
    amount(x.cash, 9999999.99) && amount(x.hours, 999);
}

/** Adds a row, or replaces the row with the same ID (a retry). Returns its number. */
function save_(x) {
  var lock = LockService.getScriptLock();
  lock.waitLock(20000);
  try {
    var sheet = sheet_();
    var last = sheet.getLastRow();
    var row = last + 1;
    var no = 1;
    if (last > 1) {
      var rows = sheet.getRange(2, 1, last - 1, ID_COL).getValues();
      for (var i = 0; i < rows.length; i++) {
        if (rows[i][ID_COL - 1] === x.id) { row = i + 2; no = rows[i][0]; break; }
        if (typeof rows[i][0] === 'number') no = Math.max(no, rows[i][0] + 1);
      }
    }
    sheet.getRange(row, 1, 1, ID_COL).setNumberFormats([FORMATS]).setValues([[
      no, x.date, text_(x.work), typeof x.invoice === 'string' ? text_(x.invoice) : blank_(x.invoice),
      blank_(x.cash), blank_(x.hours), text_(x.id)
    ]]);
    SpreadsheetApp.flush();
    return no;
  } finally {
    lock.releaseLock();
  }
}

/** Entries of the last LIST_DAYS days, in sheet order, without their IDs. */
function list_() {
  var sheet = sheet_();
  var last = sheet.getLastRow();
  if (last < 2) return [];
  var zone = SpreadsheetApp.getActiveSpreadsheet().getSpreadsheetTimeZone();
  var from = Utilities.formatDate(new Date(Date.now() - LIST_DAYS * 86400000), zone, 'yyyy-MM-dd');
  var entries = [];
  sheet.getRange(2, 1, last - 1, ID_COL - 1).getValues().forEach(function (r) {
    if (!(r[1] instanceof Date)) return; // e.g. a total row added by hand
    var date = Utilities.formatDate(r[1], zone, 'yyyy-MM-dd');
    if (date >= from) {
      entries.push({ no: String(r[0]), date: date, work: String(r[2]), invoice: String(r[3]), cash: String(r[4]), hours: String(r[5]) });
    }
  });
  return entries;
}

/** The leading apostrophe makes Sheets store plain text: never a formula, date or number. */
function text_(s) { return "'" + s; }

function blank_(v) { return v === null ? '' : v; }

function sheet_() {
  var book = SpreadsheetApp.getActiveSpreadsheet();
  var sheet = book.getSheetByName(TAB) || book.insertSheet(TAB);
  if (sheet.getLastRow() === 0) {
    sheet.getRange(1, 1, 1, HEADER.length).setValues([HEADER]).setFontWeight('bold');
    sheet.setFrozenRows(1);
    sheet.hideColumns(ID_COL);
  }
  return sheet;
}

function newKey_() { return (Utilities.getUuid() + Utilities.getUuid()).replace(/-/g, ''); }

function json_(o) { return ContentService.createTextOutput(JSON.stringify(o)).setMimeType(ContentService.MimeType.JSON); }
