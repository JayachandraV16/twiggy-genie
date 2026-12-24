import { useCallback, useEffect, useState } from 'react'
import { api } from '../api.js'
import { isFinished } from '../lib/format.js'
import CartPanel from './CartPanel.jsx'
import Chat from './Chat.jsx'
import OrderPanel from './OrderPanel.jsx'

const POLL_MS = 15000

// The order screen: the chat on the left, the live cart and the order status on the right.
export default function Shop({ onLoggedOut }) {
  const [cart, setCart] = useState(null)
  const [order, setOrder] = useState(null) // null: no order yet
  const [cancelling, setCancelling] = useState(false)
  const [problem, setProblem] = useState('')

  const loadCart = useCallback(() => api('GET', '/api/cart').then(setCart).catch(() => {}), [])
  // The server answers 400 "no order yet" for a new user: that means "none", not a failure.
  const loadOrder = useCallback(() => api('GET', '/api/orders/latest').then(setOrder).catch(() => {}), [])

  useEffect(() => { loadCart(); loadOrder() }, [loadCart, loadOrder])

  // Poll only while an order is still moving.
  const active = order && !isFinished(order.status)
  useEffect(() => {
    if (!active) return undefined
    const id = setInterval(loadOrder, POLL_MS)
    return () => clearInterval(id)
  }, [active, loadOrder])

  async function cancel() {
    setCancelling(true)
    setProblem('')
    try {
      await api('POST', `/api/orders/${order.order_id}/cancel`)
      await loadOrder()
    } catch (e) {
      setProblem(e.message)
      loadOrder()
    } finally {
      setCancelling(false)
    }
  }

  return (
    <main className="shop">
      <Chat onCartChange={loadCart} onOrderChange={loadOrder} onLoggedOut={onLoggedOut} />
      <aside>
        <CartPanel cart={cart} />
        <OrderPanel order={order} onCancel={cancel} cancelling={cancelling} />
        {problem && <div className="alert" role="alert">{problem}</div>}
      </aside>
    </main>
  )
}
