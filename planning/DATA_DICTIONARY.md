# Campaign evidence

The challenge data contains 500 scored requests, 37 disjoint worked requests, and 30 campaign briefs. Each request is a separate allocation decision. Join on its case ID before retrieving deliveries, then join on exact delivery IDs for historical reports. The request gives the allocation budget, cutoff, decision deadline, primary metric, and secondary limit.

## Files and keys

| File | Rows | Key or identifying fields | Contents |
| --- | ---: | --- | --- |
| `marketing_requests.csv` | 500 | `case_id` | `campaign_id`, `question`, `as_of`, `decision_deadline`, `budget_usd`, `objective`, `success_event`, `outcome_value_usd`, `incentive_cost_usd`, `secondary_metric`, `secondary_operator`, `secondary_limit_pct` |
| `sample_marketing_requests.csv` | 37 | `case_id` | The same fields as the scored requests |
| `sample_output.csv` | 37 | `case_id` | Worked plans for the samples |
| `output.csv` | 0 | `case_id` | The submission header from the published output contract |
| `campaign_briefs/*.md` | 30 | `Campaign ID` in each brief | Shared campaign goals, audience, outcome definition, budget and deadline |
| `case_scopes.sqlite` | 1,239 | `scope_id` | `case_id`, `country`, `region`, `audience`, `platform`, `channel`, `device`, `os`, `language`, `age_band`, `eligible`, `max_spend_usd` |
| `ads.sqlite` | 221 | `ad_id` | `campaign_id`, `ad_copy`, `cta`, `media_path`, `ad_source`, `brand` |
| `delivery_report.sqlite` | 2,155 | `delivery_id` | `scope_id`, `delivery_date`, `impressions`, `clicks`, `interactions`, `video_starts`, `spend_usd`, `ad_id` |
| `outcome_reports.sqlite` | 4,571 | `report_id` and unique `(delivery_id, event, reported_on)` | `delivery_id`, `event`, `stage`, `count`, `reported_on`, `settles_on`, `measurement_definition` |
| `secondary_reports.sqlite` | 2,193 | `report_id` and unique `(delivery_id, metric, reported_on)` | `delivery_id`, `metric`, `numerator`, `denominator`, `window_days`, `reported_on`, `settles_on` |
| `ad_limits.sqlite` | 792 | `limit_id`, history keyed by `(scope_id, ad_id)` | `scope_id`, `ad_id`, `max_spend_usd`, `remaining_capacity`, `effective_on`, `reported_on`, `reason` |
| `ab_tests.sqlite` | 210 | `(comparison_id, arm_id, delivery_id)` | `assignment_method`, `changed_element`, `held_fixed`, `reported_on` |
| `video_segment_metrics.sqlite` | 594 | `segment_report_id` | `delivery_id`, `segment_start_ms`, `segment_end_ms`, `playbacks_at_start`, `playbacks_at_end`, `cta_clicks`, `reported_on` |

```mermaid
erDiagram
    BRIEF ||--o{ REQUEST : campaign_id
    REQUEST o|--|{ SCOPE : case_id
    SCOPE ||--o{ DELIVERY : scope_id
    AD ||--o{ DELIVERY : ad_id
    DELIVERY ||--o{ OUTCOME : delivery_id
    DELIVERY ||--o{ SECONDARY : delivery_id
    DELIVERY ||--o{ VIDEO_SEGMENT : delivery_id
    DELIVERY ||--o{ ARM_ASSIGNMENT : delivery_id
    SCOPE ||--o{ AD_LIMIT : scope_id
    AD ||--o{ AD_LIMIT : ad_id
```

## Retrieval behavior

`load_requests(path)` preserves request strings and blank fields. `EvidenceStore(dataset_dir)` reads each named SQLite table with `mode=ro&immutable=1` and indexes the released rows for repeated access. `bundle(request, include_peer=False)` returns a fresh view of the brief, scopes, observed ads, deliveries, reports, limits, comparisons, and segments linked to that request.

