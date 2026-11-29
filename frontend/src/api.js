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

export async function register(username, password) {
  const res = await fetch(`${API_BASE}/register`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ username, password }),
  })
  if (!res.ok) throw await failure(res, 'Sign-up failed')
  return res.json()
}

export async function fetchConfig() {
  const res = await fetch(`${API_BASE}/config`)
  return res.ok ? res.json() : { registration_open: false }
}

async function cameraCall(path, method = 'GET', body) {
  const res = await fetch(`${API_BASE}/cameras${path}`, {
    method,
    headers: body ? { 'Content-Type': 'application/json' } : undefined,
    body: body ? JSON.stringify(body) : undefined,
  })
  if (res.status === 401) throw new Error('unauthorized')
  if (!res.ok) throw await failure(res, 'Camera request failed')
  return res.json()
}

export const fetchCameras = () => cameraCall('')
export const addCamera = (name) => cameraCall('', 'POST', { name })
export const newPairingCode = (id) => cameraCall(`/${id}/pairing`, 'POST')
export const removeCamera = (id) => cameraCall(`/${id}`, 'DELETE')

export async function fetchTelegram() {
  const res = await fetch(`${API_BASE}/telegram`)
  if (res.status === 401) throw new Error('unauthorized')
  return res.ok ? res.json() : { available: false, linked: false }
}

export async function startTelegramLink() {
  const res = await fetch(`${API_BASE}/telegram/link`, { method: 'POST' })
  if (!res.ok) throw await failure(res, 'Could not start Telegram link')
  return res.json()
}

export async function disconnectTelegram() {
  await fetch(`${API_BASE}/telegram`, { method: 'DELETE' })
}

export function cameraStreamUrl(id) {
  return id === 'local' ? `${API_BASE}/stream` : `${API_BASE}/cameras/${id}/stream`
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
  if (res.status === 401) throw new Error('unauthorized')
  if (!res.ok) throw new Error('Failed to fetch events')
  return res.json()
}

export function streamUrl() {
  return `${API_BASE}/stream`
}

// Live alerts. Reconnects by itself (e.g. after the backend restarts) and calls onOpen each time it
// (re)connects, so the caller can reload anything missed while it was disconnected.
export function connectEventSocket(onEvent, onOpen) {
  let socket
  let retryTimer
  let closed = false

  const connect = () => {
    const protocol = window.location.protocol === 'https:' ? 'wss' : 'ws'
    socket = new WebSocket(`${protocol}://${window.location.host}/ws/events`)
    socket.onopen = () => onOpen && onOpen()
    socket.onmessage = (message) => {
      onEvent(JSON.parse(message.data))
    }
    socket.onclose = () => {
      if (!closed) retryTimer = setTimeout(connect, 3000)
    }
  }
  connect()

  return {
    close() {
      closed = true
      clearTimeout(retryTimer)
      socket.close()
    },
  }
}
