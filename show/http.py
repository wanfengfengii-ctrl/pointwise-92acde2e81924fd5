from exhibit import BusinessError, fields, query_beat
from show.pulses import issue_pulse, read_public_pulse
from show.selection import read_selection_receipt, receive_preparation, select_scene


def handle_select(body, proofs, programs, ledger, request_claim):
    return select_scene(body, proofs, programs, ledger, request_claim)


def handle_selection_lookup(query, ledger):
    request, = fields(query, 'request')
    return read_selection_receipt(ledger, request)


def handle_preparation(body, proofs, programs, ledger):
    return receive_preparation(body, proofs, programs, ledger)


def handle_pulse(body, programs, ledger, deliver):
    session, beat = fields(body, 'session', 'beat')
    should_deliver = body.get('deliver', True)
    if type(should_deliver) is not bool:
        raise BusinessError('invalid_delivery', 'deliver must be a boolean')
    signal = issue_pulse(programs, ledger, session, beat).as_dict()
    delivery = deliver(signal) if should_deliver else {}
    return {'pulse': signal, 'delivery': delivery}


def handle_pulse_lookup(query, programs, ledger):
    session, beat = fields(query, 'session', 'beat')
    return {'pulse': read_public_pulse(programs, ledger, session, query_beat(beat)).as_dict()}
