import { useState } from 'react'
import { useNavigate } from 'react-router-dom'

import { createTask } from '../api.js'

export default function UploadPage() {
  const navigate = useNavigate()
  const [resume, setResume] = useState(null)
  const [projects, setProjects] = useState(null)
  const [jdTexts, setJdTexts] = useState([''])
  const [error, setError] = useState('')
  const [submitting, setSubmitting] = useState(false)

  function updateJd(index, value) {
    setJdTexts((current) => current.map((text, i) => (i === index ? value : text)))
  }

  function addJd() {
    setJdTexts((current) => [...current, ''])
  }

  function removeJd(index) {
    setJdTexts((current) =>
      current.length === 1 ? current : current.filter((_, i) => i !== index),
    )
  }

  async function handleSubmit(event) {
    event.preventDefault()
    setError('')

    if (!resume) {
      setError('请先选择简历 PDF')
      return
    }
    const filled = jdTexts.map((text) => text.trim()).filter(Boolean)
    if (filled.length === 0) {
      setError('请至少填写一段 JD')
      return
    }

    const form = new FormData()
    form.append('resume', resume)
    filled.forEach((text) => form.append('jd_texts', text))
    if (projects) form.append('projects', projects)

    setSubmitting(true)
    try {
      const { task_id: taskId } = await createTask(form)
      navigate(`/task/${taskId}`)
    } catch (err) {
      // 422 detail comes straight from the server
      setError(err.message)
    } finally {
      setSubmitting(false)
    }
  }

  return (
    <form onSubmit={handleSubmit} className="space-y-6">
      <section className="rounded-lg border border-slate-200 bg-white p-6">
        <h2 className="text-base font-semibold text-slate-900">简历</h2>
        <p className="mt-1 text-sm text-slate-500">文字版 PDF(扫描件无法解析)</p>
        <input
          type="file"
          accept=".pdf,application/pdf"
          onChange={(e) => setResume(e.target.files?.[0] ?? null)}
          className="mt-3 block w-full text-sm text-slate-600 file:mr-4 file:rounded-md file:border-0 file:bg-slate-900 file:px-4 file:py-2 file:text-sm file:font-medium file:text-white hover:file:bg-slate-700"
        />
      </section>

      <section className="rounded-lg border border-slate-200 bg-white p-6">
        <div className="flex items-center justify-between">
          <div>
            <h2 className="text-base font-semibold text-slate-900">目标岗位 JD</h2>
            <p className="mt-1 text-sm text-slate-500">每段一个岗位,可添加多个</p>
          </div>
          <button
            type="button"
            onClick={addJd}
            className="rounded-md border border-slate-300 px-3 py-1.5 text-sm font-medium text-slate-700 hover:bg-slate-50"
          >
            + 添加 JD
          </button>
        </div>

        <div className="mt-4 space-y-4">
          {jdTexts.map((text, index) => (
            <div key={index} className="space-y-2">
              <div className="flex items-center justify-between">
                <span className="text-sm font-medium text-slate-600">JD {index + 1}</span>
                <button
                  type="button"
                  onClick={() => removeJd(index)}
                  disabled={jdTexts.length === 1}
                  className="text-sm text-slate-400 hover:text-red-600 disabled:cursor-not-allowed disabled:opacity-40"
                >
                  删除
                </button>
              </div>
              <textarea
                value={text}
                onChange={(e) => updateJd(index, e.target.value)}
                rows={6}
                placeholder="粘贴岗位描述全文…"
                className="w-full rounded-md border border-slate-300 p-3 text-sm outline-none focus:border-slate-900 focus:ring-1 focus:ring-slate-900"
              />
            </div>
          ))}
        </div>
      </section>

      <section className="rounded-lg border border-slate-200 bg-white p-6">
        <h2 className="text-base font-semibold text-slate-900">
          项目介绍 <span className="font-normal text-slate-400">(可选)</span>
        </h2>
        <p className="mt-1 text-sm text-slate-500">
          .txt / .md,用于挖掘简历上没写、但能补足空缺的项目
        </p>
        <input
          type="file"
          accept=".txt,.md"
          onChange={(e) => setProjects(e.target.files?.[0] ?? null)}
          className="mt-3 block w-full text-sm text-slate-600 file:mr-4 file:rounded-md file:border-0 file:bg-slate-100 file:px-4 file:py-2 file:text-sm file:font-medium file:text-slate-700 hover:file:bg-slate-200"
        />
      </section>

      {error && (
        <p
          role="alert"
          className="rounded-md border border-red-200 bg-red-50 px-4 py-3 text-sm text-red-700"
        >
          {error}
        </p>
      )}

      <button
        type="submit"
        disabled={submitting}
        className="w-full rounded-md bg-slate-900 px-4 py-3 text-sm font-semibold text-white hover:bg-slate-700 disabled:opacity-50"
      >
        {submitting ? '提交中…' : '开始分析'}
      </button>
    </form>
  )
}
