import { api } from '../api/workspace.js';
import { additionsPanel, renderConfirmed } from '../components/additions.js';
import { resultChart } from '../components/chart.js';
import { empty, exportButton, heading } from '../components/common/heading.js';
import { status } from '../components/common/status.js';
import { table } from '../components/common/table.js';
import { notice } from '../hooks/forms.js';
import { escapeHtml as e, shortId, timeText } from '../utils/format.js';

export async function resultsPage(profile, account, id) {
  const runs = await api.runs();
  const chosen = id || runs[0]?.id;
  if (!chosen) return { html: heading(profile.labels.results, profile.algorithm) +
    empty('还没有计算结果', '创建计算单，等待后台完成计算。', '<a href="#runs">回计算页面</a>') };
  const run = await api.run(chosen);
  const selector = runs.map(item => `<option value="${item.id}" ${item.id === run.id ? 'selected' : ''}>
      ${e(item.label)} · ${e(shortId(item.id))}</option>`).join('');
  const actions = run.result ? exportButton('/runs/' + run.id + '/csv', 'analysis.csv', '导出计算结果') : '';
  const intro = heading(profile.labels.results, profile.labels.action, actions) +
    `<div class="result-pick"><label>计算单<select id="choose-result">${selector}</select></label>
    ${status(run.status)}<span class="muted">${e(timeText(run.created_at))}</span></div>`;
  const mount = root => {
    root.querySelector('#choose-result').onchange = event => { location.hash = '#results/' + event.target.value; };
  };
  if (!run.result) {
    return {
      html: intro + (run.status === 'failed' ?
        empty('计算失败', run.error, '<a href="#runs">调整输入后重试</a>') :
        `<div class="empty"><h2>等待后台计算</h2><p>页面会自动更新当前计算状态。</p></div>`),
      mount,
      poll: ['queued', 'running'].includes(run.status),
    };
  }
  const result = run.result;
  const overview = result.additions ? await api.additions(run.id) : null;
  const addition = overview ? additionsPanel(profile, run, account) :
    '<p class="muted">此计算单没有加派预估。</p>';
  return {
    html: intro + `<div class="board results-board"><aside class="side">
      <h2>本次口径</h2><dl class="meta"><dt>${e(profile.parameter.label)}</dt><dd>${e(run.parameter)}</dd>
      <dt>数据版本</dt><dd><a href="#datasets/${run.dataset_id}">${shortId(run.dataset_id)}</a></dd>
      </dl><p class="muted">${e(profile.downstream)}</p>
      <a class="button" href="#handoff/${run.id}">查看签审</a>
      </aside><section class="work">
      <h2>${e(result.summary)}</h2>
      <dl class="metrics">${result.metrics.map(metric => `<div><dt>${e(metric.label)}</dt><dd>${e(metric.value)}</dd></div>`).join('')}</dl>
      ${resultChart(result.rows, profile.chart)}
      <h3>${e(profile.labels.action)}</h3>
      ${table(profile.result_columns, result.rows)}
      ${addition}
      <details class="details"><summary>计算说明</summary><ul>${result.notes.map(note => '<li>' + e(note) + '</li>').join('')}</ul></details>
      </section></div>`,
    mount(root, refresh) {
      root.querySelector('#choose-result').onchange = event => { location.hash = '#results/' + event.target.value; };
      if (!overview) return;
      renderConfirmed(root, overview);
      const quotaSave = root.querySelector('#quota-save');
      if (quotaSave) quotaSave.onclick = async () => {
        const minutes = Number(root.querySelector('#quota-input').value);
        quotaSave.disabled = true;
        try {
          renderConfirmed(root, await api.setQuota(run.id, minutes));
          resetKey(root);
          notice('已更新共用额度。');
        } catch (problem) {
          notice(problem.message, 'error');
        } finally {
          quotaSave.disabled = false;
        }
      };
      const form = root.querySelector('#addition-form');
      if (form) form.onsubmit = async event => {
        event.preventDefault();
        const button = form.querySelector('button[type=submit]');
        const error = form.querySelector('[data-error]');
        const samples = [...form.elements.samples.selectedOptions].map(option => option.value);
        if (!samples.length) { error.textContent = '请至少选择一个点位。'; return; }
        error.textContent = '';
        button.disabled = true;
        try {
          const saved = await api.confirmAdditions(run.id, {
            group_name: form.elements.group_name.value,
            idempotency_key: form.dataset.key,
            samples,
          });
          renderConfirmed(root, saved);
          const parts = [];
          if (saved.confirmed?.length) parts.push(`已确认 ${saved.confirmed.length} 处加派`);
          if (saved.already_claimed?.length) parts.push(`${saved.already_claimed.join('、')} 已被本班其他组占用`);
          if (saved.blocked?.length) parts.push(`${saved.blocked.join('、')} 因余量不足未排入`);
          if (saved.idempotent_replay) parts.push('该请求此前已确认，未重复扣工时');
          notice(parts.join('；') + '。');
          resetKey(root);
        } catch (problem) {
          error.textContent = problem.message;
        } finally {
          button.disabled = false;
        }
      };
    },
  };
}

function resetKey(root) {
  const form = root.querySelector('#addition-form');
  if (form) form.dataset.key = (crypto.randomUUID?.() ?? 'key-' + Date.now() + Math.random()).slice(0, 64);
}
