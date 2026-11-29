import { escapeHtml as e } from '../utils/format.js';

function statusChip(value) {
  const kind = value === '可加派' ? 'approve' : value === '交领班判断' ? 'hold' : '';
  return `<span class="status ${kind ? 's-' + kind : ''}">${e(value)}</span>`;
}

function newKey() {
  return (crypto.randomUUID?.() ?? 'key-' + Date.now() + '-' + Math.random().toString(16).slice(2)).slice(0, 64);
}

export function additionsPanel(profile, run, account) {
  const parameter = profile.add_parameter;
  const plan = run.result.additions;
  const manual = plan.filter(item => item.add_status === '交领班判断').length;
  const eligible = plan.filter(item => item.add_status === '可加派');
  const rows = plan.map(item => `<tr>
    <td>${e(item.sample_id)}</td><td>${e(item.site)}</td>
    <td>${e(item.single_cases)} 条</td><td>${item.single_estimate == null ? '—' : e(item.single_estimate)}</td>
    <td>${e(item.double_cases)} 条</td><td>${item.double_estimate == null ? '—' : e(item.double_estimate)}</td>
    <td>${item.add_saving == null ? '—' : e(item.add_saving)}</td>
    <td>${statusChip(item.add_status)}</td></tr>`).join('');
  const editable = account.role === 'analyst';
  const form = editable ? `
    <div class="quota-form">
      <label>${e(parameter.label)}
        <input type="number" id="quota-input" min="${parameter.min}" max="${parameter.max}"
          step="${parameter.step}" value="${parameter.default}"></label>
      <button type="button" class="quiet" id="quota-save">保存共用额度</button>
      <span class="muted">同一班次两个作业组共用此额度，按双人停用预估扣减。</span>
    </div>
    <form id="addition-form" class="addition-form" data-key="${newKey()}">
      <label>作业组<input name="group_name" maxlength="60" placeholder="例如 一组" required></label>
      <label>本次加派点位<select name="samples" multiple size="${Math.min(Math.max(eligible.length, 3), 8)}">
        ${eligible.map(item => `<option value="${e(item.sample_id)}">${e(item.sample_id)} ${e(item.site)}
          · 省 ${e(item.add_saving)} 分 / 扣 ${e(item.add_cost)} 分</option>`).join('') || '<option disabled>没有可加派点位</option>'}
      </select></label>
      <p class="muted">保存时按共用额度余量重新挑选，使预计节省分钟数最多；同一额度下的重试不会重复扣工时，若另一组已先占用，会按剩余额度重算。</p>
      <div class="form-error" data-error role="alert"></div>
      <button type="submit" ${eligible.length ? '' : 'disabled'}>确认加派</button>
    </form>` : '<p class="muted">仅分析员可以设置额度并确认加派。</p>';
  return `<section class="additions" data-run="${e(run.id)}">
    <div class="work-head"><div><h2>机动人手加派</h2>
      <p class="muted">按实际到场人数拆成单人和双人两组完工记录，用派班前条件相近的案例分别估计停用时长；
      双人预估比单人预估少的分钟数即预计节省。任一组缺少可比案例时交领班判断。</p></div></div>
    <div class="metrics" id="addition-metrics"></div>
    ${form}
    <h3>加派判断</h3>
    <div class="table-scroll" tabindex="0"><table>
      <thead><tr><th>工单号</th><th>饮水点</th><th>单人可比</th><th>单人预估</th><th>双人可比</th>
        <th>双人预估</th><th>预计节省</th><th>加派判断</th></tr></thead>
      <tbody>${rows}</tbody></table></div>
    ${manual ? `<p class="muted">${manual} 处点位因任一组可比案例不足或双人并不更快而交领班判断，不参与自动加派。</p>` : ''}
    <div id="addition-confirmed"></div>
  </section>`;
}

export function additionMetrics(overview) {
  return [
    ['共用额度（分）', overview.quota],
    ['已扣工时（分）', overview.charged_minutes],
    ['余量（分）', overview.leftover_minutes],
    ['预计节省（分）', overview.confirmed_savings],
  ].map(([label, value]) =>
    `<div><dt>${e(label)}</dt><dd>${e(value)}</dd></div>`).join('');
}

export function confirmedBlock(overview) {
  if (!overview.confirmed.length) return '<p class="muted">还没有已确认的加派安排。</p>';
  const rows = overview.confirmed.map(item => `<tr>
    <td>${e(item.sample_id)}</td><td>${e(item.site)}</td><td>${e(item.group)}</td>
    <td>${e(item.single_estimate)} → ${e(item.double_estimate)}</td>
    <td>${e(item.cost)}</td><td>${e(item.saving)}</td></tr>`).join('');
  return `<h3>已确认的加派安排 · 预计节省 ${e(overview.confirmed_savings)} 分钟</h3>
    <div class="table-scroll" tabindex="0"><table><thead><tr><th>工单号</th><th>饮水点</th><th>作业组</th>
    <th>停用预估（单→双）</th><th>扣工时</th><th>预计节省</th></tr></thead><tbody>${rows}</tbody></table></div>`;
}

export function renderConfirmed(root, overview) {
  const metrics = root.querySelector('#addition-metrics');
  if (metrics) metrics.innerHTML = additionMetrics(overview);
  const block = root.querySelector('#addition-confirmed');
  if (block) block.innerHTML = confirmedBlock(overview);
  const quota = root.querySelector('#quota-input');
  if (quota && overview.quota) quota.value = overview.quota;
  const select = root.querySelector('#addition-form select[name=samples]');
  if (select) {
    const claimed = new Set(overview.confirmed.map(item => item.sample_id));
    for (const option of [...select.options]) {
      if (claimed.has(option.value)) option.remove();
    }
    const submit = root.querySelector('#addition-form button[type=submit]');
    if (submit) submit.disabled = select.options.length === 0;
  }
}
