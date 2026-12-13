"""Compute campaign evidence at the request cutoff. All inputs are data records."""
from __future__ import annotations

import re
from collections import defaultdict
from datetime import date
from decimal import Decimal


def decimal(value):
    return Decimal(str(value))


def number(value):
    """Only round for display. Keep ratios unrounded until after ranking/checks."""
    if value is None:
        return None
    return float(round(decimal(value), 2))


def _latest(rows, *dates):
    return max(rows, key=lambda row: tuple(row[k] for k in dates), default=None)


def _visible(rows, cutoff):
    return [r for r in rows if r['reported_on'] <= cutoff]


def _matches(rate_numerator, denominator, request):
    threshold = decimal(request['secondary_limit_pct']) * denominator
    if request['secondary_operator'] == '<=':
        return rate_numerator * 100 <= threshold
    if request['secondary_operator'] == '>=':
        return rate_numerator * 100 >= threshold
    raise ValueError('Only inclusive limits are supported')


def _select(delivery, reports, request, limit, override, registry):
    """An operational export is never the replacement for a qualification audit."""
    did = delivery['delivery_id']
    outcomes = [r for r in reports['outcomes'][did]
                if r['stage'] == 'outcome' and r['event'] == request['success_event']]
    audits = [r for r in reports['secondary'][did] if r['metric'] == request['secondary_metric']]
    reasons = []
    usable = []
    for row in outcomes:
        definition = (row.get('measurement_definition') or '').lower()
        if re.search(r'operational dashboard|includes repeated|dashboard placeholder', definition):
            reasons.append(f"{row['report_id']} is an operational export outside the qualifying definition.")
        else:
            usable.append(row)
    outcome = _latest(usable, 'reported_on')
    audit = _latest(audits, 'reported_on')
    if outcome:
        reasons.append(f"{outcome['report_id']} is the latest qualifying snapshot by {request['as_of']}.")
    if audit:
        reasons.append(f"{audit['report_id']} is the latest matching secondary review by the cutoff.")
    # Require the exact same delivery, metric and publication eligibility. Neither
    # a pending revision nor an explicit signed replacement can be rolled back.
    if override:
        sources = override.get('source_ids') or []
        oid = override.get('outcome_report_id')
        sid = override.get('secondary_report_id')
        alternate = next((r for r in usable if r['report_id'] == oid), None)
        if (alternate and oid in sources and all(s in registry for s in sources)
                and override.get('reason') and outcome['count'] is not None
                and 'signed' in (alternate.get('measurement_definition') or '').lower()
                and 'signed' not in (outcome.get('measurement_definition') or '').lower()):
            outcome = alternate
            reasons.append(f"{oid} has an applicable signed definition. {override['reason']}")
        if ((oid and (not outcome or oid != outcome['report_id'])) or
                (sid and (not audit or sid != audit['report_id']))):
            reasons.append("Ignored a conflict with the active report or cohort.")
    result = {'outcome': outcome, 'secondary': audit, 'limit': limit, 'reasons': reasons}
    if 'require zero live-mode misroutes' in request['question'].lower():
        result['routing_audit'] = _latest(
            [r for r in reports['secondary'][did] if r['metric'] == 'live_mode_misrouting_rate'],
            'reported_on')
    return result


def _status(rows, field):
    if any(not r for r in rows):
        return 'unavailable'
    if any(r[field] is None for r in rows):
        return 'pending' if all(r.get('settles_on') for r in rows if r[field] is None) else 'unavailable'
    if any(re.search(r'partial (?:window|export)|incomplete (?:day|window)|final day is incomplete',
                     r.get('measurement_definition') or '', re.I) for r in rows):
        return 'partial_window'
    return 'confirmed'


