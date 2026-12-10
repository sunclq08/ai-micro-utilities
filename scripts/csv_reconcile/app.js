(() => {
  'use strict';
  const byId = id => document.getElementById(id);
  const pro = typeof ReconcilePro === 'undefined' ? null : ReconcilePro;
  const sides = ['reference', 'actual'];
  const fields = ['firstKey', 'secondKey', 'amount', 'tolerance', 'compareText'];
  const exceptionHeaders = Array.from(document.querySelectorAll('.exception-table th'), header => header.textContent);
  const pageSize = 40;
  const state = {
    mode: 'single', files: { reference: [], actual: [] }, work: [], columns: new Map(),
    rule: { ...Reconcile.defaultRule }, restoredRule: false, sample: false, loading: false, running: false,
    readVersion: 0, reportVersion: 0, report: null, page: 0
  };

  function announce(id, message, error = false) {
    const element = byId(id);
    element.textContent = message;
    element.dataset.error = String(error);
  }

  function syncControls() {
    const hasWork = state.work.length > 0;
    const hasTables = state.work.some(job => job.reference && job.actual);
    const hasReadErrors = state.work.some(job => job.issues.length);
    byId('rule-fields').disabled = state.loading || !state.columns.size;
    byId('run').disabled = state.loading || state.running || !hasWork
      || (hasTables && !state.columns.size && !state.restoredRule && !hasReadErrors && state.mode === 'single');
    byId('tolerance').disabled = !state.rule.amount;
    byId('run').textContent = state.mode === 'batch' ? 'Run batch reconciliation' : 'Compare files';
    byId('columns-help').textContent = state.mode === 'batch'
      ? 'One rule applies to all pairs. A pair missing a rule column is reported separately.'
      : 'Choose the column that identifies each record in both files.';
  }

  function clearReport() {
    state.reportVersion++;
    state.running = false;
    state.report = null;
    state.page = 0;
    byId('results').hidden = true;
    byId('exception-rows').replaceChildren();
    announce('run-note', '');
  }

  function showFiles() {
    byId('clear-files').disabled = !sides.some(side => state.files[side].length);
    for (const side of sides) {
      const names = state.files[side].map(file => file.name);
      byId(side + '-file-state').textContent = names.length
        ? names.slice(0, 3).join(', ') + (names.length > 3 ? ' and ' + (names.length - 3) + ' more' : '')
        : 'No file selected';
    }
  }

  function fillRuleControls() {
    const first = state.columns.keys().next().value ?? '';
    if (!state.restoredRule && state.columns.size) {
      if (!state.columns.has(state.rule.firstKey)) state.rule.firstKey = first;
      for (const field of ['secondKey', 'amount']) {
        if (!state.columns.has(state.rule[field])) state.rule[field] = '';
      }
    }
    for (const [field, empty] of [['firstKey', 'Choose a column'], ['secondKey', 'None'], ['amount', 'Compare as text']]) {
      const select = byId(field);
      const selected = state.rule[field];
      select.replaceChildren(new Option(empty, ''));
      for (const [id, label] of state.columns) select.add(new Option(label, id));
      if (selected && !state.columns.has(selected)) select.add(new Option(selected + ' (unavailable in these files)', selected));
      select.value = selected;
    }
    byId('tolerance').value = state.rule.tolerance;
    byId('compareText').checked = state.rule.compareText;
    syncControls();
  }

  async function loadWorkItem(job) {
    if (job.issues.length) return { ...job, reference: null, actual: null };
    const issues = [];
    const read = async (file, side) => {
      try {
        return await Reconcile.readTable(file);
      } catch (error) {
        issues.push(Reconcile.issue('invalid-file', side + ' file ' + file.name + ' — ' + error.message));
        return null;
      }
    };
    const [reference, actual] = await Promise.all([
      read(job.referenceFile, 'Reference'), read(job.actualFile, 'Actual')
    ]);
    return { ...job, reference, actual, issues };
  }

  async function refreshFiles() {
    const version = ++state.readVersion;
    clearReport();
    state.work = [];
    state.columns.clear();
    state.loading = true;
    syncControls();
    showFiles();
    announce('files-note', 'Reading the selected files…');
    try {
      const [referenceFile] = state.files.reference;
      const [actualFile] = state.files.actual;
      const jobs = state.mode === 'batch' ? pro.pairFiles(state.files)
        : referenceFile && actualFile ? [{ name: 'Selected files', referenceFile, actualFile, issues: [] }] : [];
      const loaded = [];
      for (const job of jobs) {
        loaded.push(await loadWorkItem(job));
        if (version !== state.readVersion) return;
      }
      state.work = loaded;
      for (const { reference, actual } of loaded) {
        if (!reference || !actual) continue;
        for (const { id, label } of Reconcile.sharedColumns(reference, actual)) {
          if (!state.columns.has(id)) state.columns.set(id, label);
        }
      }
      const failed = loaded.filter(job => job.issues.length).length;
      if (!jobs.length) {
        announce('files-note', state.mode === 'batch' ? 'Select CSV files from at least one side.' : 'Select one file on each side.');
      } else if (failed) {
        announce('files-note', failed + (failed === 1 ? ' file group needs attention. ' : ' file groups need attention. ') + 'Run the check to see details.');
      } else if (!state.columns.size) {
        announce('files-note', 'No shared headers were found. Check the column names in the selected files.', true);
      } else {
        announce('files-note', loaded.length === 1 ? 'One file pair is ready.' : loaded.length + ' file pairs are ready.');
      }
    } catch (error) {
      if (version === state.readVersion) announce('files-note', error.message, true);
    } finally {
      if (version === state.readVersion) {
        state.loading = false;
        fillRuleControls();
      }
    }
  }

  function applyRule(rule) {
    state.rule = { ...rule };
    state.restoredRule = true;
    clearReport();
    fillRuleControls();
  }

  function clearFiles() {
    state.sample = false;
    for (const side of sides) {
      const input = byId(side + '-file');
      input.value = '';
      input.multiple = state.mode === 'batch';
      state.files[side] = [];
    }
    refreshFiles();
  }

  function setMode(mode) {
    if (mode === state.mode) return;
    state.mode = mode;
    clearFiles();
  }

  function appendRow(body, values, issueRow) {
    const row = body.insertRow();
    if (issueRow) {
      row.dataset.issue = issueRow.code;
      row.setAttribute('role', 'row');
    }
    for (const [index, value] of values.entries()) {
      const cell = row.insertCell();
      const text = String(value);
      const display = text.length > 480 ? text.slice(0, 480) + '…' : text || '—';
      if (issueRow) {
        cell.setAttribute('role', 'cell');
        const label = document.createElement('span');
        label.className = 'cell-label';
        label.setAttribute('aria-hidden', 'true');
        label.textContent = exceptionHeaders[index];
        const content = document.createElement('span');
        content.textContent = display;
        cell.append(label, content);
      } else {
        cell.textContent = display;
      }
      if (issueRow && index === 2) cell.className = 'issue-type';
      if (issueRow && index === 6) cell.dataset.number = '';
    }
    return row;
  }

  function showExceptionPage() {
    const rows = state.report.exceptions;
    const pageCount = Math.max(1, Math.ceil(rows.length / pageSize));
    const body = byId('exception-rows');
    body.replaceChildren();
    for (const item of rows.slice(state.page * pageSize, (state.page + 1) * pageSize)) {
      appendRow(body, [item.file, item.key, item.label, item.column, item.reference, item.actual, item.difference, item.details], item);
    }
    byId('pager').hidden = pageCount === 1;
    byId('previous').disabled = state.page === 0;
    byId('next').disabled = state.page + 1 >= pageCount;
    byId('page-status').textContent = 'Page ' + (state.page + 1) + ' of ' + pageCount;
    byId('empty').hidden = !!rows.length;
    byId('empty').textContent = state.report.keysChecked
      ? 'No exceptions were found for the selected rules.' : 'No data rows were available to compare.';
    byId('exception-wrap').hidden = !rows.length;
  }

  function showResults() {
    const { compared, keysChecked, matched, exceptions } = state.report;
    byId('compared').textContent = compared.toLocaleString('en');
    byId('keys').textContent = keysChecked.toLocaleString('en');
    byId('exception-count').textContent = exceptions.length.toLocaleString('en');
    byId('unique-matches').textContent = matched.toLocaleString('en') + ' unique keys matched on both sides.';
    pro?.renderFileSummary(state, appendRow, byId);
    byId('results').hidden = false;
    showExceptionPage();
  }

  async function run(event) {
    event.preventDefault();
    if (byId('run').disabled) return;
    clearReport();
    const version = state.reportVersion;
    state.running = true;
    syncControls();
    announce('run-note', 'Reconciling…');
    try {
      const ready = state.work.some(job => job.reference && job.actual);
      const rule = ready && (state.columns.size || state.restoredRule) ? Reconcile.validateRule(state.rule) : null;
      const report = { compared: 0, keysChecked: 0, matched: 0, exceptions: [], pairs: [] };
      for (const job of state.work) {
        await new Promise(resolve => setTimeout(resolve, 0));
        if (version !== state.reportVersion) return;
        const result = job.reference && job.actual
          ? rule ? Reconcile.compare(job.reference, job.actual, rule)
            : { exceptions: [Reconcile.issue('missing-rule-column', 'These files have no common column to match on.')] }
          : { exceptions: job.issues };
        report.compared += result.compared ? 1 : 0;
        report.keysChecked += result.keysChecked ?? 0;
        report.matched += result.matched ?? 0;
        report.pairs.push({ ...job, compared: result.compared, count: result.exceptions.length });
        for (const item of result.exceptions) report.exceptions.push({
          ...item, file: job.name, referenceFile: job.referenceFile?.name ?? '', actualFile: job.actualFile?.name ?? ''
        });
      }
      state.report = report;
      showResults();
      announce('run-note', 'Review complete. ' + report.exceptions.length.toLocaleString('en') + ' exceptions.');
      if (document.activeElement === document.body || document.activeElement === byId('run')) {
        byId('results-title').focus();
      }
    } catch (error) {
      if (version === state.reportVersion) announce('run-note', error.message, true);
    } finally {
      if (version === state.reportVersion) {
        state.running = false;
        syncControls();
      }
    }
  }

  function sampleFiles() {
    const make = (name, text) => new File([text], name, { type: 'text/csv' });
    const reference = make('april.csv', 'record_id,amount,status\nF-001,75.20,open\nF-002,3600000,open\nF-003,88,open\nF-005,55,open\n');
    const actual = make('april.csv', 'record_id,amount,status\nF-001,75.20,open\nF-002,3950000,open\nF-004,87,open\nF-005,55,open\nF-005,55,open\n');
    return state.mode === 'batch' ? pro.demo(make, reference, actual) : { reference: [reference], actual: [actual] };
  }

  for (const side of sides) {
    byId(side + '-file').addEventListener('change', event => {
      if (state.sample) {
        state.files = { reference: [], actual: [] };
        state.sample = false;
      }
      state.files[side] = [...event.target.files];
      refreshFiles();
    });
  }
  for (const field of fields) {
    byId(field).addEventListener('input', event => {
      state.rule[field] = field === 'compareText' ? event.target.checked : event.target.value;
      clearReport();
      syncControls();
    });
  }
  byId('demo').addEventListener('click', () => {
    for (const side of sides) byId(side + '-file').value = '';
    state.sample = true;
    state.restoredRule = false;
    state.rule = { ...Reconcile.defaultRule, firstKey: 'record_id', amount: 'amount' };
    state.files = sampleFiles();
    refreshFiles();
  });
  byId('clear-files').addEventListener('click', () => {
    clearFiles();
    byId('reference-file').focus();
  });
  byId('previous').addEventListener('click', () => { state.page--; showExceptionPage(); });
  byId('next').addEventListener('click', () => { state.page++; showExceptionPage(); });
  byId('workspace').addEventListener('submit', run);
  pro?.connect({ byId, state, setMode, applyRule, announce });
  fillRuleControls();
})();
