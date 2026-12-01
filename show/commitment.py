from art.origin import PageOrigin, same_proof_pair
from exhibit import SIDES, BusinessError, Database, beat_number, decode, encode, fields, identifier
from session.schedule import next_unissued_beat, previous_planned_beat


def bound_decision(session, beat, request, proof, claims):
    identifier(request, 'request')
    identifier(proof, 'proof')
    if not isinstance(claims, dict) or set(claims) != set(SIDES):
        raise BusinessError('incomplete_claims', 'A decision requires exactly one claim from each screen', 409)
    origins = []
    bound = {}
    for side in SIDES:
        owner, preparation = fields(claims[side], 'request', 'preparation')
        target, number, generation, source = fields(preparation, 'session', 'beat', 'generation', 'origin')
        origin = PageOrigin.from_dict(source)
        beat_number(generation)
        if (owner != request or target != session or beat_number(number) != beat
                or origin.side != side or origin.proof != proof):
            raise BusinessError('inconsistent_claim', 'A claim differs from the requested scene and beat', 409)
        origins.append(origin)
        bound[side] = {'request': request, 'preparation': {'session': session, 'beat': beat,
                       'generation': generation, 'origin': origin.as_dict()}}
    if not same_proof_pair(*origins):
        raise BusinessError('inconsistent_claim', 'The claims do not form a proof pair', 409)
    return {'request': request, 'proof': proof, 'claims': bound}


