(() => {
  const trial = document.querySelector('[data-trial]');
  if (trial) {
    const kind = trial.dataset.trial;
    const input = trial.querySelector('input');
    const result = trial.querySelector('output');
    const signed = cents => (cents > 0 ? '+' : '') + (cents / 100).toFixed(2);
    function calculate() {
      const value = input.value.trim();
      if (kind === 'invoice') {
        if (!/^[a-z0-9][a-z0-9_. /-]{0,63}$/i.test(value)) {
          result.textContent = 'Start the reference with a letter or digit.';
          return;
        }
        const normalized = value.toUpperCase().replace(/[ /-]/g, '');
        result.textContent = value === 'AP/017' ? 'Exact repeat · same reference'
          : normalized === 'AP017' ? 'Format repeat · both normalize to AP017'
          : 'Different reference · same date and total, check both';
        return;
      }
      if (!/^-?\d{1,9}(?:\.\d{1,2})?$/.test(value)) {
        result.textContent = 'Use up to 9 whole digits and 2 decimal places.';
        return;
      }
      const [whole, part = ''] = value.replace('-', '').split('.');
      const cents = (Number(whole) * 100 + Number(part.padEnd(2, '0'))) * (value.startsWith('-') ? -1 : 1);
      const delta = cents - (kind === 'ledger' ? 10000 : 9701);
      result.textContent = (delta === 0 ? 'Match' : 'Variance') + ' · ' + signed(delta) + ' USD';
    }
    input.addEventListener('input', calculate);
    trial.querySelector('button').addEventListener('click', () => {
      input.value = input.defaultValue;
      calculate();
      input.focus();
    });
    trial.hidden = false;
    calculate();
  }
  const filter = document.getElementById('flags');
  if (!filter) return;
  const rows = Array.from(document.querySelectorAll('tbody tr[data-flag]'));
  const count = document.getElementById('count');
  function update() {
    let total = 0;
    for (const row of rows) {
      row.hidden = filter.checked && row.dataset.flag !== '1';
      if (!row.hidden) total++;
    }
    count.textContent = total + ' of ' + rows.length + ' rows';
  }
  filter.closest('.controls').hidden = false;
  filter.addEventListener('change', update);
  update();
})();
