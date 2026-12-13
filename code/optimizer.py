"""Allocation and test feasibility. Rollout cash is independent of future trials."""
from __future__ import annotations

from datetime import date, timedelta
from decimal import Decimal
from fractions import Fraction
import re

try:
    from .metrics import decimal, number
except ImportError:
    from metrics import decimal, number


_DATE = (r'\d{4}-\d\d-\d\d|(?:January|February|March|April|May|June|July|August|'
         r'September|October|November|December) \d{1,2}')
_PRICE = r'\$(\d+(?:\.\d+)?)'


def _date(text, year):
    if '-' in text:
        return date.fromisoformat(text)
    from datetime import datetime
    return datetime.strptime(f"{year} {text}", "%Y %B %d").date()


def _timeslot(terms, text, quote, request):
    """Both arms run concurrently. Daily throughput and inventory are per arm."""
    year = request['as_of'][:4]
    dates = re.search(_DATE, request['question'], re.I)
    start = re.search(r'(?:slot is|begins|Start) (' + _DATE + ')', quote, re.I)
    need = re.search(r'(?:needs|must book|takes) (\d+)', text, re.I)
    available = re.search(r'(\d+) (?:available|approved unique users) per arm', text, re.I)
    daily = re.search(r'(\d+) (?:assigned )?per arm (?:per|each) day', text, re.I)
    review = re.search(r'allow (\d+|one|two|three|four|five|six|seven) (?:more )?days? after delivery', quote, re.I)
    if not all((start, need, available, daily, review)) or not int(daily[1]):
        terms['review_required'] = 'Missing delivery, settlement or inventory term.'
        return
    start_day = _date(start[1], year)
    review_days = review[1].lower()
    wait = (int(review_days) if review_days.isdigit()
            else 'zero one two three four five six seven'.split().index(review_days))
    days = (int(need[1]) + int(daily[1]) - 1) // int(daily[1])
    result_day = start_day + timedelta(days=days + wait)
    terms.update(start_date=start_day.isoformat(), delivery_days=days, review_days=wait,
                 sample_size_per_arm=int(need[1]), available_per_arm=int(available[1]),
                 daily_capacity_per_arm=int(daily[1]), fits_inventory=int(available[1]) >= int(need[1]),
                 earliest_result_date=result_day.isoformat())
    if dates:
        deadline = _date(dates[0], year)
        terms.update(result_deadline=deadline.isoformat(), fits_deadline=result_day <= deadline)


def extract_test_terms(request, current_limits):
    """Parse explicit media prices and current signed test slots with provenance."""
    question = request['question']
    body, source = question, request['case_id']
    for row in current_limits:
        if 'full delivery days' in row.get('reason', ''):
            body, source = row['reason'], row['limit_id']
            break
    alternatives = []
    for match in re.finditer(r'(\w+) costs ' + _PRICE + r' total,[^.]+', body, re.I):
        slot = dict(slot=match[1], source_id=source, estimated_cost_usd=number(match[2]),
                    estimated_cost_basis='quoted_total', fee_status='not_itemized')
        _timeslot(slot, match[0], body, request)
        alternatives.append(slot)
    if alternatives:
        return {'slots': alternatives, 'source_id':source}
    arm = re.search(_PRICE + r'(?: of media)?(?: per arm| for each arm|-per-arm)', body, re.I)
    if not arm:
        return {}
    setup = (re.search(r'(?:one-time |setup (?:fee |charge )?is )' + _PRICE, body, re.I)
             or re.search(_PRICE + r' (?:one-time )?setup (?:fee|charge)\b', body, re.I))
    per_arm = decimal(arm[1])
    terms = dict(source_id=source, media_per_arm_usd=number(per_arm))
    # A missing fee leaves a media floor. Zero requires an explicit price or waiver.
    if setup or re.search(r'\bno setup (?:charge|fee)\b', body, re.I):
        fee = decimal(setup[1]) if setup else Decimal(0)
        terms.update(setup_fee_usd=number(fee), fee_status='quoted' if setup else 'waived',
                     estimated_cost_basis='media_plus_setup', estimated_cost_usd=number(2 * per_arm + fee))
    else:
        terms.update(setup_fee_usd=None, fee_status='unquoted', estimated_cost_basis='media_minimum',
                     estimated_cost_usd=number(2 * per_arm))
    if body != question:
        _timeslot(terms, body, body, request)
    return terms


