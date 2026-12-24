import { useState } from 'react'
import { api } from '../api.js'
import ProfileFields, { emptyProfile, toBody } from './ProfileFields.jsx'

export default function Auth({ onLoggedIn }) {
  const [mode, setMode] = useState('login')
  const [email, setEmail] = useState('')
  const [password, setPassword] = useState('')
  const [profile, setProfile] = useState(emptyProfile)
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)

  async function submit(event) {
    event.preventDefault()
    setError('')
    setBusy(true)
    try {
      const body = mode === 'login' ? { email, password } : { email, password, ...toBody(profile) }
      onLoggedIn(await api('POST', mode === 'login' ? '/api/auth/login' : '/api/auth/signup', body))
    } catch (e) {
      setError(e.message)
    } finally {
      setBusy(false)
    }
  }

  return (
    <div className="center">
      <form className="card auth" onSubmit={submit}>
        <div className="brand big"><span className="logo">T</span> Twiggy Genie</div>
        <p className="muted">Tell Genie what you feel like eating. It finds it, checks it is safe for you, and orders it after you say yes.</p>
        <div className="tabs">
          <button type="button" className={mode === 'login' ? 'tab active' : 'tab'} onClick={() => { setMode('login'); setError('') }}>Log in</button>
          <button type="button" className={mode === 'signup' ? 'tab active' : 'tab'} onClick={() => { setMode('signup'); setError('') }}>Sign up</button>
        </div>
        <label>Email
          <input type="email" required value={email} onChange={(e) => setEmail(e.target.value)} autoComplete="email" />
        </label>
        <label>Password {mode === 'signup' && <span className="muted">(8 characters or more)</span>}
          <input type="password" required minLength={mode === 'signup' ? 8 : undefined} value={password}
            onChange={(e) => setPassword(e.target.value)} autoComplete={mode === 'login' ? 'current-password' : 'new-password'} />
        </label>
        {mode === 'signup' && <ProfileFields value={profile} onChange={setProfile} />}
        {error && <div className="alert" role="alert">{error}</div>}
        <button className="primary" disabled={busy}>{busy ? 'Please wait…' : mode === 'login' ? 'Log in' : 'Create my account'}</button>
      </form>
    </div>
  )
}
