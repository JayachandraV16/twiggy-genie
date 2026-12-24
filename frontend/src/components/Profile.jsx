import { useState } from 'react'
import { api } from '../api.js'
import ProfileFields, { fromUser, toBody } from './ProfileFields.jsx'

export default function Profile({ user, onSaved }) {
  const [profile, setProfile] = useState(fromUser(user))
  const [message, setMessage] = useState('')
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)

  async function save(event) {
    event.preventDefault()
    setError('')
    setMessage('')
    setBusy(true)
    try {
      onSaved(await api('PATCH', '/api/me', toBody(profile)))
      setMessage('Saved. Genie will use this from your next message.')
    } catch (e) {
      setError(e.message)
    } finally {
      setBusy(false)
    }
  }

  return (
    <main className="page">
      <form className="card profile" onSubmit={save}>
        <h2>Your profile</h2>
        <p className="muted">{user.email}. Diet and allergies are checked by the server on every dish, not only by Genie.</p>
        <ProfileFields value={profile} onChange={setProfile} />
        {error && <div className="alert" role="alert">{error}</div>}
        {message && <div className="ok" role="status">{message}</div>}
        <button className="primary" disabled={busy}>{busy ? 'Saving…' : 'Save'}</button>
      </form>
    </main>
  )
}
