import { useEffect, useState } from 'react'
import { fetchConfig, login, register } from '../api.js'

export default function Login({ onLoggedIn }) {
  const [mode, setMode] = useState('signin') // 'signin' | 'signup'
  const [canRegister, setCanRegister] = useState(false)
  const [username, setUsername] = useState('')
  const [password, setPassword] = useState('')
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)

  useEffect(() => {
    fetchConfig().then((c) => setCanRegister(c.registration_open))
  }, [])

  async function submit(e) {
    e.preventDefault()
    setError('')
    setBusy(true)
    try {
      onLoggedIn(await (mode === 'signup' ? register : login)(username, password))
    } catch (err) {
      setError(err.message)
    } finally {
      setBusy(false)
    }
  }

  const signup = mode === 'signup'
  return (
    <form className="panel login" onSubmit={submit}>
      <h2>{signup ? 'Create account' : 'Sign in'}</h2>
      <input placeholder="Username" value={username} onChange={(e) => setUsername(e.target.value)} autoFocus autoCapitalize="none" />
      <input
        type="password"
        placeholder={signup ? 'Password (8+ characters)' : 'Password'}
        value={password}
        onChange={(e) => setPassword(e.target.value)}
      />
      <button type="submit" disabled={busy}>{signup ? 'Create account' : 'Sign in'}</button>
      {error && <p className="error">{error}</p>}
      {canRegister && (
        <button type="button" className="link" onClick={() => { setMode(signup ? 'signin' : 'signup'); setError('') }}>
          {signup ? 'Already have an account? Sign in' : 'New here? Create an account'}
        </button>
      )}
    </form>
  )
}
