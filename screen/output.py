from dataclasses import dataclass

from art.layout import ProofPage
from exhibit import BusinessError, decode, encode
from screen.readiness import finish_claim, read_claim_for_pulse
from show.pulses import PublicPulse


@dataclass(frozen=True)
class ActualPage:
    session: str
    beat: int
    page: ProofPage

    def as_dict(self):
        return {'session': self.session, 'beat': self.beat, 'side': self.page.origin.side,
                **self.page.as_dict()}

    @classmethod
    def from_dict(cls, data):
        return cls(data['session'], data['beat'], ProofPage.from_dict(data))


def consume_pulse(pages, pulse: PublicPulse):
    signal = encode(pulse.as_dict())
    key = (pulse.session, pulse.beat)
    with pages.db.write() as connection:
        previous_output = connection.execute('SELECT pulse, actual FROM outputs WHERE session=? AND beat=?',
                                             key).fetchone()
        if previous_output is not None:
            if previous_output['pulse'] != signal:
                raise BusinessError('pulse_conflict', 'This beat has a different stored signal', 409)
            return ActualPage.from_dict(decode(previous_output['actual']))
        state = pages.state(connection, pulse.session)
        if state['last_beat'] != pulse.previous:
            raise BusinessError('screen_beat_order', 'The screen needs its preceding public beat first', 409)
        if pulse.decision is None:
            page = ProofPage.from_dict(decode(state['current_page']))
        else:
            expected_claim = pulse.decision['claims'][pages.side]
            page = read_claim_for_pulse(state, expected_claim)
        actual = ActualPage(pulse.session, pulse.beat, page)
        connection.execute('INSERT INTO outputs VALUES (?, ?, ?, ?)', (*key, signal, encode(actual.as_dict())))
        connection.execute('UPDATE screens SET current_page=?, last_beat=? WHERE session=?',
                           (encode(page.as_dict()), pulse.beat, pulse.session))
        finish_claim(connection, pulse.session, pulse.beat, state)
        return actual


def read_local_actual(pages, session, beat):
    with pages.db.read() as connection:
        row = connection.execute('SELECT actual FROM outputs WHERE session=? AND beat=?',
                                 (session, beat)).fetchone()
    if row is None:
        raise BusinessError('unknown_actual', 'This screen has no actual page at that beat', 404)
    return ActualPage.from_dict(decode(row['actual']))
