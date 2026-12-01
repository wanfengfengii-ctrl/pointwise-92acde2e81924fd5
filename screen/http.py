from art.layout import ProofPage
from exhibit import BusinessError, fields, identifier, query_beat
from screen.output import consume_pulse, read_local_actual
from screen.readiness import ReadyClaim, claim_candidate
from screen.staging import stage_page
from show.pulses import PublicPulse


def handle_stage(body, proofs, programs, pages):
    session, beat, side, origin = fields(body, 'session', 'beat', 'side', 'origin')
    return stage_page(proofs, programs, pages, session, beat, side, origin).as_dict()


def accept_local_claim(body, pages):
    result = claim_candidate(pages, ReadyClaim.from_dict(body))
    return {'claim': result.as_dict() if result is not None else None}


def build_actual_report(actual):
    return {'session': actual.session, 'beat': actual.beat, 'side': actual.page.origin.side,
            'origin': actual.page.origin.as_dict()}


def _actual_response(actual):
    return {'actual': actual.as_dict(), 'report': build_actual_report(actual)}


def accept_public_pulse(body, pages):
    pulse = PublicPulse.from_dict(body)
    if pulse.guarded:
        raise BusinessError('guarded_signal_blocked',
                            'A guarded signal must be handled through /guarded-cut', 409)
    return _actual_response(consume_pulse(pages, pulse))


def handle_guarded_cut(body, pages, cuts):
    return cuts.handle(body, pages)


def handle_local_actual(query, pages):
    session, beat = fields(query, 'session', 'beat')
    actual = read_local_actual(pages, identifier(session, 'session'), query_beat(beat))
    return _actual_response(actual)


def handle_opening_install(body, pages):
    session, page = fields(body, 'session', 'page')
    pages.install_opening(identifier(session, 'session'), ProofPage.from_dict(page))
    return {'session': session, 'side': pages.side, 'status': 'initialized'}
