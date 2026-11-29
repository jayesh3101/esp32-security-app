import { useState } from 'react'
import { addCamera, newPairingCode, removeCamera } from '../api.js'

export default function Cameras({ cameras, selectedId, onSelect, onChanged }) {
  const [name, setName] = useState('')
  const [error, setError] = useState('')

  async function run(action) {
    setError('')
    try {
      await action()
      await onChanged()
    } catch (err) {
      setError(err.message)
    }
  }

  async function add(e) {
    e.preventDefault()
    if (!name.trim()) return
    await run(async () => {
      const cam = await addCamera(name.trim())
      setName('')
      onSelect(cam.id)
    })
  }

  return (
    <section className="panel">
      <h2>Cameras</h2>
      <ul className="camera-list">
        {cameras.map((cam) => (
          <li key={cam.id} className={cam.id === selectedId ? 'selected' : ''}>
            <button className="camera-pick" onClick={() => onSelect(cam.id)}>
              <span className={`dot ${cam.paired && cam.online ? 'on' : ''}`} />
              {cam.name}
              <small>{!cam.paired ? 'waiting to pair' : cam.online ? 'online' : 'offline'}</small>
            </button>
            {!cam.paired && cam.pairing_code && <span className="code" title="Enter this on the camera's setup page">{cam.pairing_code}</span>}
            {cam.id !== 'local' && (
              <>
                <button className="small" title="Disconnect the camera and show a new pairing code" onClick={() => run(() => newPairingCode(cam.id))}>
                  Re-pair
                </button>
                <button className="small danger" onClick={() => window.confirm(`Remove ${cam.name}?`) && run(() => removeCamera(cam.id))}>
                  Remove
                </button>
              </>
            )}
          </li>
        ))}
        {cameras.length === 0 && <p className="hint">No cameras yet. Add one below.</p>}
      </ul>
      <form className="add-camera" onSubmit={add}>
        <input placeholder="Camera name (e.g. Front gate)" value={name} onChange={(e) => setName(e.target.value)} maxLength={40} />
        <button type="submit">Add camera</button>
      </form>
      {error && <p className="error">{error}</p>}
    </section>
  )
}
