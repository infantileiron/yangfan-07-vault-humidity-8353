export const roles = { analyst: '分析员', reviewer: '复核员', viewer: '观察员' };
export const stages = { queued: '排队中', running: '计算中', succeeded: '已完成', failed: '失败' };
export const decisions = { approve: '签发', hold: '暂缓' };
export const machineStatuses = { idle: '空闲可借', broken: '报修停借' };
export const loanStatuses = { pending: '待决', borrowed: '已借出', rejected: '未派机' };
export const planRowStatuses = {
  planned: '安排派机',
  waiting: '等待空闲机',
  ineffective: '开机难达标',
  compliant: '湿度达标',
};
export const auditActions = {
  dataset_imported: '导入数据',
  run_queued: '提交计算',
  run_succeeded: '完成计算',
  run_failed: '计算失败',
  review_approve: '签发交接',
  review_hold: '暂缓交接',
  machine_added: '登记除湿机',
  machine_broken: '报修除湿机',
  machine_fixed: '修复除湿机',
  plan_created: '生成派机计划',
  plan_rebuilt: '重排派机计划',
  loan_borrowed: '领机借出',
  loan_rejected: '领机未派机',
  repair_loan_kept: '报修保留借用',
};
