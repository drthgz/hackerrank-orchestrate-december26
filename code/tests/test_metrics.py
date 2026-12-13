"""Numerical regression and independent, small counterexamples for campaign decisions."""
from __future__ import annotations

from copy import deepcopy
import csv
import json
from pathlib import Path
import sys
import unittest

CODE = Path(__file__).resolve().parents[1]
DATA = CODE.parent / 'dataset'
sys.path.insert(0, str(CODE))

from evidence import EvidenceStore, load_requests
from metrics import analyze
from optimizer import optimize


def fixture(**request_changes):
    request = dict(case_id='trial', campaign_id='client', question='Allocate.', budget_usd='100',
                   as_of='2026-03-15', decision_deadline='2026-03-18', objective='cost_per_outcome',
                   success_event='kept', secondary_metric='returns', secondary_operator='<=',
                   secondary_limit_pct='10')
    request.update(request_changes)
    return dict(request=request, ads=[], scopes=[], deliveries=[], outcomes=[], secondary=[],
                comparisons=[], limits=[], source_registry={'trial': {'record': request}})


def add(b, ad='ad_1', scope='A', spend=80, n=10, num=1, den=20):
    i = str(len(b['deliveries']) + 1)
    if not any(s['scope_id'] == scope for s in b['scopes']):
        b['scopes'].append(dict(scope_id=scope, case_id='trial', eligible=1, region=scope,
                                country='US', max_spend_usd=None))
    if not any(a['ad_id'] == ad for a in b['ads']):
        b['ads'].append(dict(ad_id=ad, ad_source='campaign', campaign_id='client'))
    b['deliveries'].append(dict(delivery_id=i, ad_id=ad, scope_id=scope, spend_usd=spend,
                                delivery_date='2026-02-28'))
    b['outcomes'].append(dict(delivery_id=i, report_id='o'+i, reported_on='2026-03-10', stage='outcome',
                              event='kept', count=n, measurement_definition=None, settles_on=None))
    b['secondary'].append(dict(delivery_id=i, report_id='s'+i, reported_on='2026-03-10',
                               metric='returns', numerator=num, denominator=den, window_days=7,
                               settles_on=None))
    return i


def cap(b, ad, amount, when='2026-03-11', scope='A', **changes):
    row = dict(ad_id=ad, scope_id=scope, limit_id='L'+str(len(b['limits'])), max_spend_usd=amount,
               remaining_capacity=None, effective_on=when, reported_on=when, reason='Signed booking.')
    b['limits'].append(dict(row, **changes))


def run(b, interpretation=None):
    before = deepcopy(b)
    a = analyze(b, interpretation)
    p = optimize(b, a, interpretation)
    assert b == before
    json.dumps((a,p), allow_nan=False)
    return a,p


def amounts(plan):
    return {(r['ad_variant_id'],r['scope']['scope_id']):r['allocation_usd'] for r in plan['allocations']}


