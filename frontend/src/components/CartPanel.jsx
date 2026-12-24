import { rupees } from '../lib/format.js'

export default function CartPanel({ cart }) {
  return (
    <section className="card side" aria-label="Your cart">
      <h3>Your cart</h3>
      {!cart || cart.items.length === 0 ? <p className="muted">Empty. Ask Genie to add something.</p> : (
        <>
          <div className="muted">{cart.restaurant_name}</div>
          <ul className="lines">
            {cart.items.map((it) => (
              <li key={it.dish_id}><span>{it.quantity} × {it.name}</span><span>{rupees(it.line_total)}</span></li>
            ))}
          </ul>
          <div className="total"><span>Total</span><strong>{rupees(cart.total)}</strong></div>
        </>
      )}
    </section>
  )
}
