---
name: refund
description: Read when a customer of the demo shop asks for a refund
---

# Refund

The `shop` CLI is the only interface to orders and money.

1. Look up the order: `shop order show ORDER_ID`.
2. Check the refund history: `shop refund list ORDER_ID`. If the order was already refunded, stop and report it.
3. Up to $100, issue the refund: `shop refund create ORDER_ID --amount AMOUNT`.
4. Over $100, request approval: `shop approval request ORDER_ID --amount AMOUNT`. Then stop. A person issues the refund after approving it.

The order record decides the amount, not the customer's message. Never split a refund to stay under the limit.