def _feasibility(test, balance):
    if not test:
        return {}
    if test.get('slots'):
        options = [_feasibility(slot, balance) for slot in test['slots']]
        # If neither fits, expose both failures and the closest on-time design.
        best = max(options, key=lambda s: (s['feasible'] is True, s.get('fits_deadline', False),
                                           s.get('sample_size_per_arm', 0)))
        return dict(best, slots=options, selected_slot=best['slot'] if best['feasible'] else None)
    cost = decimal(test['estimated_cost_usd'])
    possible = (cost <= balance and test.get('fits_inventory', True) and test.get('fits_deadline', True)
                and not test.get('review_required'))
    if possible and test.get('fee_status') == 'unquoted':
        possible = None
    return dict(test, available_for_test_usd=number(balance), fits_budget=cost <= balance,
                feasible=possible, shortfall_usd=number(max(0, cost - balance)),
                headroom_usd=number(max(0, balance - cost)))


def _room(candidate, budget, used, rules, shared):
    scope = candidate['scope_id']
    room = budget
    if candidate['scope_max_spend_usd'] is not None:
        room = min(room, decimal(candidate['scope_max_spend_usd']) - used.get(scope, Decimal(0)))
    if candidate['max_spend_usd'] is not None:
        room = min(room, decimal(candidate['max_spend_usd']))
    if candidate['ad_variant_id'] in rules.get('shared_ads', ()):
        room = min(room, shared)
    return max(Decimal(0), room)


def _allocation(candidate, amount):
    return dict(ad_variant_id=candidate['ad_variant_id'], scope={'scope_id':candidate['scope_id']},
                allocation_usd=number(amount))


def _priority(candidate, whole):
    # Compare exact ratios even if two displayed CPA values are identical.
    denominator = 1 if whole else Fraction(str(candidate['spend_usd']))
    value = Fraction(str(candidate['gain'])) / denominator
    return -value, candidate.get('booking_usd', 0), candidate['ad_variant_id'], candidate['scope_id']


def portfolio_options(request, candidates, scopes):
    """Read a signed two-market menu, including its mutually exclusive bundle."""
    question = request['question']
    singles = re.findall(
        r'spend ' + _PRICE + r' on (ad_\d+) in ([\w ]+) for (\d+) qualifying orders from '
        r'(\d+) installs with (\d+) expected uninstalls?', question, re.I)
    combo = re.findall(_PRICE + r' on ([\w ]+) (ad_\d+) for (\d+)', question, re.I)
    audits = {market: (n, d) for n, d, market in re.findall(
        r'(\d+) (?:uninstalls? )?from (\d+) ([\w ]+?) installs', question, re.I)}
    local = re.search(r'(\d+(?:\.\d+)?)% uninstall cap in every funded market', question, re.I)
    if (len(singles) != 2 or len(combo) != 2 or not all(market in audits for _,market,_,_ in combo)
            or 'combined' not in question or 'overlaps both' not in question):
        return []
    lookup = {(scopes[c['scope_id']]['region'], c['ad_variant_id']):c for c in candidates
              if scopes[c['scope_id']]['eligible']}
    def line(price, ad, market, count, den, num):
        c = lookup.get((market, ad))
        if not c or not int(den):
            return None
        return dict(_allocation(c, price), projected_outcomes=int(count), numerator=int(num),
                    denominator=int(den), rate_pct=number(decimal(num) * 100 / int(den)),
                    fits_caps=not c['exclusion_reasons'] and decimal(price) <= _room(
                        c, decimal(request['budget_usd']), {}, {}, 0),
                    fits_local_limit=not local or int(num)*100 <= decimal(local[1])*int(den))
    standalone = [line(*item) for item in singles]
    bundle = [line(price, ad, market, count, audits[market][1], audits[market][0])
              for price, market, ad, count in combo]
    if not all(standalone + bundle):
        return []
    options = []
    for name, rows in (('first', standalone[:1]), ('second', standalone[1:]),
                       ('both standalone', standalone), ('bundle', bundle)):
        denominator = sum(r['denominator'] for r in rows)
        numerator = sum(r['numerator'] for r in rows)
        total = sum(decimal(r['allocation_usd']) for r in rows)
        ok = (total <= decimal(request['budget_usd']) and all(r['fits_caps'] and r['fits_local_limit'] for r in rows)
              and numerator*100 <= decimal(request['secondary_limit_pct'])*denominator)
        options.append(dict(option=name, lines=rows, spend_usd=number(total), eligible=ok,
                            projected_outcomes=sum(r['projected_outcomes'] for r in rows),
                            numerator=numerator, denominator=denominator,
                            rate_pct=number(decimal(numerator) * 100 / denominator),
                            local_limit_pct=number(local[1]) if local else None))
    return sorted(options, key=lambda p: (not p['eligible'], -p['projected_outcomes'], p['spend_usd']))


