/**
 * Optima — HET page (#page-het): Hedge Effectiveness Testing.
 *
 * The page collects the loan terms, the method and the hedge documentation, and shows
 * what the HET engine returns. It computes nothing itself: every number comes from
 * POST /api/v1/het/run, and the Excel and PDF files from /het/report and /het/report/pdf
 * (the same engine and writers as scripts/run_het.py).
 *
 * Uses from optima_core.js: API, showPage, updateBreadcrumb, navStack.
 */
(function () {
  'use strict';

  const $h = (id) => document.getElementById(id);
  const esc = (s) => String(s ?? '').replace(/[&<>"]/g, c => ({'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;'}[c]));
  const MONTHS = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'];

  // ── display formatting only ──
  function num(v, d = 2) {
    if (v === null || v === undefined || v === '') return '—';
    const n = Number(v);
    if (!Number.isFinite(n)) return esc(v);
    const t = Math.abs(n).toLocaleString('en-US', {minimumFractionDigits: d, maximumFractionDigits: d});
    return (n < 0 && Number(t.replace(/,/g, '')) !== 0) ? `(${t})` : t;
  }
  const signed = (v, d = 4) => (v === null || v === undefined) ? '—'
    : (Number(v) < 0 ? '−' : '') + Math.abs(Number(v)).toFixed(d);
  const numCls = (v) => (Number(v) < 0 ? ' het-neg' : '');
  const pct = (r, d = 2) => (r === null || r === undefined) ? 'n/a' : (Number(r) * 100).toFixed(d) + '%';
  function day(iso) {
    if (!iso) return '—';
    const m = /^(\d{4})-(\d{2})-(\d{2})/.exec(String(iso));
    return m ? `${m[3]}-${MONTHS[Number(m[2]) - 1]}-${m[1]}` : esc(iso);
  }
  const sci = (v) => (v === null || v === undefined) ? 'n/a (exact fit)' : Number(v).toExponential(2).toUpperCase();
  const pill = (ok, yes, no, na = 'n/a') => ok === true ? `<span class="het-pill het-pass">${yes}</span>`
    : ok === false ? `<span class="het-pill het-fail">${no}</span>` : `<span class="het-pill het-na">${na}</span>`;

  const LOAN_LABELS = {
    optima_id: 'Optima ID', transaction_id: 'Transaction ID', currency: 'Currency', notional: 'Notional',
    drawdown_rate: 'Drawdown Rate', start_date: 'Start Date', effective_date: 'Effective Date',
    maturity_date: 'Maturity Date', coupon_benchmark: 'Coupon Benchmark', spread_bp: 'Spread (bp)',
    repayment_frequency: 'Repayment Frequency', drawdown_frequency: 'Drawdown Frequency',
    day_count: 'Day Count Convention', arrear_advance: 'Arrear / Advance',
    stub_start_date: 'Stub Start Date', stub_end_date: 'Stub End Date',
  };
  // documentation: fields shown on the form (the rest are fixed text, printed in the report)
  const DOC_HIDDEN = new Set(['retro_type', 'pro_type', 'pro_method', 'pro_validity']);
  const DOC_WIDE = new Set(['hi_description', 'hi_partial_description', 'hin_description']);
  const DOC_SECTIONS = [
    {title: '1–9 · Hedge relationship', nos: [1, 2, 3, 4, 5, 6, 7, 8, 9], grid: 4},
    {title: '10 · Hedged item (underlying exposure / hypothetical derivative)', nos: [10], grid: 2, pair: 'a'},
    {title: '11 · Hedging instrument', nos: [11], grid: 2, pair: 'b'},
    {title: '12–14 · Effectiveness assessment, measurement and requirements', nos: [12, 13, 14], grid: 4},
    {title: '15–18 · Sign-off', nos: [15, 16, 17, 18], grid: 4},
  ];

  const het = {
    options: null,
    lastPayload: null,     // loan, method, designation date of the last successful run
    lastResult: null,
    auto: {},              // documentation auto values from the last run
    view: 'hedging_instrument',
    bound: false,

    async open() {
      showPage('page-het');
      navStack = ['modules'];
      updateBreadcrumb([{text: 'Hedge Effectiveness Testing'}]);
      window.scrollTo(0, 0);
      if (!het.bound) het.bind();
      if (!het.options) {
        try {
          const r = await fetch(API + '/het/options');
          het.options = await json(r);
          het.buildForms();
        } catch (e) {
          het.showErrors('Could not load the HET options', [e.message]);
        }
      }
    },

    bind() {
      het.bound = true;
      document.querySelectorAll('#page-het .het-top-tab').forEach(b =>
        b.addEventListener('click', () => het.tab(b.dataset.hetTab)));
      document.querySelectorAll('#page-het .het-subtab').forEach(b =>
        b.addEventListener('click', () => het.subtab(b.dataset.hetSub)));
      $h('het-loan-file').addEventListener('change', e => het.loadLoan(e.target.files[0]));
      $h('het-doc-file').addEventListener('change', e => het.loadDoc(e.target.files[0]));
      $h('het-irs-source').addEventListener('change', e => {
        $h('het-irs-file').style.display = e.target.value === 'upload' ? '' : 'none';
      });
      $h('het-method').addEventListener('change', het.renderChain);
      $h('het-run').addEventListener('click', het.run);
      $h('het-reset').addEventListener('click', het.reset);
      ['het-dl-excel', 'het-doc-excel'].forEach(id => $h(id).addEventListener('click', () => het.download('excel')));
      ['het-dl-pdf', 'het-doc-pdf'].forEach(id => $h(id).addEventListener('click', () => het.download('pdf')));
    },

    tab(id) {
      document.querySelectorAll('#page-het .het-top-tab').forEach(b => b.classList.toggle('het-active', b.dataset.hetTab === id));
      document.querySelectorAll('#page-het .het-pane').forEach(p => p.classList.toggle('het-active', p.id === id));
      if (id === 'het-results') het.resizeChart();
    },

    subtab(id) {
      document.querySelectorAll('#page-het .het-subtab').forEach(b => b.classList.toggle('het-active', b.dataset.hetSub === id));
      document.querySelectorAll('#page-het .het-subpane').forEach(p => p.classList.toggle('het-active', p.id === id));
      if (id === 'het-r-reg') het.resizeChart();
    },

    // ── forms ──
    buildForms() {
      const o = het.options;
      const grid = $h('het-loan-grid');
      grid.innerHTML = '';
      o.loan_fields.forEach(f => {
        const id = 'het-loan-' + f.key;
        const choices = o.loan_choices[f.key];
        let control;
        if (choices) {
          control = `<select id="${id}">${['', ...choices].map(c => `<option value="${esc(c)}">${esc(c)}</option>`).join('')}</select>`;
        } else if (f.kind === 'date') {
          control = `<input type="date" id="${id}">`;
        } else if (f.kind === 'number' || f.kind === 'spread') {
          control = `<input type="text" inputmode="decimal" id="${id}">`;
        } else {
          control = `<input type="text" id="${id}">`;
        }
        grid.insertAdjacentHTML('beforeend', `<div class="het-field"><label for="${id}">${esc(LOAN_LABELS[f.key] || f.label)}</label>${control}</div>`);
        if (f.key === 'drawdown_rate') {
          grid.insertAdjacentHTML('beforeend', '<div class="het-field"><label for="het-loan-hedged">Hedged Amount</label><input id="het-loan-hedged" readonly></div>');
        }
      });
      ['notional', 'drawdown_rate'].forEach(k => $h('het-loan-' + k).addEventListener('input', het.updateHedged));
      $h('het-loan-optima_id').addEventListener('change', het.lookupTrade);
      $h('het-loan-start_date').addEventListener('change', () => {
        if (!$h('het-designation').dataset.touched) $h('het-designation').value = $h('het-loan-start_date').value;
      });
      $h('het-designation').addEventListener('change', e => { e.target.dataset.touched = '1'; });

      const m = $h('het-method');
      m.innerHTML = Object.keys(o.methods).map(k => `<option>${esc(k)}</option>`).join('');
      m.value = 'Regression Analysis';
      const [lo, hi] = o.effective_range;
      $h('het-range').value = `${Math.round(lo * 100)}% – ${Math.round(hi * 100)}%`;
      $h('het-irs-source').options[0].textContent = 'Default: ' + o.default_irs_workbook;
      het.renderChain();
      het.buildDoc();
    },

    renderChain() {
      const steps = het.options?.methods[$h('het-method').value] || [];
      $h('het-chain').innerHTML = steps.map(s => `<span class="het-chip">${esc(s)}</span>`).join(' <span aria-hidden="true">→</span> ');
    },

    buildDoc() {
      const fields = het.options.documentation_fields;
      const html = [];
      let pairOpen = false;
      DOC_SECTIONS.forEach(sec => {
        if (sec.pair === 'a') { html.push('<div class="het-irs-row">'); pairOpen = true; }
        html.push(`<section class="het-section"${sec.pair ? ' style="flex:1 1 520px"' : ''}><div class="het-section-header"><span>${esc(sec.title)}</span></div><div class="het-section-body het-grid het-grid-${sec.grid}">`);
        fields.filter(f => sec.nos.includes(f.no) && !DOC_HIDDEN.has(f.key)).forEach(f => html.push(het.docField(f, sec.grid)));
        html.push('</div></section>');
        if (sec.pair === 'b' && pairOpen) { html.push('</div>'); pairOpen = false; }
      });
      $h('het-doc-form').innerHTML = html.join('');
      het.fillAuto();
    },

    docField(f, grid) {
      const id = 'het-doc-' + f.key;
      const label = `${f.no} · ${esc(f.label || f.particular.replace(/:$/, ''))}${f.kind === 'auto' ? '<span class="het-src">auto</span>' : ''}`;
      let cls = '';
      if (f.kind === 'textarea' || DOC_WIDE.has(f.key)) cls = 'het-span-all';
      else if (grid === 4 && f.key === 'nature_of_risk') cls = 'het-span-2';
      let control;
      if (f.kind === 'auto') {
        control = `<input id="${id}" readonly>`;
      } else if (f.kind === 'textarea') {
        const rows = (f.default || '').length > 220 ? 4 : 2;
        control = `<textarea id="${id}" rows="${rows}">${esc(f.default || '')}</textarea>`;
      } else if (f.kind === 'select') {
        control = `<select id="${id}">${f.options.map(o => `<option${o === f.default ? ' selected' : ''}>${esc(o)}</option>`).join('')}</select>`;
      } else if (f.kind === 'date') {
        control = `<input type="date" id="${id}">`;
      } else {
        control = `<input type="text" id="${id}" value="${esc(f.default || '')}">`;
      }
      return `<div class="het-field ${cls}"><label for="${id}">${label}</label>${control}</div>`;
    },

    fillAuto() {
      (het.options?.documentation_fields || []).filter(f => f.kind === 'auto').forEach(f => {
        const el = $h('het-doc-' + f.key);
        if (!el) return;
        if (f.key === 'signature') { el.value = 'Signed on the printed PDF'; return; }
        el.value = het.auto[f.key] ?? '';
        el.placeholder = 'filled after Run';
      });
    },

    docValues() {
      const out = {};
      (het.options?.documentation_fields || []).filter(f => f.kind !== 'auto').forEach(f => {
        const el = $h('het-doc-' + f.key);
        if (!el) return;
        const v = el.value.trim();
        out[f.key] = (f.kind === 'date' && !v) ? null : v;
      });
      return out;
    },

    setField(el, value) {
      if (!el) return;
      const v = (value === null || value === undefined) ? '' : String(value);
      if (el.tagName === 'SELECT' && ![...el.options].some(o => o.value === v)) {
        const opt = document.createElement('option');
        opt.value = v; opt.textContent = v + ' (not in list)';
        el.appendChild(opt);
      }
      el.value = v;
    },

    loanValues() {
      const out = {};
      het.options.loan_fields.forEach(f => {
        const v = $h('het-loan-' + f.key).value.trim();
        out[f.key] = v === '' ? null : v;
      });
      return out;
    },

    updateHedged() {
      const n = Number(String($h('het-loan-notional').value).replace(/,/g, ''));
      const r = Number($h('het-loan-drawdown_rate').value);
      const ok = $h('het-loan-notional').value !== '' && $h('het-loan-drawdown_rate').value !== '' && Number.isFinite(n) && Number.isFinite(r);
      $h('het-loan-hedged').value = ok ? num(n * r, 2) : '';
    },

    // ── workbook imports ──
    async loadLoan(file) {
      if (!file) return;
      const st = $h('het-loan-status');
      st.className = 'het-import-status'; st.textContent = 'Reading…';
      const form = new FormData(); form.append('file', file);
      try {
        const data = await json(await fetch(API + '/het/loan-workbook', {method: 'POST', body: form}));
        Object.entries(data.loan).forEach(([k, v]) => het.setField($h('het-loan-' + k), v));
        $h('het-designation').value = data.loan.start_date || '';
        delete $h('het-designation').dataset.touched;
        het.updateHedged();
        st.className = 'het-import-status het-ok';
        st.textContent = `✓ ${data.file} — ${data.method_rules}`;
        het.lookupTrade();
      } catch (e) {
        st.className = 'het-import-status het-bad';
        st.textContent = 'Not loaded: ' + e.message;
        if (e.issues) het.showErrors('Loan Details workbook', e.issues);
      }
      $h('het-loan-file').value = '';
    },

    async loadDoc(file) {
      if (!file) return;
      const st = $h('het-doc-status');
      st.className = 'het-import-status'; st.textContent = 'Reading…';
      const form = new FormData(); form.append('file', file);
      try {
        const data = await json(await fetch(API + '/het/documentation-workbook', {method: 'POST', body: form}));
        Object.entries(data.documentation).forEach(([k, v]) => het.setField($h('het-doc-' + k), v));
        st.className = 'het-import-status het-ok';
        st.textContent = `✓ ${data.file} loaded`;
      } catch (e) {
        st.className = 'het-import-status het-bad';
        st.textContent = 'Not loaded: ' + e.message + (e.issues ? ' — ' + e.issues.join('; ') : '');
      }
      $h('het-doc-file').value = '';
    },

    async lookupTrade() {
      const id = $h('het-loan-optima_id').value.trim();
      const card = $h('het-irs-card');
      if (!id) return;
      card.classList.remove('het-bad');
      card.innerHTML = '<span class="het-muted">Looking up the IRS test case…</span>';
      try {
        const d = await json(await fetch(API + '/het/irs-trade?optima_id=' + encodeURIComponent(id)));
        const t = d.terms;
        const kv = (k, v, big) => `<div class="het-kv${big ? ' het-big' : ''}"><b>${k}</b><span>${v}</span></div>`;
        card.innerHTML = [
          kv('Test case', `${esc(d.test_case)} · ${esc(t.trade_id)}`, true),
          kv(`${esc(t.fixed_direction)} fixed`, `${t.fixed_rate_percent.toFixed(2)}% · ${esc(t.fixed_day_count)} · ${esc(t.fixed_frequency)}`),
          kv(`${esc(t.floating_direction)} floating`, `${esc(t.floating_index)} ${esc(t.floating_tenor || '')}${t.floating_spread_bp ? ' + ' + t.floating_spread_bp + ' bp' : ''}`),
          kv('Valuation date', day(t.valuation_date)),
          kv('Notional', `${num(t.notional, 0)} ${esc(t.currency)}${t.amortising ? ' (amortising)' : ''}`),
          kv('Effective', day(t.effective_date)),
          kv('Maturity', day(t.maturity_date)),
          kv('Workbook', esc(d.workbook)),
        ].join('');
      } catch (e) {
        card.classList.add('het-bad');
        card.innerHTML = `<span class="het-muted">${esc(e.message)}</span>`;
      }
    },

    reset() {
      het.options.loan_fields.forEach(f => { $h('het-loan-' + f.key).value = ''; });
      $h('het-loan-hedged').value = '';
      $h('het-designation').value = '';
      delete $h('het-designation').dataset.touched;
      $h('het-method').value = 'Regression Analysis';
      het.renderChain();
      $h('het-irs-card').innerHTML = '<span class="het-muted">Enter or load the loan\'s Optima ID to find its IRS test case.</span>';
      $h('het-loan-status').textContent = '';
      het.hideErrors();
    },

    // ── run ──
    payload(withDoc) {
      const p = {...het.lastPayload};
      if (withDoc) p.documentation = het.docValues();
      return p;
    },

    form(payload) {
      const form = new FormData();
      form.append('payload', JSON.stringify(payload));
      const file = $h('het-irs-source').value === 'upload' ? $h('het-irs-file').files[0] : null;
      if (file) form.append('irs_workbook', file);
      return form;
    },

    async run() {
      het.hideErrors();
      if ($h('het-irs-source').value === 'upload' && !$h('het-irs-file').files[0]) {
        het.showErrors('IRS input workbook', ['Choose the workbook to upload, or select the default workbook.']);
        return;
      }
      const payload = {
        loan: het.loanValues(),
        method: $h('het-method').value,
        designation_date: $h('het-designation').value || null,
      };
      const btn = $h('het-run');
      btn.disabled = true;
      $h('het-run-status').textContent = 'Running the hedge effectiveness test…';
      try {
        const data = await json(await fetch(API + '/het/run', {method: 'POST', body: het.form(payload)}));
        het.lastPayload = payload;
        het.lastResult = data;
        het.auto = data.documentation_auto || {};
        het.fillAuto();
        het.render(data);
        $h('het-run-status').textContent = `Run complete: ${data.files.excel}`;
        ['het-doc-excel', 'het-doc-pdf'].forEach(id => { $h(id).disabled = false; });
        $h('het-doc-hint').textContent = `The PDF report combines this tab with the run of ${data.loan.optima_id} (${data.test_case}).`;
        het.tab('het-results');
        het.download('excel');   // automatic download after each successful run
      } catch (e) {
        $h('het-run-status').textContent = 'Run failed.';
        het.showErrors(e.message, e.issues || []);
      } finally {
        btn.disabled = false;
      }
    },

    async download(kind) {
      if (!het.lastPayload) return;
      const status = $h('het-download-status');
      const url = API + (kind === 'pdf' ? '/het/report/pdf' : '/het/report');
      const label = kind === 'pdf' ? 'PDF report' : 'Excel';
      status.textContent = `Preparing ${label}…`;
      try {
        const r = await fetch(url, {method: 'POST', body: het.form(het.payload(true))});
        if (!r.ok) await json(r);
        const blob = await r.blob();
        const m = /filename="([^"]+)"/.exec(r.headers.get('Content-Disposition') || '');
        const name = m ? m[1] : (kind === 'pdf' ? 'HET_report.pdf' : 'HET_results.xlsx');
        const a = document.createElement('a');
        a.href = URL.createObjectURL(blob); a.download = name;
        document.body.appendChild(a); a.click(); a.remove();
        setTimeout(() => URL.revokeObjectURL(a.href), 10000);
        status.textContent = `${name} downloaded`;
      } catch (e) {
        status.textContent = `${label} failed: ${e.message}` + (e.issues ? ' — ' + e.issues.join('; ') : '');
        if (kind === 'pdf') het.tab('het-results');
      }
    },

    showErrors(title, issues) {
      const box = $h('het-errors');
      box.innerHTML = `<b>${esc(title)}</b>` + (issues.length ? `<ul>${issues.map(i => `<li>${esc(i)}</li>`).join('')}</ul>` : '');
      box.style.display = '';
      het.tab('het-setup');
    },
    hideErrors() { $h('het-errors').style.display = 'none'; },

    // ── results ──
    render(d) {
      $h('het-results-empty').style.display = 'none';
      $h('het-results-body').style.display = '';
      $h('het-sched-empty').style.display = 'none';
      $h('het-sched-body').style.display = '';
      $h('het-result-summary').innerHTML = `<b>Run complete</b> · ${esc(d.method)} (${d.steps_run.map(esc).join(' → ')}) · ${esc(d.loan.optima_id)} / ${esc(d.test_case)} · designation ${day(d.designation_date)} · reporting ${day(d.reporting_date)}`;
      $h('het-download-status').textContent = '';
      het.renderVerdicts(d);
      het.renderTerms(d);
      het.renderCTM(d);
      het.renderDO(d);
      het.renderRegression(d);
      het.renderValuations(d);
      het.renderSchedules(d);
      $h('het-notes-list').innerHTML = d.notes.map(n => `<li>${esc(n)}</li>`).join('');
      het.subtab('het-r-ctm');
    },

    renderVerdicts(d) {
      const [lo, hi] = d.effective_range;
      const range = `${Math.round(lo * 100)}–${Math.round(hi * 100)}%`;
      $h('het-verdicts').innerHTML = d.verdicts.map(v => {
        let value, sub;
        if (v.test === 'Critical Terms Match') {
          const checks = d.critical_terms.checks;
          value = v.passed ? 'PASSED' : 'FAILED';
          sub = `${checks.filter(c => c.status === 'Match').length} of ${checks.filter(c => c.status !== 'Not compared').length} terms match`;
        } else if (v.test === 'Regression') {
          value = d.regression.passed === null ? 'N/A' : (v.passed ? 'PASSED' : 'FAILED');
          sub = d.regression.slope === null ? esc(d.regression.reason) : `Slope ${signed(d.regression.slope)} · R² ${num(d.regression.r_squared, 4)}`;
        } else {
          value = pct(v.value);
          sub = v.passed === null ? 'Not computable' : `${v.passed ? 'Within' : 'Outside'} ${range} · ${v.passed ? 'effective' : 'not effective'}`;
        }
        const title = v.test === 'Retrospective' ? 'Retrospective · Dollar Offset' : v.test.replace('Prospective ', 'Prospective · ').replace('%', '% shock');
        return `<div class="het-verdict ${v.passed === true ? 'het-pass' : 'het-fail'}"><span class="het-label">${esc(title)}</span><div class="het-v">${value}</div><div class="het-s">${sub}</div></div>`;
      }).join('');
    },

    renderTerms(d) {
      const l = d.loan, a = d.actual_terms, h = d.hypothetical_terms;
      const leg = (t, kind) => kind === 'fixed'
        ? `${t.fixed_direction} ${t.fixed_rate_percent.toFixed(2)}%`
        : `${t.floating_direction} ${t.floating_index} ${t.floating_tenor || ''}${t.floating_spread_bp ? ' + ' + t.floating_spread_bp + ' bp' : ' · spread NIL'}`;
      const rows = [
        ['Currency', l.currency, a.currency, h.currency],
        ['Notional / hedged amount', num(d.hedged_amount, 0), num(a.notional, 0), num(h.notional, 0)],
        ['Effective → maturity', `${day(l.effective_date)} → ${day(l.maturity_date)}`, `${day(a.effective_date)} → ${day(a.maturity_date)}`, `${day(h.effective_date)} → ${day(h.maturity_date)}`],
        ['Fixed leg', '—', leg(a, 'fixed'), leg(h, 'fixed')],
        ['Floating leg', `${l.coupon_benchmark || '—'}${l.spread_bp ? ' + ' + l.spread_bp + ' bp' : ''}`, leg(a, 'floating'), leg(h, 'floating')],
        ['Payment frequency', l.repayment_frequency, a.floating_frequency, h.floating_frequency],
        ['Day count', l.day_count || '—', a.floating_day_count, h.floating_day_count],
      ];
      $h('het-terms').innerHTML = '<thead><tr><th>Term</th><th>Loan (hedged item)</th><th>Actual derivative (IRS)</th><th>Hypothetical derivative</th></tr></thead><tbody>'
        + rows.map(r => `<tr>${r.map(c => `<td>${esc(c)}</td>`).join('')}</tr>`).join('') + '</tbody>';
    },

    renderCTM(d) {
      const val = (v) => (typeof v === 'number') ? num(v, Number.isInteger(v) ? 0 : 2) : (/^\d{4}-\d{2}-\d{2}$/.test(String(v)) ? day(v) : esc(v ?? '—'));
      const rows = d.critical_terms.checks.map(c => `<tr><td>${esc(c.term)}</td><td>${val(c.loan)}</td><td>${val(c.derivative)}</td><td>${
        c.status === 'Match' ? pill(true, 'Match') : c.status === 'Mismatch' ? pill(false, '', 'Mismatch') : pill(null, '', '', esc(c.status))}</td><td class="het-wrap">${esc(c.note)}</td></tr>`).join('');
      $h('het-r-ctm').innerHTML = `<div class="het-table-container"><table><thead><tr><th>Term</th><th>Loan</th><th>Derivative</th><th>Result</th><th>Note</th></tr></thead><tbody>${rows}</tbody></table></div>`
        + `<p class="het-note">Critical Terms Match: <b>${d.critical_terms.passed ? 'PASSED' : 'FAILED'}</b>. A mismatch fails the test; Dollar Offset still runs.</p>`;
    },

    renderDO(d) {
      const pane = $h('het-r-do');
      if (!d.retrospective) {
        pane.innerHTML = `<div class="het-empty">Dollar Offset not performed (method: ${esc(d.method)}).</div>`;
        return;
      }
      const [lo, hi] = d.effective_range;
      const pos = (r) => (Math.min(Math.max(r * 100, 40), 160) - 40) / 120 * 100;
      const tests = [['Retrospective (designation → reporting)', 'Retrospective', d.retrospective, 'At designation (' + day(d.designation_date) + ')', 'At reporting date (' + day(d.reporting_date) + '), clean']]
        .concat(Object.entries(d.prospective).map(([k, o]) => [`Prospective · ${k} index shock`, `Prospective ${k}`, o, 'At reporting date', `Shocked by ${k}`]));
      const gauges = tests.map(([title, , o]) => `<div class="het-gauge"><div class="het-gauge-head"><span class="het-label">${esc(title)}</span>${pill(o.effective, 'Effective', 'Not effective')}</div>
        <div class="het-gauge-v">${pct(o.ratio)}</div>
        <div class="het-track"><div class="het-band" style="left:${pos(lo)}%;width:${pos(hi) - pos(lo)}%"></div>${o.ratio === null ? '' : `<div class="het-mark" style="left:${pos(o.ratio)}%"></div>`}</div>
        <div class="het-scale"><span>40%</span><span>${Math.round(lo * 100)}% — ${Math.round(hi * 100)}%</span><span>160%</span></div></div>`).join('');
      const ccy = d.actual_terms.currency;
      const rows = tests.map(([, name, o, s, e]) => `
        <tr><td rowspan="3"><b>${esc(name)}</b></td><td>${s}</td><td class="het-n${numCls(o.derivative_start)}">${num(o.derivative_start)}</td><td class="het-n${numCls(o.hypothetical_start)}">${num(o.hypothetical_start)}</td><td class="het-n" rowspan="3"><b>${pct(o.ratio)}</b></td></tr>
        <tr><td>${e}</td><td class="het-n${numCls(o.derivative_end)}">${num(o.derivative_end)}</td><td class="het-n${numCls(o.hypothetical_end)}">${num(o.hypothetical_end)}</td></tr>
        <tr class="het-total"><td>Change</td><td class="het-n${numCls(o.derivative_change)}">${num(o.derivative_change)}</td><td class="het-n${numCls(o.hypothetical_change)}">${num(o.hypothetical_change)}</td></tr>`).join('');
      pane.innerHTML = `<div class="het-gauges">${gauges}</div>
        <div class="het-table-container het-pad"><table><thead><tr><th>Test</th><th>Fair value (${esc(ccy)})</th><th class="het-n">Derivative</th><th class="het-n">Hypothetical</th><th class="het-n">Ratio |ΔDer / ΔHypo|</th></tr></thead><tbody>${rows}</tbody></table></div>
        <p class="het-note">Provisional: fair value at designation taken as 0; shocks scale the projected index rates by (1 ± 5%). Full list on the Notes tab.</p>`;
    },

    renderRegression(d) {
      const pane = $h('het-r-reg');
      const g = d.regression;
      if (!g) {
        pane.innerHTML = `<div class="het-empty">Regression not performed (method: ${esc(d.method)}).</div>`;
        return;
      }
      if (g.slope === null) {
        pane.innerHTML = `<div class="het-empty">Regression not computable: ${esc(g.reason)}.</div>`;
        return;
      }
      const ccy = d.actual_terms.currency;
      const crit = g.checks.map(c => `<tr><td><b>${esc(c.criterion.split(/ (?=[<>≥]|in )/)[0])}</b></td><td>${esc(c.criterion)}</td><td class="het-n"><b>${esc(c.value)}</b></td><td>${pill(c.passed, 'PASS', 'FAIL')}</td></tr>`).join('');
      const sign = g.slope < 0 ? '−' : '+';
      const coef = g.coefficients.map(c => {
        const slope = c.name.startsWith('Slope');
        const v = (x) => slope ? signed(x, 4) : num(x, 2);
        return `<tr${slope ? ' class="het-total"' : ''}><td>${esc(c.name)}</td><td class="het-n">${v(c.value)}</td><td class="het-n">${sci(c.std_error)}</td><td class="het-n">${c.t_stat === null ? 'n/a' : num(c.t_stat, 2)}</td><td class="het-n">${sci(c.p_value)}</td><td class="het-n">${v(c.lower_95)}</td><td class="het-n">${v(c.upper_95)}</td></tr>`;
      }).join('');
      const pts = g.points.map((p, i) => `<tr><td>${i + 1}</td><td class="het-n">${(p.shock * 100).toFixed(1)}%</td><td class="het-n${numCls(p.x)}">${num(p.x, 0)}</td><td class="het-n${numCls(p.y)}">${num(p.y, 0)}</td><td class="het-n${numCls(p.fitted)}">${num(p.fitted, 0)}</td><td class="het-n">${num(Math.abs(p.y - p.fitted) < 1e-6 ? 0 : p.y - p.fitted, 2)}</td></tr>`).join('');
      const stat = (k, v) => `<div class="het-stat"><b>${k}</b>${v}</div>`;
      pane.innerHTML = `<div class="het-reg-top">
          <div class="het-reg-verdict ${g.passed ? 'het-pass' : 'het-fail'}"><span class="het-label" style="color:inherit">Overall result</span><strong>${g.passed ? 'HEDGE EFFECTIVE' : 'NOT EFFECTIVE'}</strong><span>${g.passed ? 'All three acceptance criteria hold' : 'At least one acceptance criterion fails'}</span></div>
          <div class="het-reg-main"><div class="het-table-container"><table><thead><tr><th>Acceptance test</th><th>Criterion</th><th class="het-n">Result</th><th>Pass</th></tr></thead><tbody>${crit}</tbody></table></div>
          <p class="het-fitted">Fitted line <b>y = ${num(g.intercept, 2)} ${sign} ${Math.abs(g.slope).toFixed(4)} x</b> <span class="het-muted">— a ${esc(ccy)} 1 change in the hypothetical is offset by ${esc(ccy)} ${Math.abs(g.slope).toFixed(4)} in the derivative (ideal: −1).</span></p></div>
        </div>
        <div class="het-reg-body">
          <div class="het-reg-left">
            <div class="het-stats">${stat('Multiple R', num(g.multiple_r, 4))}${stat('R²', num(g.r_squared, 4))}${stat('Adj. R²', num(g.adjusted_r_squared, 4))}${stat('Std error', num(g.standard_error, 2))}${stat('Observations', g.observations)}</div>
            <div class="het-table-container"><table><thead><tr><th>Coefficient</th><th class="het-n">Value</th><th class="het-n">Std error</th><th class="het-n">t stat</th><th class="het-n">p-value</th><th class="het-n">Lower 95%</th><th class="het-n">Upper 95%</th></tr></thead><tbody>${coef}</tbody></table></div>
            <div class="het-scroll"><table><thead><tr><th>#</th><th class="het-n">Index shock</th><th class="het-n">x: Δ Hypo FV</th><th class="het-n">y: Δ Derivative FV</th><th class="het-n">Fitted y</th><th class="het-n">Residual</th></tr></thead><tbody>${pts}</tbody></table></div>
          </div>
          <div class="het-chart" id="het-reg-chart"></div>
        </div>
        <p class="het-note">Assumptions (provisional): ${g.observations} simulated index-rate scenarios on the reporting-date market data; OLS with intercept; criteria above. Full text on the Notes tab.</p>`;
      het.drawChart(g, ccy);
    },

    drawChart(g, ccy) {
      const el = $h('het-reg-chart');
      if (!el) return;
      if (typeof Plotly === 'undefined') { el.innerHTML = het.svgChart(g, ccy); return; }
      const xs = g.points.map(p => p.x);
      const order = xs.map((x, i) => i).sort((a, b) => xs[a] - xs[b]);
      Plotly.newPlot(el, [
        {x: xs, y: g.points.map(p => p.y), mode: 'markers', type: 'scatter', name: 'Scenarios',
         marker: {color: '#1F4E79', size: 8},
         text: g.points.map(p => `shock ${(p.shock * 100).toFixed(1)}%`),
         hovertemplate: '%{text}<br>x %{x:,.0f}<br>y %{y:,.0f}<extra></extra>'},
        {x: order.map(i => xs[i]), y: order.map(i => g.points[i].fitted), mode: 'lines', type: 'scatter',
         name: 'Fitted line', line: {color: '#C00000', width: 2}, hoverinfo: 'skip'},
      ], {
        title: {text: 'Change in fair value: derivative vs hypothetical', font: {size: 13}},
        margin: {l: 70, r: 20, t: 40, b: 50}, paper_bgcolor: '#fff', plot_bgcolor: '#fff',
        font: {family: 'Inter, sans-serif', color: '#163B5C', size: 11},
        xaxis: {title: `Hypothetical (${ccy})`, zeroline: true, zerolinecolor: '#B7D8EA', gridcolor: '#EEF4F8', tickformat: ',.0f'},
        yaxis: {title: `Derivative (${ccy})`, zeroline: true, zerolinecolor: '#B7D8EA', gridcolor: '#EEF4F8', tickformat: ',.0f'},
        legend: {orientation: 'h', y: -0.18}, autosize: true,
      }, {responsive: true, displaylogo: false});
    },

    // A static chart when Plotly (loaded from its CDN) is not available, e.g. offline.
    svgChart(g, ccy) {
      const W = 560, H = 360, P = 50;
      const span = Math.max(...g.points.map(p => Math.max(Math.abs(p.x), Math.abs(p.y))), 1) * 1.1;
      const X = (v) => W / 2 + v / span * (W / 2 - P), Y = (v) => H / 2 - v / span * (H / 2 - P);
      const xs = g.points.map(p => p.x), x0 = Math.min(...xs), x1 = Math.max(...xs);
      const fit = (x) => g.intercept + g.slope * x;
      const dots = g.points.map(p => `<circle cx="${X(p.x).toFixed(1)}" cy="${Y(p.y).toFixed(1)}" r="4.5" fill="#1F4E79"><title>shock ${(p.shock * 100).toFixed(1)}%: x ${num(p.x, 0)}, y ${num(p.y, 0)}</title></circle>`).join('');
      return `<svg viewBox="0 0 ${W} ${H}" role="img" aria-label="Scenarios and fitted line" style="width:100%;height:100%">
        <line x1="${P / 2}" y1="${H / 2}" x2="${W - P / 2}" y2="${H / 2}" stroke="#B7D8EA"/><line x1="${W / 2}" y1="${P / 2}" x2="${W / 2}" y2="${H - P / 2}" stroke="#B7D8EA"/>
        <line x1="${X(x0)}" y1="${Y(fit(x0))}" x2="${X(x1)}" y2="${Y(fit(x1))}" stroke="#C00000" stroke-width="2"/>${dots}
        <text x="${W - P / 2}" y="${H / 2 + 16}" text-anchor="end" font-size="11" fill="#3E7194">x: Δ Hypothetical (${esc(ccy)})</text>
        <text x="${W / 2 + 6}" y="${P / 2 + 8}" font-size="11" fill="#3E7194">y: Δ Derivative (${esc(ccy)})</text></svg>`;
    },

    resizeChart() {
      const el = $h('het-reg-chart');
      if (el && typeof Plotly !== 'undefined' && el.data) setTimeout(() => Plotly.Plots.resize(el), 0);
    },

    renderValuations(d) {
      const row = (name, v) => `<tr><td>${esc(name)}</td><td class="het-n${numCls(v.pv_pay)}">${num(v.pv_pay)}</td><td class="het-n${numCls(v.pv_receive)}">${num(v.pv_receive)}</td><td class="het-n${numCls(v.npv)}">${num(v.npv)}</td><td class="het-n${numCls(v.net_accrued)}">${num(v.net_accrued)}</td><td class="het-n${numCls(v.clean)}"><b>${num(v.clean)}</b></td></tr>`;
      const a = d.valuations.actual, h = d.valuations.hypothetical;
      $h('het-r-val').innerHTML = `<div class="het-table-container"><table><thead><tr><th>Instrument (${esc(d.actual_terms.currency)})</th><th class="het-n">PV pay leg</th><th class="het-n">PV receive leg</th><th class="het-n">NPV (dirty)</th><th class="het-n">Net accrued</th><th class="het-n">Clean value</th></tr></thead><tbody>
        ${row(`Actual derivative (pay ${a.pay_leg})`, a)}${row(`Hypothetical derivative (pay ${h.pay_leg})`, h)}</tbody></table></div>
        <p class="het-note">Engine values at the reporting date ${day(d.reporting_date)}. Clean value = NPV − net accrued.</p>`;
    },

    renderSchedules(d) {
      const views = d.schedules;
      if (!views[het.view]) het.view = 'hedging_instrument';
      $h('het-sched-views').innerHTML = Object.entries(views).map(([k, v]) =>
        `<button type="button" data-view="${k}" class="${k === het.view ? 'het-active' : ''}">${esc(v.title)}</button>`).join('');
      $h('het-sched-views').querySelectorAll('button').forEach(b => b.addEventListener('click', () => {
        het.view = b.dataset.view; het.renderSchedules(het.lastResult);
      }));
      $h('het-sched-ccy').textContent = `Same views as the Excel workbook · ${d.actual_terms.currency}`;
      const v = views[het.view];
      const val = v.valuation;
      const fixedPays = v.fixed_side === 'pay';
      const card = (k, x, primary) => `<div class="het-card"${primary ? ' style="background:rgba(47,134,181,.06)"' : ''}><b>${k}</b><span class="${numCls(x).trim()}">${num(x)}</span></div>`;
      $h('het-sched-cards').innerHTML = card(`PV of ${fixedPays ? 'pay' : 'receive'} leg (fixed)`, fixedPays ? Math.abs(val.pv_pay) : Math.abs(val.pv_receive))
        + card(`PV of ${fixedPays ? 'receive' : 'pay'} leg (floating)`, fixedPays ? Math.abs(val.pv_receive) : Math.abs(val.pv_pay))
        + card('NPV — MTM', val.npv, true) + card('Accrued (net)', val.net_accrued) + card('Clean MTM', val.clean);
      const shock = val.shock ? ` × ${(1 + val.shock).toFixed(2)}` : '';
      const fSide = fixedPays ? 'Pay fixed side' : 'Receive fixed side';
      const gSide = fixedPays ? 'Receive floating side' : 'Pay floating side';
      const rows = v.rows.map(r => `<tr><td>${day(r.payment_date)}</td><td>${day(r.start)}</td><td>${day(r.end)}</td>
        <td class="het-n het-lb">${num(r.fixed.repay, 0)}</td><td class="het-n">${num(r.fixed.outstanding, 0)}</td><td class="het-n">${num(r.fixed.interest)}</td><td class="het-n">${r.zero === null ? '—' : r.zero.toFixed(3)}</td><td class="het-n">${r.df.toFixed(6)}</td><td class="het-n">${num(r.fixed.pv)}</td>
        <td class="het-lb2">${r.floating.reset === 'Compounded' ? 'Compounded' : day(r.floating.reset)}</td><td class="het-n">${r.floating.rate.toFixed(4)}</td><td class="het-n">${num(r.floating.outstanding, 0)}</td><td class="het-n">${num(r.floating.interest)}</td><td class="het-n">${num(r.floating.pv)}</td></tr>`).join('');
      $h('het-sched-table').innerHTML = `<thead><tr><th colspan="3" class="het-group">Dates</th><th colspan="6" class="het-group het-lb">${fSide}</th><th colspan="5" class="het-group het-lb2">${gSide}</th></tr>
        <tr><th>Payment</th><th>Start</th><th>End</th><th class="het-n het-lb">Principal repay</th><th class="het-n">Outstanding</th><th class="het-n">Interest</th><th class="het-n">Disc. rate %</th><th class="het-n">DF</th><th class="het-n">Disc. CF</th>
        <th class="het-lb2">Reset date</th><th class="het-n">Fwd rate %${shock}</th><th class="het-n">Outstanding</th><th class="het-n">Interest</th><th class="het-n">Disc. CF</th></tr></thead>
        <tbody>${rows}<tr class="het-total"><td colspan="8">Total (PV)</td><td class="het-n">${num(v.fixed_pv_total)}</td><td colspan="4" class="het-lb2"></td><td class="het-n">${num(v.floating_pv_total)}</td></tr></tbody>`;
      $h('het-resets').innerHTML = '<thead><tr><th>Reset date</th><th class="het-n">Index rate %</th></tr></thead><tbody>'
        + (d.reset_rates.length ? d.reset_rates.map(r => `<tr><td>${day(r.reset_date)}</td><td class="het-n">${r.rate_percent.toFixed(4)}</td></tr>`).join('')
          : `<tr><td colspan="2" class="het-muted">None${d.reset_rates_note ? ' (' + esc(d.reset_rates_note) + ')' : ''}</td></tr>`) + '</tbody>';
      $h('het-dfs').innerHTML = '<thead><tr><th>Date</th><th class="het-n">DF</th><th class="het-n">Zero rate %</th></tr></thead><tbody>'
        + d.discount_factors.map(r => `<tr><td>${day(r.date)}</td><td class="het-n">${r.df.toFixed(8)}</td><td class="het-n">${r.zero_percent === null ? '—' : r.zero_percent.toFixed(4)}</td></tr>`).join('') + '</tbody>';
    },
  };

  // Reads a JSON response; errors carry the server's message and issue list.
  async function json(r) {
    const text = await r.text();
    let data = null;
    try { data = JSON.parse(text); } catch {
      throw new Error(`server error ${r.status} ${r.statusText}`.trim() + ' (see the API server log)');
    }
    if (!r.ok) {
      const d = data?.detail;
      const err = new Error((d && typeof d === 'object' ? d.message : d) || `${r.status} ${r.statusText}`);
      if (d && Array.isArray(d.issues)) err.issues = d.issues;
      throw err;
    }
    return data;
  }

  window.OptimaHET = het;
})();
