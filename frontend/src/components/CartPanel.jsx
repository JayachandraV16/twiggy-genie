import { rupees } from '../lib/format.js'

const MAX_QUANTITY = 20 // the same limit as the server

// The cart. With `onChange` the quantities can be edited. With `onCheckout` there is a button to go on.
export default function CartPanel({ cart, onChange, onCheckout, busy }) {
  const empty = !cart || cart.items.length === 0
  return (
    <section className="card side" aria-label="Your cart">
      <h3>Your cart</h3>
      {empty ? <p className="muted">Empty. Ask Genie, or browse and add dishes yourself.</p> : (
        <>
          <div className="muted">{cart.restaurant_name}</div>
          <ul className="lines">
            {cart.items.map((it) => (
              <li key={it.dish_id}>
                <span className="cart-name">{it.name}</span>
                {onChange ? (
                  <span className="stepper">
                    <button aria-label={`Fewer ${it.name}`} disabled={busy} onClick={() => onChange(it.dish_id, it.quantity - 1)}>−</button>
                    <span aria-live="polite">{it.quantity}</span>
                    <button aria-label={`More ${it.name}`} disabled={busy || it.quantity >= MAX_QUANTITY} onClick={() => onChange(it.dish_id, it.quantity + 1)}>+</button>
                    <button className="link" aria-label={`Remove ${it.name}`} disabled={busy} onClick={() => onChange(it.dish_id, 0)}>Remove</button>
                  </span>
                ) : <span>{it.quantity} ×</span>}
                <span>{rupees(it.line_total)}</span>
              </li>
            ))}
          </ul>
          <div className="total"><span>Dishes</span><strong>{rupees(cart.total)}</strong></div>
          {onCheckout && <button className="primary wide" disabled={busy} onClick={onCheckout}>Review and place order</button>}
        </>
      )}
    </section>
  )
}
