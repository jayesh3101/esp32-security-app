export default function Header({ lastEventTime, username, onLogout }) {
  const lastAlertText = lastEventTime
    ? `Last alert: ${new Date(lastEventTime).toLocaleString()}`
    : 'No alerts yet'

  return (
    <header className="topbar">
      <h1>ESP32 Security Dashboard</h1>
      <span>{lastAlertText}</span>
      <span>
        {username} <button onClick={onLogout}>Sign out</button>
      </span>
    </header>
  )
}
