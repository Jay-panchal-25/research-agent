const API_BASE = import.meta.env.VITE_API_BASE || ''

async function request(path, options = {}) {
  const res = await fetch(`${API_BASE}${path}`, {
    headers: {
      'Content-Type': 'application/json',
      ...(options.headers || {}),
    },
    ...options,
  })
  if (!res.ok) {
    const text = await res.text()
    let message = `Request failed (${res.status})`
    try {
      const json = JSON.parse(text)
      message = json.detail || json.message || message
    } catch {
      if (text) message = text
    }
    throw new Error(message)
  }
  return res.json()
}

export async function checkHealth() {
  return request('/health')
}

export async function sendChatMessage(sessionId, message) {
  return request('/api/chat', {
    method: 'POST',
    body: JSON.stringify({ session_id: sessionId, message }),
  })
}

export async function streamChatMessage(sessionId, message, onEvent) {
  const res = await fetch(`${API_BASE}/api/chat/stream`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ session_id: sessionId, message }),
  })
  if (!res.ok) {
    const text = await res.text()
    throw new Error(text || `Stream failed (${res.status})`)
  }
  if (!res.body) {
    throw new Error('Streaming is not supported by this browser')
  }

  const reader = res.body.getReader()
  const decoder = new TextDecoder()
  let buffer = ''

  while (true) {
    const { done, value } = await reader.read()
    if (done) break
    buffer += decoder.decode(value, { stream: true })
    const chunks = buffer.split('\n\n')
    buffer = chunks.pop() || ''

    for (const chunk of chunks) {
      for (const line of chunk.split('\n')) {
        if (!line.startsWith('data: ')) continue
        const payload = line.slice(6).trim()
        if (!payload) continue
        try {
          onEvent(JSON.parse(payload))
        } catch {
          // ignore malformed keepalive/partial chunks
        }
      }
    }
  }
}

export async function getJobStatus(jobId) {
  return request(`/api/chat/jobs/${encodeURIComponent(jobId)}`)
}

export async function listSessions() {
  return request('/api/chat/sessions')
}

export async function getSession(sessionId) {
  return request(`/api/chat/sessions/${encodeURIComponent(sessionId)}`)
}

export async function resetSession(sessionId) {
  return request(`/api/chat/sessions/${encodeURIComponent(sessionId)}/reset`, {
    method: 'POST',
  })
}

export async function deleteSession(sessionId) {
  return request(`/api/chat/sessions/${encodeURIComponent(sessionId)}`, {
    method: 'DELETE',
  })
}

export function getReportPdfUrl(reportId) {
  return `${API_BASE}/api/reports/${encodeURIComponent(reportId)}/pdf`
}