def _bounds(request, audit):
    """Compute decision bounds only for an explicit fixed-cohort handoff."""
    question = request['question']
    n = re.search(r'fixed (\d+)-checkout cohort:\s*(\d+) have been adjudicated', question, re.I)
    known = re.search(r'records (\d+) misroutes among the (\d+) adjudicated', question, re.I)
    if not (n and known and 'at most one misroute' in question and 'worst-case' in question
            and request['secondary_operator'] == '<=' and audit['status'] == 'pending'):
        return {}
    total, resolved = map(int, n.groups())
    errors, checked = map(int, known.groups())
    if not (0 <= errors <= resolved == checked < total == audit['denominator']):
        return {}
    worst = errors + total - resolved
    safe = _matches(worst, total, request)
    tolerated = int(decimal(request['secondary_limit_pct']) * total // 100) - errors
    return dict(best_case_pct=number(decimal(errors) * 100 / total),
                worst_case_pct=number(decimal(worst) * 100 / total),
                max_additional_misroutes=max(0, min(total - resolved, tolerated)),
                adjudicated=resolved, unresolved=total - resolved, known_misroutes=errors,
                authorized_by_bound=safe,
                meets_limit=True if safe else (None if _matches(errors, total, request) else False))


def _secondary(request, audits):
    status = _status(audits, 'numerator')
    den = sum(r['denominator'] for r in audits) if all(
        r and r['denominator'] is not None for r in audits) else None
    num = sum(r['numerator'] for r in audits) if status in ('confirmed', 'partial_window') else None
    windows = {r['window_days'] for r in audits if r}
    if den == 0 or len(windows) > 1:
        status = 'unavailable'
    result = dict(name=request['secondary_metric'], unit='percent', status=status,
                  numerator=num, denominator=den,
                  window_days=next(iter(windows)) if len(windows) == 1 else None,
                  value=number(decimal(num) * 100 / den) if num is not None and den and len(windows)==1 else None,
                  operator=request['secondary_operator'], limit=number(request['secondary_limit_pct']),
                  meets_limit=_matches(num, den, request) if status == 'confirmed' and den else None)
    if status == 'pending':
        result['settles_on'] = max(r['settles_on'] for r in audits if r.get('settles_on'))
        result.update(_bounds(request, result))
    return result


def _contribution(request, ad, limit):
    if request.get('outcome_value_usd') not in ('', None):
        return decimal(request['outcome_value_usd'])
    reason = (limit or {}).get('reason', '')
    signed = re.search(r'Contribution is \$([\d.]+) per qualifying', reason, re.I)
    if signed and 'signed' in reason.lower():
        return decimal(signed[1])
    # The request may state one amount for each product.
    terms = re.search(r'signed contribution terms published and effective on (\d{4}-\d\d-\d\d) ([^.]+(?:\.\d+[^.]*)*)',
                      request['question'], re.I)
    if terms and terms[1] <= request['as_of']:
        amount = re.search(r'\$(\d+(?:\.\d+)?) (?:per qualifying unit )?for ' + re.escape(ad) + r'\b', terms[2])
        if amount:
            return decimal(amount[1])
    return None


def _primary(request, ad, spend, outcomes, limit, booking):
    name = request['objective']
    status = _status(outcomes, 'count')
    n = sum(r['count'] for r in outcomes) if status in ('confirmed', 'partial_window') else None
    primary = dict(name=name, unit='count' if name == 'max_confirmed_outcomes' else 'USD',
                   status=status, value=None)
    details = {}
    if status == 'pending':
        primary['settles_on'] = max(r['settles_on'] for r in outcomes if r.get('settles_on'))
    if n is None:
        return primary, n, details, None
    booked_n, cost = n, spend
    if booking == 'whole':
        price = (limit or {}).get('max_spend_usd')
        text = (limit or {}).get('reason', '').lower()
        if spend <= 0 or not price or status != 'confirmed' or 'signed' not in text:
            primary['status'] = 'unavailable'
            return primary, n, details, None
        cost = decimal(price)
        booked_n = int(cost * n // spend)
        details.update(booking_usd=number(cost), projected_outcomes=booked_n)
        primary['status'] = 'projected'
    value = None
    if name == 'cost_per_outcome':
        value = spend / n if n else None
    elif name == 'net_value':
        contribution = _contribution(request, ad, limit)
        incentive = decimal(request.get('incentive_cost_usd') or 0)
        if contribution is not None:
            details.update(outcome_value_usd=number(contribution), incentive_cost_usd=number(incentive))
            value = booked_n * (contribution - incentive) - cost
    elif name == 'max_confirmed_outcomes':
        value = booked_n
    else:
        raise ValueError('Unsupported objective')
    if value is None:
        primary['status'] = 'unavailable'
    primary['value'] = number(value) if name != 'max_confirmed_outcomes' else value
    return primary, n, details, (value if name == 'net_value' else booked_n)


def _poolable(ids, assignments, selected):
    if len(ids) == 1:
        return True
    if any(d not in assignments for d in ids):
        return False
    rows = [assignments[d] for d in ids]
    if len({(r['comparison_id'], r['arm_id']) for r in rows}) != 1:
        return False
    reviews = [selected[d]['secondary'] for d in ids]
    if len({r['window_days'] for r in reviews if r}) > 1:
        return False
    method = ' '.join(r['assignment_method'] for r in rows).lower()
    if re.search(r'overlap|refill|unlinked|replenish|repeat shoppers', method):
        return False
    design = method + ' ' + ' '.join(r['held_fixed'] for r in rows).lower()
    return bool(re.search(r'disjoint|deduplicat|mutually exclusive assignment|randomized share', design))


def _rules(request):
    question = request['question']
    needed = re.search(r'at least (\d+) confirmed outcomes', question, re.I)
    shared = re.search(r'shared cap covers (ad_\d+) and (ad_\d+) together', question, re.I)
    caps = [(d, decimal(v)) for d,v in re.findall(
        r'shared cap published and effective on (\d{4}-\d\d-\d\d) (?:was|is) \$(\d+(?:\.\d+)?)',
        question, re.I) if d <= request['as_of']]
    booking = 'divisible'
    if 'cannot be prorated' in question:
        booking = 'portfolio'
    elif 'No partial blocks' in question or 'full-budget alternatives' in question:
        booking = 'whole'
    rules = dict(booking=booking, minimum_count=int(needed[1]) if needed else None)
    if shared:
        date, cap = max(caps) if caps else (None, 0)
        rules.update(shared_ads=list(shared.groups()), shared_cap_usd=number(cap), effective_on=date)
    return rules


def _candidate(request, scope, ad, lines, selected, rules, extra_exclusions):
    ids = [d['delivery_id'] for d in lines]
    limit = selected[ids[0]]['limit']
    sid, aid = scope['scope_id'], ad['ad_id']
    spend = sum(decimal(d['spend_usd']) for d in lines)
    outcomes = [selected[d]['outcome'] for d in ids]
    sec = _secondary(request, [selected[d]['secondary'] for d in ids])
    primary, count, extra, gain = _primary(request, aid, spend, outcomes, limit, rules['booking'])
    metric = dict(ad_variant_id=aid, scope={'scope_id':sid}, delivery_ids=ids, spend_usd=number(spend),
                  qualifying_outcomes=count, primary=primary, secondary=sec, **extra)
    cap = (limit or {}).get('max_spend_usd')
    capacity = (limit or {}).get('remaining_capacity')
    reasons = list(extra_exclusions)
    if 'routing_audit' in selected[ids[0]]:
        zero_rule = dict(request, secondary_metric='live_mode_misrouting_rate',
                         secondary_operator='<=', secondary_limit_pct='0')
        check = _secondary(zero_rule, [selected[d]['routing_audit'] for d in ids])
        metric['additional_audit'] = check
        if check['meets_limit'] is not True:
            reasons.append('Separate live-mode review does not establish zero misroutes')
    if not scope['eligible']:
        reasons.append('Ineligible scope')
    if scope.get('max_spend_usd') == 0:
        reasons.append('Scope cap is zero')
    if cap == 0 or capacity == 0:
        reasons.append('Ad has no remaining spend or fulfillment capacity')
    if capacity and count:
        # A capacity is in outcomes. Convert at the observed rate and floor cents.
        room = (spend * capacity * 100 // count) / 100
        cap = min(decimal(cap), room) if cap is not None else room
    if primary['status'] not in ('confirmed','projected'):
        reasons.append(f"Primary {primary['status']}")
    if sec['meets_limit'] is not True:
        reasons.append('Worst-case rate exceeds the limit' if sec.get('authorized_by_bound') is False
                       else 'Secondary limit failed' if sec['meets_limit'] is False else f"Secondary {sec['status']}")
    if count == 0:
        reasons.append('Zero qualifying outcomes')
    if rules['minimum_count'] and count is not None and count < rules['minimum_count']:
        reasons.append(f"Below {rules['minimum_count']} confirmed outcomes")
    if spend <= 0 or (gain is not None and gain <= 0):
        reasons.append('No positive return supported')
    source_ids = [request['case_id'], sid, aid] + ids
    for did in ids:
        for name in ['outcome', 'secondary', 'limit']:
            record = selected[did][name]
            if record:
                source_ids.append(record['limit_id' if name == 'limit' else 'report_id'])
        if selected[did].get('routing_audit'):
            source_ids.append(selected[did]['routing_audit']['report_id'])
    candidate = dict(ad_variant_id=aid, scope_id=sid, delivery_ids=ids, spend_usd=number(spend),
                     qualifying_outcomes=count, scope_max_spend_usd=scope.get('max_spend_usd'),
                     max_spend_usd=number(cap), remaining_capacity=capacity, primary_status=primary['status'],
                     secondary_status=sec['status'], meets_limit=sec['meets_limit'],
                     efficiency=float(decimal(gain) / spend) if gain is not None and spend > 0 else None,
                     gain=number(gain), source_ids=list(dict.fromkeys(source_ids)),
                     exclusion_reasons=reasons, **extra)
    return metric, candidate


def _describe_metric(metric, *, eligible):
    s, p = metric['secondary'], metric['primary']
    ids = '+'.join(metric['delivery_ids'])
    value = p['status'] if p['value'] is None else f"{p['value']} {p['unit']}"
    outcomes = metric['qualifying_outcomes']
    if outcomes is None:
        n = f"{'qualifying' if eligible else 'reported'} count {p['status']}"
    else:
        n = f"{outcomes} qualifying" if eligible else f"{outcomes} reported outcomes within this delivery only"
    check = ('pass' if s['meets_limit'] else 'fail') if s['meets_limit'] is not None else 'unresolved'
    review = f"{s['numerator']}/{s['denominator']} = {s['value']}%" if s['value'] is not None else s['status']
    if 'worst_case_pct' in s:
        review += f", range {s['best_case_pct']}–{s['worst_case_pct']}%"
    return (f"{metric['ad_variant_id']} ({ids}) spent ${metric['spend_usd']} for {n}, "
            f"{p['name']} {value}. {s['name']} {review} ({check} against {s['operator']} {s['limit']}%).")


def _comparisons(assignments, by_delivery, ads, scopes, segments, references):
    tests = defaultdict(lambda: defaultdict(list))
    for did, row in assignments.items():
        if did in by_delivery:
            tests[row['comparison_id']][row['arm_id']].append(row)
    completed = []
    for cid, groups in tests.items():
        arms = sorted(groups)
        if len(arms) < 2:
            continue
        varied = [groups[arms[1]][0]['changed_element']]
        fixed = [groups[arms[1]][0]['held_fixed']]
        findings = []
        tested_ads = []
        tested_metrics = []
        for arm in arms:
            rows = groups[arm]
            ids = [r['delivery_id'] for r in rows]
            unique = {tuple(by_delivery[did]['delivery_ids']): by_delivery[did] for did in ids}
            results = list(unique.values())
            tested_metrics.append(results)
            tested_ads.append(ads[results[0]['ad_variant_id']])
            # A separate refill can report the target event without establishing
            # eligible, distinct subjects for the original assignment.
            descriptions = []
            for metric in results:
                scope = scopes[metric['scope']['scope_id']]
                refill = any(re.match(r'refill\b', assignments[did]['assignment_method'], re.I)
                             for did in metric['delivery_ids'])
                descriptions.append(_describe_metric(metric, eligible=scope['eligible'] and not refill))
            findings.append(f"{arm} " + ' '.join(descriptions))
            if 'playback window' in varied[0]:
                for did in ids:
                    for segment in segments[did]:
                        references.append(dict(source_id=segment['segment_report_id'],
                            detail=(f"{did} recorded playback {segment['segment_start_ms']}–"
                                    f"{segment['segment_end_ms']} ms from the original start.")))
                    if segments[did]:
                        start = min(s['segment_start_ms'] for s in segments[did])
                        end = max(s['segment_end_ms'] for s in segments[did])
                        findings.append(f"{did} recorded playback bounds {start}–{end} ms.")
            if len(results) > 1:
                findings.append(f"Keep these deliveries separate. {rows[-1]['assignment_method']}")
        if len(tested_ads) == 2:
            changes = []
            for field, label in [('cta','CTA'),('ad_copy','copy'),('media_path','asset')]:
                if tested_ads[0].get(field) != tested_ads[1].get(field):
                    changes.append(label)
            varied += changes
            multi_cohort = any(len(items) != 1 for items in tested_metrics)
            if 'language' in varied[0].lower():
                languages = {scopes[m['scope']['scope_id']].get('language')
                             for items in tested_metrics for m in items}
                if len(languages) == 1 and None not in languages:
                    fixed.append(f"Audience language setting {next(iter(languages))}")
            if multi_cohort:
                findings.append('Assignment differences prevent attributing the combined outcome to the edit.')
            elif len(changes) > 1:
                findings.append('Multiple elements changed. The result compares the full ads.')
            elif 'changed the presentation' in varied[0]:
                findings.append('The result compares the two presentations as delivered.')
            elif any(items[0]['primary']['status'] != 'confirmed' for items in tested_metrics):
                findings.append('Wait for both qualifying reports before crediting the edit.')
            elif changes == ['copy']:
                findings.append('The comparison isolates the copy change within this tested audience.')
        completed.append(dict(comparison_id=cid, status='analyzed', arms=arms, varied=varied,
                              held_fixed=fixed, finding=' '.join(findings)))
    return completed


def _references(request, scopes, lines, selected, tests, rules):
    detail = {request['case_id']: (f"${request['budget_usd']} available at {request['as_of']}, "
                  f"{request['objective']} with {request['secondary_metric']} "
                  f"{request['secondary_operator']} {request['secondary_limit_pct']}%.")}
    if rules.get('shared_ads'):
        detail[request['case_id']] += (f" Shared cap ${rules['shared_cap_usd']} on "
                                       f"{', '.join(rules['shared_ads'])} effective {rules['effective_on']}.")
    for line in lines:
        did, sid, ad = line['delivery_id'], line['scope_id'], line['ad_id']
        scope = scopes[sid]
        if not scope['eligible'] and did not in tests:
            continue
        cap = scope.get('max_spend_usd')
        limit = f" within a ${cap} cap" if cap is not None else ''
        market = scope.get('region') or scope.get('country')
        status = 'eligible' if scope['eligible'] else 'ineligible'
        detail[sid] = f"{sid} in {market} is {status}{limit}."
        detail[did] = f"{ad} in {sid} spent ${line['spend_usd']} on {line['delivery_date']}."
        reports = selected[did]
        out, sec, rule = reports['outcome'], reports['secondary'], reports['limit']
        if out:
            result = out['count'] if out['count'] is not None else f"pending to {out.get('settles_on')}"
            detail[out['report_id']] = f"{did} {out['event']} {result}, reported {out['reported_on']}."
        if sec:
            result = (f"{sec['numerator']}/{sec['denominator']}" if sec['numerator'] is not None
                      else f"pending to {sec.get('settles_on')}")
            detail[sec['report_id']] = f"{did} {sec['metric']} {result} over {sec['window_days']} days."
        if reports.get('routing_audit'):
            route = reports['routing_audit']
            detail[route['report_id']] = (f"{did} separate live-mode review covered {route['denominator']} "
                                          f"checkouts with {route['numerator']} misroutes.")
        if rule:
            limits = []
            if rule.get('max_spend_usd') is not None:
                limits.append(f"${rule['max_spend_usd']} ceiling")
            if rule.get('remaining_capacity') is not None:
                limits.append(f"{rule['remaining_capacity']} capacity")
            detail[rule['limit_id']] = f"{sid} {ad} {', '.join(limits)} effective {rule['effective_on']}."
    for row in tests.values():
        detail[row['comparison_id']] = "Arm assignment, reported comparison design and held conditions."
    return [dict(source_id=k, detail=v) for k,v in detail.items()]


def _engagement(line, reports, references):
    """Reconstruct only engagement definitions explicitly identified by the extract."""
    events = ('outbound_click', 'engagement_interaction', 'landing_engaged_session', 'engaged_landing_page_session')
    main = _latest([r for r in reports if r['stage'] == 'funnel' and r['event'] in events], 'reported_on')
    if not main:
        return None
    event = main['event']
    definition = main.get('measurement_definition') or ''
    cohort = [main]
    denominator = line.get('impressions')
    unit = 'impressions'
    if event in ('landing_engaged_session', 'engaged_landing_page_session'):
        base = _latest([r for r in reports if r['event'] == 'landing_page_session'], 'reported_on')
        denominator = base.get('count') if base else None
        unit = 'landing sessions'
        cohort.append(base)
    status = _status(cohort, 'count')
    if not denominator:
        status = 'unavailable'
    match = re.search(r'(\d{4}-\d\d-\d\d) through (\d{4}-\d\d-\d\d)', definition)
    start, end = match.groups() if match else (None, None)
    days = (date.fromisoformat(end) - date.fromisoformat(start)).days + 1 if match else None
    numerator = main['count']
    pct = number(decimal(numerator) * 100 / denominator) if numerator is not None and denominator else None
    did = line['delivery_id']
    refs = [did, line['scope_id'], line['ad_id']]
    for record in cohort:
        if record:
            refs.append(record['report_id'])
            references.append(dict(source_id=record['report_id'],
                               detail=f"{did} {record['event']} {record['count']}. {record['measurement_definition'] or ''}"))
    references.append(dict(source_id=did, detail=f"{line['ad_id']} had {numerator} {event} across {denominator} {unit}."))
    return dict(delivery_id=did, ad_variant_id=line['ad_id'], scope_id=line['scope_id'], event=event,
                numerator=numerator, denominator=denominator, denominator_type=unit,
                value=pct, unit='percent', status=status, window_start=start, window_end=end,
                window_days=days, source_ids=refs)


def _benchmark(bundle, outcomes, references, reviews):
    request = bundle['request']
    match = re.search(r'\b(delivery_\d+) as the reference extract', request['question'], re.I)
    if not match:
        return {}
    by_id = {d['delivery_id']:d for d in bundle['deliveries'] if d['delivery_date'] <= request['as_of']}
    sid = match[1]
    if sid not in by_id:
        reviews.append(f"Retrieve the requested {sid} with peer evidence enabled at the cutoff.")
        return dict(requested_delivery_id=sid, status='unavailable')
    scopes = {r['scope_id']:r for r in bundle['scopes']}
    ref_line = by_id[sid]
    ref = _engagement(ref_line, outcomes[sid], references)
    eligible = [d for d in by_id.values() if scopes[d['scope_id']]['eligible'] == 1
                and scopes[d['scope_id']]['case_id'] == request['case_id']
                and any(r['event'] == 'outbound_click' for r in outcomes[d['delivery_id']])]
    if not ref or len(eligible) != 1:
        reviews.append(f"Verify the engagement denominators and comparison cohort for {sid}.")
        return dict(requested_delivery_id=sid, status='unavailable')
    client_line = eligible[0]
    client = _engagement(client_line, outcomes[client_line['delivery_id']], references)
    if not client:
        return dict(requested_delivery_id=sid, status='unavailable')
    left, right = scopes[ref['scope_id']], scopes[client['scope_id']]
    dimensions = ['country','region','audience','platform','channel','language','age_band','device','os']
    differ = [k for k in dimensions if left.get(k) != right.get(k)]
    references.append(dict(source_id=ref['scope_id'], detail=(
        f"Reference {left.get('region')} on {left.get('channel')} for {left.get('audience')}. "
        f"Different dimensions: {', '.join(differ) or 'none'}.")))
    same_event = ref['event'] == client['event'] and ref['denominator_type'] == client['denominator_type']
    same_window = bool(ref['window_days'] and ref['window_days'] == client['window_days'])
    comparable = (same_event and not differ and same_window and ref['status'] == client['status'] == 'confirmed')
    result = _latest([r for r in outcomes[sid] if r['stage'] == 'outcome'], 'reported_on')
    if result:
        references.append(dict(source_id=result['report_id'], detail=f"{sid} measures {result['event']}."))
    same_goal = bool(result and result['event'] == request['success_event'])
    caveat = ('Matched click definitions, cohort and window length support a descriptive engagement benchmark.'
              if comparable else 'Keep these rates separate because the populations, events or complete windows do not match.')
    return dict(reference=ref, client=client, differing_dimensions=differ,
                same_window_length=same_window, same_window_dates=bool(same_window and ref['window_start']==client['window_start']),
                same_event_and_denominator=same_event, same_qualifying_goal=same_goal,
                reference_goal=result['event'] if result else None, engagement_comparable=comparable,
                caveat=caveat + ' Engagement alone cannot establish a causal lift or justify rollout.')


def analyze(bundle, interpretation=None):
    """Return auditable metric rows and all alternatives, without modifying the evidence."""
    interpretation = interpretation or {}
    request = bundle['request']
    cutoff = request['as_of']
    registry = bundle.get('source_registry', {})
    rules = _rules(request)
    scopes = {s['scope_id']:s for s in bundle['scopes'] if s['case_id'] == request['case_id']}
    ads = {a['ad_id']:a for a in bundle['ads'] if a['ad_source'] == 'campaign'
           and a['campaign_id'] == request['campaign_id']}
    groups = defaultdict(list)
    lines = []
    for line in bundle['deliveries']:
        pair = (line['scope_id'], line['ad_id'])
        if pair[0] in scopes and pair[1] in ads and line['delivery_date'] <= cutoff:
            groups[pair].append(line)
            lines.append(line)
    limits = defaultdict(list)
    for row in _visible(bundle.get('limits', []), cutoff):
        if row['effective_on'] <= cutoff:
            limits[row['scope_id'], row['ad_id']].append(row)
    reports = {}
    for name in ['outcomes','secondary']:
        reports[name] = defaultdict(list)
        for report in _visible(bundle[name], cutoff):
            reports[name][report['delivery_id']].append(report)
    overrides = {r.get('delivery_id'):r for r in interpretation.get('report_overrides') or []
                 if isinstance(r, dict)}
    assignments = {r['delivery_id']:r for r in _visible(bundle.get('comparisons', []), cutoff)}
    segments = defaultdict(list)
    for row in _visible(bundle.get('segments', []), cutoff):
        segments[row['delivery_id']].append(row)
    selected = {}
    for line in lines:
        pair = (line['scope_id'], line['ad_id'])
        limit = _latest(limits[pair], 'effective_on', 'reported_on')
        did = line['delivery_id']
        selected[did] = _select(line, reports, request, limit, overrides.get(did), registry)
    metrics, candidates, notes, reviews, pools = [], [], [], [], []
    by_delivery = {}
    excludes = defaultdict(list)
    for item in interpretation.get('excluded_pairs') or []:
        if not isinstance(item, dict):
            reviews.append('Invalid placement exclusion.')
            continue
        pair = item.get('scope_id'), item.get('ad_variant_id')
        ids = item.get('source_ids') or []
        if pair not in groups or not item.get('reason') or not ids or not all(s in registry for s in ids):
            reviews.append('An exclusion did not match a visible placement and source.')
            continue
        excludes[pair].append(item['reason'])
    if rules.get('minimum_count'):
        notes.append(f"Require {rules['minimum_count']} confirmed outcomes before expanding an unproven option.")
    if rules.get('shared_ads'):
        notes.append(f"Use the ${rules['shared_cap_usd']} shared cap effective {rules['effective_on']} once.")
        if not rules['effective_on']:
            reviews.append('No active shared limit found.')
    quote_rows = {}
    for (sid, aid), deliveries in groups.items():
        ids = [d['delivery_id'] for d in deliveries]
        rule = selected[ids[0]]['limit']
        reasons = excludes[sid, aid]
        if rule:
            quote_rows[rule['limit_id']] = rule
            text = rule.get('reason', '').lower()
            if ('caption-only placement' in text or 'no attached image or video' in text) and ads[aid].get('media_path'):
                reasons.append('Attached media is outside the approved caption-only placement.')
            if ('must show' in text or 'in the video itself' in text) and not ads[aid].get('media_path'):
                reasons.append('Placement calls for visual evidence but ad has no attached media.')
            duration = re.search(r'maximum (\d+(?:\.\d+)?)-second video slot', text)
            if duration and any(segments[d] and (
                    max(s['segment_end_ms'] for s in segments[d]) -
                    min(s['segment_start_ms'] for s in segments[d])) > decimal(duration[1])*1000 for d in ids):
                reasons.append(f"Played window exceeded the approved {duration[1]}-second slot.")
        combine = _poolable(ids, assignments, selected)
        if not combine:
            reasons.append('No verified common assignment or measurement window')
            reviews.append(f"Cannot pool {', '.join(ids)} without assignment and cohort reconciliation.")
        elif len(ids) > 1:
            assignment = assignments[ids[0]]
            pools.append(dict(delivery_ids=ids, comparison_id=assignment['comparison_id'],
                              arm_id=assignment['arm_id'], reason=assignment['assignment_method']))
        for grouped in ([deliveries] if combine else [[d] for d in deliveries]):
            metric, candidate = _candidate(request, scopes[sid], ads[aid], grouped, selected, rules, reasons)
            candidates.append(candidate)
            for did in metric['delivery_ids']:
                by_delivery[did] = metric
            if scopes[sid]['eligible']:
                metrics.append(metric)
                if candidate['qualifying_outcomes'] and candidate['primary_status'] == 'unavailable':
                    reviews.append(f"Review missing signed terms or observation window for {sid} {aid}.")
    if not interpretation and (re.search(
            r'placement approval requires|actual (?:delivered|footage)|approved (?:cue|product card)|'
            r'production rule|signed placement note|approved render|production clearance|placement handoff',
            request['question'], re.I) or any(re.search(
            r'only cleared render|signed trafficking handoff|artwork|working pickup-time|gallery|'
            r'in-hand|silent graphic|talent window|must show|caption-only|consideration page',
            row.get('reason',''), re.I) for row in quote_rows.values())):
        reviews.append('Verify creative clearance against the supplied asset and placement terms before release.')
    references = _references(request, scopes, lines, selected, assignments, rules)
    benchmark = _benchmark(bundle, reports['outcomes'], references, reviews)
    try:
        from .optimizer import extract_test_terms, portfolio_options
    except ImportError:
        from optimizer import extract_test_terms, portfolio_options
    options = []
    if rules['booking'] == 'portfolio':
        options = portfolio_options(request, candidates, scopes)
        if options and options[0]['eligible']:
            choice = options[0]
            for line in choice['lines']:
                metric = next(m for m in metrics if m['scope'] == line['scope']
                              and m['ad_variant_id'] == line['ad_variant_id'])
                metric['historical_primary'] = metric['primary']
                metric['historical_secondary'] = metric['secondary']
                metric['primary'] = dict(metric['primary'], status='projected', value=line['projected_outcomes'])
                metric['secondary'] = dict(metric['secondary'], status='projected', numerator=line['numerator'],
                        denominator=line['denominator'], value=line['rate_pct'], meets_limit=None,
                        limit_applies_to='combined rollout')
                if choice['local_limit_pct'] is not None:
                    metric['secondary'].update(local_limit_pct=choice['local_limit_pct'],
                                               meets_local_limit=line['fits_local_limit'])
                metric.update(booking_usd=line['allocation_usd'], projected_outcomes=line['projected_outcomes'],
                              rollout_secondary=dict(numerator=choice['numerator'], denominator=choice['denominator'],
                                  value=choice['rate_pct'], limit=number(request['secondary_limit_pct']), meets_limit=True))
    trigger = {}
    conditional = re.search(r'creative test for (ad_\d+) only if .*?settled count of zero', request['question'], re.I)
    if conditional:
        rows = [m for m in metrics if m['ad_variant_id'] == conditional[1]]
        ids = [d for m in rows for d in m['delivery_ids']]
        eligible = any(m['qualifying_outcomes'] == 0 and _status(
            [selected[d]['outcome'] for d in m['delivery_ids']], 'count') == 'confirmed' for m in rows)
        trigger = dict(ad_variant_id=conditional[1], eligible=eligible,
                       source_ids=[selected[d]['outcome']['report_id'] for d in ids if selected[d]['outcome']])
        notes.append(f"{conditional[1]} " + ('has a settled zero, so propose a follow-up test.' if eligible
                     else 'has no settled zero at cutoff, so defer the conditional test.'))
    return dict(metrics=metrics, candidates=candidates, notes=notes, selected_reports=selected, portfolio_options=options,
                test_trigger=trigger,
                evidence_refs=references, comparisons=_comparisons(assignments, by_delivery, ads, scopes, segments, references),
                benchmark=benchmark,
                test_terms=extract_test_terms(request, list(quote_rows.values())), rules=rules,
                review_required=reviews, pooled_groups=pools)
