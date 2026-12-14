from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from decimal import ROUND_HALF_UP, Decimal
from typing import Any

from .fallback import insufficient_evidence_output
from .resilience import ResilientGateway
from .trace import TraceWriter

CENT = Decimal('0.01')
TOOLS = {
    'order-agent': {'get_order', 'get_order_items', 'get_seller'},
    'payment-agent': {'get_payments'},
    'shipment-agent': {'get_shipment'},
    'refund-agent': {'get_refunds'},
    'policy-agent': {'get_policy'},
}


def money(value: Any) -> Decimal:
    return Decimal(str(value)).quantize(CENT, rounding=ROUND_HALF_UP)


def timestamp(value: str | None) -> datetime | None:
    if not value:
        return None
    parsed = datetime.fromisoformat(value.replace('Z', '+00:00'))
    return parsed.replace(tzinfo=UTC) if parsed.tzinfo is None else parsed.astimezone(UTC)


@dataclass
class Decision:
    issue: str = 'insufficient_evidence'
    status: str = 'needs_investigation'
    confidence: float = 0.2
    cause: str = 'MISSING_REQUIRED_EVIDENCE'
    party: str = 'unknown'
    party_id: str | None = None
    lines: list[dict[str, Any]] = field(default_factory=list)
    actions: list[str] = field(default_factory=lambda: ['ESCALATE_TO_MANUAL_REVIEW'])
    conflicts: list[dict[str, Any]] = field(default_factory=list)

    def refund(self, reason: str, amount: Decimal, entity: str) -> None:
        if amount > 0:
            self.lines.append({
                'reason_code': reason, 'amount_brl': float(amount), 'entity_id': entity,
            })


class Investigation:
    """Case-local mailbox: tool ownership, evidence and observable handoffs."""

    def __init__(self, case: dict, gateway: ResilientGateway, trace: TraceWriter):
        self.case = case
        self.cid = case['case_id']
        self.gateway = gateway
        self.trace = trace
        self.evidence: dict[str, dict] = {}

    def emit(self, event: str, actor: str, **fields: Any) -> None:
        self.trace.emit(case_id=self.cid, event_type=event, actor=actor, **fields)

    async def query(self, actor: str, tool: str, **args: str) -> dict:
        if tool not in TOOLS[actor]:
            raise ValueError(f'{actor} cannot call {tool}')
        self.emit('task_assigned', 'coordinator', target=actor,
                  decision_code=tool.upper())
        evidence = await self.gateway.call(tool, case_id=self.cid, **args)
        # The wire envelope has no case_id; correlate it with the scoped request.
        self.evidence[evidence['evidence_ref']] = {**evidence, 'case_id': self.cid}
        self.emit('tool_result_consumed', actor, tool_name=tool,
                  evidence_refs=[evidence['evidence_ref']])
        self.emit('handoff', actor, target='coordinator',
                  decision_code='EVIDENCE_FOUND' if evidence['data'].get('found', True)
                  else 'ENTITY_NOT_FOUND', evidence_refs=[evidence['evidence_ref']])
        return evidence['data']

    async def policy(self, topic: str) -> dict:
        result = await self.query('policy-agent', 'get_policy', topic=topic)
        self.emit('policy_decided', 'policy-agent', decision_code=topic.upper(),
                  evidence_refs=[ref for ref, ev in self.evidence.items()
                                 if ev['data'].get('topic') == topic])
        return result


def payment_decision(payments: list[dict], items: list[dict], policy: dict) -> Decision:
    """Payment specialist: authorization duplicates, excess and split tenders."""
    captures = [p for p in payments if p.get('status') == 'captured']
    if not captures or not items:
        return Decision()
    total = sum((money(p['payment_value']) for p in captures), Decimal(0))
    expected = sum((money(i['price']) + money(i['freight_value']) for i in items), Decimal(0))
    groups: dict[tuple[str, Decimal], list[dict]] = defaultdict(list)
    for payment in captures:
        if payment.get('authorization_id'):
            groups[(payment['authorization_id'], money(payment['payment_value']))].append(payment)
    duplicates = [p for group in groups.values() for p in group[1:]]
    if duplicates and 'same authorization_id and amount' in policy.get('duplicate_capture', ''):
        d = Decision('duplicate_charge', 'action_required', 0.98, 'DUPLICATE_CAPTURE',
                     'payment_provider', actions=['REFUND_DUPLICATE_CHARGE'])
        for payment in duplicates:
            d.refund('DUPLICATE_CAPTURE', money(payment['payment_value']),
                     payment['payment_reference'])
        return d
    if total > expected and 'refund the difference' in policy.get('overcharge', '').lower():
        d = Decision('payment_mismatch', 'action_required', 0.98, 'PAYMENT_OVERCHARGE',
                     'payment_provider', actions=['REFUND_OVERCHARGE'])
        d.refund('OVERCHARGE', total - expected, items[0]['item_id'].split('#')[0])
        return d
    if total == expected and len(captures) > 1 and policy.get('split_payment'):
        return Decision('valid_split_payment', 'no_action', 0.98, 'VALID_SPLIT_PAYMENT',
                        'customer', actions=['EXPLAIN_SPLIT_PAYMENT'])
    if total == expected:
        return Decision('unsupported_claim', 'no_action', 0.95, 'PAYMENT_MATCHES_ORDER',
                        'customer', actions=['EXPLAIN_VALID_PAYMENT'])
    return Decision(cause='PAYMENT_TOTAL_UNRESOLVED')


