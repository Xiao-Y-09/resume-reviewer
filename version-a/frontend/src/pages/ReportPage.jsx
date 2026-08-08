import { useEffect, useState } from 'react'
import { Link, useParams } from 'react-router-dom'

import { fetchOverview } from '../api.js'

export default function ReportPage() {
  const { taskId } = useParams()
  const [rows, setRows] = useState([])
  const [error, setError] = useState('')
  const [loading, setLoading] = useState(true)

  useEffect(() => {
    fetchOverview(taskId)
      .then(setRows)
      .catch((err) => setError(err.message))
      .finally(() => setLoading(false))
  }, [taskId])

  return (
    <div className="space-y-4">
      <div className="flex items-baseline justify-between">
        <h2 className="text-lg font-semibold text-slate-900">适配度总览</h2>
        <Link to="/" className="text-sm text-slate-500 hover:text-slate-900">
          再分析一份
        </Link>
      </div>

      {error && (
        <p
          role="alert"
          className="rounded-md border border-red-200 bg-red-50 px-4 py-3 text-sm text-red-700"
        >
          {error}
        </p>
      )}

      <div className="overflow-x-auto rounded-lg border border-slate-200 bg-white">
        <table className="w-full text-left text-sm">
          <thead className="border-b border-slate-200 text-slate-500">
            <tr>
              <th className="px-6 py-3 font-medium">岗位</th>
              <th className="px-6 py-3 font-medium">总分</th>
              <th className="px-6 py-3 font-medium">硬性满足</th>
              <th className="px-6 py-3" />
            </tr>
          </thead>
          <tbody className="divide-y divide-slate-100">
            {rows.map((row) => (
              <tr key={row.jd_id} className="hover:bg-slate-50">
                <td className="px-6 py-4">
                  <span className="font-medium text-slate-900">{row.label ?? row.jd_id}</span>
                  <span className="ml-2 text-xs text-slate-400">{row.jd_id}</span>
                  {row.review_passed === false && (
                    <span className="ml-2 rounded bg-amber-100 px-1.5 py-0.5 text-xs text-amber-800">
                      建议未通过复核
                    </span>
                  )}
                </td>
                <td className="px-6 py-4 tabular-nums font-semibold text-slate-900">
                  {Number(row.total_score).toFixed(1)}
                </td>
                <td className="px-6 py-4 tabular-nums text-slate-700">
                  {row.hard_met} / {row.hard_total}
                </td>
                <td className="px-6 py-4 text-right">
                  <Link
                    to={`/report/${taskId}/jd/${row.jd_id}`}
                    className="font-medium text-slate-900 underline underline-offset-4 hover:text-slate-600"
                  >
                    查看
                  </Link>
                </td>
              </tr>
            ))}
            {rows.length === 0 && (
              <tr>
                <td colSpan={4} className="px-6 py-8 text-center text-slate-500">
                  {loading ? '读取中…' : '暂无报告'}
                </td>
              </tr>
            )}
          </tbody>
        </table>
      </div>
    </div>
  )
}
