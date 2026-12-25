import { STATUS_LABELS, STATUS_STEPS, isFinished } from '../lib/format.js'
import Summary from './Summary.jsx'

export default function OrderPanel({ order, onCancel, cancelling }) {
  if (!order) {
    return <section className="card side" aria-label="Your order"><h3>Your order</h3><p className="muted">No orders yet.</p></section>
  }
  const cancelled = order.status === 'CANCELLED'
  const at = STATUS_STEPS.indexOf(order.status)
  return (
    <section className="card side" aria-label="Your order">
      <h3>Your order</h3>
      <div className="order-id">{order.order_id}</div>
      {cancelled ? <div className="badge off">Cancelled</div> : (
        <ol className="steps">
          {STATUS_STEPS.map((s, i) => (
            <li key={s} className={i < at ? 'done' : i === at ? 'now' : ''}>{STATUS_LABELS[s]}</li>
          ))}
        </ol>
      )}
      {!isFinished(order.status) && <div className="muted">About {order.minutes_remaining} min left</div>}
      <details className="summary-toggle">
        <summary>Order summary</summary>
        <Summary items={order.items} price={order} total={order.total} notes={order} />
      </details>
      {order.can_cancel && <button onClick={onCancel} disabled={cancelling}>{cancelling ? 'Cancelling…' : 'Cancel this order'}</button>}
    </section>
  )
}
