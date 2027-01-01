---
name: state-health-check
description: A full review of ONE state - deliveries, problem categories, policy and revenue. Use when the user asks for a health check, review or overview of a state. Not for a single figure.
---
# State health check

1. If the user didn't name a state, ask which one and stop.
2. Assign these tasks together, in one round:
   - delivery: "For <STATE>: the late rate with counts, the 3 categories with the worst
     late rate, and whether it meets company late-rate policy. Also give the overall
     national late rate."
   - sales: "Total revenue, number of orders and average order value for <STATE>."
3. Answer in exactly this layout:

   **<STATE> health check**
   | Measure | <STATE> | National |
   |---|---|---|
   | Late rate | | |
   | Delivered orders | | |
   | Revenue (BRL) | | not compared |
   | Average order (BRL) | | not compared |

   **Worst categories:** name (late of delivered), three of them
   **Policy:** the verdict, without changing its meaning
   **Watch out for:** any small-number warning, or "Nothing"

Don't add recommendations.