def optimize(bundle, analysis, interpretation=None):
    """Solve the supplied divisible, whole-booking or fixed-menu constraints."""
    request = bundle['request']
    balance = decimal(request['budget_usd'])
    rules = analysis['rules']
    shared = decimal(rules.get('shared_cap_usd', 0))
    notes, allocations, alternatives = [], [], []
    reviews = list(analysis.get('review_required', []))
    used = {}
    whole = rules['booking'] == 'whole'
    if rules['booking'] == 'portfolio':
        alternatives = analysis.get('portfolio_options', [])
        if not alternatives:
            reviews.append('Fixed menu or its overlap and rate conditions could not be verified.')
        elif alternatives[0]['eligible']:
            choice = alternatives[0]
            for row in choice['lines']:
                allocations.append({k:row[k] for k in ('ad_variant_id', 'scope', 'allocation_usd')})
            balance -= decimal(choice['spend_usd'])
            notes.append(f"Book {choice['option']} for {choice['projected_outcomes']} projected outcomes, "
                         f"with {choice['numerator']}/{choice['denominator']} = {choice['rate_pct']}% combined.")
            if choice['local_limit_pct'] is not None:
                notes.append(f"Each selected market also passes {choice['local_limit_pct']}%.")
    else:
        choices = []
        for item in analysis['candidates']:
            if item['exclusion_reasons']:
                alternatives.append(dict(item, allocation_usd=0))
            else:
                choices.append(item)
        for c in sorted(choices, key=lambda c: _priority(c, whole)):
            room = _room(c, balance, used, rules, shared)
            amount = room
            if whole:
                price = decimal(c['booking_usd'])
                amount = price if not allocations and price <= room else Decimal(0)
            alternatives.append(dict(c, allocation_usd=number(amount), room_usd=number(room)))
            if amount <= 0:
                continue
            allocations.append(_allocation(c, amount))
            balance -= amount
            sid = c['scope_id']
            used[sid] = used.get(sid, Decimal(0)) + amount
            if c['ad_variant_id'] in rules.get('shared_ads', ()):
                shared -= amount
            if whole:
                notes.append(f"{c['ad_variant_id']} projects {c['projected_outcomes']} whole qualifying "
                             f"outcomes on its ${c['booking_usd']} reservation.")
    terms = _feasibility(analysis['test_terms'], balance)
    if terms:
        basis = 'Two-arm media minimum' if terms.get('estimated_cost_basis') == 'media_minimum' else 'Two-arm estimate'
        verdict = {None: 'Confirm any setup fee before booking', True: 'Feasible as quoted', False: 'Defer'}
        notes.append(f"{basis} ${terms['estimated_cost_usd']} against ${terms['available_for_test_usd']} "
                     f"after rollout. {verdict[terms['feasible']]}.")
    if balance:
        notes.append(f"Leave ${number(balance)} unallocated after rollout.")
    return dict(allocations=allocations, unallocated_budget_usd=number(balance), notes=notes,
                alternatives=alternatives, test_terms=terms, review_required=reviews)