def refund_decision(refunds: list[dict], policy: dict, received_at: str) -> Decision:
    """Refund specialist uses the case timestamp, never the machine's current date."""
    if not refunds:
        return Decision(cause='REFUND_RECORD_MISSING')
    failed = [r for r in refunds if r.get('status') == 'failed']
    if failed and 're-issue' in policy.get('failed_refund', '').lower():
        d = Decision('refund_failed', 'action_required', 0.98, 'REFUND_PROCESSING_FAILED',
                     'payment_provider', actions=['REISSUE_REFUND'])
        for refund in failed:
            d.refund('FAILED_REFUND', money(refund['amount']), refund['refund_id'])
        return d
    pending = [r for r in refunds if r.get('status') == 'pending']
    if pending and policy.get('pending_within_sla'):
        now = timestamp(received_at)
        for refund in pending:
            requested = timestamp(refund.get('requested_at'))
            deadline = timestamp(refund.get('expected_by'))
            if deadline is None and requested is not None and 'processing_days' in policy:
                deadline = requested + timedelta(days=int(policy['processing_days']))
            if now is None or deadline is None or now > deadline or (
                requested is not None and now < requested
            ):
                return Decision(cause='REFUND_SLA_REQUIRES_REVIEW')
        return Decision('refund_pending', 'no_action', 0.98, 'REFUND_WITHIN_SLA',
                        'payment_provider', actions=['INFORM_REFUND_EXPECTED_DATE'])
    return Decision(cause='REFUND_STATUS_REQUIRES_REVIEW')


def shipment_decision(order: dict, items: list[dict], shipment: dict,
                      policy: dict, source_policy: dict | None = None) -> Decision:
    """Shipment specialist: calendar delivery dates and precise handoff timestamps."""
    delivered = timestamp(shipment.get('delivered_at'))
    order_delivered = timestamp(order.get('order_delivered_customer_date'))
    estimated = timestamp(order.get('order_estimated_delivery_date'))
    conflicts = []
    if delivered != order_delivered:
        authoritative = source_policy and 'shipment' in source_policy.get('delivery_date', '')
        conflicts.append({
            'field': 'delivered_at', 'sources': ['order', 'shipment'],
            'selected_source': 'shipment' if authoritative else None,
            'resolution_code': 'SHIPMENT_AUTHORITATIVE' if authoritative else 'UNRESOLVED',
        })
        if not authoritative:
            return Decision(cause='UNRESOLVED_SOURCE_CONFLICT', conflicts=conflicts)
    if delivered is None or estimated is None or not policy.get('definition'):
        return Decision(conflicts=conflicts)
    confidence = 0.95 if conflicts else 0.98
    if delivered.date() <= estimated.date():
        return Decision('unsupported_claim', 'no_action', confidence, 'DELIVERED_ON_TIME',
                        'customer', actions=['EXPLAIN_ON_TIME_DELIVERY'], conflicts=conflicts)
    limits = [timestamp(i.get('shipping_limit_date')) for i in items]
    handed = timestamp(shipment.get('handed_to_carrier_at'))
    if not limits or any(limit is None for limit in limits) or handed is None:
        return Decision(cause='HANDOFF_EVIDENCE_MISSING', conflicts=conflicts)
    if not policy.get('responsibility') or 'freight_value' not in policy.get('compensation', ''):
        return Decision(cause='UNSUPPORTED_DELIVERY_POLICY', conflicts=conflicts)
    seller_late = handed > max(limit for limit in limits if limit is not None)
    sellers = sorted({i['seller_id'] for i in items})
    d = Decision(
        'late_delivery_seller' if seller_late else 'late_delivery_logistics',
        'action_required', confidence,
        'SELLER_LATE_HANDOFF' if seller_late else 'CARRIER_DELIVERY_DELAY',
        'seller' if seller_late else 'logistics_provider',
        sellers[0] if seller_late and len(sellers) == 1 else (
            None if seller_late else shipment.get('carrier_id')
        ),
        actions=['REFUND_SHIPPING_FEE'], conflicts=conflicts,
    )
    d.refund('LATE_DELIVERY_FREIGHT', sum((money(i['freight_value']) for i in items),
                                       Decimal(0)), order['order_id'])
    return d


