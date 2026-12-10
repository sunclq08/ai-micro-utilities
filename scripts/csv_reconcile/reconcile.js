const Reconcile = (() => {
  const scale = 1_000_000n;
  const defaultRule = {
    version: 1, firstKey: '', secondKey: '', amount: '', tolerance: '0.00', compareText: true
  };

  const labels = {
    'missing-actual': 'Missing from actual',
    'missing-reference': 'Missing from reference',
    'duplicate-actual': 'Duplicate actual key',
    'duplicate-reference': 'Duplicate reference key',
    'blank-key': 'Blank key field',
    'invalid-row': 'Invalid field count',
    'amount-difference': 'Amount above tolerance',
    'invalid-amount': 'Invalid amount',
    'text-difference': 'Changed text',
    'schema-difference': 'Different headers',
    'missing-rule-column': 'Rule column unavailable',
    'invalid-file': 'File error',
    'missing-file': 'Missing file',
    'duplicate-file': 'Duplicate filename'
  };

  function normalizeHeader(value) {
    return value.trim().normalize('NFC').toLowerCase();
  }

  function issue(code, details, fields = {}) {
    return { code, label: labels[code], key: '', column: '', reference: '', actual: '', difference: '', details, ...fields };
  }

  function decimal(text) {
    const value = String(text).trim();
    if (!/^[+-]?(?:\d{1,24}(?:\.\d{1,6})?|\.\d{1,6})$/.test(value)) return undefined;
    const [whole, fraction = ''] = value.replace(/^[+-]/, '').split('.');
    const units = BigInt(whole || '0') * scale + BigInt(fraction.padEnd(6, '0'));
    return value.startsWith('-') ? -units : units;
  }

  function formatDecimal(units) {
    const negative = units < 0n;
    const absolute = negative ? -units : units;
    const whole = String(absolute / scale);
    const fraction = String(absolute % scale).padStart(6, '0').replace(/0+$/, '');
    return (negative ? '-' : '') + whole + (fraction ? '.' + fraction : '');
  }

  function validateRule(value) {
    if (!value || value.version !== 1 || typeof value.compareText !== 'boolean') {
      throw new Error('Choose a version 1 CSV Reconciler rule file.');
    }
    const rule = { version: 1, compareText: value.compareText };
    for (const field of ['firstKey', 'secondKey', 'amount']) {
      if (typeof value[field] !== 'string' || value[field].length > 200) throw new Error('Invalid rule column name.');
      rule[field] = normalizeHeader(value[field]);
    }
    if (!rule.firstKey) throw new Error('Choose a primary key column.');
    const selected = [rule.firstKey, rule.secondKey, rule.amount].filter(Boolean);
    if (new Set(selected).size !== selected.length) throw new Error('Use distinct columns for the keys and amount.');
    if (typeof value.tolerance !== 'string') throw new Error('Enter a non-negative tolerance with up to six decimal places.');
    const tolerance = decimal(value.tolerance);
    if (tolerance === undefined || tolerance < 0n) throw new Error('Enter a non-negative tolerance with up to six decimal places.');
    rule.tolerance = formatDecimal(tolerance);
    return rule;
  }

  async function readTable(file) {
    if (file.size > 2 * 1024 * 1024) throw new Error('CSV files may be at most 2 MiB each.');
    const bytes = await file.arrayBuffer();
    let text;
    try {
      text = new TextDecoder('utf-8', { fatal: true }).decode(bytes);
    } catch {
      throw new Error('Save this file as UTF-8 CSV.');
    }
    if (text.includes('\0')) throw new Error('Unexpected NUL character. Save this file as UTF-8 CSV.');
    const [header, ...records] = CsvRecords.parse(text, { keepEmptyRows: true });
    if (!header) throw new Error('The file needs a header row.');
    if (records.length > 50_000) throw new Error('The CSV exceeds 50,000 data rows.');
    if (header.cells.length > 256) throw new Error('The CSV exceeds 256 columns.');
    const columns = new Map();
    for (const [index, raw] of header.cells.entries()) {
      const label = raw.trim();
      const id = normalizeHeader(label);
      if (!id || label.length > 200) throw new Error('Each header needs a name of 1 to 200 characters.');
      if (columns.has(id)) throw new Error(`Header "${label}" appears more than once.`);
      columns.set(id, { id, label, index });
    }
    return { columns, records };
  }

  function sharedColumns(reference, actual) {
    return [...reference.columns.values()].filter(({ id }) => actual.columns.has(id));
  }

  function displayKey(values) {
    return values.length === 1 ? values[0] : JSON.stringify(values);
  }

  function indexRecords(table, keys, side, exceptions) {
    const index = new Map();
    for (const row of table.records) {
      if (row.cells.length !== table.columns.size) {
        exceptions.push(issue('invalid-row', `${side} line ${row.line}: expected ${table.columns.size} fields, found ${row.cells.length}.`));
        continue;
      }
      const values = keys.map(({ index }) => row.cells[index].trim());
      if (values.includes('')) {
        exceptions.push(issue('blank-key', `${side} line ${row.line}: every match key must have a value.`, {
          key: displayKey(values),
          column: keys.filter((_, index) => !values[index]).map(({ label }) => label).join(', ')
        }));
        continue;
      }
      const key = CsvRecords.keyFor(values);
      if (!index.has(key)) index.set(key, []);
      index.get(key).push(row);
    }
    return index;
  }

  function compareAmount(left, right, leftColumn, rightColumn, tolerance, key, exceptions) {
    const reference = left.cells[leftColumn.index].trim();
    const actual = right.cells[rightColumn.index].trim();
    const base = decimal(reference);
    const observed = decimal(actual);
    const fields = { key, column: leftColumn.label, reference, actual };
    if (base === undefined || observed === undefined) {
      const lines = [];
      if (base === undefined) lines.push(`reference line ${left.line}`);
      if (observed === undefined) lines.push(`actual line ${right.line}`);
      exceptions.push(issue('invalid-amount', `Expected a decimal number in ${lines.join(' and ')}.`, fields));
      return;
    }
    const delta = observed - base;
    if (delta > tolerance || delta < -tolerance) {
      exceptions.push(issue('amount-difference', `Allowed absolute difference: ${formatDecimal(tolerance)}.`, {
        ...fields, difference: formatDecimal(delta)
      }));
    }
  }

  function compare(reference, actual, rule) {
    const exceptions = [];
    const keys = [rule.firstKey, rule.secondKey].filter(Boolean);
    const ruleColumns = [...keys, rule.amount].filter(Boolean);
    for (const column of ruleColumns) {
      const missing = [];
      if (!reference.columns.has(column)) missing.push('reference');
      if (!actual.columns.has(column)) missing.push('actual');
      if (missing.length) exceptions.push(issue('missing-rule-column', `Column is absent from ${missing.join(' and ')}.`, { column }));
    }
    if (exceptions.length) return { keysChecked: 0, matched: 0, exceptions, compared: false };

    const referenceOnly = [...reference.columns.values()].filter(({ id }) => !actual.columns.has(id)).map(({ label }) => label);
    const actualOnly = [...actual.columns.values()].filter(({ id }) => !reference.columns.has(id)).map(({ label }) => label);
    if (referenceOnly.length || actualOnly.length) {
      exceptions.push(issue('schema-difference', 'These headers exist on only one side.', {
        reference: referenceOnly.join(', '), actual: actualOnly.join(', ')
      }));
    }
    const left = indexRecords(reference, keys.map(id => reference.columns.get(id)), 'Reference', exceptions);
    const right = indexRecords(actual, keys.map(id => actual.columns.get(id)), 'Actual', exceptions);
    const ignored = new Set(ruleColumns);
    const textColumns = rule.compareText ? sharedColumns(reference, actual).filter(({ id }) => !ignored.has(id)) : [];
    const tolerance = decimal(rule.tolerance);
    let matched = 0;
    let keysChecked = 0;
    for (const [encoded, referenceRows, actualRows] of CsvRecords.pairs(left, right)) {
      const key = displayKey(JSON.parse(encoded));
      keysChecked++;
      if (!referenceRows) exceptions.push(issue('missing-reference', 'The key exists only in the actual file.', { key }));
      if (!actualRows) exceptions.push(issue('missing-actual', 'The key exists only in the reference file.', { key }));
      if (referenceRows?.length > 1) {
        exceptions.push(issue('duplicate-reference', `Reference lines: ${referenceRows.map(row => row.line).join(', ')}.`, { key }));
      }
      if (actualRows?.length > 1) {
        exceptions.push(issue('duplicate-actual', `Actual lines: ${actualRows.map(row => row.line).join(', ')}.`, { key }));
      }
      if (referenceRows?.length !== 1 || actualRows?.length !== 1) continue;
      const [first] = referenceRows;
      const [second] = actualRows;
      matched++;
      if (rule.amount) {
        compareAmount(first, second, reference.columns.get(rule.amount), actual.columns.get(rule.amount), tolerance, key, exceptions);
      }
      for (const column of textColumns) {
        const planned = first.cells[column.index];
        const observed = second.cells[actual.columns.get(column.id).index];
        if (planned !== observed) {
          exceptions.push(issue('text-difference', `Reference line ${first.line}, actual line ${second.line}.`, {
            key, column: column.label, reference: planned, actual: observed
          }));
        }
      }
    }
    return { keysChecked, matched, exceptions, compared: true };
  }

  return { defaultRule, issue, readTable, compare, sharedColumns, validateRule };
})();
