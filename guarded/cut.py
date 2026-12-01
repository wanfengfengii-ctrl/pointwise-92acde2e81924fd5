"""Screen-side state machine for a guarded screen cut."""
import os
from datetime import datetime, timedelta, timezone

from exhibit import BusinessError, Database, decode, encode, fields, identifier, screen_side
from guarded.receipts import (ACTIONS, find_evidence, parse_evidence, parse_signal,
                              require_evidence, sign)

ABORT_WINDOW_SECONDS = int(os.environ.get('GUARDED_ABORT_WINDOW_SECONDS', '300'))

# Routing rules published to every trusted caller on the station.
ACTION_ROUTES = {
    'inspect': {'screens': ('left', 'right'), 'requires': []},
    'cover': {'screens': ('left',), 'requires': []},
    'switch': {'screens': ('left', 'right'),
               'requires': ['left cover receipt before the right screen may switch',
                            'right switch receipt before the left screen restores']},
    'abort': {'screens': ('left', 'right'),
              'requires': ['the left screen aborts first',
                           'left abort receipt when acting on the right screen']},
    'restore': {'screens': ('left',),
                'requires': ['the opposite-screen terminal receipt naming the final outcome']},
}


def utc_now():
    return datetime.now(timezone.utc)


def isoformat(moment):
    return moment.astimezone(timezone.utc).isoformat().replace('+00:00', 'Z')


