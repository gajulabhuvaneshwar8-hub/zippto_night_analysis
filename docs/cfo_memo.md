# MEMO — Zippto Night Owl Decision

**To:** CFO & Leadership Team | **From:** Data Analytics | **Date:** 23 Dec 2026  
**Subject:** Keep Night Delivery With Conditions — End the Free-Delivery Waiver

## Decision

**Keep night delivery (00:00–04:00 IST) with conditions:**
1. **End the ₹25 free-delivery waiver immediately** in all 4 cities.
2. **Keep Bengaluru** (4 night stores; profitable at ₹25 fee).
3. **Keep Mumbai on watch** at ₹25 fee (about break-even, uncertain).
4. **Run a 4-week consolidation pilot in Hyderabad and Gurugram** (2 night stores per city, ₹25 fee). **Stop rule:** exit night delivery in either city if actual store-night profit stays below ₹0.

## Three Pieces of Evidence

1. **Nights lose ₹21.52/order today — driven by fixed store cost in low-volume cities.**  
   Across 56 nights (`29,343` orders; `16.89%` of volume), night delivery lost **₹−631,513** (Option A; Option B `₹−24.36`/order, Option C `₹−34.44`/order). Only **141 / 896 (15.74%)** store-nights earned profit `≥₹0`. Each city carries **₹515,200** in fixed store cost, crushing **Hyderabad (`₹−52.14`/order, `0.45%` profitable nights)** and **Gurugram (`₹−50.65`/order, `0.00%`)**, while **Bengaluru (`₹−1.77`/order, `43.75%`)** is nearly break-even even with half of orders waived.

2. **Free delivery destroys margin without growing the night customer base.**  
   Across all 42,000 assigned users (SRM `p = 0.3389`; OLS-adjusted for tenure, pre-GMV, and city unchanged), free delivery did **not** lift conversion (`21.53%` vs `21.18%`, `p = 0.377`) or cannibalise day orders (`p = 0.275`). It cut night pre-store margin by **₹−12.48/user (−30.96%, 95% CI [−₹14.18, −₹10.79])** and total (night+day) margin by **₹−7.47/user (`p = 0.0204`)**. Dropping the waiver (pooled **−6.94%** volume adjustment) cuts 8-week losses from **₹−631,513** to **₹−368,266** and makes **Bengaluru profitable (+₹64,199; +₹6.85/order)** and **Mumbai about break-even (+₹1,930; +₹0.23/order)**.

3. **Growth's "habit" lift is a novelty effect that faded to zero by Week 16.**  
   Order lift fell **−4.26 pp/week (`p = 0.0022`)**, from **+36.57%** (Week 9) to **+7.47%** (Week 15, NS) and **−0.03%** (Week 16, `p = 0.994`). At Weeks 15–16 steady state (`× 4`), 100% free delivery loses **₹672,204 more** per 8 weeks than 100% control (95% CI **[−₹779,208, −₹565,200]**) — worse than the conservative 8-week average (**₹−524,050**).

## Risks

Novelty vs long-run retention (8-week window only); consolidation assumes clean demand transfer across 2 stores without SLA loss; potential shared-rider interference (though delivery times matched: `12.51` vs `12.52 min`); higher night refund rate (`2.72%` vs `1.81%`, Option C worsens night CM to `₹−34.44`); Mumbai uncertainty (95% CI `−₹35,844` to `+₹25,605`).

## What Would Change This Decision

- **Stop** Hyderabad/Gurugram if actual store-night profit stays `< ₹0` after the 4-week 2-store pilot, or Mumbai if it slips sustainably negative at ₹25.
- **Expand/keep 4 stores** only if organic demand hits **~37+ orders/store-night at ₹25** (or night AOV rises ~₹100 toward day AOV ₹575).
- **Re-test fee waivers** only as capped first-order or high-MOV offers.
