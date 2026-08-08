import { useEffect, useRef, useState } from 'react'
import { useNavigate, useParams } from 'react-router-dom'

import { fetchTaskProgress } from '../api.js'
import { POLL_INTERVAL_S, STAGE_LABELS, STAGE_ORDER, TERMINAL_STAGES } from '../constants.js'

function StageBar({ stage }) {
  if (stage === 'failed') {
    return <span className="text-sm font-medium text-red-600">失败</span>
  }

  const reached = STAGE_ORDER.indexOf(stage)
  return (
    <div className="flex items-center gap-2">
      {STAGE_ORDER.map((name, index) => (
        <span
          key={name}
          title={STAGE_LABELS[name]}
          className={`h-1.5 w-8 rounded-full ${
            index <= reached ? 'bg-slate-900' : 'bg-slate-200'
          }`}
        />
      ))}
      <span className="ml-2 text-sm text-slate-600">{STAGE_LABELS[stage] ?? stage}</span>
    </div>
  )
}

export default function TaskPage() {
  const { taskId } = useParams()
  const navigate = useNavigate()
  const [rows, setRows] = useState([])
  const [error, setError] = useState('')
  const navigated = useRef(false)

  useEffect(() => {
    let cancelled = false

    async function poll() {
      try {
        const progress = await fetchTaskProgress(taskId)
        if (cancelled) return

        setRows(progress)
        setError('')

        const finished =
          progress.length > 0 &&
          progress.every((row) => TERMINAL_STAGES.includes(row.stage))

        if (finished && !navigated.current) {
          navigated.current = true
          navigate(`/report/${taskId}`)
        }
      } catch (err) {
        if (!cancelled) setError(err.message)
      }
    }

    poll()
    const timer = setInterval(poll, POLL_INTERVAL_S * 1000)
    return () => {
      cancelled = true
      clearInterval(timer)
    }
  }, [taskId, navigate])

  return (
    <div className="space-y-4">
      <div>
        <h2 className="text-lg font-semibold text-slate-900">分析进度</h2>
        <p className="mt-1 text-sm text-slate-500">
          每 {POLL_INTERVAL_S} 秒刷新一次,全部完成后自动跳转报告
        </p>
      </div>

      {error && (
        <p
          role="alert"
          className="rounded-md border border-red-200 bg-red-50 px-4 py-3 text-sm text-red-700"
        >
          {error}
        </p>
      )}

      <ul className="divide-y divide-slate-200 rounded-lg border border-slate-200 bg-white">
        {rows.map((row) => (
          <li key={row.jd_id} className="flex items-start justify-between gap-6 px-6 py-4">
            <div className="min-w-0">
              <p className="text-sm font-medium text-slate-900">{row.jd_id}</p>
              {row.error && (
                <p className="mt-1 break-words text-sm text-red-600">{row.error}</p>
              )}
            </div>
            <StageBar stage={row.stage} />
          </li>
        ))}
        {rows.length === 0 && !error && (
          <li className="px-6 py-8 text-center text-sm text-slate-500">读取中…</li>
        )}
      </ul>
    </div>
  )
}
