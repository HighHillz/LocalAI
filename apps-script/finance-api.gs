/**
 * Lumen Finance API
 *
 * A standalone web app that runs as you and accepts requests without a Google
 * sign-in. Every request must carry the API key from Script Properties, so the
 * URL alone is not enough to read or write anything.
 *
 * Script Properties:
 *   GENERAL_AI_API_KEY  shared secret, also in ~/.config/lumen-agent/finance.key
 *   SHEET_ID            the finance spreadsheet's ID
 *
 * Actions:
 *   summary             balances from the Dashboard
 *   monthSummary        income / expense / investment for one month
 *   categories          expenses by category for one month
 *   recentTransactions  newest transactions first
 *   options             transaction types and the Lists tab
 *   transactions        every transaction between two dates, oldest first
 *   addTransaction      appends one row (the agent asks the user first)
 *   updateTransaction   rewrites one row, if it is still what the user approved
 *   deleteTransaction   moves one row to the Deleted tab, under the same check
 */

const TYPES = ['Expense', 'Income', 'Investment', 'Transfer'];

// Lists tab columns, matched on their row-1 header.
const LISTS_SHEET = 'Lists';
const ACCOUNT_HEADER = /account/i;
const CATEGORY_HEADER = /categor/i;

const MAX_LIMIT = 50;
const MAX_DESCRIPTION = 200;
const MAX_AMOUNT = 10000000;
const MIN_DATE = '2015-01-01';
const MAX_DAYS_AHEAD = 366;
const DELETED_SHEET = 'Deleted';
const REQUEST_TTL_SECONDS = 6 * 60 * 60;

function doPost(e) {
  try {
    const request = JSON.parse(e.postData.contents);

    const apiKey = PropertiesService
      .getScriptProperties()
      .getProperty('GENERAL_AI_API_KEY');

    if (!apiKey || request.apiKey !== apiKey) {
      return jsonResponse_({
        success: false,
        error: 'Unauthorized'
      });
    }

    let result;

    switch (request.action) {
      case 'summary':
        result = getSummary_();
        break;

      case 'monthSummary':
        result = getMonthSummary_(request.month);
        break;

      case 'categories':
        result = getCategorySummary_(request.month);
        break;

      case 'recentTransactions':
        result = getRecentTransactions_(request.limit);
        break;

      case 'options':
        result = getOptions_();
        break;

      case 'transactions':
        result = getTransactions_(request.from, request.to);
        break;

      case 'addTransaction':
        result = once_(request.requestId, () => addTransactionRow_(request.transaction));
        break;

      case 'updateTransaction':
        result = once_(request.requestId, () =>
          updateTransactionRow_(request.id, request.expected, request.transaction));
        break;

      case 'deleteTransaction':
        result = once_(request.requestId, () =>
          deleteTransactionRow_(request.id, request.expected));
        break;

      default:
        throw new Error('Unknown action: ' + request.action);
    }

    return jsonResponse_({
      success: true,
      data: result
    });

  } catch (error) {
    return jsonResponse_({
      success: false,
      error: error.message
    });
  }
}


/**
 * Run once from the editor: it asks for access to the spreadsheet and logs
 * the Dashboard summary, which confirms SHEET_ID is right.
 */
function checkSetup() {
  Logger.log(JSON.stringify(getSummary_()));
  Logger.log(JSON.stringify(getOptions_()));
}


/* ============================================================
   READ ACTIONS
   ============================================================ */

/**
 * Current financial summary, read from the values the Dashboard calculates.
 */
function getSummary_() {
  const sheet = book_().getSheetByName('Dashboard');

  if (!sheet) {
    throw new Error('Dashboard sheet not found.');
  }

  return {
    netWorth: sheet.getRange('B5').getValue(),
    bank: sheet.getRange('D5').getValue(),
    wallet: sheet.getRange('F5').getValue(),
    investments: sheet.getRange('H5').getValue(),
    cashRemaining: sheet.getRange('H13').getValue()
  };
}


/**
 * Monthly income / expense / investment summary.
 *
 * month format: "Aug 2026"
 */
function getMonthSummary_(month) {
  requireMonth_(month);

  let income = 0;
  let expense = 0;
  let investment = 0;

  getTransactionData_().forEach(row => {
    const type = row[3];
    const amount = Number(row[4]) || 0;

    if (monthKey_(row[1]) !== month) {
      return;
    }

    if (type === 'Income') {
      income += amount;
    }

    if (type === 'Expense') {
      expense += amount;
    }

    if (type === 'Investment') {
      investment += amount;
    }
  });

  return {
    month: month,
    income: income,
    expense: expense,
    investment: investment,
    cashRemaining: income - expense - investment
  };
}


