from art.layout import ProofPage
from exhibit import BusinessError, Database, decode, encode, screen_side


class ScreenPages:
    def __init__(self, path, side):
        self.side = screen_side(side)
        self.db = Database(path)
        self.db.initialize('''
            CREATE TABLE IF NOT EXISTS screens (
                session TEXT PRIMARY KEY,
                current_page TEXT NOT NULL,
                candidate TEXT,
                generation INTEGER NOT NULL DEFAULT 0,
                claim TEXT,
                last_beat INTEGER
            );
            CREATE TABLE IF NOT EXISTS outputs (
                session TEXT NOT NULL,
                beat INTEGER NOT NULL,
                pulse TEXT NOT NULL,
                actual TEXT NOT NULL,
                PRIMARY KEY (session, beat)
            );
        ''')

    def install_opening(self, session, page):
        if page.origin.side != self.side:
            raise BusinessError('wrong_screen', 'Opening page belongs to the other screen', 409)
        with self.db.write() as connection:
            connection.execute('''
                INSERT INTO screens(session, current_page) VALUES (?, ?)
                ON CONFLICT(session) DO NOTHING
            ''', (session, encode(page.as_dict())))

    @staticmethod
    def state(connection, session):
        row = connection.execute('SELECT * FROM screens WHERE session=?', (session,)).fetchone()
        if row is None:
            raise BusinessError('screen_uninitialized', 'Install the opening page first', 409)
        return row

    def read_current(self, session):
        with self.db.read() as connection:
            return ProofPage.from_dict(decode(self.state(connection, session)['current_page']))

    def read_candidate(self, session):
        with self.db.read() as connection:
            candidate = self.state(connection, session)['candidate']
        return decode(candidate) if candidate is not None else None

    def last_consumed_beat(self, session):
        with self.db.read() as connection:
            return self.state(connection, session)['last_beat']

    def replace_candidate(self, session, beat, page):
        if page.origin.side != self.side:
            raise BusinessError('wrong_screen', 'Candidate page belongs to the other screen', 409)
        with self.db.write() as connection:
            state = self.state(connection, session)
            if state['last_beat'] is not None and beat <= state['last_beat']:
                raise BusinessError('beat_consumed', 'The screen has already consumed this beat', 409)
            if state['claim'] is not None:
                raise BusinessError('candidate_held', 'The candidate is reserved until its public beat', 409)
            generation = state['generation'] + 1
            preparation = {'session': session, 'beat': beat, 'generation': generation,
                           'origin': page.origin.as_dict()}
            candidate = {'preparation': preparation, 'page': page.as_dict()}
            connection.execute('UPDATE screens SET candidate=?, generation=? WHERE session=?',
                               (encode(candidate), generation, session))
            return preparation
