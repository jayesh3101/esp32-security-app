import { cameraStreamUrl } from '../api.js'

export default function LiveStream({ camera }) {
  let body
  if (!camera) {
    body = <p className="hint">Add a camera to see its live feed here.</p>
  } else if (!camera.paired) {
    body = <p className="hint">This camera is not paired yet. Enter code <strong>{camera.pairing_code}</strong> on the camera's setup page.</p>
  } else if (!camera.online) {
    body = <p className="hint">{camera.name} is offline. Check that it has power and a Wi-Fi/hotspot connection.</p>
  } else {
    // key = camera id: switching cameras reconnects the stream
    body = <img key={camera.id} className="stream-frame" src={cameraStreamUrl(camera.id)} alt={`${camera.name} live`} />
  }
  return (
    <section className="panel">
      <h2>Live Feed{camera ? ` - ${camera.name}` : ''}</h2>
      {body}
    </section>
  )
}
