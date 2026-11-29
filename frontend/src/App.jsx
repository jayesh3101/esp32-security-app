import { useCallback, useEffect, useState } from 'react'
import Header from './components/Header.jsx'
import LiveStream from './components/LiveStream.jsx'
import Cameras from './components/Cameras.jsx'
import TelegramPanel from './components/TelegramPanel.jsx'
import EventFeed from './components/EventFeed.jsx'
import Login from './components/Login.jsx'
import { fetchEvents, fetchCameras, connectEventSocket, fetchMe, logout } from './api.js'

export default function App() {
  const [user, setUser] = useState(undefined) // undefined = still checking, null = logged out
  const [events, setEvents] = useState([])
  const [cameras, setCameras] = useState([])
  const [selectedId, setSelectedId] = useState(null)

  useEffect(() => {
    fetchMe().then(setUser).catch(() => setUser(null))
  }, [])

  const onApiError = useCallback((err) => {
    if (err.message === 'unauthorized') setUser(null) // session expired: back to the sign-in page
    else console.error(err)
  }, [])

  const reloadCameras = useCallback(
    () => fetchCameras().then(setCameras).catch(onApiError),
    [onApiError],
  )

  useEffect(() => {
    if (!user) return
    const reload = () => fetchEvents().then(setEvents).catch(onApiError)
    reload()
    reloadCameras()

    // Reload on every (re)connect and every 30 s, so alerts are never missed after a backend restart.
    const socket = connectEventSocket((event) => {
      setEvents((prev) => (prev.some((e) => e.id === event.id) ? prev : [event, ...prev]))
    }, reload)
    const eventTimer = setInterval(reload, 30000)
    const cameraTimer = setInterval(reloadCameras, 5000) // online / paired status
    return () => {
      socket.close()
      clearInterval(eventTimer)
      clearInterval(cameraTimer)
    }
  }, [user, onApiError, reloadCameras])

  // Keep a valid camera selected (first one by default; fall back if the selected one was removed).
  useEffect(() => {
    if (cameras.length && !cameras.some((c) => c.id === selectedId)) setSelectedId(cameras[0].id)
    if (!cameras.length && selectedId !== null) setSelectedId(null)
  }, [cameras, selectedId])

  async function handleLogout() {
    await logout()
    setEvents([])
    setCameras([])
    setSelectedId(null)
    setUser(null)
  }

  if (user === undefined) return <p>Loading...</p>
  if (user === null) return <Login onLoggedIn={setUser} />

  const selected = cameras.find((c) => c.id === selectedId) || null
  return (
    <>
      <Header lastEventTime={events[0]?.timestamp} username={user.username} onLogout={handleLogout} />
      <div className="dashboard">
        <div className="column">
          <LiveStream camera={selected} />
          <Cameras cameras={cameras} selectedId={selectedId} onSelect={setSelectedId} onChanged={reloadCameras} />
          <TelegramPanel />
        </div>
        <EventFeed events={events} />
      </div>
    </>
  )
}
