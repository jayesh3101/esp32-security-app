export default function EventCard({ event }) {
  return (
    <li className="event-card">
      {event.photo_url && <img src={event.photo_url} alt="Motion alert" />}
      <div className="meta">
        <strong>{event.caption || 'Motion detected'}</strong>
        <span className="time">
          {event.camera_id ? `${event.node_id} · ` : ''}
          {new Date(event.timestamp).toLocaleString()}
        </span>
      </div>
    </li>
  )
}
