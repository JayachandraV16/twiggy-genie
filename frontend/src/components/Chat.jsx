import { useCallback, useEffect, useRef, useState } from 'react'
import { ApiError, api, streamChat } from '../api.js'
import { CART_TOOLS, applyToLast, fromHistory, lastPreview, newAssistant } from '../lib/turn.js'
import ConfirmBar from './ConfirmBar.jsx'
import Message from './Message.jsx'

const IDEAS = ['Find a veg dish under ₹200', 'Something spicy and cheap', 'What can I order in 30 minutes?']
const MAX = 1000

export default function Chat({ onCartChange, onOrderChange, onLoggedOut }) {
  const [messages, setMessages] = useState([])
  const [input, setInput] = useState('')
  const [busy, setBusy] = useState(false)
  const [waiting, setWaiting] = useState(false) // the server is waiting for the user's yes
  const [notice, setNotice] = useState('')
  const [loaded, setLoaded] = useState(false)
  const end = useRef(null)
  const box = useRef(null)
  const loggedOut = useRef(onLoggedOut) // a ref, so a new function from the parent does not reload the history
  loggedOut.current = onLoggedOut

  const loadHistory = useCallback(async () => {
    const data = await api('GET', '/api/chat')
    setWaiting(data.waiting_for_confirmation)
    return data
  }, [])

  useEffect(() => {
    loadHistory()
      .then((data) => setMessages(fromHistory(data.messages)))
      .catch((e) => { if (e.status === 401) loggedOut.current(); else setNotice(e.message) })
      .finally(() => setLoaded(true))
  }, [loadHistory])

  useEffect(() => { end.current?.scrollIntoView({ block: 'end' }) }, [messages, waiting])

  async function send(text) {
    const message = text.trim()
    if (!message || busy || !loaded) return
    setNotice('')
    setInput('')
    setBusy(true)
    setMessages((m) => [...m, { role: 'user', text: message }, newAssistant()])
    const update = (kind, data) => setMessages((m) => applyToLast(m, kind, data))
    try {
      await streamChat(message, (kind, data) => {
        update(kind, data)
        if (kind === 'tool_result' && data.ok) {
          if (CART_TOOLS.has(data.name) || data.name === 'preview_order') onCartChange()
          if (data.name === 'place_order') onOrderChange()
        }
      })
    } catch (e) {
      if (e instanceof ApiError && e.status === 401) { loggedOut.current(); return }
      setNotice(e.message)
      // A refused message (limit, busy) never reached Genie: take the empty reply away.
      setMessages((m) => {
        const last = m[m.length - 1]
        return last && last.role === 'assistant' && last.parts.length === 0 && !last.error ? m.slice(0, -2) : m
      })
      if (!(e instanceof ApiError && e.status > 0)) setInput(message)
    } finally {
      setBusy(false)
      onCartChange()
      onOrderChange()
      loadHistory().catch(() => {})
      box.current?.focus()
    }
  }

  function keydown(event) {
    if (event.key === 'Enter' && !event.shiftKey) {
      event.preventDefault()
      send(input)
    }
  }

  async function reset() {
    if (busy || !window.confirm('Start a new conversation? Your cart and orders are kept.')) return
    try {
      await api('DELETE', '/api/chat')
      setMessages([])
      setWaiting(false)
      setNotice('')
    } catch (e) {
      setNotice(e.message)
    }
  }

  const showConfirm = waiting && !busy
  return (
    <section className="chat card" aria-label="Chat with Genie">
      <div className="chat-head">
        <strong>Genie</strong>
        <button className="link" onClick={reset} disabled={busy || messages.length === 0}>New conversation</button>
      </div>
      <div className="log" role="log" aria-live="polite">
        {loaded && messages.length === 0 && (
          <div className="welcome">
            <h2>What are you hungry for?</h2>
            <p className="muted">Genie searches, checks your diet and allergies, and shows you a preview. It only orders after you say yes.</p>
            <div className="ideas">{IDEAS.map((t) => <button key={t} onClick={() => send(t)} disabled={busy}>{t}</button>)}</div>
          </div>
        )}
        {messages.map((m, i) => <Message key={i} message={m} live={busy && i === messages.length - 1} />)}
        {showConfirm && <ConfirmBar preview={lastPreview(messages)} disabled={busy} onAnswer={send} />}
        <div ref={end} />
      </div>
      {notice && <div className="alert" role="alert">{notice}</div>}
      <div className="composer">
        <textarea ref={box} rows={1} value={input} maxLength={MAX} placeholder="Type what you want to eat…"
          onChange={(e) => setInput(e.target.value)} onKeyDown={keydown} disabled={busy || !loaded} aria-label="Message" />
        <button className="primary" onClick={() => send(input)} disabled={busy || !loaded || !input.trim()}>{busy ? '…' : 'Send'}</button>
      </div>
    </section>
  )
}
