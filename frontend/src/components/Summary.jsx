import { chargeRows, lineTotal, noteLines } from '../lib/checkout.js'
import { rupees } from '../lib/format.js'

// One order summary for the chat card, the checkout and the order panel:
// each dish with its price and quantity, then every charge, then the final amount, then the instructions.
export default function Summary({ items, price, notes, total }) {
  return (
    <div className="summary">
      <ul className="lines">
        {items.map((it, i) => (
          <li key={it.dish_id ?? i}>
            <span>{it.quantity} × {it.name} <span className="muted">@ {rupees(it.price)}</span></span>
            <span>{rupees(lineTotal(it))}</span>
          </li>
        ))}
      </ul>
      <ul className="lines charges">
        {chargeRows(price).map((r) => (
          <li key={r.label}><span>{r.label}</span><span>{r.value < 0 ? '−' + rupees(-r.value) : rupees(r.value)}</span></li>
        ))}
      </ul>
      <div className="total"><span>Total to pay</span><strong>{rupees(total)}</strong></div>
      {notes && <ul className="notes">{noteLines(notes).map((l) => <li key={l}>{l}</li>)}</ul>}
    </div>
  )
}
