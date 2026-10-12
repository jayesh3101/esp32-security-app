const API_BASE = '/api'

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
