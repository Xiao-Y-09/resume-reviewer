import { useEffect, useState } from 'react'
import { Link, useParams } from 'react-router-dom'

import { fetchReport } from '../api.js'
import { VERDICT_LABELS } from '../constants.js'

function EvidenceList({ evidences }) {
  if (!evidences || evidences.length === 0) return null

  return (
    <details className="mt-2">
      <summary className="cursor-pointer text-xs text-slate-500 hover:text-slate-800">
        证据 {evidences.length} 条
      </summary>
      <ul className="mt-2 space-y-1.5">
        {evidences.map((evidence, index) => (
          <li
            key={`${evidence.ref}-${index}`}
            className="rounded border border-slate-200 bg-slate-50 px-3 py-2 text-xs text-slate-600"
          >
            <span className="mr-2 font-mono font-semibold text-slate-900">{evidence.ref}</span>
            {evidence.text}
          </li>
        ))}
      </ul>
    </details>
  )
}

function InvalidNote() {
  return (
    <span className="ml-2 rounded bg-slate-200 px-1.5 py-0.5 text-xs text-slate-600">
      证据生成失败
    </span>
  )
}

function VerdictBadge({ verdict }) {
  const good = verdict === 'good'
  return (
    <span
      className={`rounded px-2 py-0.5 text-xs font-medium ${
        good ? 'bg-emerald-100 text-emerald-800' : 'bg-amber-100 text-amber-900'
      }`}
    >
      {VERDICT_LABELS[verdict] ?? verdict}
    </span>
  )
}

export default function ReportDetail() {
  const { taskId, jdId } = useParams()
  const [report, setReport] = useState(null)
  const [error, setError] = useState('')

  useEffect(() => {
    fetchReport(taskId, jdId)
      .then(setReport)
      .catch((err) => setError(err.message))
  }, [taskId, jdId])

  if (error) {
    return (
      <p
        role="alert"
        className="rounded-md border border-red-200 bg-red-50 px-4 py-3 text-sm text-red-700"
      >
        {error}
      </p>
    )
  }

  if (!report) {
    return <p className="text-sm text-slate-500">读取中…</p>
  }

  const overall = report.overall ?? {}

  return (
    <div className="space-y-8">
      <div className="flex items-baseline justify-between">
        <div>
          <h2 className="text-lg font-semibold text-slate-900">
            {report.label ?? report.jd_id}
          </h2>
          <p className="mt-1 text-sm text-slate-500">
            总分 <span className="font-semibold text-slate-900">
              {Number(report.total_score).toFixed(1)}
            </span>
          </p>
        </div>
        <Link
          to={`/report/${taskId}`}
          className="text-sm text-slate-500 hover:text-slate-900"
        >
          返回总览
        </Link>
      </div>

      {report.review_passed === false && (
        <p className="rounded-md border border-amber-200 bg-amber-50 px-4 py-3 text-sm text-amber-900">
          部分建议未通过自动复核,以下内容可能引用不完整,请对照原文自行判断。
        </p>
      )}

      {/* ---------- overall ---------- */}
      <section className="rounded-lg border border-slate-200 bg-white p-6">
        <h3 className="text-base font-semibold text-slate-900">总体意见</h3>

        <p
          className={`mt-3 whitespace-pre-line text-sm leading-relaxed ${
            overall.evidence_invalid ? 'text-slate-400' : 'text-slate-700'
          }`}
        >
          {overall.summary || '（未生成）'}
          {overall.evidence_invalid && <InvalidNote />}
        </p>

        <EvidenceList evidences={overall.evidences} />

        {overall.add_suggestions?.length > 0 && (
          <div className="mt-5">
            <h4 className="text-sm font-semibold text-slate-900">建议新增</h4>
            <ul className="mt-2 space-y-3">
              {overall.add_suggestions.map((item, index) => (
                <li
                  key={`${item.req_id}-${index}`}
                  className="rounded-md border border-slate-200 p-3"
                >
                  <div className="flex items-center gap-2">
                    {item.req_id && (
                      <span className="rounded bg-slate-100 px-1.5 py-0.5 font-mono text-xs text-slate-700">
                        {item.req_id}
                      </span>
                    )}
                  </div>
                  <p className="mt-1.5 text-sm text-slate-700">{item.suggestion}</p>
                  <EvidenceList evidences={item.evidences} />
                </li>
              ))}
            </ul>
          </div>
        )}
      </section>

      {/* ---------- hard requirements ---------- */}
      <section className="rounded-lg border border-slate-200 bg-white">
        <h3 className="border-b border-slate-200 px-6 py-4 text-base font-semibold text-slate-900">
          硬性要求核对
        </h3>
        <ul className="divide-y divide-slate-100">
          {(report.hard_checklist ?? []).map((item) => (
            <li key={item.req_id} className="flex items-start gap-4 px-6 py-4">
              <span
                className={`mt-0.5 rounded px-2 py-0.5 text-xs font-medium ${
                  item.met ? 'bg-emerald-100 text-emerald-800' : 'bg-red-100 text-red-800'
                }`}
              >
                {item.met ? '满足' : '不满足'}
              </span>
              <div className="min-w-0">
                <p className="text-sm font-medium text-slate-900">
                  <span className="mr-2 font-mono text-xs text-slate-500">{item.req_id}</span>
                  {item.skill}
                </p>
                <p className="mt-1 break-words text-sm text-slate-600">{item.evidence}</p>
              </div>
            </li>
          ))}
          {(report.hard_checklist ?? []).length === 0 && (
            <li className="px-6 py-6 text-sm text-slate-500">该 JD 没有硬性要求</li>
          )}
        </ul>
      </section>

      {/* ---------- per bullet ---------- */}
      <section className="space-y-4">
        <h3 className="text-base font-semibold text-slate-900">逐条意见</h3>

        {(report.per_bullet ?? []).map((row) => (
          <article
            key={row.bullet_id}
            className="rounded-lg border border-slate-200 bg-white p-6"
          >
            <p className="text-sm text-slate-900">
              <span className="mr-2 font-mono text-xs text-slate-500">{row.bullet_id}</span>
              {row.bullet_text}
            </p>

            <ul className="mt-4 space-y-3">
              {row.related.map((related, index) => (
                <li
                  key={`${related.req_id}-${index}`}
                  className={`rounded-md border p-3 ${
                    related.evidence_invalid
                      ? 'border-slate-200 bg-slate-50'
                      : 'border-slate-200'
                  }`}
                >
                  <div className="flex items-center gap-2">
                    <span className="font-mono text-xs text-slate-500">{related.req_id}</span>
                    <VerdictBadge verdict={related.verdict} />
                    {related.evidence_invalid && <InvalidNote />}
                  </div>
                  <p
                    className={`mt-2 text-sm ${
                      related.evidence_invalid ? 'text-slate-400' : 'text-slate-700'
                    }`}
                  >
                    {related.suggestion || '（未生成建议）'}
                  </p>
                  <EvidenceList evidences={related.evidences} />
                </li>
              ))}
            </ul>
          </article>
        ))}

        {(report.per_bullet ?? []).length === 0 && (
          <p className="rounded-lg border border-slate-200 bg-white px-6 py-6 text-sm text-slate-500">
            暂无逐条意见
          </p>
        )}
      </section>
    </div>
  )
}
