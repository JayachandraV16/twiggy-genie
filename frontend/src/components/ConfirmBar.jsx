import { rupees } from '../lib/format.js'

// Shown while the server is waiting for the user's yes. The buttons only send the words "yes" or "no":
// the order is still placed by the server, after it has seen the preview and a plain yes.
export default function ConfirmBar({ preview, disabled, onAnswer }) {
  return (
    <div className="confirm" role="region" aria-label="Confirm your order">
      {preview ? (
        <>
          <div className="confirm-head">
            <strong>{preview.restaurant_name}</strong>
            <span>{rupees(preview.total)} · about {preview.eta_minutes} min</span>
          </div>
          <ul>{preview.items.map((it) => <li key={it.dish_id}>{it.quantity} × {it.name} <span className="muted">{rupees(it.line_total)}</span></li>)}</ul>
          {preview.requires_high_value_confirmation && (
            <div className="warn">This order is above ₹2,000, so Genie will ask you to confirm twice.</div>
          )}
        </>
      ) : <div>Genie is waiting for your confirmation.</div>}
      <div className="confirm-actions">
        <button className="primary" disabled={disabled} onClick={() => onAnswer('yes')}>Yes, place my order</button>
        <button disabled={disabled} onClick={() => onAnswer('no')}>No, cancel</button>
        <span className="muted">Want a change? Just type it.</span>
      </div>
    </div>
  )
}
