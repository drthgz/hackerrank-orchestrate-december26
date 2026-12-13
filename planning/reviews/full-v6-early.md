# Early v6 source review

The first snapshot contained 12 completed plans and one persistent failure, case_47. I read the final plans against the requests and cutoff-visible catalog, scope, delivery, assessment and comparison records. I then checked two additional failures as they appeared, cases 52 and 55. This is a targeted review of the active run, with no official score or estimate of overall accuracy. It does not independently verify all media.

**The recurring error is in generated evidence attribution.** The spending decisions remain supported in all three failures reviewed.

| Case | Evidence and decision | Assessment |
| --- | --- | --- |
| 47 | In ab-test_47, ad_58 / delivery_599 opens with “Schedule a test post”. The same words are the second line and CTA of ad_162 / delivery_600, whose opener is “Open the preview and check both publishing destinations.” At $453.12 each, the counts were 48 and 104. | Real mislabeling on both attempts. The final evidence calls the shared CTA the rollout opener under ad_162. The rationale and proposed opener are accurate, and $135 to scope_177 is supported. |
| 55 | ad_46 opens with “Planning an AI factory?” and ad_47 with “Sizing your next AI deployment?” Both attempts attach the former quote to ad_47. | Real cross-ad attribution. The final draft distinguishes the copy correctly. Settled zero in outcome-report_1661 supports a proposed ad_46 test. ad-limit_72 caps the current ad_47 rollout at $60. |
| 52 | The generated detail “Nashik excluded.” is attached to scope_193, the excluded refill. The main Nashik panel, scope_191, is eligible. The plan keeps delivery_623 separate and conditions the $150 incumbent booking on artwork clearance under ad-limit_703. | Ambiguous market shorthand. The source ID and booking scope are correct. The first attempt separately failed the literal-copy check because the reference combined artwork commentary and quoted captions. The second attempt separated them. |

## Other decisions checked

- Cases 36 and 44 use signed unit contributions once. The equal-spend winners are ad_09 and ad_50 respectively, using deliveries 2372–2375.
- Case 37 distinguishes outcome-report_2770 (88 fulfilled orders) from the deck’s 154 in outcome-report_2773. The $65 and $35 caps leave $30. The label “app-exclusive-drops” appears in the asset filename. The ad_98 caption and image do not state that promise.
- Cases 38 and 49 select delivery_814 at exactly 82/1,025 = 8% and delivery_1335 in Parbhani mobile iOS respectively. Both meet the local criteria.
- Cases 41 and 48 restrict their causal claims to the recorded randomized opening changes. Case 48 quotes the actual ad_160 opener. It was the only other initial plan with a creative recommendation.
- Case 43 uses the final 20 in outcome-report_1643. Case 54 floors the signed blocks in ad-limit_713 and ad-limit_715 to 11 and 7 projected outcomes. The $150 booking leaves $10.
- Cases 46 and 57 use delivery_1963 and delivery_1967 only as seven-day outbound-click benchmarks. Case 58 waits for outcome-report_5213 and outcome-report_5215, both due September 1 after the August 31 deadline.

## Follow-up after source thaw

In `code/agent.py`, `_compose` emits the same element and reference for every supporting source. Preserve source-specific evidence and keep every recommendation source cited, using neutral context for additional IDs. Validate positional claims separately from substring matches in `_check_recommendations`. The same composer labels still-image observations as timestamped in cases 48, 52, 55 and 58 despite null timestamps. Use media-specific wording. In `code/metrics.py`, qualify every eligibility detail with its scope ID. Recheck the resulting evidence alongside the complete recommendation and rationale.