/**
 * Category-wise expense summary for one month.
 */
function getCategorySummary_(month) {
  requireMonth_(month);

  const categories = {};

  getTransactionData_().forEach(row => {
    const type = row[3];
    const amount = Number(row[4]) || 0;

    if (monthKey_(row[1]) !== month || type !== 'Expense') {
      return;
    }

    const name = row[6] || 'Uncategorized';
    categories[name] = (categories[name] || 0) + amount;
  });

  return categories;
}


/**
 * The most recent transactions, newest first.
 */
function getRecentTransactions_(limit) {
  limit = Math.min(Math.max(Number(limit) || 5, 1), MAX_LIMIT);

  return getTransactionData_()
    .sort((a, b) => (new Date(b[1]) - new Date(a[1])) || (Number(b[0]) - Number(a[0])))
    .slice(0, limit)
    .map(asTransaction_);
}


/**
 * Every transaction from one date to another, both included and both
 * optional (yyyy-MM-dd), oldest first.
 */
function getTransactions_(from, to) {
  const start = from ? formatDate_(parseDate_(from)) : '';
  const end = to ? formatDate_(parseDate_(to)) : '9999-12-31';

  return getTransactionData_()
    .filter(row => row[1] instanceof Date)
    .map(asTransaction_)
    .filter(t => t.date >= start && t.date <= end)
    .sort((a, b) => a.date.localeCompare(b.date) || (Number(a.id) - Number(b.id)));
}


/**
 * The transaction types and every list on the Lists tab, so the model picks
 * an existing name instead of inventing one.
 */
function getOptions_() {
  return {
    types: TYPES,
    lists: readLists_()
  };
}


/* ============================================================
   WRITE ACTIONS
   ============================================================ */

/**
 * Runs a write at most once per requestId, one at a time. A retry of a request
 * that already succeeded gets the first result back instead of a second write.
 */
function once_(requestId, write) {
  const cache = CacheService.getScriptCache();
  const key = requestId ? 'request:' + requestId : null;
  const lock = LockService.getScriptLock();

  lock.waitLock(20000);

  try {
    const done = key ? cache.get(key) : null;

    if (done) {
      return JSON.parse(done);
    }

    const result = write();

    // Written out before the lock is released, so the next request sees it.
    SpreadsheetApp.flush();

    if (key) {
      cache.put(key, JSON.stringify(result), REQUEST_TTL_SECONDS);
    }

    return result;

  } finally {
    lock.releaseLock();
  }
}


/**
 * Checks every field of a transaction and returns the values to write, in the
 * Lists tab's own spelling. Adding and editing both go through here.
 */
function validate_(data) {
  if (!data) {
    throw new Error('transaction is required.');
  }

  const type = String(data.type || '');

  if (TYPES.indexOf(type) === -1) {
    throw new Error('type must be one of: ' + TYPES.join(', ') + '.');
  }

  const date = parseDate_(data.date);
  const latest = new Date(Date.now() + MAX_DAYS_AHEAD * 24 * 60 * 60 * 1000);

  if (data.date < MIN_DATE || date > latest) {
    throw new Error('date ' + data.date + ' is too far in the past or future.');
  }

  const description = cleanText_(data.description);

  if (!description) {
    throw new Error('description is required.');
  }

  // Number() alone also accepts true, [5] and "".
  const amount = typeof data.amount === 'number'
    ? Math.round(data.amount * 100) / 100
    : NaN;

  if (!isFinite(amount) || amount <= 0 || amount > MAX_AMOUNT) {
    throw new Error('amount must be a number between 0.01 and ' + MAX_AMOUNT + '.');
  }

  const lists = readLists_();
  const accounts = namesUnder_(lists, ACCOUNT_HEADER);

  let account;
  let category;

  if (type === 'Transfer') {
    if (!data.fromAccount || !data.toAccount) {
      throw new Error('Both fromAccount and toAccount are required.');
    }

    const from = listed_(data.fromAccount, accounts, 'account');
    const to = listed_(data.toAccount, accounts, 'account');

    if (from === to) {
      throw new Error('fromAccount and toAccount cannot be the same.');
    }

    account = from + ' → ' + to;
    category = 'Transfer';

  } else {
    if (!data.account || !data.category) {
      throw new Error('account and category are required.');
    }

    account = listed_(data.account, accounts, 'account');
    category = listed_(data.category, categoriesFor_(lists, type), 'category');
  }

  return { date, description, type, amount, account, category };
}


