import { useEffect, useState } from 'react'
import { api } from './api.js'
import Auth from './components/Auth.jsx'
import Profile from './components/Profile.jsx'
import Shop from './components/Shop.jsx'

export default function App() {
  const [user, setUser] = useState(undefined) // undefined: still checking. null: not logged in.
  const [page, setPage] = useState('chat')

  useEffect(() => {
    api('GET', '/api/me').then(setUser).catch(() => setUser(null))
  }, [])

  async function logout() {
    try {
      await api('POST', '/api/auth/logout')
    } finally {
      setUser(null)
      setPage('chat')
    }
  }

  if (user === undefined) return <div className="center muted">Loading…</div>
  if (user === null) return <Auth onLoggedIn={setUser} />

  return (
    <div className="app">
      <header className="topbar">
        <div className="brand"><span className="logo">T</span> Twiggy Genie</div>
        <nav>
          <button className={page === 'chat' ? 'tab active' : 'tab'} onClick={() => setPage('chat')}>Order</button>
          <button className={page === 'profile' ? 'tab active' : 'tab'} onClick={() => setPage('profile')}>Profile</button>
        </nav>
        <div className="who">
          <span className="muted">{user.name || user.email}</span>
          <button className="link" onClick={logout}>Log out</button>
        </div>
      </header>
      {page === 'chat'
        ? <Shop user={user} onLoggedOut={() => setUser(null)} />
        : <Profile user={user} onSaved={setUser} />}
    </div>
  )
}
