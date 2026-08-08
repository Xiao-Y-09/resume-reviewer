// Thin fetch layer. Server error text is surfaced verbatim so a 422 tells the
// user exactly which limit they broke.

async function request(url, options) {
  const response = await fetch(url, options)

  if (!response.ok) {
    let detail = `请求失败(HTTP ${response.status})`
    try {
      const body = await response.json()
      if (body && body.detail) {
        detail = typeof body.detail === 'string' ? body.detail : JSON.stringify(body.detail)
      }
    } catch {
      // non-JSON error body: keep the status-based message
    }
    const error = new Error(detail)
    error.status = response.status
    throw error
  }

  return response.json()
}

export function createTask(formData) {
  return request('/api/tasks', { method: 'POST', body: formData })
}

export function fetchTaskProgress(taskId) {
  return request(`/api/tasks/${encodeURIComponent(taskId)}`)
}

export function fetchOverview(taskId) {
  return request(`/api/reports/${encodeURIComponent(taskId)}`)
}

export function fetchReport(taskId, jdId) {
  return request(
    `/api/reports/${encodeURIComponent(taskId)}/jd/${encodeURIComponent(jdId)}`,
  )
}
