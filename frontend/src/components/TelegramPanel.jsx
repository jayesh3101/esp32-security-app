import { useEffect, useState } from 'react'
import { disconnectTelegram, fetchTelegram, startTelegramLink } from '../api.js'

export default function TelegramPanel() {
  const [status, setStatus] = useState(null) // { available, linked }
  const [linkUrl, setLinkUrl] = useState('')
  const [error, setError] = useState('')

  const refresh = () => fetchTelegram().then(setStatus).catch(() => {})

  useEffect(() => {
    refresh()
  }, [])

  // While the user is in Telegram pressing Start, keep checking until the link shows up.
  useEffect(() => {
    if (!linkUrl) return
    const timer = setInterval(() => {
      fetchTelegram().then((s) => {
        setStatus(s)
        if (s.linked) setLinkUrl('')
      })
    }, 3000)
    return () => clearInterval(timer)
  }, [linkUrl])

  if (!status || !status.available) return null

  async function connect() {
    setError('')
    try {
      setLinkUrl((await startTelegramLink()).url)
    } catch (err) {
      setError(err.message)
    }
  }

  async function disconnect() {
    await disconnectTelegram()
    setLinkUrl('')
    refresh()
  }

  return (
    <section className="panel">
      <h2>Telegram alerts</h2>
      {status.linked ? (
        <>
          <p className="hint">Connected. Alerts from your cameras arrive in Telegram.</p>
          <button className="small danger" onClick={disconnect}>Disconnect</button>
        </>
      ) : linkUrl ? (
        <>
          <p className="hint">Open Telegram and press <strong>Start</strong>. This page updates by itself.</p>
          <a className="button" href={linkUrl} target="_blank" rel="noopener noreferrer">Open Telegram</a>
        </>
      ) : (
        <>
          <p className="hint">Get a photo message on Telegram when your camera sees something.</p>
          <button onClick={connect}>Connect Telegram</button>
        </>
      )}
      {error && <p className="error">{error}</p>}
    </section>
  )
}
