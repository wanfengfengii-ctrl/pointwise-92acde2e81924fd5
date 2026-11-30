from dataclasses import dataclass

from art.origin import PageOrigin
from exhibit import BusinessError, Database, beat_number, decode, encode, fields, identifier, screen_side


@dataclass(frozen=True)
class ReportedActual:
    session: str
    beat: int
    side: str
    origin: PageOrigin

    def as_dict(self):
        return {'session': self.session, 'beat': self.beat, 'side': self.side, 'origin': self.origin.as_dict()}

    @classmethod
    def from_dict(cls, body):
        session, beat, side, origin = fields(body, 'session', 'beat', 'side', 'origin')
        return cls(identifier(session, 'session'), beat_number(beat), screen_side(side),
                   PageOrigin.from_dict(origin))


class ActualInbox:
    def __init__(self, path):
        self.db = Database(path)
        self.db.initialize('''
            CREATE TABLE IF NOT EXISTS actual_inbox (
                session TEXT NOT NULL,
                beat INTEGER NOT NULL,
                side TEXT NOT NULL,
                payload TEXT NOT NULL,
                PRIMARY KEY (session, beat, side)
            );
        ''')

    def accept(self, actual):
        key = (actual.session, actual.beat, actual.side)
        payload = encode(actual.as_dict())
        with self.db.write() as connection:
            row = connection.execute('SELECT payload FROM actual_inbox WHERE session=? AND beat=? AND side=?',
                                     key).fetchone()
            if row is not None:
                if row['payload'] != payload:
                    raise BusinessError('actual_conflict', 'The first actual for this screen and beat is retained', 409)
                return 'duplicate'
            connection.execute('INSERT INTO actual_inbox VALUES (?, ?, ?, ?)', (*key, payload))
            return 'accepted'

    def read_sides(self, session, beat):
        with self.db.read() as connection:
            rows = connection.execute('SELECT side, payload FROM actual_inbox WHERE session=? AND beat=?',
                                      (session, beat))
            return {row['side']: ReportedActual.from_dict(decode(row['payload'])) for row in rows}
