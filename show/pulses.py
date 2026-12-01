from dataclasses import dataclass

from exhibit import BusinessError, beat_number, fields, identifier
from session.queries import require_program_beat
from show.commitment import bound_decision


@dataclass(frozen=True)
class PublicPulse:
    session: str
    beat: int
    previous: int | None
    decision: dict | None
    guarded: bool = False

    def as_dict(self):
        signal = {'session': self.session, 'beat': self.beat, 'previous': self.previous,
                  'decision': self.decision}
        if self.guarded:
            signal['guarded'] = True
        return signal

    @classmethod
    def from_dict(cls, body):
        session, beat, previous, decision = fields(body, 'session', 'beat', 'previous', 'decision')
        identifier(session, 'session')
        beat_number(beat)
        if previous is not None and beat_number(previous) >= beat:
            raise BusinessError('invalid_previous', 'The preceding beat must be earlier than the signal')
        if decision is not None:
            request, proof, claims = fields(decision, 'request', 'proof', 'claims')
            decision = bound_decision(session, beat, request, proof, claims)
        guarded = body.get('guarded', False)
        if type(guarded) is not bool:
            raise BusinessError('invalid_guarded', 'guarded must be a boolean')
        return cls(session, beat, previous, decision, guarded)


def issue_pulse(programs, ledger, session, beat):
    program = require_program_beat(programs, session, beat)
    return PublicPulse.from_dict(ledger.record_public_pulse(session, beat, program['beats']))


def read_public_pulse(programs, ledger, session, beat):
    require_program_beat(programs, session, beat)
    return PublicPulse.from_dict(ledger.read_pulse(session, beat))