- **Scope.** Client deliveries are restricted to matching case scopes and campaign ads. Eligible scopes number 726, including 646 with explicit spend caps. The bundle retains the 468 ineligible scopes and their visible evidence for explanation. There are 45 peer deliveries in 45 scopes with null `case_id`. Peer inclusion is explicit and uses the campaign ID of each peer ad. Peer scopes carry no eligibility or funding limits.
- **Cutoff.** Delivery dates and report publication dates must be on or before `as_of`. A placement limit also needs its effective date on or before `as_of`. The release contains 68 limits that were visible but future-effective at the cutoff and 116 that were unpublished. The audit records the IDs and exclusion reasons. The available rows and registry omit those values.
- **Snapshots.** The bundle retains every visible publication. Outcomes have 167 revised delivery-event keys, and secondary reports have 76 revised delivery-metric keys. The analyst selects the latest applicable report for the exact event or metric and its governing definition. Raw snapshots are alternative observations of the same delivery, so adding them inflates totals. A confirmed zero is numeric. A missing report is unavailable. A report with a null count and expected settlement date remains pending until confirmation is published. A confirmed update can publish after the expected date.
- **Delivery and tests.** There are 98 two-arm comparisons. Arm IDs repeat across tests, and 14 arms include a second delivery. Ten scope-ad pairs have distinct delivery IDs on the same date. Read assignment, deduplication, and outcome-definition evidence before pooling cohorts. When pooling is supported, combine spend and counts before dividing. Report a descriptive contrast when assignment or measurement prevents a causal claim.
- **Media.** The catalog includes eight client ads with no media. Six ads list multiple ordered files in newline-delimited `media_path` values. Segment ranges use milliseconds from the start of the original linked video. Engagement can identify a promising edit. Qualifying outcomes and the secondary limit govern adoption.
- **Caps and economics.** Scope spend caps apply across all funded variants in that scope. A visible zero ad cap blocks that variant in that placement. Read the request and visible limit reasons for signed contributions, per-arm prices, fees, delivery schedules, and local fulfillment limits. Structured request fields remain authoritative.

The `source_registry` maps case, campaign, scope, ad, delivery, report, limit, comparison, and segment IDs to the corresponding records. The brief is registered under its campaign ID with the dataset-relative path, decoded text, and SHA-256 of the original bytes. Each comparison ID maps to its list of visible arm rows. The `retrieval_audit` records the cutoff, filters, included and excluded counts, ineligible scope IDs, and excluded record IDs and reasons.

Focused views are available through `EvidenceStore.tool(name, arguments, request)`.

| Tool | Evidence |
| --- | --- |
| `get_brief` | Brief and its source ID |
| `get_scopes` | Client scope eligibility and visible cap history |
| `get_performance` | Client deliveries and cutoff-visible outcome and secondary snapshots |
| `get_comparisons` | Visible comparison assignments |
| `get_peer_evidence` | Same-campaign peer scopes, ads, deliveries, reports, and segment measurements |
| `get_creative_metadata` | Client ad copy, CTA, media paths, and linked segment measurements. Optional `ad_id` narrows the view. |

All views inherit the supplied request identity and cutoff. The creative metadata view supplies paths for a separate media inspection step.

## Worked checks

| Sample | What it verifies | Evidence |
| --- | --- | --- |
| `case_01` | A $6 Boston video misses the 10% uninstall ceiling at 12%. The $9 text passes at 4%. Seattle's pending text review cannot qualify it at cutoff. | `ab-test_01`, `ad-limit_01`, `secondary-report_04` |
| `case_06` | Pool $105 spend and 37 confirmed intended downloads for $2.84 per download. The individual markets each need a secondary check. | `outcome-report_172`, `outcome-report_190`, `secondary-report_95`, `secondary-report_105` |
| `case_16` | The $30 ad cap draws from London's $75 scope cap, leaving room for a $45 follow-on booking. | `ad-limit_05`, `scope_93` |
| `case_34` | The opening and pickup selector draw 0.71 and 5.28 CTA clicks per 100 opening playbacks, respectively. The selector's original window is 00:04–00:07.8. | `video-segment_443`, `video-segment_473` |
| `case_35` | The cheaper $3 route has a zero cap. The $5 route can take $50 from the $70 request, leaving $20 unallocated. | `ad-limit_07`, `ad-limit_08` |
| `case_636` and `case_637` | Two $25 experiment arms fit against $60 remaining after rollout and fall $20 short against $30. The experiment proposal leaves the rollout balance intact. | `ad-limit_69`, worked plans |

Run the retrieval tests from the repository root.

```bash
python3 -B -m unittest discover -s code/tests -p test_evidence.py -v
```
