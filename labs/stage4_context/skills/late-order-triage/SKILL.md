---
name: late-order-triage
description: Decide which late orders to deal with first, and what each customer is owed. Use when the user asks to triage, prioritise or sort out late orders. Not for late rates.
---
# Late order triage

1. Assign these tasks together, in one round:
   - delivery: "List the 5 most days late orders <in STATE, if the user named one>, with
     full order IDs and days late."
   - policy: "Give the severity levels by days late, the compensation for each level, and
     the first action and deadline for each level."
2. Answer with one table, most days late first:

   | Order ID | State | Days late | Severity | Customer is owed | First action |

   Write every order ID in full.
3. Under the table, state the compensation exclusions from policy. They can't be checked
   in this data, so say a person must check them.
4. Offer to draft an escalation for ONE order. Never call propose_escalation until the
   user has picked an order.
