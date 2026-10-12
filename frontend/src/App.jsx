import { useEffect, useState } from 'react'
import Header from './components/Header.jsx'
import LiveStream from './components/LiveStream.jsx'
import EventFeed from './components/EventFeed.jsx'
import { fetchEvents, connectEventSocket } from './api.js'

export default function App() {
  const [events, setEvents] = useState([])

  useEffect(() => {
    fetchEvents().then(setEvents).catch(console.error)

    const socket = connectEventSocket((event) => {
      setEvents((prev) => [event, ...prev])
    })
    return () => socket.close()
  }, [])

  return (
    <>
      <Header lastEventTime={events[0]?.timestamp} />
      <div className="dashboard">
        <LiveStream />
        <EventFeed events={events} />
      </div>
    </>
  )
}
