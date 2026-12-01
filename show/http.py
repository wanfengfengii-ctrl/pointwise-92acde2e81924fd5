from exhibit import BusinessError, beat_number, decode, fields, query_beat
from review.reconcile import reconcile_actuals
from session.queries import require_program_beat
from session.schedule import previous_planned_beat
from show.pulses import issue_pulse, read_public_pulse
from show.selection import read_selection_receipt, receive_preparation, select_scene


def handle_select(body, proofs, programs, ledger, request_claim):
    return select_scene(body, proofs, programs, ledger, request_claim)


def handle_selection_lookup(query, ledger):
    request, = fields(query, 'request')
    return read_selection_receipt(ledger, request)


def handle_preparation(body, proofs, programs, ledger):
    return receive_preparation(body, proofs, programs, ledger)


def _require_previous_reconciled(programs, inbox, ledger, session, beat):
    program = programs.read_program(session)
    previous = previous_planned_beat(program['beats'], beat)
    if previous is None:
        return
    review = reconcile_actuals(session, previous, inbox.read_sides(session, previous))
    if review.status != 'reconciled':
        raise BusinessError('previous_beat_pending',
                            f'The preceding beat {previous} has not been reconciled yet', 202,
                            {'review': review.as_dict()})


def handle_pulse(body, programs, ledger, deliver, inbox=None):
    session, beat = fields(body, 'session', 'beat')
    should_deliver = body.get('deliver', True)
    if type(should_deliver) is not bool:
        raise BusinessError('invalid_delivery', 'deliver must be a boolean')
    guarded = body.get('guarded', False)
    if type(guarded) is not bool:
        raise BusinessError('invalid_guarded', 'guarded must be a boolean')
    if guarded:
        if should_deliver:
            raise BusinessError('invalid_delivery', 'A guarded pulse must be issued with deliver=false')
        program = require_program_beat(programs, session, beat_number(beat))
        with ledger.db.read() as connection:
            existing = connection.execute(
                'SELECT payload FROM public_pulses WHERE session=? AND beat=?', (session, beat)).fetchone()
        if existing is None:
            open_guard = ledger.open_guarded_beat(session)
            if open_guard is not None:
                raise BusinessError('guard_unresolved',
                                    f'Guarded beat {open_guard} must be closed before another beat is issued',
                                    202, {'guarded_beat': open_guard})
            if ledger.confirmed_proof_at(session, beat) is None:
                raise BusinessError('cut_not_confirmed',
                                    'A guarded pulse needs a confirmed scene for the beat', 409)
            _require_previous_reconciled(programs, inbox, ledger, session, beat)
        signal = ledger.record_guarded_pulse(session, beat, program['beats'])
        return {'pulse': signal, 'delivery': {}}
    with ledger.db.read() as connection:
        existing = connection.execute(
            'SELECT payload FROM public_pulses WHERE session=? AND beat=?', (session, beat)).fetchone()
    if existing is not None and decode(existing['payload']).get('guarded'):
        raise BusinessError('pulse_mode_conflict',
                            'This beat was already issued as a guarded pulse', 409)
    open_guard = ledger.open_guarded_beat(session)
    if open_guard is not None and existing is None:
        raise BusinessError('guard_unresolved',
                            f'Guarded beat {open_guard} must be closed before another beat is issued',
                            202, {'guarded_beat': open_guard})
    signal = issue_pulse(programs, ledger, session, beat).as_dict()
    delivery = deliver(signal) if should_deliver else {}
    return {'pulse': signal, 'delivery': delivery}


def handle_pulse_lookup(query, programs, ledger):
    session, beat = fields(query, 'session', 'beat')
    return {'pulse': read_public_pulse(programs, ledger, session, query_beat(beat)).as_dict()}
