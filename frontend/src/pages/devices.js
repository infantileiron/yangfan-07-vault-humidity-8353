import { api } from '../api/workspace.js';
import { table } from '../components/common/table.js';
import { empty, heading } from '../components/common/heading.js';
import { loanStatuses, machineStatuses, planRowStatuses } from '../constants/enums.js';
import { bindForm, notice } from '../hooks/forms.js';
import { escapeHtml as e, shortId, timeText } from '../utils/format.js';

function token() {
  if (window.crypto?.randomUUID) return window.crypto.randomUUID();
  return 't-' + Date.now().toString(36) + '-' + Math.random().toString(36).slice(2, 10);
}

const planColumns = [
  { key: 'room', label: '库房' },
  { key: 'forecast_rh', label: '未开机预测（%）' },
  { key: 'excess_rh', label: '超湿（百分点）' },
  { key: 'drop_rh', label: '估计降幅（百分点）' },
  { key: 'expected_with_machine', label: '开机后预计（%）' },
  { key: 'status', label: '派机安排' },
  { key: 'machine_code', label: '安排机器' },
];

export async function devicesPage(profile, account) {
  const canEdit = account.role === 'analyst';
  const [machines, plans, loans, runs] = await Promise.all([
    api.machines(), api.plans(), api.loans(), api.runs(),
  ]);
  const succeededRuns = runs.filter(run => run.status === 'succeeded');
  const activePlan = plans.find(plan => plan.active) || null;

  const runOptions = succeededRuns.map(run =>
    `<option value="${run.id}">${e(run.label)} · 阈值 ${e(run.parameter)}</option>`).join('');
  const addMachineForm = canEdit ? `
    <form id="machine-form" class="stacked">
      <h2>登记移动除湿机</h2>
      <label>机器编号<input name="code" maxlength="40" placeholder="DM-03" required></label>
      <label>名称<input name="name" maxlength="120" placeholder="三号移动除湿机" required></label>
      <div class="form-error" data-error role="alert"></div><button type="submit">登记</button>
    </form>` : '';

  const planForm = canEdit ? `
    <form id="plan-form" class="stacked">
      <h2>生成派机计划</h2>
      <label>依据计算单（可留空用未开机预测）<select name="run_id">
        <option value="">未开机预测（最近未开机班均值）</option>${runOptions}</select></label>
      <p class="muted">按各房估计降幅与空闲机器，优先让开机后能降到湿度线下的超湿库房达标。</p>
      <div class="form-error" data-error role="alert"></div><button type="submit">生成/重排计划</button>
    </form>` : '';

  const machineTable = machines.length ? table([
    { key: 'code', label: '编号' }, { key: 'name', label: '名称' },
    { key: 'status', label: '状态' }, { key: 'note', label: '备注' }, { key: 'actions', label: '操作' },
  ], machines, (row, column) => {
    if (column.key === 'status') return e(machineStatuses[row.status] || row.status);
    if (column.key === 'note') return e(row.note);
    if (column.key === 'actions' && canEdit) {
      return row.status === 'idle'
        ? `<button type="button" class="quiet repair-btn" data-id="${e(row.id)}" data-kind="broken">报修停借</button>`
        : `<button type="button" class="quiet repair-btn" data-id="${e(row.id)}" data-kind="fixed">修复投用</button>`;
    }
    return e(row[column.key]);
  }) : empty('还没有除湿机台账', canEdit ? '在左侧登记可借用的移动除湿机。' : '等待分析员登记设备。');

  const planCell = (row, column, value) => {
    if (column.key === 'status') return e(planRowStatuses[value] || value);
    if (column.key === 'drop_rh' || column.key === 'expected_with_machine') return e(value);
    if (column.key === 'machine_code') return e(value || '—');
    if (column.key === 'excess_rh') return e(value);
    return e(value);
  };

  const loanByRoom = new Map(
    loans.filter(loan => loan.plan_id === activePlan?.id).map(loan => [loan.room, loan]),
  );

  const loanButton = (row) => {
    if (!canEdit || !activePlan || row.status !== 'planned' || !row.machine_code) return '';
    const existing = loanByRoom.get(row.room);
    if (existing) {
      return `<span class="muted">${e(loanStatuses[existing.status] || existing.status)}</span>`;
    }
    return `<button type="button" class="quiet loan-btn" data-room="${e(row.room)}"
      data-token="${e(token())}">提交领机申请</button>`;
  };

  const planTable = activePlan ? table(
    [...planColumns, { key: 'loan', label: '领机' }],
    activePlan.rows,
    (row, column) => column.key === 'loan' ? loanButton(row) : planCell(row, column, row[column.key]),
  ) : empty('还没有派机计划', canEdit ? '选择计算单或用未开机预测生成一份计划。' : '等待分析员生成计划。');

  const loanTable = loans.length ? table([
    { key: 'room', label: '库房' }, { key: 'status', label: '申请结果' },
    { key: 'dehumidifier_id', label: '机器' }, { key: 'applicant', label: '申请人' },
    { key: 'created_at', label: '时间' },
  ], loans, (row, column) => {
    if (column.key === 'status') return e(loanStatuses[row.status] || row.status);
    if (column.key === 'dehumidifier_id') return e(shortId(row.dehumidifier_id));
    if (column.key === 'created_at') return e(timeText(row.created_at));
    return e(row[column.key]);
  }) : '<p class="muted">暂无领机申请。</p>';

  return {
    html: heading(profile.labels.devices, '按未开机预测与同房配对降幅，把有限的移动除湿机借给开机后能达标的超湿库房') +
      `<div class="board"><aside class="side">${planForm}${addMachineForm}
        <h2>设备台账</h2>${machineTable}</aside>
      <section class="work">
        <div class="work-head"><h2>当前派机计划</h2>
          ${activePlan ? `<span class="muted">阈值 ${e(activePlan.threshold)}% · 空闲机 ${e(activePlan.free_machine_count)} 台 · ${e(timeText(activePlan.created_at))}</span>` : ''}</div>
        ${planTable}
        <details class="details"><summary>口径说明</summary><ul>
          <li>降幅来自同房「库内外湿度相近」的开机班与未开机班配对，每班最多参与一次，空白开机记录按未知处理。</li>
          <li>仅当降幅已知且开机后预计湿度低于阈值时才派机；机器不足时按达标余量优先，无法达标者不浪费机器。</li>
          <li>领机申请带幂等令牌，回执丢失重试不会重复占机；同一台机器同一时间只借给一间库房。</li>
          <li>报修后只重排空闲机器，已借出安排照旧，坏机停借。</li>
        </ul></details>
        <h3>领机记录</h3>${loanTable}
      </section></div>`,
    mount(root, refresh) {
      bindForm(root, 'machine-form', async data => {
        await api.addMachine({ code: data.get('code'), name: data.get('name') });
        notice('已登记除湿机。');
        refresh();
      });
      bindForm(root, 'plan-form', async data => {
        const runId = data.get('run_id');
        await api.createPlan(runId ? { run_id: runId } : {});
        notice('已生成最新派机计划。');
        refresh();
      });
      root.querySelectorAll('.repair-btn').forEach(button => {
        button.onclick = async () => {
          const kind = button.dataset.kind;
          const call = kind === 'broken' ? api.reportBroken : api.repairMachine;
          await call(button.dataset.id, { note: kind === 'broken' ? '现场报修' : '已修复' });
          notice(kind === 'broken' ? '已停借并重排空闲机。' : '已重新投用并重排。');
          refresh();
        };
      });
      root.querySelectorAll('.loan-btn').forEach(button => {
        button.onclick = async () => {
          const result = await api.applyLoan({
            plan_id: activePlan.id, room: button.dataset.room, client_token: button.dataset.token,
          });
          notice(result.created === false ? '回执已存在，未重复占机。' : '领机申请已处理。');
          refresh();
        };
      });
    },
  };
}
