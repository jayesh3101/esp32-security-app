const API_BASE = '/api'

async function failure(res, fallback) {
  const body = await res.json().catch(() => ({}))
  return new Error(body.detail || fallback)
}

export async function login(username, password) {
  const res = await fetch(`${API_BASE}/login`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ username, password }),
  })
  if (!res.ok) throw await failure(res, 'Login failed')
  return res.json()
}

export async function logout() {
  await fetch(`${API_BASE}/logout`, { method: 'POST' })
}

// Resolves to the user, or null when not logged in.
export async function fetchMe() {
  const res = await fetch(`${API_BASE}/me`)
  return res.ok ? res.json() : null
}

export async function fetchEvents(limit = 50) {
  const res = await fetch(`${API_BASE}/events?limit=${limit}`)
  if (!res.ok) throw new Error('Failed to fetch events')
  return res.json()
}

export function streamUrl() {
  return `${API_BASE}/stream`
}

export function connectEventSocket(onEvent) {
  const protocol = window.location.protocol === 'https:' ? 'wss' : 'ws'
  const socket = new WebSocket(`${protocol}://${window.location.host}/ws/events`)
  socket.onmessage = (message) => {
    onEvent(JSON.parse(message.data))
  }
  return socket
}
