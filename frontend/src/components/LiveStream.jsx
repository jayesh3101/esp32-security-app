import { streamUrl } from '../api.js'

export default function LiveStream() {
  return (
    <section className="panel">
      <h2>Live Feed</h2>
      <img className="stream-frame" src={streamUrl()} alt="ESP32-CAM live stream" />
    </section>
  )
}
