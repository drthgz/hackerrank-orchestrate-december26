# Measurement and allocation policy

The numeric pass receives one case bundle at a time. The original request supplies the objective, qualifying event, limit direction, threshold and remaining budget. The brief defines the outcome. A specific signed request can narrow those terms. No numeric function selects an answer by case ID or reads worked outputs.

## Evidence and settlement

1. Retain campaign ads and deliveries in this request's scopes through `as_of`. Ineligible deliveries remain visible for explaining an exclusion. Peer ads never enter the allocation pool.
2. Match the qualifying event and outcome stage by delivery ID. Remove operational dashboard exports that count repeat submissions or placeholders. Select the latest applicable report through the cutoff. For instance, `outcome-report_2200` reconciles 13 households and replaces the earlier signed count. `outcome-report_5211` includes repeated submissions and pending checks.
3. Select the latest matching secondary audit independently, including a published pending revision. For example, `secondary-report_2517` reopens the practice-organization audit. Earlier closed snapshots cannot clear that ad. Use the audit's own denominator and window, including failed attempts where the audit counts them.
4. Keep each selected record and reason in `selected_reports`. Store historical spend, qualifying outcomes, underlying audit counts, delivery IDs and statuses with the metrics. Retain candidate exclusions and active cap IDs for review. Cite both the delivery and its matching reports.

| State | Use |
| --- | --- |
| Confirmed | Published qualifying count or complete review, including a measured zero |
| Pending | Null result with an expected settlement date. Preserve the date even when it falls before the decision deadline. |
| Unavailable | Missing qualifying evidence, incompatible windows or zero denominator. A zero qualifying count remains visible even when cost per outcome is undefined. |
| Partial window | Explicitly incomplete measurement. Report covered counts and avoid using it for a full-period approval. |
| Projected | Signed plan or requested forecast. Keep historical observations separate. |

The published statuses are lowercase with underscores. A missing value is JSON null. The secondary check is null when unresolved. A fixed-denominator handoff can prove a pass even while the point estimate is pending.

## Formulas

Let `S` be observed delivery spend, `Q` the qualifying count, `V` the signed contribution per outcome and `I` a separate per-outcome incentive. If a contribution already reflects offer credits, do not deduct those credits again.

| Metric | Reported value | Unit | Divisible spend priority |
| --- | --- | --- | --- |
| `cost_per_outcome` | S / Q when Q is positive | USD | Higher Q / S |
| `max_confirmed_outcomes` | Q | count | Higher Q / S |
| `net_value` | Q × (V − I) − S | USD | Higher positive net / S |
| Secondary | 100 × reviewed numerator / reviewed denominator | percent | Inclusive request operator before display rounding |

Use decimal arithmetic for money and exact ratios for priority. Report ordinary rates and USD to two decimal places. Apply minimum confirmed-count rules when stated and check any separate requirement for zero live-mode misroutes. Only a settled zero triggers a conditional follow-up test.

For a valid repeated arm, sum spend, counts and reviewed numerators and denominators separately before division. Matching ad, scope, arm, window and assignment evidence are required. For example, the disjoint batches `delivery_536` and `delivery_537` combine to $880.16, 192 outcomes and 64/720 reviewed uninstalls. Unlinked or overlapping refills stay separate. A revised return count already removed from retained orders is never deducted twice.

A completed comparison reports both recorded arm IDs, qualifying outcomes, spend and secondary results. A CTA change alongside a copy change prevents a single-element claim. An explicitly requested benchmark has its own diagnostics. Outbound clicks and interaction counts use impressions, while engaged sessions use the reported landing-session denominator. Compare event, denominator, placement, audience, window length and coverage. An engagement benchmark cannot justify funding. Check qualifying goals separately before comparing final outcomes.

## Rollout and uncertainty

- Use the latest local ad limit with both publication and effective dates through the cutoff. Apply zero capacity as a hard stop. Convert a positive outcome capacity into a spend ceiling at the observed rate, rounding down to cents. This is an estimate. The worked positive-capacity example already has a tighter spend ceiling.
- Fund candidates with confirmed qualifying evidence and a passing secondary check. For the supplied divisible cases, fill in marginal priority order subject to remaining budget, aggregate scope cap, local ad cap and applicable shared clearance. Apply one current shared cap once across named ads. The worked Red Bull buy uses the ad ceiling in `ad-limit_05` and leaves the rest of that market available to a second ad.
- For indivisible blocks, compute `floor(quoted price × Q / S)` and choose at most one feasible booking. For full-price contribution reservations, multiply the projected count by `V − I`, then subtract the booking price. Defer all nonpositive choices. Use the settled historical secondary rate.
- For a signed fixed two-market menu, compare both standalones singly and together against the mutually exclusive bundle. Apply the combined projected numerator and denominator and any additional local limit. Keep per-market projections, aggregate check and historical values distinct.
- For a fixed cohort with unresolved reviews, bound the final rate using the known adverse count and the largest permitted additional count. The allowable additional errors equal the lesser of unresolved cases and the nonnegative difference between the allowed integer error count and known errors. A worst-case rule blocks spend whenever the upper bound fails. The final rate can remain uncertain.
- The unallocated balance always equals remaining request cash less rollout bookings. Price future tests separately.

## Proposed test costs and timing

Compare `estimated_cost_usd` with the post-rollout cash balance to compute `fits_budget`, headroom and shortfall. This comparison does not authorize a booking. Apply rollout caps to the rollout and check any separately stated test restrictions.

| Quoted terms | Estimate basis | Treatment of fees |
| --- | --- | --- |
| Both arms priced together | `quoted_total` | Use the signed total once. Leave the fee breakdown unspecified. |
| Media per arm and a setup price or waiver | `media_plus_setup` | Double the media price and add setup once. An explicit waiver counts as zero. |
| Media per arm only | `media_minimum` | Double the media price. Mark `fee_status` as `unquoted` and `setup_fee_usd` as null. |

At $25 per arm with $60 left, the $50 media minimum fits with $10 headroom for any additional charges. Overall `feasible` remains null until the fee is known. A known budget, inventory or deadline failure still sets `feasible` to false.

Check distinct eligible inventory and daily capacity per arm. For simultaneous arms, delivery days equal the ceiling of required sample divided by daily capacity. Add full delivery and review days to the day-zero start. Use an explicit test result deadline only. Select the largest feasible mutually exclusive slot, retaining rejected alternatives.

## Scope and checks

The baseline recognizes the supplied phrasing for signed quotes, test terms, handoffs, shared caps, fixed menus and bounded audits. It does not solve arbitrary overlapping budgets, infer unknown contribution terms, verify every visual cue or interpret arbitrary new contract prose. Human or model interpretation can supply cited placement exclusions. Overrides cannot import future reports or supersede a pending audit with a favorable historical rate. Proposed pools and monetary suggestions do not bypass the numeric checks. Review flagged evidence or unsupported language before submission. Numeric review alone cannot establish creative eligibility, assignment integrity beyond supplied records or causal generalization.

Run `python3 -m unittest discover -s code/tests -p 'test_metrics.py' -v` from the repository root. Independent fixtures test cutoff, ratios, pending and partial reviews, bounds, test feasibility, assignment, capacity, discrete quotes and benchmarks. A test-only regression compares every published sample allocation, unallocated balance and all 270 primary/secondary pairs across 37 requests. The 500 scored requests have no worked allocation key. Independent reconstruction of the numeric pass is separate from a full agent evaluation.
