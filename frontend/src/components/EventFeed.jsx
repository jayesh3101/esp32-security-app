import EventCard from './EventCard.jsx'

export default function EventFeed({ events }) {
  return (
    <section className="panel">
      <h2>Alerts</h2>
      <ul className="event-list">
        {events.map((event) => (
          <EventCard key={event.id} event={event} />
        ))}
        {events.length === 0 && <p>No alerts yet.</p>}
      </ul>
    </section>
  )
}
