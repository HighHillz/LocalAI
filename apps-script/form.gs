/**
 * The mobile "Add Transaction" form, bound to the finance spreadsheet.
 * form-index.html is its page, saved in the script project as "index".
 *
 * The page's dropdowns don't protect anything: whoever can open the form can
 * call addTransaction() with any values, so every field is checked here.
 */

const FORM_TYPES = ['Expense', 'Income', 'Transfer'];
const FORM_MAX_AMOUNT = 10000000;

function doGet() {
  return HtmlService
    .createHtmlOutputFromFile('index')
    .setTitle('Add Transaction');
}


function addTransaction(data) {
  const book = SpreadsheetApp.getActiveSpreadsheet();
  const sheet = book.getSheetByName('Transactions');

  if (!sheet) {
    throw new Error('Transactions sheet not found.');
  }

  data = data || {};

  if (FORM_TYPES.indexOf(data.type) === -1) {
    throw new Error('Type must be one of: ' + FORM_TYPES.join(', ') + '.');
  }

  const date = formDate_(data.date, book.getSpreadsheetTimeZone());

  // Sheets runs text starting with "=" as a formula, so drop that start.
  const description = String(data.description || '')
    .replace(/[\u0000-\u001f\u007f]+/g, ' ')
    .replace(/^[\s=+\-@']+/, '')
    .trim()
    .slice(0, 200);

  if (!description) {
    throw new Error('Description is required.');
  }

  const amount = Math.round(parseFloat(data.amount) * 100) / 100;

  if (!isFinite(amount) || amount <= 0 || amount > FORM_MAX_AMOUNT) {
    throw new Error('Amount must be between 0.01 and ' + FORM_MAX_AMOUNT + '.');
  }

  let account;
  let category;

  if (data.type === 'Transfer') {
    const from = formListed_(book, data.fromAccount, /account/i, 'From account');
    const to = formListed_(book, data.toAccount, /account/i, 'To account');

    if (from === to) {
      throw new Error('From and To accounts cannot be the same.');
    }

    account = from + ' → ' + to;
    category = 'Transfer';
  } else {
    account = formListed_(book, data.account, /account/i, 'Account');
    category = formListed_(book, data.category, formCategoryHeader_(book, data.type), 'Category');
  }

  // Two submissions at once must not land on the same row or ID.
  const lock = LockService.getScriptLock();
  lock.waitLock(20000);

  try {
    const row = sheet.getLastRow() + 1;
    const id = Math.max(
      formLargestId_(sheet),
      formLargestId_(book.getSheetByName('Deleted'))
    ) + 1;

    sheet.getRange(row, 1, 1, 7).setValues([[
      id, date, description, data.type, amount, account, category
    ]]);

    sheet.getRange(row, 9).setValue(
      Utilities.formatDate(date, book.getSpreadsheetTimeZone(), 'MMM yyyy')
    );

    SpreadsheetApp.flush();
  } finally {
    lock.releaseLock();
  }

  return 'Transaction added successfully!';
}


function formDate_(value, timeZone) {
  value = String(value || '');

  if (!/^\d{4}-\d{2}-\d{2}$/.test(value)) {
    throw new Error('Date is required.');
  }

  const date = Utilities.parseDate(value, timeZone, 'yyyy-MM-dd');

  if (Utilities.formatDate(date, timeZone, 'yyyy-MM-dd') !== value) {
    throw new Error('Date ' + value + ' does not exist.');
  }

  return date;
}


/**
 * Matches the type's own column ("Expense Category") if the Lists tab has one,
 * otherwise every category column.
 */
function formCategoryHeader_(book, type) {
  const headers = book.getSheetByName('Lists').getDataRange().getDisplayValues()[0];
  const own = new RegExp(type + '.*categor', 'i');

  return headers.some(h => own.test(h)) ? own : /categor/i;
}


/**
 * The Lists tab's spelling of a name, or an error if it isn't listed.
 */
function formListed_(book, value, headerPattern, what) {
  const rows = book.getSheetByName('Lists').getDataRange().getDisplayValues();
  const wanted = String(value || '').trim().toLowerCase();

  for (let col = 0; col < rows[0].length; col++) {
    if (!headerPattern.test(rows[0][col])) {
      continue;
    }

    for (let i = 1; i < rows.length; i++) {
      const name = String(rows[i][col]).trim();

      if (name && name.toLowerCase() === wanted) {
        return name;
      }
    }
  }

  throw new Error(what + ' is not in the Lists tab.');
}


function formLargestId_(sheet) {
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
