/**
 * DeskPilot menu rules: which action is allowed for which ticket, how the
 * request to n8n is built, how n8n's answer is explained, and how the setup
 * step plans headers and formulas.
 *
 * Plain JavaScript that runs in Google Apps Script and under Node. It never
 * touches SpreadsheetApp, UrlFetchApp or any other Google service: the
 * Apps Script-only files (Setup.js, Actions.js, CleanTab.js) read the Sheet,
 * pass plain values in, and act on what comes back.
 */
var DeskPilotRules = (function () {
  // Resolved when called, not when the file loads, so file order in the
  // Apps Script editor does not matter.
  function schema() {
    return typeof DeskPilotSchema !== 'undefined' ? DeskPilotSchema : require('./Schema.js');
  }

  var ACTIONS = {
    approve: { label: 'Approve and send' },
    edit: { label: 'Send edited reply' },
    reject: { label: 'Reject' },
    retry: { label: 'Retry failed ticket' },
  };

  var MIN_SECRET_LENGTH = 16;
  var PREVIEW_LENGTH = 500;

  function ok(extra) {
    var r = { ok: true, message: '' };
    if (extra) for (var k in extra) r[k] = extra[k];
    return r;
  }

  function refuse(message) {
    return { ok: false, message: message };
  }

  function text(value) {
    if (value === null || value === undefined) return '';
    if (Object.prototype.toString.call(value) === '[object Date]') return value.toISOString();
    return String(value).trim();
  }

  function shorten(s, max) {
    s = String(s);
    return s.length > max ? s.slice(0, max - 1) + '…' : s;
  }

  // --- Selection -------------------------------------------------------------

  /**
   * Is the user's selection one ticket row on a tab the menu works on?
   * sel: { sheetName, numRanges, startRow, numRows }
   */
  function checkSelection(sel) {
    var S = schema();
    var allowed = [S.TABS.TICKETS, S.TABS.APPROVALS];
    if (allowed.indexOf(sel.sheetName) === -1) {
      return refuse(
        'This works on the Tickets or Approvals tab. You are on "' +
          sel.sheetName +
          '". Go to one of those tabs, click any cell in the ticket\'s row, and try again.'
      );
    }
    if (sel.numRanges !== 1) {
      return refuse(
        'You selected ' +
          sel.numRanges +
          ' separate areas. Click one cell in a single ticket row and try again.'
      );
    }
    if (sel.numRows !== 1) {
      return refuse(
        'You selected ' +
          sel.numRows +
          ' rows. DeskPilot acts on one ticket at a time. Click one cell in a single ticket row and try again.'
      );
    }
    if (sel.startRow < 2) {
      return refuse('Row 1 is the header. Click a cell in a ticket row below it and try again.');
    }
    return ok();
  }

  // --- Reading rows ------------------------------------------------------------

  /** Turn a header row and a value row into { column_name: value }. */
  function rowToTicket(headerRow, valueRow) {
    var t = {};
    for (var i = 0; i < headerRow.length; i++) {
      var name = text(headerRow[i]);
      if (name && !(name in t)) t[name] = i < valueRow.length ? valueRow[i] : '';
    }
    return t;
  }

  /**
   * Find which sheet rows hold a ticket_id.
   * idValues: the ticket_id column from row 2 down, as a flat list.
   * Returns 1-based sheet row numbers.
   */
  function findTicketRows(idValues, ticketId) {
    var want = text(ticketId);
    var rows = [];
    if (!want) return rows;
    for (var i = 0; i < idValues.length; i++) {
      if (text(idValues[i]) === want) rows.push(i + 2);
    }
    return rows;
  }

  /** Explain a lookup result. Returns { ok, row } or a refusal. */
  function checkTicketRows(ticketId, rows) {
    var S = schema();
    var id = text(ticketId);
    if (!id) {
      return refuse('The selected row has no ticket_id. Click a cell in a row that has a ticket.');
    }
    if (rows.length === 0) {
      return refuse(
        'No ticket with id "' + id + '" was found on the ' + S.TABS.TICKETS + ' tab. Nothing was done.'
      );
    }
    if (rows.length > 1) {
      return refuse(
        'Ticket "' +
          id +
          '" appears more than once on the ' +
          S.TABS.TICKETS +
          ' tab (rows ' +
          rows.join(', ') +
          '). Fix the duplicate first so DeskPilot knows which row is real. Nothing was done.'
      );
    }
    return ok({ row: rows[0] });
  }

  // --- State rules -------------------------------------------------------------

  /** May this action run on this ticket? Returns { ok, message }. */
  function checkAction(action, ticket) {
    var S = schema();
    if (!ACTIONS[action]) return refuse('Unknown action "' + action + '".');
    var id = text(ticket.ticket_id);
    if (!id) return refuse('The selected row has no ticket_id. Nothing was done.');
    var status = text(ticket.status);
    var name = 'Ticket ' + id;

    if (action === 'retry') {
      if (status === S.STATUS.FAILED) return ok();
      if (status === S.STATUS.PROCESSING) {
        return refuse(name + ' is already being processed. Nothing was done.');
      }
      return refuse(
        'Only failed tickets can be retried. ' +
          name +
          ' has status "' +
          (status || 'blank') +
          '". Nothing was done.'
      );
    }

    // approve, edit and reject all need a ticket that waits for a human.
    if (status !== S.STATUS.AWAITING_APPROVAL) {
      return refuse(wrongStateMessage(name, status, ticket) + ' Nothing was done.');
    }

    var draft = text(ticket.draft_reply);
    var finalReply = text(ticket.final_reply);

    if (action === 'approve') {
      if (!draft) {
        return refuse(
          name +
            ' has no draft reply to send. Type a reply in its final_reply cell on the Tickets tab and use "Send edited reply", or use "Reject". Nothing was done.'
        );
      }
      if (finalReply) {
        return refuse(
          name +
            ' has text in final_reply. To send that text, use "Send edited reply". To send the draft as written, clear the final_reply cell first. Nothing was done.'
        );
      }
    }

    if (action === 'edit') {
      if (!finalReply) {
        return refuse(
          name +
            ' has an empty final_reply. Type your reply in its final_reply cell on the Tickets tab, then try again. Nothing was done.'
        );
      }
      if (finalReply === draft) {
        return refuse(
          'The final_reply of ' +
            name +
            ' is the same as the draft. Use "Approve and send" instead, so the log shows the draft was sent unchanged. Nothing was done.'
        );
      }
    }

    return ok();
  }

  function wrongStateMessage(name, status, ticket) {
    var S = schema();
    switch (status) {
      case S.STATUS.APPROVED_SENT:
      case S.STATUS.EDITED_SENT: {
        var when = text(ticket.sent_at);
        var who = text(ticket.approver);
        return (
          name +
          ' was already sent' +
          (when ? ' on ' + when : '') +
          (who ? ' by ' + who : '') +
          ' (status "' +
          status +
          '").'
        );
      }
      case S.STATUS.REJECTED:
        return name + ' was already rejected.';
      case S.STATUS.AUTO_REPLIED:
        return name + ' was answered automatically, so there is nothing to approve.';
      case S.STATUS.PROCESSING:
        return name + ' is still being processed. Wait until its status is "awaiting_approval".';
      case S.STATUS.FAILED:
        return name + ' failed during processing. Use "Retry failed ticket" instead.';
      case '':
        return name + ' has no status yet.';
      default:
        return (
          name +
          ' has status "' +
          status +
          '", which DeskPilot does not recognise. Fix the status cell first.'
        );
    }
  }

  /** The text of the "are you sure?" question shown before sending. */
  function confirmPrompt(action, ticket) {
    var id = text(ticket.ticket_id);
    var subject = text(ticket.subject);
    var about = subject ? ' ("' + shorten(subject, 80) + '")' : '';
    switch (action) {
      case 'approve':
        return {
          title: 'Approve and send',
          text:
            'Send this draft reply to the customer for ticket ' +
            id +
            about +
            '?\n\n' +
            shorten(text(ticket.draft_reply), PREVIEW_LENGTH),
        };
      case 'edit':
        return {
          title: 'Send edited reply',
          text:
            'Send your edited reply to the customer for ticket ' +
            id +
            about +
            '?\n\n' +
            shorten(text(ticket.final_reply), PREVIEW_LENGTH),
        };
      case 'reject':
        return {
          title: 'Reject',
          text:
            'Reject ticket ' +
            id +
            about +
            '?\n\nDeskPilot will not send any reply. If the customer still needs an answer, someone must follow up by hand.',
        };
      case 'retry':
        return {
          title: 'Retry failed ticket',
          text: 'Send ticket ' + id + about + ' back to the agent to try again?',
        };
      default:
        throw new Error('Unknown action ' + action);
    }
  }

  // --- Settings and approver ---------------------------------------------------

  /**
   * Check the Script Properties. props: { DESKPILOT_WEBHOOK_URL: ..., ... }
   * Returns { ok, message, url, secret }. Never puts the secret in a message.
   */
  function checkSettings(props) {
    var S = schema();
    var urlName = S.SETTINGS.WEBHOOK_URL;
    var secretName = S.SETTINGS.WEBHOOK_SECRET;
    var url = text(props && props[urlName]);
    var secret = text(props && props[secretName]);
    var missing = [];
    if (!url) missing.push(urlName);
    if (!secret) missing.push(secretName);
    if (missing.length) {
      return refuse(
        'DeskPilot is not set up yet: ' +
          missing.join(' and ') +
          (missing.length > 1 ? ' are' : ' is') +
          ' missing. In the Apps Script editor open Project Settings (the gear icon), find Script Properties, and add ' +
          (missing.length > 1 ? 'them' : 'it') +
          '. The setup guide explains each one. Nothing was sent.'
      );
    }
    if (/\s/.test(url) || !/^https:\/\/[^/]+\.[^/]+/i.test(url)) {
      return refuse(
        urlName +
          ' must be a full web address that starts with https://, such as the Production URL of the n8n webhook. It is now "' +
          shorten(url, 80) +
          '". Nothing was sent.'
      );
    }
    if (secret.length < MIN_SECRET_LENGTH) {
      return refuse(
        secretName +
          ' is too short. Use a long random value of at least ' +
          MIN_SECRET_LENGTH +
          ' characters, the same one n8n checks. Nothing was sent.'
      );
    }
    return ok({ url: url, secret: secret });
  }

  /** The approver must be a real email, because the log records who sent what. */
  function checkApprover(email) {
    var e = text(email);
    if (!e || !/^[^@\s]+@[^@\s]+\.[^@\s]+$/.test(e)) {
      return refuse(
        'DeskPilot could not read the email of your Google account, so it cannot record who did this. Make sure you are signed in to Google and have allowed the script to see your email when it asked for permission. Nothing was sent.'
      );
    }
    return ok({ email: e });
  }

  /** A short description of where the settings point, without the secret. */
  function describeSettings(props) {
    var S = schema();
    var url = text(props && props[S.SETTINGS.WEBHOOK_URL]);
    var secret = text(props && props[S.SETTINGS.WEBHOOK_SECRET]);
    var lines = [];
    lines.push(S.SETTINGS.WEBHOOK_URL + ': ' + (url ? 'set, host ' + hostOf(url) : 'MISSING'));
    lines.push(
      S.SETTINGS.WEBHOOK_SECRET + ': ' + (secret ? 'set (' + secret.length + ' characters, not shown)' : 'MISSING')
    );
    var check = checkSettings(props);
    lines.push(check.ok ? 'Settings look complete.' : check.message.replace(/ Nothing was sent\.$/, ''));
    return lines.join('\n');
  }

  function hostOf(url) {
    var m = /^[a-z]+:\/\/([^/?#]+)/i.exec(text(url));
    return m ? m[1] : '(not a web address)';
  }

  // --- The request to n8n ------------------------------------------------------

  /** The JSON body agreed in docs/CONTRACT.md, "The Sheet and n8n". */
  function buildWebhookBody(action, ticket, approver) {
    if (!ACTIONS[action]) throw new Error('Unknown action ' + action);
    var body = {
      ticket_id: text(ticket.ticket_id),
      action: action,
      approver: text(approver),
    };
    if (action === 'edit') body.final_reply = text(ticket.final_reply);
    return body;
  }

  /**
   * Everything UrlFetchApp.fetch needs: { url, params }.
   * The secret goes in a header only, never in the body.
   */
  function buildWebhookRequest(action, ticket, approver, settings) {
    var S = schema();
    var headers = {};
    headers[S.SECRET_HEADER] = settings.secret;
    return {
      url: settings.url,
      params: {
        method: 'post',
        contentType: 'application/json',
        payload: JSON.stringify(buildWebhookBody(action, ticket, approver)),
        headers: headers,
        muteHttpExceptions: true,
        followRedirects: false,
      },
    };
  }

  /** Explain n8n's answer in plain words. Returns { ok, message }. */
  function describeResponse(code, bodyText, action, ticketId) {
    var id = text(ticketId);
    var said = n8nMessage(bodyText);
    var tail = said ? '\n\nn8n said: ' + said : '';
    var label = ACTIONS[action] ? ACTIONS[action].label : action;

    if (code >= 200 && code < 300) {
      var done = {
        approve: 'n8n accepted the approval of ticket ' + id + '. It sends the draft and sets the status to "approved_sent".',
        edit: 'n8n accepted your edited reply for ticket ' + id + '. It sends it and sets the status to "edited_sent".',
        reject: 'n8n accepted the rejection of ticket ' + id + '. No reply will be sent. The status becomes "rejected".',
        retry: 'n8n accepted the retry of ticket ' + id + '. The status goes back to "processing" while the agent works.',
      }[action];
      return ok({
        message:
          done +
          '\n\nIf the status has not changed within a minute, check the n8n executions list.' +
          tail,
      });
    }
    if (code === 401 || code === 403) {
      return refuse(
        'n8n refused "' +
          label +
          '" for ticket ' +
          id +
          ' because the secret did not match. Check that DESKPILOT_WEBHOOK_SECRET in Script Properties is the same value n8n expects. Nothing was sent.' +
          tail
      );
    }
    if (code === 404) {
      return refuse(
        'n8n could not find the webhook. Check DESKPILOT_WEBHOOK_URL and that the "Send approved reply" workflow is active in n8n. Nothing was sent.' +
          tail
      );
    }
    if (code === 409) {
      return refuse(
        'n8n says ticket ' +
          id +
          ' is not in a state that allows "' +
          label +
          '". Someone may have acted on it already. Nothing was sent.' +
          tail
      );
    }
    if (code === 400 || code === 422) {
      return refuse('n8n rejected the request as incomplete or invalid. Nothing was sent.' + tail);
    }
    if (code >= 300 && code < 400) {
      return refuse(
        'The webhook address redirects somewhere else (code ' +
          code +
          '). Put the final https:// address in DESKPILOT_WEBHOOK_URL. Nothing was sent.'
      );
    }
    if (code >= 500) {
      return refuse(
        'n8n had an error (code ' +
          code +
          ') while handling ticket ' +
          id +
          '. The reply may or may not have gone out. Check the ticket\'s status and the n8n executions list before trying again.' +
          tail
      );
    }
    return refuse(
      'n8n answered with an unexpected code ' +
        code +
        '. Check the ticket\'s status and the n8n executions list before trying again.' +
        tail
    );
  }

  /** What to say when the request never got an answer (network error, timeout). */
  function describeFetchError(errorMessage, url) {
    return (
      'DeskPilot could not get an answer from n8n at ' +
      hostOf(url) +
      '. n8n may be stopped, or not reachable from the internet. If the request timed out, n8n may still have received it, so check the ticket\'s status before trying again.\n\nDetails: ' +
      shorten(text(errorMessage), 200)
    );
  }

  function n8nMessage(bodyText) {
    var raw = text(bodyText);
    if (!raw) return '';
    try {
      var parsed = JSON.parse(raw);
      if (parsed && typeof parsed === 'object') {
        var m = parsed.message || parsed.error || parsed.detail;
        if (m) return shorten(text(typeof m === 'string' ? m : JSON.stringify(m)), 300);
        return '';
      }
    } catch (e) {
      // Not JSON. Fall through and show the start of the text.
    }
    return shorten(raw, 300);
  }

  // --- Setup planning ------------------------------------------------------------

  /**
   * Decide what to do with the Tickets header row.
   * Returns { action: 'write' | 'ok' | 'append' | 'conflict', header, missing, extra, duplicates }.
   * 'write' only when row 1 is empty. Existing columns are never moved,
   * renamed or deleted; missing ones are added at the end.
   */
  function planHeader(existingRow, expected) {
    var existing = [];
    var lastFilled = -1;
    for (var i = 0; i < existingRow.length; i++) {
      existing.push(text(existingRow[i]));
      if (existing[i]) lastFilled = i;
    }
    existing = existing.slice(0, lastFilled + 1);

    if (existing.length === 0) {
      return { action: 'write', header: expected.slice(), missing: expected.slice(), extra: [], duplicates: [] };
    }

    var seen = {};
    var duplicates = [];
    for (var j = 0; j < existing.length; j++) {
      var n = existing[j];
      if (!n) continue;
      if (seen[n] && duplicates.indexOf(n) === -1) duplicates.push(n);
      seen[n] = true;
    }
    var missing = expected.filter(function (c) {
      return !seen[c];
    });
    var extra = existing.filter(function (c) {
      return c && expected.indexOf(c) === -1;
    });
    var dupExpected = duplicates.filter(function (d) {
      return expected.indexOf(d) !== -1;
    });
    if (dupExpected.length) {
      return { action: 'conflict', header: existing, missing: missing, extra: extra, duplicates: dupExpected };
    }
    if (missing.length === 0) {
      return { action: 'ok', header: existing, missing: [], extra: extra, duplicates: [] };
    }
    return {
      action: 'append',
      header: existing.concat(missing),
      missing: missing,
      extra: extra,
      duplicates: [],
    };
  }

  function quoteSheet(name) {
    return "'" + String(name).replace(/'/g, "''") + "'";
  }

  function needColumns(positions, names) {
    var S = schema();
    names.forEach(function (n) {
      if (!positions[n]) throw new Error('The ' + S.TABS.TICKETS + ' tab has no "' + n + '" column.');
    });
  }

  /**
   * Formula for Approvals!A2: the Tickets rows whose status is awaiting_approval.
   * positions: Tickets header name -> column number.
   */
  function approvalsFormula(positions) {
    var S = schema();
    needColumns(positions, S.APPROVALS_COLUMNS.concat(['status', 'received_at']));
    var L = S.columnLetter;
    var maxCol = 0;
    for (var k in positions) if (positions[k] > maxCol) maxCol = positions[k];
    var range = quoteSheet(S.TABS.TICKETS) + '!A2:' + L(maxCol);
    var select = S.APPROVALS_COLUMNS.map(function (c) {
      return L(positions[c]);
    }).join(', ');
    var q =
      'select ' +
      select +
      " where " +
      L(positions.status) +
      " = '" +
      S.STATUS.AWAITING_APPROVAL +
      "' order by " +
      L(positions.received_at);
    return '=IFERROR(QUERY(' + range + ', "' + q + '", 0), "Nothing is waiting for approval.")';
  }

  /**
   * Formula for Daily!A1: tickets per day, category and decision, with cost.
   * The day is read from received_at whether it holds a real date-time or
   * text that starts with YYYY-MM-DD, and written as YYYY-MM-DD text.
   */
  function dailyFormula(positions) {
    var S = schema();
    needColumns(positions, ['ticket_id', 'received_at', 'category', 'decision', 'cost_usd']);
    var t = quoteSheet(S.TABS.TICKETS);
    function col(name) {
      var l = S.columnLetter(positions[name]);
      return t + '!' + l + '2:' + l;
    }
    var labels = S.DAILY_COLUMNS;
    var q =
      'select Col1, Col2, Col3, sum(Col5), sum(Col4)' +
      " where Col1 is not null and Col1 <> ''" +
      ' group by Col1, Col2, Col3 order by Col1, Col2, Col3' +
      " label Col1 '" +
      labels[0] +
      "', Col2 '" +
      labels[1] +
      "', Col3 '" +
      labels[2] +
      "', sum(Col5) '" +
      labels[3] +
      "', sum(Col4) '" +
      labels[4] +
      "'";
    var data =
      'LET(keep, ARRAYFORMULA(' +
      col('ticket_id') +
      ' <> ""), rec, FILTER(' +
      col('received_at') +
      ', keep), HSTACK(' +
      'MAP(rec, LAMBDA(x, IF(ISNUMBER(x), TEXT(x, "yyyy-mm-dd"), IF(REGEXMATCH(TO_TEXT(x), "^\\d{4}-\\d{2}-\\d{2}"), LEFT(TO_TEXT(x), 10), "")))), ' +
      'FILTER(' +
      col('category') +
      ', keep), FILTER(' +
      col('decision') +
      ', keep), MAP(FILTER(' +
      col('cost_usd') +
      ', keep), LAMBDA(c, IF(ISNUMBER(c), c, IFERROR(VALUE(c), 0)))), SEQUENCE(ROWS(rec), 1, 1, 0)))';
    var fallback =
      '{' +
      labels
        .map(function (l) {
          return '"' + l + '"';
        })
        .join(', ') +
      '}';
    return '=IFERROR(QUERY(' + data + ', "' + q + '", 0), ' + fallback + ')';
  }

  return {
    ACTIONS: ACTIONS,
    MIN_SECRET_LENGTH: MIN_SECRET_LENGTH,
    checkSelection: checkSelection,
    rowToTicket: rowToTicket,
    findTicketRows: findTicketRows,
    checkTicketRows: checkTicketRows,
    checkAction: checkAction,
    confirmPrompt: confirmPrompt,
    checkSettings: checkSettings,
    checkApprover: checkApprover,
    describeSettings: describeSettings,
    buildWebhookBody: buildWebhookBody,
    buildWebhookRequest: buildWebhookRequest,
    describeResponse: describeResponse,
    describeFetchError: describeFetchError,
    planHeader: planHeader,
    approvalsFormula: approvalsFormula,
    dailyFormula: dailyFormula,
  };
})();

if (typeof module !== 'undefined' && module.exports) {
  module.exports = DeskPilotRules;
}
