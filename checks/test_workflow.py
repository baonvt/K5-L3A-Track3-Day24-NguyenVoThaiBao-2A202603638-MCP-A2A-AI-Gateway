"""Business boundary checks on synthetic data, independent of the course dataset."""

from copy import deepcopy

import pytest

from student_agent.fallback import insufficient_evidence_output
from student_agent.workflow import (
    payment_decision,
    refund_decision,
    shipment_decision,
    verify_output,
)

PAY_POLICY = {
    'duplicate_capture': 'Two captures with the same authorization_id and amount',
    'overcharge': 'Refund the difference.', 'split_payment': 'sum equals price plus freight',
}
SHIP_POLICY = {
    'definition': 'calendar day', 'compensation': 'Refund freight_value',
    'responsibility': 'seller after shipping limit',
}
ITEMS = [{'item_id': 'order#1', 'seller_id': 'seller', 'price': 0.1,
          'freight_value': 0.2, 'shipping_limit_date': '2018-01-02 12:00:00'}]


def capture(ref, amount, auth):
    return {'payment_reference': ref, 'payment_value': amount,
            'authorization_id': auth, 'status': 'captured'}


def test_split_tenders_use_exact_decimal_sum():
    d = payment_decision([capture('a', 0.1, 'aa'), capture('b', 0.2, 'bb')], ITEMS, PAY_POLICY)
    assert d.issue == 'valid_split_payment'
    assert d.lines == []


def test_duplicate_refunds_only_extra_capture_even_with_three_captures():
    d = payment_decision([capture(str(i), 0.3, 'same') for i in range(3)], ITEMS, PAY_POLICY)
    assert d.issue == 'duplicate_charge'
    assert [line['entity_id'] for line in d.lines] == ['1', '2']
    assert sum(line['amount_brl'] for line in d.lines) == 0.6


def test_equal_amounts_with_distinct_authorizations_are_not_duplicates():
    d = payment_decision([capture('a', 0.3, 'aa'), capture('b', 0.3, 'bb')], ITEMS, PAY_POLICY)
    assert d.issue == 'payment_mismatch'
    assert d.lines[0]['amount_brl'] == 0.3


def test_uncaptured_payment_does_not_trigger_duplicate():
    pending = {**capture('b', 0.3, 'same'), 'status': 'authorized'}
    d = payment_decision([capture('a', 0.3, 'same'), pending], ITEMS, PAY_POLICY)
    assert d.issue == 'unsupported_claim'
    assert not d.lines


@pytest.mark.parametrize(('delivered', 'handoff', 'issue'), [
    ('2018-01-04 23:59:59', '2018-01-02 12:00:01', 'unsupported_claim'),
    ('2018-01-05 00:00:00', '2018-01-02 12:00:01', 'late_delivery_seller'),
    ('2018-01-05 00:00:00', '2018-01-02 12:00:00', 'late_delivery_logistics'),
])
def test_calendar_day_and_handoff_second_boundaries(delivered, handoff, issue):
    order = {'order_id': 'order', 'order_delivered_customer_date': delivered,
             'order_estimated_delivery_date': '2018-01-04 00:00:00'}
    shipment = {'delivered_at': delivered, 'handed_to_carrier_at': handoff, 'carrier_id': 'carrier'}
    d = shipment_decision(order, ITEMS, shipment, SHIP_POLICY)
    assert d.issue == issue


def test_source_conflict_requires_policy_before_choosing_carrier():
    order = {'order_id': 'order', 'order_delivered_customer_date': '2018-01-06',
             'order_estimated_delivery_date': '2018-01-04'}
    shipment = {'delivered_at': '2018-01-04', 'handed_to_carrier_at': '2018-01-02'}
    assert shipment_decision(order, ITEMS, shipment, SHIP_POLICY).issue == 'insufficient_evidence'
    d = shipment_decision(order, ITEMS, shipment, SHIP_POLICY,
                          {'delivery_date': 'shipment is authoritative'})
    assert d.issue == 'unsupported_claim'
    assert d.conflicts[0]['selected_source'] == 'shipment'


@pytest.mark.parametrize(('received', 'issue'), [
    ('2018-01-16T12:00:00Z', 'refund_pending'),
    ('2018-01-16T12:00:01Z', 'insufficient_evidence'),
])
def test_refund_sla_uses_case_time_and_inclusive_deadline(received, issue):
    refunds = [{'status': 'pending', 'requested_at': '2018-01-01 12:00:00'}]
    d = refund_decision(refunds, {'processing_days': 15, 'pending_within_sla': 'No new refund'},
                        received)
    assert d.issue == issue
    assert not d.lines


def test_failed_refund_uses_record_amount():
    d = refund_decision([{'status': 'failed', 'amount': 12.34, 'refund_id': 'refund'}],
                        {'failed_refund': 'Re-issue the full refund'}, '2018-01-01')
    assert d.issue == 'refund_failed'
    assert d.lines == [{'reason_code': 'FAILED_REFUND', 'amount_brl': 12.34,
                        'entity_id': 'refund'}]


def test_verifier_rejects_invented_refs_money_and_entities():
    base = insufficient_evidence_output('CASE_001', reason='MISSING')
    assert verify_output(base, {})
    for change in ('ref', 'money', 'entity', 'confidence'):
        bad = deepcopy(base)
        if change == 'ref':
            bad['evidence_refs'] = ['unreceived-ref']
        elif change == 'money':
            bad['financial_resolution']['recommended_refund_brl'] = 1
        elif change == 'entity':
            bad['affected_entities']['order_ids'] = ['unobserved-order']
        else:
            bad['assessment']['confidence'] = 0.99
        assert not verify_output(bad, {})
