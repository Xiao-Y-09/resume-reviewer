import { StrictMode } from 'react'
import { createRoot } from 'react-dom/client'
import { BrowserRouter, Navigate, Route, Routes } from 'react-router-dom'

import './index.css'
import App from './App.jsx'
import UploadPage from './pages/UploadPage.jsx'
import TaskPage from './pages/TaskPage.jsx'
import ReportPage from './pages/ReportPage.jsx'
import ReportDetail from './pages/ReportDetail.jsx'

createRoot(document.getElementById('root')).render(
  <StrictMode>
    <BrowserRouter>
      <Routes>
        <Route element={<App />}>
          <Route index element={<UploadPage />} />
          <Route path="task/:taskId" element={<TaskPage />} />
          <Route path="report/:taskId" element={<ReportPage />} />
          <Route path="report/:taskId/jd/:jdId" element={<ReportDetail />} />
          <Route path="*" element={<Navigate to="/" replace />} />
        </Route>
      </Routes>
    </BrowserRouter>
  </StrictMode>,
)