def verify_output(output: dict, evidence: dict[str, dict]) -> bool:
    """Independent, tool-free checks over the draft and case-local evidence mailbox."""
    assessment = output['assessment']
    financial = output['financial_resolution']
    total = sum((money(line['amount_brl']) for line in financial['refund_lines']), Decimal(0))
    if total != money(financial['recommended_refund_brl']):
        return False
    if any(money(line['amount_brl']) < 0 for line in financial['refund_lines']):
        return False
    if assessment['primary_issue'] != 'insufficient_evidence' and not output['evidence_refs']:
        return False
    if assessment['case_status'] == 'no_action' and (total or financial['refund_lines']):
        return False
    if assessment['case_status'] == 'action_required' and not output['resolution_actions']:
        return False
    if not 0 <= assessment['confidence'] <= 1 or total < 0:
        return False
    if assessment['primary_issue'] == 'insufficient_evidence' and (
        total or assessment['confidence'] > 0.4
        or assessment['case_status'] != 'needs_investigation'
    ):
        return False
    if not set(output['evidence_refs']).issubset(evidence):
        return False
    if any(evidence[ref]['case_id'] != output['case_id'] for ref in output['evidence_refs']):
        return False
    observed: set[str] = set()

    def walk(value: Any) -> None:
        if isinstance(value, dict):
            for key, child in value.items():
                if (key.endswith('_id') or key == 'payment_reference') and isinstance(child, str):
                    observed.add(child)
                walk(child)
        elif isinstance(value, list):
            for child in value:
                walk(child)

    for ev in evidence.values():
        walk(ev['data'])
    for values in output['affected_entities'].values():
        if not set(values).issubset(observed):
            return False
    for line in financial['refund_lines']:
        if line['entity_id'] not in observed:
            return False
    for party in output['root_cause_analysis']['responsible_parties']:
        if party['party_id'] is not None and party['party_id'] not in observed:
            return False
    return True