class ShowLedger:
    def __init__(self, path):
        self.db = Database(path)
        self.db.initialize('''
            CREATE TABLE IF NOT EXISTS preparations (
                session TEXT NOT NULL,
                side TEXT NOT NULL,
                generation INTEGER NOT NULL,
                beat INTEGER NOT NULL,
                proof TEXT NOT NULL,
                payload TEXT NOT NULL,
                PRIMARY KEY (session, side, generation)
            );
            CREATE INDEX IF NOT EXISTS preparations_by_page
                ON preparations(session, beat, proof, side, generation);
            CREATE TABLE IF NOT EXISTS selections (
                request TEXT PRIMARY KEY,
                session TEXT NOT NULL,
                beat INTEGER NOT NULL,
                proof TEXT NOT NULL,
                status TEXT NOT NULL,
                decision TEXT
            );
            CREATE UNIQUE INDEX IF NOT EXISTS one_confirmed_scene
                ON selections(session, beat) WHERE status = 'confirmed';
            CREATE TABLE IF NOT EXISTS public_pulses (
                session TEXT NOT NULL,
                beat INTEGER NOT NULL,
                payload TEXT NOT NULL,
                guarded INTEGER NOT NULL DEFAULT 0,
                closed INTEGER NOT NULL DEFAULT 0,
                PRIMARY KEY (session, beat)
            );
        ''')

    def record_preparation(self, reference):
        origin = reference['origin']
        key = (reference['session'], origin['side'], reference['generation'])
        payload = encode(reference)
        with self.db.write() as connection:
            row = connection.execute('''
                SELECT payload FROM preparations WHERE session=? AND side=? AND generation=?
            ''', key).fetchone()
            if row is not None:
                if row['payload'] != payload:
                    raise BusinessError('preparation_conflict', 'This preparation identity has another page', 409)
                return 'duplicate'
            connection.execute('INSERT INTO preparations VALUES (?, ?, ?, ?, ?, ?)',
                               (*key, reference['beat'], origin['proof'], payload))
            return 'accepted'

    def read_preparations(self, session, beat, proof):
        latest = {}
        with self.db.read() as connection:
            for side in SIDES:
                row = connection.execute('''
                    SELECT payload FROM preparations WHERE session=? AND beat=? AND proof=? AND side=?
                    ORDER BY generation DESC LIMIT 1
                ''', (session, beat, proof, side)).fetchone()
                if row is not None:
                    latest[side] = decode(row['payload'])
        return latest

    @staticmethod
    def _confirmed(connection, session, beat):
        return connection.execute('''
            SELECT decision FROM selections WHERE session=? AND beat=? AND status='confirmed'
        ''', (session, beat)).fetchone()

    @staticmethod
    def _pulse(connection, session, beat):
        return connection.execute('SELECT payload FROM public_pulses WHERE session=? AND beat=?',
                                  (session, beat)).fetchone()

    @staticmethod
    def _receipt(connection, request):
        row = connection.execute('SELECT * FROM selections WHERE request=?', (request,)).fetchone()
        if row is None:
            return None
        receipt = dict(row)
        receipt['decision'] = decode(receipt['decision']) if receipt['decision'] is not None else None
        return receipt

    def record_request(self, request, session, beat, proof):
        with self.db.write() as connection:
            receipt = self._receipt(connection, request)
            if receipt is not None:
                if (receipt['session'], receipt['beat'], receipt['proof']) != (session, beat, proof):
                    raise BusinessError('request_conflict', 'The request ID already has other parameters', 409)
                return receipt
            closed = self._pulse(connection, session, beat) or self._confirmed(connection, session, beat)
            status = 'not_aired' if closed is not None else 'pending'
            connection.execute('INSERT INTO selections VALUES (?, ?, ?, ?, ?, NULL)',
                               (request, session, beat, proof, status))
            return self._receipt(connection, request)

    def read_receipt(self, request):
        with self.db.read() as connection:
            receipt = self._receipt(connection, request)
        if receipt is None:
            raise BusinessError('unknown_request', 'Unknown selection request', 404)
        return receipt

    def confirm_scene(self, request, claims):
        with self.db.write() as connection:
            receipt = self._receipt(connection, request)
            if receipt is None:
                raise BusinessError('unknown_request', 'Unknown selection request', 404)
            if receipt['status'] != 'pending':
                return receipt
            session, beat, proof = receipt['session'], receipt['beat'], receipt['proof']
            if self._pulse(connection, session, beat) or self._confirmed(connection, session, beat):
                connection.execute('UPDATE selections SET status=? WHERE request=?', ('not_aired', request))
                return self._receipt(connection, request)
            decision = bound_decision(session, beat, request, proof, claims)
            connection.execute("UPDATE selections SET status='confirmed', decision=? WHERE request=?",
                               (encode(decision), request))
            self._close_pending(connection, session, beat)
            return self._receipt(connection, request)

    @staticmethod
    def _close_pending(connection, session, beat):
        connection.execute('''
            UPDATE selections SET status='not_aired' WHERE session=? AND beat=? AND status='pending'
        ''', (session, beat))

    def record_public_pulse(self, session, beat, schedule):
        with self.db.write() as connection:
            existing = self._pulse(connection, session, beat)
            if existing is not None:
                return decode(existing['payload'])
            rows = connection.execute('SELECT beat FROM public_pulses WHERE session=?', (session,))
            next_beat = next_unissued_beat(schedule, {row['beat'] for row in rows})
            if next_beat != beat:
                raise BusinessError('beat_out_of_order', f'The next unissued beat is {next_beat}', 409)
            confirmed = self._confirmed(connection, session, beat)
            pulse = {'session': session, 'beat': beat, 'previous': previous_planned_beat(schedule, beat),
                     'decision': decode(confirmed['decision']) if confirmed is not None else None}
            connection.execute('INSERT INTO public_pulses VALUES (?, ?, ?, 0, 0)',
                               (session, beat, encode(pulse)))
            self._close_pending(connection, session, beat)
            return pulse

    def record_guarded_pulse(self, session, beat, schedule):
        with self.db.write() as connection:
            existing = self._pulse(connection, session, beat)
            if existing is not None:
                payload = decode(existing['payload'])
                if not payload.get('guarded'):
                    raise BusinessError('pulse_mode_conflict',
                                        'This beat was already issued as an ordinary public pulse', 409)
                return payload
            rows = connection.execute('SELECT beat FROM public_pulses WHERE session=?', (session,))
            issued = {row['beat'] for row in rows}
            next_beat = next_unissued_beat(schedule, issued)
            if next_beat != beat:
                raise BusinessError('beat_out_of_order', f'The next unissued beat is {next_beat}', 409)
            other_guard = connection.execute(
                'SELECT beat FROM public_pulses WHERE session=? AND guarded=1 AND closed=0',
                (session,)).fetchone()
            if other_guard is not None:
                raise BusinessError('guard_already_issued',
                                    f'The session already has guarded beat {other_guard["beat"]}', 409)
            confirmed = self._confirmed(connection, session, beat)
            if confirmed is None:
                raise BusinessError('cut_not_confirmed', 'The guarded beat has no confirmed scene', 409)
            pulse = {'session': session, 'beat': beat,
                     'previous': previous_planned_beat(schedule, beat),
                     'decision': decode(confirmed['decision']), 'guarded': True}
            connection.execute('INSERT INTO public_pulses VALUES (?, ?, ?, 1, 0)',
                               (session, beat, encode(pulse)))
            self._close_pending(connection, session, beat)
            return pulse

    def read_pulse(self, session, beat):
        with self.db.read() as connection:
            row = self._pulse(connection, session, beat)
        if row is None:
            raise BusinessError('pulse_not_issued', 'The public beat has not been issued', 404)
        return decode(row['payload'])

    def open_guarded_beat(self, session):
        """Return the still-open guarded beat, if any."""
        with self.db.read() as connection:
            row = connection.execute(
                'SELECT beat FROM public_pulses WHERE session=? AND guarded=1 AND closed=0 ORDER BY beat',
                (session,)).fetchone()
        return None if row is None else row['beat']

    def mark_guarded_closed(self, session, beat):
        with self.db.write() as connection:
            connection.execute(
                'UPDATE public_pulses SET closed=1 WHERE session=? AND beat=? AND guarded=1',
                (session, beat))

    def confirmed_proof_at(self, session, beat):
        with self.db.read() as connection:
            row = self._confirmed(connection, session, beat)
        if row is None:
            return None
        return decode(row['decision'])['proof']
