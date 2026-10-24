import { useEffect, useState } from 'react'
import Header from './components/Header.jsx'
import LiveStream from './components/LiveStream.jsx'
import EventFeed from './components/EventFeed.jsx'
import Login from './components/Login.jsx'
import { fetchEvents, connectEventSocket, fetchMe, logout } from './api.js'

export default function App() {
  const [user, setUser] = useState(undefined) // undefined = still checking, null = logged out
  const [events, setEvents] = useState([])

  useEffect(() => {
    fetchMe().then(setUser).catch(() => setUser(null))
  }, [])

  useEffect(() => {
    if (!user) return
    fetchEvents().then(setEvents).catch(console.error)

    const socket = connectEventSocket((event) => {
      setEvents((prev) => [event, ...prev])
    })
    return () => socket.close()
  }, [user])

  async function handleLogout() {
    await logout()
    setEvents([])
    setUser(null)
  }

  if (user === undefined) return <p>Loading...</p>
  if (user === null) return <Login onLoggedIn={setUser} />

  return (
    <>
      <Header lastEventTime={events[0]?.timestamp} username={user.username} onLogout={handleLogout} />
      <div className="dashboard">
        <LiveStream />
        <EventFeed events={events} />
      </div>
    </>
  )
}
