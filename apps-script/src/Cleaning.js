/**
 * DeskPilot cleaning steps for the "Raw import" tab.
 *
 * Plain JavaScript that runs in Google Apps Script and under Node. Every step
 * is a separate function that takes values and returns new values; nothing
 * here changes its input. CleanTab.js reads the raw tab, calls cleanTable,
 * and writes the result to the "Cleaned" tab.
 *
 * Steps, in order:
 *   1. trim whitespace in every cell and tidy the header names
 *   2. drop rows that are entirely blank
 *   3. fix dates written in mixed formats (to YYYY-MM-DD or YYYY-MM-DD HH:MM)
 *   4. standardise category labels to the shop's fixed list
 *      (also channel names and email case)
 *   5. remove duplicate rows (rows that are identical once cleaned)
 *   6. flag rows that share a ticket id but differ, instead of guessing
 */
var DeskPilotCleaning = (function () {
  function schema() {
    return typeof DeskPilotSchema !== 'undefined' ? DeskPilotSchema : require('./Schema.js');
  }

  var NOTES_COLUMN = 'cleaning_notes';
  var SOURCE_COLUMN = 'source_row';

  // Raw header (after normaliseHeader) -> the name used in Cleaned.
  var HEADER_ALIASES = {
    ticket_id: ['ticket_id', 'ticketid', 'ticket', 'ticket_no', 'ticket_number', 'id', 'case_id'],
    created_at: [
      'created_at',
      'created',
      'date',
      'created_date',
      'date_created',
      'submitted',
      'submitted_at',
      'received_at',
      'received',
      'timestamp',
      'opened',
    ],
    customer_email: ['customer_email', 'email', 'e_mail', 'email_address', 'customer_e_mail', 'from'],
    channel: ['channel', 'source', 'via', 'contact_channel'],
    category: ['category', 'categories', 'topic', 'issue_type', 'type_of_issue', 'queue'],
    subject: ['subject', 'title', 'summary'],
    message: ['message', 'body', 'description', 'text', 'instruction', 'customer_message'],
  };

  var DATE_COLUMNS = ['created_at'];

  // --- Step 1: whitespace --------------------------------------------------------

  /** "  Customer   E-mail " -> "customer_e_mail" */
  function normaliseHeader(h) {
    return cleanText(h)
      .toLowerCase()
      .replace(/[^a-z0-9]+/g, '_')
      .replace(/^_+|_+$/g, '');
  }

  /**
   * Trim one cell. Non-breaking and zero-width spaces become normal or nothing,
   * runs of spaces and tabs become one space, line breaks are kept (at most one
   * blank line in a row). Numbers and booleans are left alone.
   */
  function cleanText(value) {
    if (value === null || value === undefined) return '';
    if (typeof value !== 'string') return value;
    return value
      .replace(/\r\n?/g, '\n')
      .replace(/[   ]/g, ' ')
      .replace(/[​-‍﻿]/g, '')
      .replace(/[ \t\f\v]+/g, ' ')
      .split('\n')
      .map(function (line) {
        return line.trim();
      })
      .join('\n')
      .replace(/\n{3,}/g, '\n\n')
      .trim();
  }

  /**
   * Map raw headers to clean names. Known aliases get the standard name; other
   * columns keep their tidied name. A second column that maps to a name already
   * taken keeps its own tidied name, so no column is lost.
   */
  function canonicalHeaders(rawHeader) {
    var lookup = {};
    for (var canon in HEADER_ALIASES) {
      HEADER_ALIASES[canon].forEach(function (alias) {
        lookup[alias] = canon;
      });
    }
    var used = {};
    return rawHeader.map(function (h, i) {
      var norm = normaliseHeader(h) || 'column_' + (i + 1);
      var name = lookup[norm] || norm;
      if (used[name]) name = used[norm] ? norm + '_' + (i + 1) : norm;
      used[name] = true;
      return name;
    });
  }

  function isBlankRow(row) {
    for (var i = 0; i < row.length; i++) {
      var v = row[i];
      if (v === null || v === undefined) continue;
      if (typeof v === 'string' && cleanText(v) === '') continue;
      return false;
    }
    return true;
  }

  // --- Step 3: dates ---------------------------------------------------------------

  var MONTHS = {
    jan: 1, january: 1, feb: 2, february: 2, mar: 3, march: 3, apr: 4, april: 4,
    may: 5, jun: 6, june: 6, jul: 7, july: 7, aug: 8, august: 8,
    sep: 9, sept: 9, september: 9, oct: 10, october: 10, nov: 11, november: 11,
    dec: 12, december: 12,
  };
  var WEEKDAYS = /\b(mon|tue|tues|wed|thu|thur|thurs|fri|sat|sun)(day|nesday|sday|urday)?\b\.?/g;
  var TIME = '(?:[ t]+(\\d{1,2})(?::(\\d{2}))?(?::(\\d{2})(?:\\.\\d+)?)?\\s*(am|pm)?)?';
  var ZONE = '(?:\\s*(z|utc|gmt|[+-]\\d{2}:?\\d{2}))?';

  var RE_ISO = new RegExp('^(\\d{4})[-/.](\\d{1,2})[-/.](\\d{1,2})' + TIME + ZONE + '$');
  var RE_NUMERIC = new RegExp('^(\\d{1,2})[-/.](\\d{1,2})[-/.](\\d{4}|\\d{2})' + TIME + ZONE + '$');
  var RE_MONTH_FIRST = new RegExp('^([a-z]+)\\.?[ -](\\d{1,2})[ -](\\d{4}|\\d{2})' + TIME + ZONE + '$');
  var RE_DAY_FIRST = new RegExp('^(\\d{1,2})[ -]([a-z]+)\\.?[ -](\\d{4}|\\d{2})' + TIME + ZONE + '$');

  function pad(n) {
    return (n < 10 ? '0' : '') + n;
  }

  function isRealDate(y, m, d) {
    if (m < 1 || m > 12 || d < 1) return false;
    var days = [31, (y % 4 === 0 && y % 100 !== 0) || y % 400 === 0 ? 29 : 28, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31];
    return d <= days[m - 1];
  }

  function fullYear(y) {
    var n = parseInt(y, 10);
    return String(y).length === 2 ? 2000 + n : n;
  }

  function toHour(h, ampm) {
    if (h === undefined) return null;
    var hour = parseInt(h, 10);
    if (ampm) {
      if (hour < 1 || hour > 12) return NaN;
      if (ampm === 'am') hour = hour === 12 ? 0 : hour;
      else hour = hour === 12 ? 12 : hour + 12;
    }
    return hour;
  }

  function format(y, m, d, hour, minute) {
    var s = y + '-' + pad(m) + '-' + pad(d);
    if (hour !== null) s += ' ' + pad(hour) + ':' + pad(minute || 0);
    return s;
  }

  /**
   * Read one date cell written in any common format.
   * options.dayFirst: how to read 03/04/2026 when both parts could be the month.
   *   false (default) reads it the US way, March 4; true reads it as 3 April.
   * Returns { ok, value, ambiguous, zoneDropped, changed }. When ok is false,
   * value is the original text, unchanged.
   */
  function parseDate(value, options) {
    var dayFirst = !!(options && options.dayFirst);
    var original = value;
    if (value === null || value === undefined || value === '') {
      return { ok: false, blank: true, value: '', changed: false };
    }

    // A spreadsheet serial number: days since 1899-12-30.
    var asNumber = typeof value === 'number' ? value : /^\d{5}(\.\d+)?$/.test(String(value).trim()) ? parseFloat(value) : NaN;
    if (!isNaN(asNumber)) {
      if (asNumber < 20000 || asNumber > 80000) return { ok: false, value: original, changed: false };
      var ms = Math.round((asNumber - 25569) * 86400000);
      var dt = new Date(ms);
      var hasTime = asNumber % 1 !== 0;
      var v = format(
        dt.getUTCFullYear(),
        dt.getUTCMonth() + 1,
        dt.getUTCDate(),
        hasTime ? dt.getUTCHours() : null,
        dt.getUTCMinutes()
      );
      return { ok: true, value: v, ambiguous: false, zoneDropped: false, changed: v !== String(original) };
    }

    var s = String(value)
      .toLowerCase()
      .replace(WEEKDAYS, ' ')
      .replace(/(\d)(st|nd|rd|th)\b/g, '$1')
      .replace(/,/g, ' ')
      .replace(/\bat\b/g, ' ')
      .replace(/(\d)\s*([ap])\.?m\b\.?/g, '$1 $2m')
      .replace(/\s+/g, ' ')
      .trim();
    // "2pm" style times without minutes are handled by TIME; "t" separates ISO time.

    var y, mo, d, h, mi, ampm, zone, ambiguous = false, m;

    if ((m = RE_ISO.exec(s))) {
      y = +m[1]; mo = +m[2]; d = +m[3]; h = m[4]; mi = m[5]; ampm = m[7]; zone = m[8];
    } else if ((m = RE_NUMERIC.exec(s))) {
      var a = +m[1];
      var b = +m[2];
      y = fullYear(m[3]);
      if (a > 12 && b <= 12) { d = a; mo = b; }
      else if (b > 12 && a <= 12) { mo = a; d = b; }
      else if (a <= 12 && b <= 12) {
        ambiguous = a !== b;
        if (dayFirst) { d = a; mo = b; } else { mo = a; d = b; }
      } else {
        return { ok: false, value: original, changed: false };
      }
      h = m[4]; mi = m[5]; ampm = m[7]; zone = m[8];
    } else if ((m = RE_MONTH_FIRST.exec(s)) && MONTHS[m[1]]) {
      mo = MONTHS[m[1]]; d = +m[2]; y = fullYear(m[3]); h = m[4]; mi = m[5]; ampm = m[7]; zone = m[8];
    } else if ((m = RE_DAY_FIRST.exec(s)) && MONTHS[m[2]]) {
      d = +m[1]; mo = MONTHS[m[2]]; y = fullYear(m[3]); h = m[4]; mi = m[5]; ampm = m[7]; zone = m[8];
    } else {
      return { ok: false, value: original, changed: false };
    }

    if (!isRealDate(y, mo, d)) return { ok: false, value: original, changed: false };
    var hour = toHour(h, ampm);
    var minute = mi === undefined ? 0 : +mi;
    if (hour !== null && (isNaN(hour) || hour > 23 || minute > 59)) {
      return { ok: false, value: original, changed: false };
    }
    var out = format(y, mo, d, hour, minute);
    return {
      ok: true,
      value: out,
      ambiguous: ambiguous,
      zoneDropped: !!zone,
      changed: out !== String(original),
    };
  }

  // --- Step 4: labels ---------------------------------------------------------------

  function labelKey(label) {
    return cleanText(String(label === null || label === undefined ? '' : label))
      .toLowerCase()
      .replace(/&/g, ' and ')
      .replace(/[^a-z0-9]+/g, ' ')
      .trim();
  }

  // Exact labels (after labelKey) seen in messy exports, and the public
  // datasets considered for the demo (Bitext categories, ticket queues).
  var CATEGORY_SYNONYMS = {
    'order status': 'order_status', 'order tracking': 'order_status', 'tracking': 'order_status',
    'where is my order': 'order_status', 'wismo': 'order_status', 'order': 'order_status',
    'shipping': 'shipping', 'shipment': 'shipping', 'delivery': 'shipping', 'delivery issue': 'shipping',
    'returns': 'returns', 'return': 'returns', 'returns and exchanges': 'returns', 'exchange': 'returns',
    'refunds': 'refunds', 'refund': 'refunds', 'refund request': 'refunds',
    'order change': 'order_change', 'change order': 'order_change', 'cancel order': 'order_change',
    'cancellation': 'order_change', 'cancel': 'order_change', 'cancellation fee': 'order_change',
    'shipping address': 'order_change', 'address change': 'order_change',
    'product question': 'product_question', 'product': 'product_question', 'product info': 'product_question',
    'product support': 'product_question', 'sales and pre sales': 'product_question', 'pre sales': 'product_question',
    'warranty': 'warranty', 'warranty claim': 'warranty', 'defect': 'warranty', 'damaged item': 'warranty',
    'payment': 'payment', 'payments': 'payment', 'billing': 'payment', 'billing and payments': 'payment',
    'invoice': 'payment', 'payment issue': 'payment',
    'account privacy': 'account_privacy', 'account': 'account_privacy', 'privacy': 'account_privacy',
    'data request': 'account_privacy', 'gdpr': 'account_privacy',
    'complaint': 'complaint', 'complaints': 'complaint', 'feedback': 'other', 'review': 'other',
    'other': 'other', 'misc': 'other', 'miscellaneous': 'other', 'general': 'other',
    'general inquiry': 'other', 'general enquiry': 'other', 'question': 'other', 'n a': 'other',
    'na': 'other', 'none': 'other', 'newsletter': 'other', 'customer service': 'other',
  };

  // Tried in order when there is no exact match. First match wins.
  var CATEGORY_KEYWORDS = [
    [/\b(refund|money back|reimburse)/, 'refunds'],
    [/\b(return|exchange|send back)/, 'returns'],
    [/\b(warrant|defect|broken|faulty|repair|damaged)/, 'warranty'],
    [/\b(privacy|gdpr|personal data|delete my|account|login|password)/, 'account_privacy'],
    [/\b(cancel|change order|modify order|address)/, 'order_change'],
    [/\b(payment|billing|invoice|charge|card|declined)/, 'payment'],
    [/\b(where is|tracking|track|order status|status)/, 'order_status'],
    [/\b(ship|deliver|courier|delay|late|transit)/, 'shipping'],
    [/\b(product|size|dimension|material|stock|sales)/, 'product_question'],
    [/\b(complain|unhappy|angry|rude|disappoint)/, 'complaint'],
  ];

  /**
   * Map a messy category label to the shop's fixed list.
   * Returns { value, known, blank, changed }. An unknown label becomes "other"
   * with known=false, so the cleaning notes can say so.
   */
  function standardiseCategory(label) {
    var original = label === null || label === undefined ? '' : String(label);
    var key = labelKey(original);
    var allowed = schema().ENUMS.category;
    if (!key) return { value: 'other', known: false, blank: true, changed: original !== 'other' };
    var underscored = key.replace(/ /g, '_');
    var value = null;
    if (allowed.indexOf(underscored) !== -1) value = underscored;
    else if (CATEGORY_SYNONYMS[key]) value = CATEGORY_SYNONYMS[key];
    else {
      for (var i = 0; i < CATEGORY_KEYWORDS.length; i++) {
        if (CATEGORY_KEYWORDS[i][0].test(key)) {
          value = CATEGORY_KEYWORDS[i][1];
          break;
        }
      }
    }
    if (!value) return { value: 'other', known: false, blank: false, changed: true };
    return { value: value, known: true, blank: false, changed: value !== original };
  }

  var CHANNEL_SYNONYMS = {
    'web form': 'web_form', 'webform': 'web_form', 'web': 'web_form', 'form': 'web_form',
    'website': 'web_form', 'contact form': 'web_form', 'online form': 'web_form',
    'email': 'email', 'e mail': 'email', 'mail': 'email',
    'chat': 'chat', 'live chat': 'chat', 'livechat': 'chat', 'web chat': 'chat', 'messenger': 'chat',
  };

  /** Returns { value, known, changed }. Unknown channels are kept as written. */
  function standardiseChannel(label) {
    var original = label === null || label === undefined ? '' : String(label);
    var key = labelKey(original);
    if (!key) return { value: '', known: true, changed: original !== '' };
    var value = CHANNEL_SYNONYMS[key] || (schema().ENUMS.channel.indexOf(key.replace(/ /g, '_')) !== -1 ? key.replace(/ /g, '_') : null);
    if (!value) return { value: original, known: false, changed: false };
    return { value: value, known: true, changed: value !== original };
  }

  /** Lower-case an email and strip "mailto:". Returns { value, valid, changed }. */
  function standardiseEmail(value) {
    var original = value === null || value === undefined ? '' : String(value);
    var v = original.trim().replace(/^mailto:/i, '').replace(/^<|>$/g, '').toLowerCase();
    var valid = v === '' || /^[^@\s]+@[^@\s]+\.[^@\s]+$/.test(v);
    return { value: v, valid: valid, changed: v !== original };
  }

  // --- Step 5 and 6: duplicates ------------------------------------------------------

  function rowKey(row) {
    return JSON.stringify(
      row.map(function (v) {
        return typeof v === 'string' ? v.toLowerCase() : v;
      })
    );
  }

  /**
   * Remove rows identical to an earlier row (text compared without case).
   * items: [{ row, source }]. Returns { kept, removed: [{ source, sameAs }] }.
   */
  function removeDuplicates(items) {
    var firstSource = {};
    var kept = [];
    var removed = [];
    items.forEach(function (item) {
      var key = rowKey(item.row);
      if (key in firstSource) {
        removed.push({ source: item.source, sameAs: firstSource[key] });
      } else {
        firstSource[key] = item.source;
        kept.push(item);
      }
    });
    return { kept: kept, removed: removed };
  }

  /** Rows that share a ticket id but differ. Returns { source: [other sources] }. */
  function findIdConflicts(items, idIndex) {
    var byId = {};
    items.forEach(function (item) {
      var id = String(item.row[idIndex] === undefined ? '' : item.row[idIndex]).toLowerCase();
      if (!id) return;
      (byId[id] = byId[id] || []).push(item.source);
    });
    var conflicts = {};
    for (var id in byId) {
      var sources = byId[id];
      if (sources.length < 2) continue;
      sources.forEach(function (s) {
        conflicts[s] = sources.filter(function (o) {
          return o !== s;
        });
      });
    }
    return conflicts;
  }

  // --- The whole run -----------------------------------------------------------------

  /**
   * Clean a raw table (first row = header). Does not change `values`.
   * Returns { header, rows, report }. Rows keep the raw order; two columns are
   * added: cleaning_notes (what was changed or doubtful) and source_row (the
   * row number on the raw tab, counting the header as row 1).
   */
  function cleanTable(values, options) {
    var report = {
      rawRows: 0,
      blankRowsRemoved: 0,
      cellsTrimmed: 0,
      datesFixed: 0,
      datesAssumed: 0,
      datesNotUnderstood: 0,
      datesBlank: 0,
      zonesDropped: 0,
      categoriesChanged: 0,
      categoriesUnknown: 0,
      categoriesBlank: 0,
      channelsChanged: 0,
      channelsUnknown: 0,
      emailsChanged: 0,
      emailsInvalid: 0,
      duplicatesRemoved: 0,
      idConflictRows: 0,
      rowsOut: 0,
      dayFirst: !!(options && options.dayFirst),
    };
    if (!values || values.length === 0) {
      return { header: [], rows: [], report: report };
    }

    // Step 1: header. Drop notes/source columns from an earlier run, so cleaning
    // an already-cleaned table gives the same result.
    var header = canonicalHeaders(values[0]);
    var keepCols = [];
    header.forEach(function (h, i) {
      if (h !== NOTES_COLUMN && h !== SOURCE_COLUMN) keepCols.push(i);
    });
    var outHeader = keepCols.map(function (i) {
      return header[i];
    });
    var width = outHeader.length;
    function idx(name) {
      return outHeader.indexOf(name);
    }

    report.rawRows = values.length - 1;
    var items = [];
    for (var r = 1; r < values.length; r++) {
      var rawRow = values[r] || [];
      // Step 2: blank rows.
      if (isBlankRow(rawRow)) {
        report.blankRowsRemoved++;
        continue;
      }
      // Step 1: trim every cell.
      var row = keepCols.map(function (c) {
        var v = c < rawRow.length ? rawRow[c] : '';
        var cleaned = cleanText(v);
        if (typeof v === 'string' && cleaned !== v) report.cellsTrimmed++;
        return cleaned;
      });
      while (row.length < width) row.push('');
      items.push({ row: row, source: r + 1, notes: [] });
    }

    // Steps 3 and 4, cell by cell.
    var dateCols = DATE_COLUMNS.map(idx).filter(function (i) {
      return i !== -1;
    });
    var catCol = idx('category');
    var chanCol = idx('channel');
    var mailCol = idx('customer_email');
    items.forEach(function (item) {
      var row = item.row;
      dateCols.forEach(function (c) {
        var p = parseDate(row[c], options);
        if (p.blank) {
          report.datesBlank++;
          item.notes.push(outHeader[c] + ' is blank');
          return;
        }
        if (!p.ok) {
          report.datesNotUnderstood++;
          item.notes.push(outHeader[c] + ' not understood: "' + row[c] + '"');
          return;
        }
        if (p.changed) report.datesFixed++;
        if (p.ambiguous) {
          report.datesAssumed++;
          item.notes.push(
            outHeader[c] + ' "' + row[c] + '" read as ' + (report.dayFirst ? 'day/month' : 'month/day')
          );
        }
        if (p.zoneDropped) {
          report.zonesDropped++;
          item.notes.push(outHeader[c] + ' time zone dropped from "' + row[c] + '"');
        }
        row[c] = p.value;
      });
      if (catCol !== -1) {
        var cat = standardiseCategory(row[catCol]);
        if (cat.blank) {
          report.categoriesBlank++;
          item.notes.push('category was blank, set to other');
        } else if (!cat.known) {
          report.categoriesUnknown++;
          item.notes.push('category "' + row[catCol] + '" not recognised, set to other');
        } else if (cat.changed) {
          report.categoriesChanged++;
        }
        row[catCol] = cat.value;
      }
      if (chanCol !== -1) {
        var ch = standardiseChannel(row[chanCol]);
        if (!ch.known) {
          report.channelsUnknown++;
          item.notes.push('channel "' + row[chanCol] + '" not recognised, kept as written');
        } else if (ch.changed) {
          report.channelsChanged++;
        }
        row[chanCol] = ch.value;
      }
      if (mailCol !== -1) {
        var em = standardiseEmail(row[mailCol]);
        if (em.changed) report.emailsChanged++;
        if (!em.valid) {
          report.emailsInvalid++;
          item.notes.push('customer_email does not look like an email');
        }
        row[mailCol] = em.value;
      }
    });

    // Step 5: duplicates, compared after cleaning.
    var dedup = removeDuplicates(items);
    report.duplicatesRemoved = dedup.removed.length;
    var bySource = {};
    dedup.kept.forEach(function (item) {
      bySource[item.source] = item;
    });
    dedup.removed.forEach(function (d) {
      bySource[d.sameAs].notes.push('duplicate on raw row ' + d.source + ' removed');
    });

    // Step 6: same id, different content.
    var idCol = idx('ticket_id');
    if (idCol !== -1) {
      var conflicts = findIdConflicts(dedup.kept, idCol);
      for (var s in conflicts) {
        report.idConflictRows++;
        bySource[s].notes.push(
          'ticket_id also used on raw row ' + conflicts[s].join(', ') + ' with different content; check by hand'
        );
      }
    }

    var rows = dedup.kept.map(function (item) {
      return item.row.concat([item.notes.join('; '), item.source]);
    });
    report.rowsOut = rows.length;
    return { header: outHeader.concat([NOTES_COLUMN, SOURCE_COLUMN]), rows: rows, report: report };
  }

  /** The report as plain sentences for the person who clicked the menu. */
  function describeReport(report) {
    var lines = [
      'Rows in Raw import: ' + report.rawRows,
      'Blank rows removed: ' + report.blankRowsRemoved,
      'Duplicate rows removed: ' + report.duplicatesRemoved,
      'Rows written to Cleaned: ' + report.rowsOut,
      '',
      'Cells with extra spaces trimmed: ' + report.cellsTrimmed,
      'Dates rewritten as YYYY-MM-DD: ' + report.datesFixed,
      'Dates where month and day could be swapped, read as ' +
        (report.dayFirst ? 'day/month' : 'month/day') +
        ': ' +
        report.datesAssumed,
      'Dates not understood (left as written): ' + report.datesNotUnderstood,
      'Blank dates: ' + report.datesBlank,
      'Category labels standardised: ' + report.categoriesChanged,
      'Category labels not recognised (set to other): ' + report.categoriesUnknown,
      'Blank categories (set to other): ' + report.categoriesBlank,
      'Channel names standardised: ' + report.channelsChanged,
      'Emails lower-cased or tidied: ' + report.emailsChanged,
      'Rows sharing a ticket_id with different content (kept, flagged): ' + report.idConflictRows,
      '',
      'Raw import was not changed. Look at the cleaning_notes column for anything to check by hand.',
    ];
    return lines.join('\n');
  }

  return {
    NOTES_COLUMN: NOTES_COLUMN,
    SOURCE_COLUMN: SOURCE_COLUMN,
    HEADER_ALIASES: HEADER_ALIASES,
    normaliseHeader: normaliseHeader,
    cleanText: cleanText,
    canonicalHeaders: canonicalHeaders,
    isBlankRow: isBlankRow,
    parseDate: parseDate,
    standardiseCategory: standardiseCategory,
    standardiseChannel: standardiseChannel,
    standardiseEmail: standardiseEmail,
    removeDuplicates: removeDuplicates,
    findIdConflicts: findIdConflicts,
    cleanTable: cleanTable,
    describeReport: describeReport,
  };
})();

if (typeof module !== 'undefined' && module.exports) {
  module.exports = DeskPilotCleaning;
}
