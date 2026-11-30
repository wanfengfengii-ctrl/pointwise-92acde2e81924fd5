from dataclasses import dataclass

from art.layout import ProofPage
from art.origin import PageOrigin
from exhibit import BusinessError, beat_number, decode, encode, fields, identifier


@dataclass(frozen=True)
class PreparationRef:
    session: str
    beat: int
    generation: int
    origin: PageOrigin

    def as_dict(self):
        return {'session': self.session, 'beat': self.beat, 'generation': self.generation,
                'origin': self.origin.as_dict()}

    @classmethod
    def from_dict(cls, body):
        session, beat, generation, origin = fields(body, 'session', 'beat', 'generation', 'origin')
        return cls(identifier(session, 'session'), beat_number(beat), beat_number(generation),
                   PageOrigin.from_dict(origin))


@dataclass(frozen=True)
class ReadyClaim:
    request: str
    preparation: PreparationRef

    def as_dict(self):
        return {'request': self.request, 'preparation': self.preparation.as_dict()}

    @classmethod
    def from_dict(cls, body):
        request, preparation = fields(body, 'request', 'preparation')
        return cls(identifier(request, 'request'), PreparationRef.from_dict(preparation))


def claim_candidate(pages, claim):
    reference = claim.preparation
    if reference.origin.side != pages.side:
        raise BusinessError('wrong_screen', 'The requested preparation is for the other screen', 409)
    with pages.db.write() as connection:
        state = connection.execute('SELECT * FROM screens WHERE session=?', (reference.session,)).fetchone()
        if state is None or (state['last_beat'] is not None and reference.beat <= state['last_beat']):
            return None
        if state['candidate'] is None:
            return None
        candidate = decode(state['candidate'])
        if candidate['preparation'] != reference.as_dict():
            return None
        if state['claim'] is not None:
            return claim if decode(state['claim']) == claim.as_dict() else None
        connection.execute('UPDATE screens SET claim=? WHERE session=?',
                           (encode(claim.as_dict()), reference.session))
        return claim


def read_claim_for_pulse(state, expected_claim):
    if state['claim'] is None or state['candidate'] is None:
        raise BusinessError('missing_claim', 'The signal requires a locally reserved page', 409)
    candidate = decode(state['candidate'])
    page = ProofPage.from_dict(candidate['page'])
    if (decode(state['claim']) != expected_claim
            or candidate['preparation'] != expected_claim['preparation']
            or page.origin.as_dict() != expected_claim['preparation']['origin']):
        raise BusinessError('claim_mismatch', 'The reserved page does not match the public signal', 409)
    return page


def finish_claim(connection, session, beat, state):
    if state['candidate'] is None:
        return
    candidate_beat = decode(state['candidate'])['preparation']['beat']
    if candidate_beat <= beat:
        connection.execute('UPDATE screens SET candidate=NULL, claim=NULL WHERE session=?', (session,))
