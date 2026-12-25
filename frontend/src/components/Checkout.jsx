import { useEffect, useState } from 'react'
import { api } from '../api.js'
import { DEFAULT_FORM, NOTE_LIMIT, canPlace, dietChoices, minutesLeft, placeBody, previewBody } from '../lib/checkout.js'
import Summary from './Summary.jsx'

// Place an order yourself. Two steps, like the server: preview (the server checks every rule and gives a confirmation
// that lasts 10 minutes), then a click on "Place order". Above Rs 2,000 you must tick a second box.
export default function Checkout({ user, cart, onPlaced, onBack }) {
  const [form, setForm] = useState(DEFAULT_FORM)
  const [preview, setPreview] = useState(null)
  const [second, setSecond] = useState(false)
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)
  const [now, setNow] = useState(Date.now())
  const set = (k, v) => { setForm((f) => ({ ...f, [k]: v })); setPreview(null); setSecond(false) } // a change needs a new preview

  useEffect(() => {
    if (!preview) return undefined
    const id = setInterval(() => setNow(Date.now()), 15000)
    return () => clearInterval(id)
  }, [preview])

  // The cart changed in another tab or in chat: the old preview is void.
  const version = cart?.version
  useEffect(() => { setPreview(null); setSecond(false) }, [version])

  async function review() {
    setBusy(true)
    setError('')
    try {
      setPreview(await api('POST', '/api/orders/preview', previewBody(form)))
      setNow(Date.now())
    } catch (e) {
      setError(e.message)
    } finally {
      setBusy(false)
    }
  }

  async function place() {
    setBusy(true)
    setError('')
    try {
      await api('POST', '/api/orders', placeBody(preview, second))
      onPlaced()
    } catch (e) {
      setError(e.message)
      setPreview(null)
    } finally {
      setBusy(false)
    }
  }

  const choices = dietChoices(user.diet)
  const empty = !cart || cart.items.length === 0
  return (
    <section className="card browse" aria-label="Checkout">
      <div className="chat-head">
        <button className="link" onClick={onBack}>← Keep shopping</button>
        <strong>Checkout</strong>
      </div>
      <div className="browse-body checkout">
        {empty && !preview ? <p>Your cart is empty.</p> : (
          <>
            <div className="muted">{cart?.restaurant_name}</div>
            <fieldset>
              <legend>Instructions for this order</legend>
              <label className="check"><input type="checkbox" checked={form.cutlery} onChange={(e) => set('cutlery', e.target.checked)} /> Include cutlery</label>
              <label>Note for the kitchen <span className="muted">(for example: less spicy)</span>
                <input maxLength={NOTE_LIMIT} value={form.food_note} onChange={(e) => set('food_note', e.target.value)} />
              </label>
              <label>Note for the rider <span className="muted">(for example: call on arrival)</span>
                <input maxLength={NOTE_LIMIT} value={form.delivery_note} onChange={(e) => set('delivery_note', e.target.value)} />
              </label>
              {choices.length > 0 && (
                <label>Stricter diet for this order only
                  <select value={form.diet} onChange={(e) => set('diet', e.target.value)}>
                    <option value="">No change</option>
                    {choices.map(([v, label]) => <option key={v} value={v}>{label}</option>)}
                  </select>
                </label>
              )}
            </fieldset>
            {!preview && <button className="primary" onClick={review} disabled={busy || empty}>{busy ? 'Checking…' : 'Review order'}</button>}
            {preview && (
              <div className="confirm" role="region" aria-label="Order summary">
                <div className="confirm-head"><strong>{preview.restaurant_name}</strong><span className="muted">about {preview.eta_minutes} min</span></div>
                <Summary items={preview.items} price={preview} total={preview.total} notes={preview} />
                <div className="muted small">Delivering to: {user.address || `your city (${user.city})`}. This preview is valid for {minutesLeft(preview.expires_at, now)} more minutes.</div>
                {preview.requires_high_value_confirmation && (
                  <label className="warn check"><input type="checkbox" checked={second} onChange={(e) => setSecond(e.target.checked)} />
                    This order is above ₹2,000. I confirm that I want to place it.</label>
                )}
                <div className="confirm-actions">
                  <button className="primary" onClick={place} disabled={busy || !canPlace(preview, second, now)}>
                    {busy ? 'Placing…' : minutesLeft(preview.expires_at, now) === 0 ? 'Expired: review again' : 'Place order'}
                  </button>
                  <button onClick={() => { setPreview(null); setSecond(false) }} disabled={busy}>Change something</button>
                </div>
              </div>
            )}
          </>
        )}
        {error && <div className="alert" role="alert">{error}</div>}
      </div>
    </section>
  )
}
