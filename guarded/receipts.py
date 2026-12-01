"""Tamper-evident receipts for the guarded screen cut.

A receipt is the original proof of a finished guarded action.  Its token is a
SHA-256 digest of the canonical JSON encoding of the receipt body, so any
station can re-check a receipt handed over by another screen without sharing
any secret.
"""
import hashlib

from exhibit import SIDES, BusinessError, beat_number, encode
from show.pulses import PublicPulse

ACTIONS = ('cover', 'switch', 'abort', 'restore')
OUTCOMES = ('switched', 'aborted')


def receipt_token(receipt):
    body = {key: value for key, value in receipt.items() if key != 'token'}
    return hashlib.sha256(encode(body).encode('ascii')).hexdigest()


def sign(receipt):
    return {**receipt, 'token': receipt_token(receipt)}


def verify(receipt, *, side=None, action=None):
    if not isinstance(receipt, dict):
        raise BusinessError('invalid_receipt', 'Evidence must be a guarded receipt object', 409)
    token = receipt.get('token')
    if not isinstance(token, str) or not token or receipt_token(receipt) != token:
        raise BusinessError('receipt_tampered', 'The guarded receipt fails its token check', 409)
    if side is not None and receipt.get('side') != side:
        raise BusinessError('receipt_wrong_screen', 'The receipt belongs to the other screen', 409)
    if action is not None and receipt.get('action') != action:
        raise BusinessError('receipt_wrong_action', 'The receipt does not certify the required action', 409)
    return receipt


def parse_signal(body):
    pulse = PublicPulse.from_dict(body)
    if not pulse.guarded:
        raise BusinessError('not_guarded_signal', 'The pulse is not a guarded cut signal', 409)
    if pulse.decision is None:
        raise BusinessError('cut_not_confirmed', 'The guarded beat has no confirmed scene', 409)
    return pulse


def receipt_matches(receipt, pulse):
    return receipt.get('session') == pulse.session and receipt.get('beat') == pulse.beat


def require_matching(receipt, pulse):
    verify(receipt)
    if not receipt_matches(receipt, pulse):
        raise BusinessError('receipt_wrong_beat', 'The receipt belongs to another beat', 409)
    return receipt


def parse_evidence(body):
    evidence = body.get('evidence', [])
    if type(evidence) is not list:
        raise BusinessError('invalid_evidence', 'evidence must be an array of original receipts')
    return [verify(receipt) for receipt in evidence]


def find_evidence(evidence, side, action, pulse):
    """Return the single receipt of the required kind, validated against the signal."""
    matches = [receipt for receipt in evidence
               if receipt.get('side') == side and receipt.get('action') == action]
    if not matches:
        return None
    if len(matches) > 1:
        raise BusinessError('duplicate_evidence', 'Only one receipt of each kind may accompany an action', 409)
    return require_matching(matches[0], pulse)


def require_evidence(evidence, side, action, pulse, extra=None):
    receipt = find_evidence(evidence, side, action, pulse)
    if receipt is None:
        raise BusinessError('evidence_missing', f'This action requires the {side} {action} receipt', 202,
                            extra or {})
    return receipt


def validate_terminal(receipt):
    beat_number(receipt['beat'])
    if receipt.get('outcome') not in OUTCOMES:
        raise BusinessError('invalid_receipt', 'A terminal receipt must name its final outcome', 409)
    if receipt.get('side') not in SIDES:
        raise BusinessError('invalid_receipt', 'The receipt must name its screen', 409)
    return receipt