async def solve_case(
    case: dict[str, Any], gateway: ResilientGateway, trace: TraceWriter,
) -> dict[str, Any]:
    inv = Investigation(case, gateway, trace)
    order_ids = case.get('referenced_order_ids', [])
    order: dict = {}
    items: list[dict] = []
    payments: list[dict] = []
    shipment: dict = {}
    decision = Decision(cause='ORDER_REFERENCE_MISSING')
    if len(order_ids) == 1:
        oid = order_ids[0]
        order = await inv.query('order-agent', 'get_order', order_id=oid)
        if not order.get('found', True):
            decision = Decision(cause='ORDER_NOT_FOUND')
        else:
            message = case.get('customer_message', '').lower()
            refund_claim = any(term in message for term in (
                "haven't received my refund", 'where is the refund', 'refund status',
            ))
            delivery_claim = any(term in message for term in (
                'late', 'promised date', 'never received', 'delivery',
            ))
            status = order.get('order_status')
            if refund_claim:
                refunds = await inv.query('refund-agent', 'get_refunds', order_id=oid)
                decision = refund_decision(refunds.get('refunds', []),
                                           await inv.policy('refund_sla'), case['received_at'])
            elif status in {'canceled', 'unavailable'}:
                items_data = await inv.query('order-agent', 'get_order_items', order_id=oid)
                items = items_data.get('items', [])
                payment_data = await inv.query('payment-agent', 'get_payments', order_id=oid)
                payments = payment_data.get('payments', [])
                refunds = await inv.query('refund-agent', 'get_refunds', order_id=oid)
                if refunds.get('refunds'):
                    decision = refund_decision(refunds['refunds'],
                                               await inv.policy('refund_sla'), case['received_at'])
                else:
                    policy = await inv.policy('refund')
                    paid = sum((money(p['payment_value']) for p in payments
                                if p.get('status') == 'captured'), Decimal(0))
                    if paid > 0 and 'full amount captured' in policy.get(
                        'canceled_or_unavailable_after_payment', ''
                    ):
                        unavailable = status == 'unavailable'
                        decision = Decision(
                            'unavailable_order_paid' if unavailable else 'canceled_order_paid',
                            'action_required', 0.98,
                            'ITEM_UNAVAILABLE_AFTER_PAYMENT' if unavailable
                            else 'ORDER_CANCELED_AFTER_PAYMENT',
                            'seller' if unavailable else 'platform',
                            items[0]['seller_id'] if unavailable and items else None,
                            actions=['REFUND_FULL_ORDER'],
                        )
                        decision.refund('UNAVAILABLE_ORDER' if unavailable else 'CANCELED_ORDER',
                                        paid, oid)
            elif delivery_claim:
                items_data = await inv.query('order-agent', 'get_order_items', order_id=oid)
                items = items_data.get('items', [])
                shipment = await inv.query('shipment-agent', 'get_shipment', order_id=oid)
                policy = await inv.policy('late_delivery')
                source_policy = None
                if timestamp(shipment.get('delivered_at')) != timestamp(
                    order.get('order_delivered_customer_date')
                ):
                    source_policy = await inv.policy('data_sources')
                decision = shipment_decision(order, items, shipment, policy, source_policy)
            else:
                items_data = await inv.query('order-agent', 'get_order_items', order_id=oid)
                items = items_data.get('items', [])
                payment_data = await inv.query('payment-agent', 'get_payments', order_id=oid)
                payments = payment_data.get('payments', [])
                decision = payment_decision(payments, items, await inv.policy('payments'))
            if decision.party == 'seller':
                for seller in sorted({i['seller_id'] for i in items}):
                    await inv.query('order-agent', 'get_seller', seller_id=seller)

            specialist = ('refund-agent' if decision.issue.startswith('refund_') else
                          'shipment-agent' if delivery_claim else
                          'order-agent' if status in {'canceled', 'unavailable'} else
                          'payment-agent')
            inv.emit('handoff', specialist, target='coordinator',
                     decision_code=decision.issue.upper(),
                     attributes={'confidence': decision.confidence})

    refs = list(inv.evidence)
    if decision.issue == 'insufficient_evidence':
        output = insufficient_evidence_output(case['case_id'], reason=decision.cause,
                                              evidence_refs=refs)
        output['data_conflicts'] = decision.conflicts
    else:
        output = {
            'schema_version': 'day24-l3a-output-v2', 'case_id': case['case_id'],
            'assessment': {'primary_issue': decision.issue, 'case_status': decision.status,
                           'confidence': decision.confidence},
            'affected_entities': {
                'order_ids': [order['order_id']],
                'item_ids': list(dict.fromkeys(i['item_id'] for i in items)),
                'seller_ids': sorted({i['seller_id'] for i in items}),
                'payment_references': list(dict.fromkeys(p['payment_reference'] for p in payments)),
                'shipment_ids': [shipment['shipment_id']] if shipment.get('shipment_id') else [],
            },
            'root_cause_analysis': {
                'ranked_causes': [{'cause_code': decision.cause, 'rank': 1}],
                'responsible_parties': [{'party_type': decision.party,
                                         'party_id': decision.party_id}],
            },
            'evidence_refs': refs, 'data_conflicts': decision.conflicts,
            'financial_resolution': {
                'currency': 'BRL',
                'recommended_refund_brl': float(sum(
                    (money(line['amount_brl']) for line in decision.lines), Decimal(0))),
                'refund_lines': decision.lines,
            },
            'resolution_actions': decision.actions,
        }
    inv.emit('task_assigned', 'coordinator', target='verifier', decision_code='CHECK_DRAFT')
    valid = verify_output(output, inv.evidence)
    if not valid:
        output = insufficient_evidence_output(case['case_id'], reason='VERIFICATION_FAILED',
                                              evidence_refs=refs)
    trace.contracts.validate_output(output, f"verifier/{case['case_id']}")
    inv.emit('verification_completed', 'verifier',
             decision_code='PASS' if valid else 'DOWNGRADED_INVALID_DRAFT', evidence_refs=refs,
             attributes={'refund_total_checked': True, 'case_scope_checked': True,
                         'confidence_checked': True})
    inv.emit('handoff', 'verifier', target='coordinator', decision_code='VERIFIED_OUTPUT')
    return output
