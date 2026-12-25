import { useCallback, useEffect, useState } from 'react'
import { api } from '../api.js'
import { isFinished } from '../lib/format.js'
import Browse from './Browse.jsx'
import CartPanel from './CartPanel.jsx'
import Chat from './Chat.jsx'
import Checkout from './Checkout.jsx'
import OrderPanel from './OrderPanel.jsx'

const POLL_MS = 15000
const MODES = [['chat', 'Ask Genie'], ['browse', 'Browse and order yourself']]

// The order screen. Left: chat, browse or checkout. Right: the cart (you can edit it) and the order status.
// Genie and your own clicks use the same cart and the same server rules.
export default function Shop({ user, onLoggedOut }) {
  const [mode, setMode] = useState('chat')
  const [cart, setCart] = useState(null)
  const [order, setOrder] = useState(null) // null: no order yet
  const [cancelling, setCancelling] = useState(false)
  const [busy, setBusy] = useState(false)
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

  async function cartAction(request) {
    setBusy(true)
    setProblem('')
    try {
      setCart(await request())
    } catch (e) {
      if (e.status === 401) onLoggedOut()
      else setProblem(e.message)
      loadCart()
    } finally {
      setBusy(false)
    }
  }

  const addDish = (dishId) => cartAction(() => api('POST', '/api/cart/items', { dish_id: dishId, quantity: 1 }))
  const changeQuantity = (dishId, quantity) => cartAction(() => (
    quantity <= 0 ? api('DELETE', `/api/cart/items/${dishId}`) : api('PATCH', `/api/cart/items/${dishId}`, { quantity })))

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

  function placed() {
    loadCart()
    loadOrder()
    setMode('chat')
  }

  return (
    <main className="shop">
      <div className="left">
        {mode !== 'checkout' && (
          <div className="modes" role="tablist">
            {MODES.map(([id, label]) => (
              <button key={id} role="tab" aria-selected={mode === id} className={mode === id ? 'tab active' : 'tab'} onClick={() => setMode(id)}>{label}</button>
            ))}
          </div>
        )}
        {mode === 'chat' && <Chat onCartChange={loadCart} onOrderChange={loadOrder} onLoggedOut={onLoggedOut} />}
        {mode === 'browse' && <Browse cart={cart} onAdd={addDish} busy={busy} />}
        {mode === 'checkout' && <Checkout user={user} cart={cart} onPlaced={placed} onBack={() => setMode('browse')} />}
      </div>
      <aside>
        <CartPanel cart={cart} onChange={changeQuantity} busy={busy} onCheckout={mode === 'checkout' ? undefined : () => setMode('checkout')} />
        <OrderPanel order={order} onCancel={cancel} cancelling={cancelling} />
        {problem && <div className="alert" role="alert">{problem}</div>}
      </aside>
    </main>
  )
}
