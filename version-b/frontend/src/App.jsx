import { Link, Outlet } from 'react-router-dom'

export default function App() {
  return (
    <div className="min-h-screen bg-slate-50 text-slate-800">
      <header className="border-b border-slate-200 bg-white">
        <div className="mx-auto flex max-w-5xl items-baseline gap-3 px-6 py-4">
          <Link to="/" className="text-lg font-semibold tracking-tight text-slate-900">
            ResumeInsight
          </Link>
          <span className="text-sm text-slate-500">简历 × JD 适配分析</span>
        </div>
      </header>

      <main className="mx-auto max-w-5xl px-6 py-8">
        <Outlet />
      </main>
    </div>
  )
}