class GuardCutStore:
    def __init__(self, path, side, proofs):
        self.side = screen_side(side)
        self.proofs = proofs
        self.db = Database(path)
        self.db.initialize('''
            CREATE TABLE IF NOT EXISTS guarded_cuts (
                session TEXT NOT NULL,
                beat INTEGER NOT NULL,
                pulse TEXT NOT NULL,
                phase TEXT NOT NULL,
                decision TEXT,
                covered_at TEXT,
                abort_deadline TEXT,
                terminal_outcome TEXT,
                receipt TEXT,
                visible_page TEXT,
                PRIMARY KEY (session, beat)
            );
            CREATE TABLE IF NOT EXISTS guarded_requests (
                request TEXT PRIMARY KEY,
                session TEXT NOT NULL,
                beat INTEGER NOT NULL,
                action TEXT NOT NULL,
                body TEXT NOT NULL,
                status TEXT NOT NULL,
                receipt TEXT
            );
        ''')

    # -- helpers ---------------------------------------------------------

    def bulletin(self, row=None, deadline_override=None):
        deadline = None
        if row is not None and row['abort_deadline'] is not None:
            deadline = row['abort_deadline']
        elif deadline_override is not None:
            deadline = deadline_override
        return {
            'abort_deadline': deadline,
            'deadline_basis': ('abort is accepted while the left screen is covered and before the '
                               'cutoff; the cutoff is the right screen switch decision or the '
                               'published deadline, whichever comes first'),
            'cover_screen': 'left',
            'routes': ACTION_ROUTES,
            'receipts': {
                'claim': 'present the original receipt of a finished action through evidence',
                'inspect': 'inspect never changes state and issues no receipt',
            },
        }

    @staticmethod
    def _row(connection, session, beat):
        return connection.execute('SELECT * FROM guarded_cuts WHERE session=? AND beat=?',
                                  (session, beat)).fetchone()

    def _request(self, connection, request_id):
        return connection.execute('SELECT * FROM guarded_requests WHERE request=?',
                                  (request_id,)).fetchone()

    def _replay_or_conflict(self, connection, request_id, body):
        existing = self._request(connection, request_id)
        if existing is None:
            return None
        if existing['body'] != encode(body):
            raise BusinessError('request_conflict', 'The request ID already has other parameters', 409)
        return existing

    @staticmethod
    def _save_request(connection, request_id, body, action, status, receipt=None):
        connection.execute('''
            INSERT INTO guarded_requests VALUES (?, ?, ?, ?, ?, ?, ?)
        ''', (request_id, body['pulse']['session'], body['pulse']['beat'], action, encode(body),
              status, encode(receipt) if receipt is not None else None))

    def _visible_proof(self, connection, row, pages):
        if row['phase'] == 'covered':
            return None
        visible = row['visible_page']
        if visible is not None:
            return decode(visible)['origin']['proof']
        return pages.read_current(row['session']).origin.proof

    def _response(self, connection, row, pages, receipt=None, deadline_override=None):
        result = {'visible': self._visible_proof(connection, row, pages),
                  'bulletin': self.bulletin(row, deadline_override)}
        if receipt is not None:
            result['receipt'] = receipt
        return result

    def _pending(self, code, message, row, pages, connection):
        # Persist any pending work recorded before this checkpoint, then answer
        # 202 without rolling the whole transaction back.
        connection.commit()
        raise BusinessError(code, message, 202,
                            {'visible': self._visible_proof(connection, row, pages),
                             'bulletin': self.bulletin(row)})

    def _need(self, evidence, side, action, pulse, row, pages, connection):
        return require_evidence(evidence, side, action, pulse,
                                {'visible': self._visible_proof(connection, row, pages),
                                 'bulletin': self.bulletin(row)})

    def _issue(self, connection, row, action, outcome=None):
        receipt = {'session': row['session'], 'beat': row['beat'], 'side': self.side,
                  'action': action, 'pulse': decode(row['pulse'])}
        if row['abort_deadline'] is not None:
            receipt['abort_deadline'] = row['abort_deadline']
        if outcome is not None:
            receipt['outcome'] = outcome
        return sign(receipt)

    # -- entry point -----------------------------------------------------

    def handle(self, body, pages):
        pulse, request_id, action = self._parse(body)
        evidence = parse_evidence(body)
        for receipt in evidence:
            if receipt.get('session') != pulse.session or receipt.get('beat') != pulse.beat:
                raise BusinessError('receipt_wrong_beat',
                                    'An evidence receipt belongs to another guarded beat', 409)
        with self.db.write() as connection:
            replay = self._replay_or_conflict(connection, request_id, body)
            if replay is not None:
                return self._replay(connection, replay, pages)
            row = self._open_or_match(connection, pulse)
            if action == 'inspect':
                return {'visible': self._visible_proof(connection, row, pages),
                        'bulletin': self.bulletin(row)}
            handler = {
                'cover': self._cover,
                'switch': self._switch,
                'abort': self._abort,
                'restore': self._restore,
            }[action]
            return handler(connection, row, pulse, evidence, pages, request_id, body)

    def _parse(self, body):
        signal_body, request_id, action = fields(body, 'pulse', 'request', 'action')
        pulse = parse_signal(signal_body)
        identifier(request_id, 'request')
        if action not in ACTIONS and action != 'inspect':
            raise BusinessError('invalid_action', 'Expected cover, switch, abort, restore or inspect')
        return pulse, request_id, action

    def _replay(self, connection, replay, pages):
        row = self._row(connection, replay['session'], replay['beat'])
        if row['terminal_outcome'] is not None and replay['status'] != 'finished':
            raise BusinessError('terminal_conflict',
                                'The cut already reached a final outcome', 409)
        if replay['status'] == 'pending':
            self._pending('action_pending', 'The request is still waiting for evidence', row, pages, connection)
        if replay['status'] == 'superseded':
            raise BusinessError('terminal_conflict',
                                'The cut reached another final outcome before this request could finish', 409)
        receipt = decode(replay['receipt'])
        return self._response(connection, row, pages, receipt)

    def _open_or_match(self, connection, pulse):
        row = self._row(connection, pulse.session, pulse.beat)
        signal = encode(pulse.as_dict())
        if row is None:
            state = connection.execute('SELECT * FROM screens WHERE session=?',
                                       (pulse.session,)).fetchone()
            if state is None:
                raise BusinessError('screen_uninitialized', 'Install the opening page first', 409)
            if state['last_beat'] != pulse.previous:
                raise BusinessError('screen_beat_order', 'The screen needs its preceding public beat first', 409)
            current = connection.execute('SELECT current_page FROM screens WHERE session=?',
                                         (pulse.session,)).fetchone()
            connection.execute('''
                INSERT INTO guarded_cuts(session, beat, pulse, phase, decision, visible_page)
                VALUES (?, ?, ?, 'open', ?, ?)
            ''', (pulse.session, pulse.beat, signal, encode(pulse.decision), current['current_page']))
            row = self._row(connection, pulse.session, pulse.beat)
        elif row['pulse'] != signal:
            raise BusinessError('signal_conflict', 'A different guarded signal already opened this beat', 409)
        return row

    # -- actions ---------------------------------------------------------

    def _cover(self, connection, row, pulse, evidence, pages, request_id, body):
        if self.side != 'left':
            raise BusinessError('action_screen_mismatch', 'Only the left screen may be covered', 409)
        if row['phase'] != 'open':
            if row['terminal_outcome'] is not None:
                raise BusinessError('terminal_conflict', 'The cut already reached a final outcome', 409)
            raise BusinessError('already_covered', 'The left screen is already covered', 409)
        covered_at = utc_now()
        window = int(os.environ.get('GUARDED_ABORT_WINDOW_SECONDS', str(ABORT_WINDOW_SECONDS)))
        deadline = covered_at + timedelta(seconds=window)
        connection.execute('''
            UPDATE guarded_cuts SET phase='covered', covered_at=?, abort_deadline=?, visible_page=NULL
            WHERE session=? AND beat=?
        ''', (isoformat(covered_at), isoformat(deadline), pulse.session, pulse.beat))
        row = self._row(connection, pulse.session, pulse.beat)
        receipt = self._issue(connection, row, 'cover')
        self._save_request(connection, request_id, body, 'cover', 'finished', receipt)
        return self._response(connection, row, pages, receipt)

    def _before_deadline(self, row):
        if row['abort_deadline'] is None:
            return True
        deadline = datetime.fromisoformat(row['abort_deadline'].replace('Z', '+00:00'))
        return utc_now() <= deadline

    @staticmethod
    def _receipt_before_deadline(receipt):
        cutoff = receipt.get('abort_deadline')
        if cutoff is None:
            return True
        deadline = datetime.fromisoformat(cutoff.replace('Z', '+00:00'))
        return utc_now() <= deadline

    def _switch(self, connection, row, pulse, evidence, pages, request_id, body):
        if row['terminal_outcome'] is not None:
            raise BusinessError('terminal_conflict', 'The cut already reached a final outcome', 409)
        decision = decode(row['decision'])
        proof = decision['proof']
        if self.side == 'right':
            # The right screen learns that the left is covered only via the
            # original cover receipt carried across screens.
            cover_receipt = find_evidence(evidence, 'left', 'cover', pulse)
            if cover_receipt is None:
                self._save_request(connection, request_id, body, 'switch', 'pending')
                self._pending('evidence_missing',
                              'The left screen cover receipt is required', row, pages, connection)
            if cover_receipt.get('outcome') is not None:
                raise BusinessError('terminal_conflict', 'The cover receipt already names an outcome', 409)
            left_abort = find_evidence(evidence, 'left', 'abort', pulse)
            if left_abort is not None:
                raise BusinessError('terminal_conflict',
                                    'The left screen already aborted; switch and abort share one outcome', 409)
            if not self._receipt_before_deadline(cover_receipt):
                raise BusinessError('abort_deadline_passed', 'The abort cutoff has passed', 409)
            if cover_receipt.get('abort_deadline') is not None and row['abort_deadline'] is None:
                connection.execute(
                    'UPDATE guarded_cuts SET abort_deadline=? WHERE session=? AND beat=?',
                    (cover_receipt['abort_deadline'], pulse.session, pulse.beat))
                row = self._row(connection, pulse.session, pulse.beat)
            page = self.proofs.read_page(proof, 'right')
            return self._finish(connection, row, pulse, 'switch', 'switched', page, pages,
                                request_id, body,
                                deadline_override=cover_receipt.get('abort_deadline'))
        # Left screen: a switch only becomes real when the right side has decided.
        terminal = find_evidence(evidence, 'right', 'switch', pulse)
        if terminal is None:
            self._save_request(connection, request_id, body, 'switch', 'pending')
            self._pending('terminal_pending', 'A right screen switch receipt is required', row, pages, connection)
        if terminal.get('outcome') != 'switched':
            raise BusinessError('terminal_conflict', 'The carried receipt names a different outcome', 409)
        if row['phase'] != 'covered':
            raise BusinessError('screen_not_covered', 'Cover the left screen before restoring it', 409)
        page = self.proofs.read_page(proof, 'left')
        return self._finish(connection, row, pulse, 'switch', 'switched', page, pages,
                            request_id, body)

    def _abort(self, connection, row, pulse, evidence, pages, request_id, body):
        if row['terminal_outcome'] is not None:
            raise BusinessError('terminal_conflict', 'The cut already reached a final outcome', 409)
        if self.side == 'left':
            if row['phase'] != 'covered':
                raise BusinessError('screen_not_covered', 'Abort is only available while the left screen is covered',
                                    409)
            if not self._before_deadline(row):
                raise BusinessError('abort_deadline_passed', 'The abort cutoff has passed', 409)
            page = pages.read_current(pulse.session)
            return self._finish(connection, row, pulse, 'abort', 'aborted', page, pages,
                                request_id, body)
        # Right screen aborts only after the left screen aborted.
        abort_receipt = self._need(evidence, 'left', 'abort', pulse, row, pages, connection)
        if abort_receipt.get('outcome') != 'aborted':
            raise BusinessError('terminal_conflict', 'The carried receipt names a different outcome', 409)
        left_switch = find_evidence(evidence, 'left', 'switch', pulse)
        if left_switch is not None:
            raise BusinessError('terminal_conflict',
                                'The left screen already switched; switch and abort share one outcome', 409)
        if abort_receipt.get('abort_deadline') is not None and row['abort_deadline'] is None:
            connection.execute(
                'UPDATE guarded_cuts SET abort_deadline=? WHERE session=? AND beat=?',
                (abort_receipt['abort_deadline'], pulse.session, pulse.beat))
            row = self._row(connection, pulse.session, pulse.beat)
        page = pages.read_current(pulse.session)
        return self._finish(connection, row, pulse, 'abort', 'aborted', page, pages,
                            request_id, body,
                            deadline_override=abort_receipt.get('abort_deadline'))

    def _restore(self, connection, row, pulse, evidence, pages, request_id, body):
        if row['terminal_outcome'] is not None:
            raise BusinessError('terminal_conflict', 'The cut already reached a final outcome', 409)
        if self.side != 'left':
            raise BusinessError('action_screen_mismatch',
                                'Only the covered left screen is restored through restore', 409)
        if row['phase'] != 'covered':
            raise BusinessError('screen_not_covered', 'The left screen is not covered', 409)
        terminal = find_evidence(evidence, 'right', 'switch', pulse)
        if terminal is None:
            terminal = find_evidence(evidence, 'right', 'abort', pulse)
        if terminal is None:
            self._save_request(connection, request_id, body, 'restore', 'pending')
            self._pending('terminal_pending',
                          'The right screen terminal receipt is required', row, pages, connection)
        decision = decode(row['decision'])
        if terminal['outcome'] == 'switched':
            page = self.proofs.read_page(decision['proof'], 'left')
        elif terminal['outcome'] == 'aborted':
            # The right screen only aborts after a valid left abort receipt, so
            # the abort outcome is already settled; the left keeps its old page.
            page = pages.read_current(pulse.session)
        else:
            raise BusinessError('terminal_conflict', 'The carried receipt names an unknown outcome', 409)
        return self._finish(connection, row, pulse, 'restore', terminal['outcome'], page, pages,
                            request_id, body)

    def _finish(self, connection, row, pulse, action, outcome, page, pages,
                request_id, body, *, deadline_override=None):
        if page.origin.side != self.side:
            raise BusinessError('wrong_screen', 'The terminal page belongs to the other screen', 409)
        self._write_output(connection, pulse, page, row)
        receipt = self._issue(connection, row, action, outcome)
        phase = 'visible'
        connection.execute('''
            UPDATE guarded_cuts SET phase=?, terminal_outcome=?, receipt=? WHERE session=? AND beat=?
        ''', (phase, outcome, encode(receipt), pulse.session, pulse.beat))
        self._save_request(connection, request_id, body, action, 'finished', receipt)
        connection.execute('''
            UPDATE guarded_requests SET status='superseded'
            WHERE session=? AND beat=? AND status='pending' AND request<>?
        ''', (pulse.session, pulse.beat, request_id))
        row = self._row(connection, pulse.session, pulse.beat)
        return self._response(connection, row, pages, receipt, deadline_override)

    def _write_output(self, connection, pulse, page, row):
        key = (pulse.session, pulse.beat)
        previous_output = connection.execute(
            'SELECT pulse, actual FROM outputs WHERE session=? AND beat=?', key).fetchone()
        signal = encode(pulse.as_dict())
        actual = {'session': pulse.session, 'beat': pulse.beat, 'side': self.side,
                  **page.as_dict()}
        if previous_output is not None:
            if previous_output['pulse'] != signal:
                raise BusinessError('pulse_conflict', 'This beat has a different stored signal', 409)
        else:
            connection.execute('INSERT INTO outputs VALUES (?, ?, ?, ?)',
                               (*key, signal, encode(actual)))
        connection.execute('UPDATE screens SET current_page=?, last_beat=?, candidate=NULL, claim=NULL '
                           'WHERE session=?', (encode(page.as_dict()), pulse.beat, pulse.session))
        connection.execute('UPDATE guarded_cuts SET visible_page=? WHERE session=? AND beat=?',
                           (encode(page.as_dict()), pulse.session, pulse.beat))
