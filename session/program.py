from exhibit import BusinessError, Database, decode, encode, identifier
from session.schedule import extend_beat_order


def scene_list(values):
    if not isinstance(values, list):
        raise BusinessError('invalid_scenes', 'Expected an array of proof IDs')
    scenes = [identifier(value, 'proof') for value in values]
    if len(set(scenes)) != len(scenes):
        raise BusinessError('invalid_scenes', 'A proof may only appear once in the scene list')
    return scenes


class ProgramStore:
    def __init__(self, path, proofs, *, initialize=True):
        self.db = Database(path)
        self.proofs = proofs
        if initialize:
            self.db.initialize('''
                CREATE TABLE IF NOT EXISTS programs (
                    session TEXT PRIMARY KEY,
                    opening_input TEXT NOT NULL,
                    opening_receipt TEXT NOT NULL,
                    plan TEXT NOT NULL
                );
            ''')

    @staticmethod
    def _read_row(connection, session):
        row = connection.execute('SELECT * FROM programs WHERE session=?', (session,)).fetchone()
        if row is None:
            raise BusinessError('unknown_session', f'Unknown session {session}', 404)
        return row

    def register_opening(self, opening_input):
        session = opening_input['session']
        signature = encode(opening_input)
        with self.db.write() as connection:
            row = connection.execute('SELECT * FROM programs WHERE session=?', (session,)).fetchone()
            if row is not None:
                if row['opening_input'] != signature:
                    raise BusinessError('opening_conflict', 'The session already has another opening', 409)
                return decode(row['opening_receipt'])
            plan = dict(opening_input)
            plan['scenes'] = list(dict.fromkeys([plan['opening'], *plan['scenes']]))
            receipt = encode(plan)
            connection.execute('INSERT INTO programs VALUES (?, ?, ?, ?)', (session, signature, receipt, receipt))
            return plan

    def register_later_arrangement(self, session, beats, scenes):
        additions = scene_list(scenes)
        for proof in additions:
            self.proofs.read_pair(proof)
        with self.db.write() as connection:
            row = self._read_row(connection, session)
            plan = decode(row['plan'])
            plan['beats'] = extend_beat_order(plan['beats'], beats)
            plan['scenes'] = list(dict.fromkeys([*plan['scenes'], *additions]))
            connection.execute('UPDATE programs SET plan=? WHERE session=?', (encode(plan), session))
            return plan

    def read_program(self, session):
        with self.db.read() as connection:
            return decode(self._read_row(connection, session)['plan'])