/**
 * Text that is safe in a cell. Sheets runs a value starting with "=" as a
 * formula, and a formula such as IMPORTXML can send the sheet's contents
 * elsewhere, so leading formula characters are dropped.
 */
function cleanText_(value) {
  return String(value === undefined || value === null ? '' : value)
    .replace(/[\u0000-\u001f\u007f]+/g, ' ')
    .replace(/^[\s=+\-@']+/, '')
    .trim()
    .slice(0, MAX_DESCRIPTION);
}


/**
 * Validates one transaction and appends it. Returns the row as written.
 */
function addTransactionRow_(data) {
  const t = validate_(data);
  const sheet = transactionsSheet_();

  return writeRow_(sheet, sheet.getLastRow() + 1, nextId_(sheet), t);
}


/**
 * Replaces a transaction's fields, keeping its ID and its place in the sheet.
 */
function updateTransactionRow_(id, expected, data) {
  const sheet = transactionsSheet_();
  const row = findUnchanged_(sheet, id, expected);

  return writeRow_(sheet, row, id, validate_(data));
}


/**
 * Moves a transaction to the Deleted tab, so a mistake can be put back by hand.
 */
function deleteTransactionRow_(id, expected) {
  const sheet = transactionsSheet_();
  const row = findUnchanged_(sheet, id, expected);
  const columns = sheet.getLastColumn();

  let deleted = book_().getSheetByName(DELETED_SHEET);

  if (!deleted) {
    deleted = book_().insertSheet(DELETED_SHEET, book_().getSheets().length);
    sheet.getRange(1, 1, 1, columns)
      .copyTo(deleted.getRange(1, 1), { contentsOnly: true });
    deleted.getRange(1, columns + 1).setValue('Deleted at');
  }

  const target = deleted.getLastRow() + 1;

  sheet.getRange(row, 1, 1, columns)
    .copyTo(deleted.getRange(target, 1), { contentsOnly: true });
  deleted.getRange(target, columns + 1).setValue(new Date());

  sheet.deleteRow(row);

  return expected;
}


function writeRow_(sheet, row, id, t) {
  const month = monthKey_(t.date);

  sheet.getRange(row, 1, 1, 7).setValues([[
    id, t.date, t.description, t.type, t.amount, t.account, t.category
  ]]);

  sheet.getRange(row, 9).setValue(month);

  return {
    id: id,
    row: row,
    date: formatDate_(t.date),
    description: t.description,
    type: t.type,
    amount: t.amount,
    account: t.account,
    category: t.category,
    month: month
  };
}


/**
 * The row number of a transaction, provided it still holds what the user was
 * shown when they approved the change. Anything else is an error.
 */
function findUnchanged_(sheet, id, expected) {
  if (!expected) {
    throw new Error('expected is required.');
  }

  const rows = sheet
    .getRange(1, 1, sheet.getLastRow(), 7)
    .getValues();
  const matches = [];

  rows.forEach((row, i) => {
    if (i > 0 && row[0] !== '' && String(row[0]) === String(id)) {
      matches.push(i);
    }
  });

  if (!matches.length) {
    throw new Error('There is no transaction #' + id + '.');
  }

  if (matches.length > 1) {
    throw new Error(
      'Transaction #' + id + ' appears ' + matches.length +
      ' times in the sheet. Give each row its own ID first.'
    );
  }

  const now = asTransaction_(rows[matches[0]]);
  const fields = ['date', 'description', 'type', 'amount', 'account', 'category'];

  if (fields.some(f => String(now[f]) !== String(expected[f]))) {
    throw new Error('Transaction #' + id + ' has changed in the sheet. Look it up again.');
  }

  return matches[0] + 1;
}


/* ============================================================
   HELPERS
   ============================================================ */

let book;

function book_() {
  if (!book) {
    const id = PropertiesService.getScriptProperties().getProperty('SHEET_ID');

    if (!id) {
      throw new Error('SHEET_ID script property is not set.');
    }

    book = SpreadsheetApp.openById(id);
  }

  return book;
}


function transactionsSheet_() {
  const sheet = book_().getSheetByName('Transactions');

  if (!sheet) {
    throw new Error('Transactions sheet not found.');
  }

  return sheet;
}


/**
 * The Lists tab as { header: [names] }: row 1 holds the headers and each
 * column below it one list. Blank cells are skipped.
 */
function readLists_() {
  const sheet = book_().getSheetByName(LISTS_SHEET);

  if (!sheet) {
    throw new Error(LISTS_SHEET + ' sheet not found.');
  }

  const values = sheet.getDataRange().getDisplayValues();
  const lists = {};

  values[0].forEach((header, col) => {
    header = String(header).trim();

    if (!header) {
      return;
    }

    lists[header] = values
      .slice(1)
      .map(row => String(row[col]).trim())
      .filter(name => name !== '');
  });

  return lists;
}


/**
 * Every name in the lists whose header matches the pattern.
 */
function namesUnder_(lists, headerPattern) {
  const headers = Object.keys(lists).filter(h => headerPattern.test(h));

  if (!headers.length) {
    throw new Error(LISTS_SHEET + ' has no column headed like ' + headerPattern + '.');
  }

  return headers.reduce((names, h) => names.concat(lists[h]), []);
}


/**
 * The categories a type may use: its own column ("Expense Category") if the
 * Lists tab has one, otherwise every category.
 */
function categoriesFor_(lists, type) {
  const own = Object.keys(lists).filter(h =>
    CATEGORY_HEADER.test(h) && h.toLowerCase().includes(type.toLowerCase()));

  return own.length
    ? own.reduce((names, h) => names.concat(lists[h]), [])
    : namesUnder_(lists, CATEGORY_HEADER);
}


/**
 * The Lists spelling of a name, matched without regard to case, or an error
 * naming the valid choices so the model can correct itself.
 */
function listed_(value, names, what) {
  const wanted = String(value).trim().toLowerCase();
  const match = names.find(name => name.toLowerCase() === wanted);

  if (!match) {
    throw new Error(
      what + ' "' + value + '" is not in the ' + LISTS_SHEET +
      ' tab. Choose one of: ' + names.join(', ') + '.'
    );
  }

  return match;
}


/**
 * Transaction rows, columns A:G, skipping rows without an ID.
 */
function getTransactionData_() {
  const sheet = transactionsSheet_();
  const lastRow = sheet.getLastRow();

  if (lastRow < 2) {
    return [];
  }

  return sheet
    .getRange(2, 1, lastRow - 1, 7)
    .getValues()
    .filter(row => row[0] !== '');
}


/**
 * A sheet row, columns A:G, as the object the agent works with.
 */
function asTransaction_(row) {
  return {
    id: row[0],
    date: formatDate_(row[1]),
    description: row[2],
    type: row[3],
    amount: Number(row[4]) || 0,
    account: row[5],
    category: row[6]
  };
}


/**
 * One more than the largest ID in use or on the Deleted tab. Unlike
 * "row number - 1", this never repeats an ID after a row has been deleted.
 */
function nextId_(sheet) {
  return Math.max(largestId_(sheet), largestId_(book_().getSheetByName(DELETED_SHEET))) + 1;
}


function largestId_(sheet) {
  if (!sheet || sheet.getLastRow() < 2) {
    return 0;
  }

  return sheet
    .getRange(2, 1, sheet.getLastRow() - 1, 1)
    .getValues()
    .map(row => Number(row[0]))
    .filter(id => isFinite(id))
    .reduce((a, b) => Math.max(a, b), 0);
}


/**
 * "yyyy-MM-dd" as a date in the spreadsheet's timezone. Impossible dates such
 * as 2026-02-31 are rejected rather than rolled into March.
 */
function parseDate_(value) {
  value = String(value || '');

  if (!/^\d{4}-\d{2}-\d{2}$/.test(value)) {
    throw new Error('date must be in the form yyyy-MM-dd.');
  }

  const date = Utilities.parseDate(value, timeZone_(), 'yyyy-MM-dd');

  if (formatDate_(date) !== value) {
    throw new Error('date ' + value + ' does not exist.');
  }

  return date;
}


function requireMonth_(month) {
  if (!month) {
    throw new Error('Month is required. Example: Aug 2026');
  }
}


/**
 * "MMM yyyy" for a date, or null for anything that isn't a date.
 */
function monthKey_(value) {
  if (!(value instanceof Date)) {
    return null;
  }

  return Utilities.formatDate(value, timeZone_(), 'MMM yyyy');
}


function formatDate_(value) {
  if (!(value instanceof Date)) {
    return value;
  }

  return Utilities.formatDate(value, timeZone_(), 'yyyy-MM-dd');
}


/**
 * The spreadsheet's own timezone (File → Settings), so dates agree with
 * what the sheet shows, whatever this project's timezone is.
 */
function timeZone_() {
  return book_().getSpreadsheetTimeZone();
}


function jsonResponse_(data) {
  return ContentService
    .createTextOutput(JSON.stringify(data))
    .setMimeType(ContentService.MimeType.JSON);
}