class MeasurementPolicy(unittest.TestCase):
    def test_named_benchmark_is_separate_from_rollout(self):
        b = fixture(question='Use delivery_50 as the reference extract for this review.')
        add(b)
        add(b, ad='peer', scope='ref', n=900)
        b['ads'][-1]['ad_source'] = 'peer'
        b['scopes'][-1].update(case_id=None, eligible=None, region='A')
        b['deliveries'][0].update(impressions=1000)
        b['deliveries'][-1].update(delivery_id='delivery_50', impressions=1000)
        for row in (b['secondary'][-1], b['outcomes'][-1]):
            row.update(delivery_id='delivery_50')
        for i, n in [('1', 20), ('delivery_50', 40)]:
            b['outcomes'].append(dict(b['outcomes'][0], delivery_id=i, report_id=i+'_click',
                event='outbound_click', stage='funnel', count=n,
                measurement_definition='Reporting window 2026-03-01 through 2026-03-07.'))
        a,p = run(b)
        self.assertEqual(amounts(p), {('ad_1','A'):100})
        self.assertTrue(a['benchmark']['engagement_comparable'])
        self.assertEqual(a['benchmark']['reference']['value'],4)
        b['outcomes'][-1].update(event='landing_engaged_session',
                                measurement_definition='The final day is a partial export.')
        b['outcomes'].append(dict(b['outcomes'][-1], report_id='sessions',
                                  event='landing_page_session', count=400))
        a,_ = run(b)
        self.assertFalse(a['benchmark']['engagement_comparable'])
        self.assertEqual(a['benchmark']['reference']['value'],10)
        self.assertEqual(a['benchmark']['reference']['status'],'partial_window')

    def test_confirmed_count_threshold_and_pending_funnel(self):
        b = fixture(question='Require at least 9 confirmed outcomes before funding an unproven option.')
        add(b,n=8,spend=8)
        add(b,'ad_2',n=10)
        b['outcomes'].append(dict(b['outcomes'][0], stage='funnel', count=45, report_id='suggested'))
        self.assertEqual(amounts(run(b)[1]),{('ad_2','A'):100})

    def test_snapshot_authority_and_evidence_cutoff(self):
        b = fixture()
        add(b)
        row = b['outcomes'][0]
        b['outcomes'].extend([
            dict(row, report_id='reconciled', reported_on='2026-03-13', count=8,
                 measurement_definition='Signed seven-day reconciliation.'),
            dict(row, report_id='dashboard', reported_on='2026-03-14', count=140,
                 measurement_definition='Operational dashboard export. Includes repeated attempts.'),
            dict(row, report_id='future', reported_on='2026-03-16', count=3),
            dict(row, report_id='funnel', reported_on='2026-03-15', stage='funnel', count=60)])
        a,_ = run(b)
        self.assertEqual(a['selected_reports']['1']['outcome']['report_id'], 'reconciled')
        self.assertEqual(a['metrics'][0]['primary']['value'], 10)
        self.assertNotIn('future', json.dumps(a))

    def test_published_pending_revision_displaces_closed_review(self):
        b = fixture()
        add(b)
        b['secondary'].append(dict(b['secondary'][0], report_id='open', numerator=None,
                                   settles_on='2026-03-16', reported_on='2026-03-15'))
        a,p = run(b, {'report_overrides':[{'delivery_id':'1','secondary_report_id':'s1',
                                          'source_ids':['trial'], 'reason':'Prefer the closed snapshot'}]})
        self.assertEqual(a['metrics'][0]['secondary']['status'],'pending')
        self.assertIsNone(a['metrics'][0]['secondary']['meets_limit'])
        self.assertEqual(p['allocations'], [])

    def test_settled_zero_is_measured_but_undefined_ratio(self):
        b = fixture(question='Recommend a creative test for ad_1 only if the current cohort has a settled count of zero.')
        add(b, n=0)
        a,p = run(b)
        self.assertEqual(a['metrics'][0]['qualifying_outcomes'],0)
        self.assertIsNone(a['metrics'][0]['primary']['value'])
        self.assertEqual(a['metrics'][0]['primary']['status'],'unavailable')
        self.assertTrue(a['test_trigger']['eligible'])
        self.assertEqual(p['unallocated_budget_usd'],100)
        b['outcomes'][0].update(count=None, settles_on='2026-03-18')
        b['outcomes'].append(dict(b['outcomes'][0], stage='funnel', count=0, report_id='placeholder'))
        self.assertFalse(run(b)[0]['test_trigger']['eligible'])

    def test_exact_limit_and_exact_ranking(self):
        b = fixture(secondary_operator='>=', secondary_limit_pct='94')
        add(b, n=900, num=93999, den=100000)
        add(b, ad='ad_2', spend=80.01, num=47, den=50)
        add(b, ad='ad_3', spend=80, num=47, den=50)
        a,p = run(b)
        self.assertEqual(a['metrics'][0]['secondary']['value'],94)
        self.assertFalse(a['metrics'][0]['secondary']['meets_limit'])
        self.assertEqual(amounts(p),{('ad_3','A'):100})

    def test_zero_denominator_partial_and_missing(self):
        b = fixture()
        add(b, num=0, den=0)
        add(b, 'ad_2')
        b['outcomes'][-1]['measurement_definition'] = 'Partial window, initial values only.'
        add(b, 'ad_3')
        b['secondary'].pop()
        a,p = run(b)
        self.assertEqual(a['metrics'][0]['secondary']['status'],'unavailable')
        self.assertEqual(a['metrics'][1]['primary']['status'],'partial_window')
        self.assertIsNone(a['metrics'][2]['secondary']['value'])
        self.assertFalse(p['allocations'])

    def test_separate_audit_cannot_be_substituted(self):
        b = fixture(question='Require zero live-mode misroutes in the separate review.')
        add(b)
        b['secondary'].append(dict(b['secondary'][0], report_id='route', metric='live_mode_misrouting_rate'))
        self.assertFalse(run(b)[1]['allocations'])
        b['secondary'][-1]['numerator'] = 0
        a,p = run(b)
        self.assertTrue(p['allocations'])
        self.assertIn('route', [r['source_id'] for r in a['evidence_refs']])

    def test_fixed_denominator_bounds(self):
        b = fixture(question=('The fixed 100-checkout cohort: 98 have been adjudicated. Each can add '
                             'at most one misroute. The handoff records 0 misroutes among the 98 adjudicated. '
                             'Require the worst-case rate.'), secondary_limit_pct='2')
        add(b,num=None,den=100)
        b['secondary'][0]['settles_on']='2026-03-18'
        a,p = run(b)
        self.assertTrue(p['allocations'])
        self.assertEqual(a['metrics'][0]['secondary']['worst_case_pct'],2)
        b['request']['question']=b['request']['question'].replace('0 misroutes','1 misroutes')
        a,p = run(b)
        self.assertFalse(p['allocations'])
        self.assertEqual(a['metrics'][0]['secondary']['max_additional_misroutes'],1)
        self.assertIsNone(a['metrics'][0]['secondary']['meets_limit'])

    def test_arm_ratio_of_sums_and_incompatible_refills(self):
        b = fixture()
        add(b,ad='ad_1')
        add(b,ad='ad_2',spend=20,n=2,num=1,den=2)
        add(b,ad='ad_2',spend=60,n=18,num=1,den=38)
        for i,arm in [('1','control'), ('2','treatment'), ('3','treatment')]:
            b['comparisons'].append(dict(comparison_id='ab', arm_id=arm, delivery_id=i,
                                         assignment_method='Disjoint randomized subjects.',
                                         held_fixed='Offer', changed_element='Caption', reported_on='2026-03-10'))
        a,p = run(b)
        self.assertEqual(amounts(p), {('ad_2','A'):100})
        self.assertEqual(a['metrics'][1]['primary']['value'],4)
        self.assertEqual(a['metrics'][1]['secondary']['value'],5)
        self.assertEqual(a['pooled_groups'][0]['delivery_ids'],['2','3'])
        b['comparisons'][-1]['assignment_method']='Refill from an unlinked roster.'
        a,p = run(b)
        self.assertEqual(amounts(p), {('ad_1','A'):100})
        self.assertFalse(a['pooled_groups'])
        self.assertIn('18 reported outcomes within this delivery only', a['comparisons'][0]['finding'])


