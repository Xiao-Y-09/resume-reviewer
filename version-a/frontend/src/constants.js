// Presentation constants only. Every threshold, weight and verdict is decided
// by the backend and arrives inside the API JSON.

export const POLL_INTERVAL_S = 2

export const STAGE_LABELS = {
  queued: '排队中',
  parsing: '解析中',
  scoring: '打分中',
  advising: '生成建议中',
  done: '完成',
  failed: '失败',
}

export const STAGE_ORDER = ['queued', 'parsing', 'scoring', 'advising', 'done']

export const TERMINAL_STAGES = ['done', 'failed']

export const VERDICT_LABELS = {
  good: '匹配',
  bad: '待补强',
}