class SpendingPolicy(unittest.TestCase):
    def test_shared_cap_local_room_and_effective_dates(self):
        b = fixture(question=('The shared cap covers ad_1 and ad_2 together. The shared cap published and '
                              'effective on 2026-03-10 was $79. The shared cap published and effective on '
                              '2026-03-16 is $90.'))
        add(b, n=24)
        add(b,'ad_2',n=20)
        add(b,'ad_2','B',n=10)
        b['scopes'][0]['max_spend_usd']=50
        cap(b,'ad_1',60)
        cap(b,'ad_1',30,'2026-03-15')
        cap(b,'ad_1',70,'2026-03-16',reported_on='2026-03-10')
        cap(b,'ad_2',100,'2026-03-10',reported_on='2026-03-16',remaining_capacity=0)
        self.assertEqual(amounts(run(b)[1]), {('ad_1','A'):30,('ad_2','A'):20,('ad_2','B'):29})
        cap(b,'ad_2',100,scope='B',remaining_capacity=0)
        self.assertEqual(run(b)[1]['unallocated_budget_usd'],50)

    def test_excluded_placement_and_peer_not_funded(self):
        b = fixture()
        add(b)
        add(b,'ad_2',n=20)
        add(b,'ad_3',n=90)
        b['ads'][-1]['ad_source']='peer'
        interp = {'excluded_pairs':[dict(reason='Unapproved', scope_id='A', ad_variant_id='ad_2',
                                          source_ids=['trial'])]}
        self.assertEqual(amounts(run(b,interp)[1]),{('ad_1','A'):100})

    def test_whole_count_and_positive_net(self):
        b = fixture(objective='max_confirmed_outcomes',question='No partial blocks.')
        add(b,spend=8.1,n=3)
        add(b,'ad_2',spend=30,n=8)
        cap(b,'ad_1',27)
        cap(b,'ad_2',91)
        a,p = run(b)
        self.assertEqual(a['metrics'][0]['projected_outcomes'],10)
        self.assertEqual(amounts(p),{('ad_2','A'):91})
        b['request'].update(objective='net_value',question='The reservations are full-budget alternatives.',
                            incentive_cost_usd='0.5')
        for row in b['limits']:
            row.update(reason='Signed finance. Contribution is $3.40 per qualifying order.')
        a,p = run(b)
        self.assertEqual(a['metrics'][0]['primary']['value'],2)
        self.assertEqual(amounts(p),{('ad_1','A'):27})
        b['request']['incentive_cost_usd']='1.00'
        self.assertFalse(run(b)[1]['allocations'])

    def test_priced_test_is_separate_and_setup_is_once(self):
        b = fixture(question='Require $20 of media per arm plus a one-time $5 setup fee.')
        add(b)
        cap(b,'ad_1',55)
        _,p = run(b)
        self.assertEqual(p['unallocated_budget_usd'],45)
        self.assertEqual(p['test_terms']['estimated_cost_usd'],45)
        self.assertEqual(p['test_terms']['setup_fee_usd'],5)
        self.assertEqual(p['test_terms']['fee_status'],'quoted')
        self.assertIs(p['test_terms']['feasible'], True)
        self.assertTrue(p['test_terms']['fits_budget'])
        self.assertNotIn('fits_deadline',p['test_terms'])
        b['request']['question'] = 'Require $20 per arm plus a $5.01 setup fee.'
        t = run(b)[1]['test_terms']
        self.assertEqual(t['estimated_cost_usd'], 45.01)
        self.assertEqual(t['shortfall_usd'], 0.01)
        self.assertIs(t['fits_budget'], False)
        self.assertIs(t['feasible'], False)

    def test_unpriced_setup_leaves_only_media_minimum(self):
        b = fixture(question='Reserve an experiment at $25 of media for each arm.')
        add(b)
        b['scopes'][0]['max_spend_usd'] = 40
        for budget, fits, headroom, shortfall in [(100, True, 10, 0), (90, True, 0, 0), (89, False, 0, 1)]:
            with self.subTest(budget=budget):
                b['request']['budget_usd'] = str(budget)
                _, p = run(b)
                t = p['test_terms']
                self.assertEqual(amounts(p), {('ad_1','A'):40})
                self.assertEqual(p['unallocated_budget_usd'], budget - 40)
                self.assertEqual(t['available_for_test_usd'], budget - 40)
                self.assertEqual(t['estimated_cost_usd'], 50)
                self.assertEqual(t['estimated_cost_basis'], 'media_minimum')
                self.assertIsNone(t['setup_fee_usd'])
                self.assertEqual(t['fee_status'], 'unquoted')
                self.assertIs(t['fits_budget'], fits)
                self.assertIs(t['feasible'], None if fits else False)
                self.assertEqual(t['headroom_usd'], headroom)
                self.assertEqual(t['shortfall_usd'], shortfall)
                self.assertNotIn('fits_deadline', t)

    def test_explicit_waiver_and_unknown_fee_with_failed_timing_or_inventory(self):
        b = fixture(question='Can a result settle by March 20?')
        add(b)
        cap(b,'ad_1',50,reason=('Start March 16 and allow two more days after delivery. '
            'Media is $23 per arm with no setup charge. The slot takes 20 unique people per arm, '
            'with 21 available per arm and 10 assigned per arm per day. Count full delivery days.'))
        t = run(b)[1]['test_terms']
        self.assertEqual(t['setup_fee_usd'], 0)
        self.assertEqual(t['fee_status'], 'waived')
        self.assertEqual(t['estimated_cost_usd'], 46)
        self.assertIs(t['feasible'], True)
        quote = b['limits'][0]
        quote['reason'] = quote['reason'].replace(' with no setup charge', '')
        self.assertIsNone(run(b)[1]['test_terms']['feasible'])
        b['request']['question'] = 'Can a result settle by March 19?'
        t = run(b)[1]['test_terms']
        self.assertTrue(t['fits_budget'])
        self.assertIs(t['fits_deadline'], False)
        self.assertIs(t['feasible'], False)
        b['request']['question'] = 'Can a result settle by March 20?'
        quote['reason'] = quote['reason'].replace('21 available', '19 available')
        t = run(b)[1]['test_terms']
        self.assertIs(t['fits_inventory'], False)
        self.assertIs(t['feasible'], False)

    def test_inventory_and_timing(self):
        b = fixture(question='Can a result settle by March 20?')
        add(b)
        cap(b,'ad_1',70,reason=('Start March 16 and allow two more days after delivery. '
            'Standard costs $28 total, needs 24 assigned users per arm, has 30 available per arm '
            'in total, and delivers 12 per arm per day. Accelerated costs $22 total, needs 16 per arm, '
            'can deliver 16 per arm per day, and has 13 approved unique users per arm in total. '
            'Count full delivery days.'))
        t = run(b)[1]['test_terms']
        self.assertEqual(t['selected_slot'],'Standard')
        self.assertEqual(t['estimated_cost_basis'], 'quoted_total')
        self.assertEqual(t['estimated_cost_usd'], 28)
        self.assertEqual(t['headroom_usd'], 2)
        self.assertNotIn('setup_fee_usd', t)
        self.assertIs(t['feasible'], True)
        self.assertEqual(t['earliest_result_date'],'2026-03-20')
        self.assertFalse(t['slots'][1]['fits_inventory'])
        b['request']['question']='Can a result settle by March 19?'
        t = run(b)[1]['test_terms']
        self.assertFalse(t['feasible'])
        self.assertIsNone(t['selected_slot'])

    def test_fixed_menu_combined_and_local_constraints(self):
        b = fixture(objective='max_confirmed_outcomes',question=(
            'First: spend $50 on ad_1 in Alpha for 10 qualifying orders from 20 installs with 3 expected '
            'uninstalls. Second: spend $50 on ad_2 in Beta for 8 qualifying orders from 20 installs with '
            '1 expected uninstall. Bundle: spend $30 on Alpha ad_1 for 9 qualifying orders and $45 on Beta '
            'ad_2 for 6. It projects 1 uninstall from 12 Alpha installs and 1 from 18 Beta installs. '
            'Bundle overlaps both and cannot be prorated. Apply combined projected counts.'))
        add(b,scope='Alpha')
        add(b,'ad_2','Beta')
        self.assertEqual(run(b)[1]['unallocated_budget_usd'],0)
        b['request']['question'] += ' Add a 12% uninstall cap in every funded market.'
        a,p = run(b)
        self.assertEqual(p['unallocated_budget_usd'],25)
        self.assertEqual(a['metrics'][0]['rollout_secondary']['value'],6.67)


@unittest.skipUnless(DATA.is_dir(), 'Regression needs the published inputs.')
class PublishedRegression(unittest.TestCase):
    def test_refill_preserves_delivery_numbers_without_claiming_unique_orders(self):
        request = next(r for r in load_requests(DATA/'marketing_requests.csv') if r['case_id'] == 'case_596')
        bundle = EvidenceStore(DATA).bundle(request)
        for assigned in (True, False):
            with self.subTest(refill_designated=assigned):
                if not assigned:
                    # Even without the explicit refill label the scope is ineligible.
                    row = next(r for r in bundle['comparisons'] if r['delivery_id'] == 'delivery_579')
                    row['assignment_method'] = 'Separate recruitment outside the eligible roster.'
                analysis, plan = run(bundle)
                text = analysis['comparisons'][0]['finding']
                self.assertIn('80 qualifying, cost_per_outcome 7.28 USD', text)
                self.assertIn('40 qualifying, cost_per_outcome 8.74 USD', text)
                self.assertIn('128 reported outcomes within this delivery only, cost_per_outcome 1.82 USD', text)
                self.assertNotIn('128 qualifying', text)
                self.assertIn('32/336 = 9.52%', text)
                self.assertEqual(amounts(plan), {('ad_41', 'scope_162'):160})

    def test_scope_eligibility_within_same_market(self):
        requests = load_requests(DATA/'marketing_requests.csv')
        request = next(r for r in requests if r['case_id'] == 'case_52')
        analysis, _ = run(EvidenceStore(DATA).bundle(request))
        details = {ref['source_id']: ref['detail'] for ref in analysis['evidence_refs']}
        self.assertIn('scope_191 in Nashik is eligible', details['scope_191'])
        self.assertIn('scope_193 in Nashik is ineligible', details['scope_193'])

    def test_worked_plans(self):
        store = EvidenceStore(DATA)
        with (DATA/'sample_output.csv').open(encoding='utf-8',newline='') as stream:
            expected = {r['case_id']:r for r in csv.DictReader(stream)}
        n = 0
        requests = load_requests(DATA/'sample_marketing_requests.csv')
        for request in requests:
            with self.subTest(request=request['case_id']):
                a,p = run(store.bundle(request))
                row = expected[request['case_id']]
                self.assertEqual(amounts(p), amounts({'allocations':json.loads(row['allocations_json'])}))
                self.assertEqual(p['unallocated_budget_usd'],float(row['unallocated_budget_usd']))
                expected_metrics = json.loads(row['decision_metrics_json'])
                metrics = {(m['ad_variant_id'],m['scope']['scope_id']):m for m in a['metrics']}
                self.assertEqual(len(expected_metrics),len(metrics))
                for sample in expected_metrics:
                    m = metrics[sample['ad_variant_id'], sample['scope']['scope_id']]
                    for key in ('primary','secondary'):
                        for field,value in sample[key].items():
                            self.assertEqual(m[key][field],value)
                    n += 1
        self.assertEqual((len(requests), n), (37,270))


if __name__ == '__main__':
    unittest.main()
