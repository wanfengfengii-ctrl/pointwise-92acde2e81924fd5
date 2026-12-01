"""Desk-side closeout for a guarded screen cut."""
from exhibit import SIDES, BusinessError, Database, beat_number, decode, encode, fields, identifier
from guarded.receipts import validate_terminal, verify
from review.reconcile import reconcile_actuals
from session.schedule import previous_planned_beat


class GuardCloseStore:
    def __init__(self, path):
        self.db = Database(path)
        self.db.initialize('''
            CREATE TABLE IF NOT EXISTS guarded_closes (
                session TEXT NOT NULL,
                beat INTEGER NOT NULL,
                outcome TEXT NOT NULL,
                payload TEXT NOT NULL,
                PRIMARY KEY (session, beat)
            );
        ''')

    def close_beat(self, session, beat, receipts, ledger, inbox, programs, proofs):
        program = ledger.read_pulse(session, beat)
        if not program.get('guarded'):
            raise BusinessError('guard_not_issued', 'This beat was not issued as a guarded pulse', 409)
        terminals = self._validate_receipts(session, beat, receipts)
        outcomes = {side: receipt['outcome'] for side, receipt in terminals.items()}
        if len(set(outcomes.values())) != 1:
            raise BusinessError('terminal_conflict',
                                'The two screens report different final outcomes', 409)
        outcome = next(iter(outcomes.values()))
        with self.db.write() as connection:
            row = connection.execute('SELECT payload FROM guarded_closes WHERE session=? AND beat=?',
                                     (session, beat)).fetchone()
            if row is not None:
                previous = decode(row['payload'])
                if previous['outcome'] != outcome:
                    raise BusinessError('guard_close_conflict',
                                        'The beat was already closed with another result', 409)
                return previous, 'duplicate'
        reports = self._reports(session, beat, outcome, ledger, inbox, programs, proofs)
        result = {'session': session, 'beat': beat, 'outcome': outcome,
                  'reports': {side: reports[side] for side in SIDES}}
        with self.db.write() as connection:
            connection.execute('INSERT INTO guarded_closes VALUES (?, ?, ?, ?)',
                               (session, beat, outcome, encode(result)))
        ledger.mark_guarded_closed(session, beat)
        return result, 'accepted'

    @staticmethod
    def _validate_receipts(session, beat, receipts):
        terminals = {}
        for side in SIDES:
            if side not in receipts:
                raise BusinessError('guard_receipt_missing',
                                    f'The {side} terminal receipt has not arrived', 202)
            receipt = receipts[side]
            verify(receipt, side=side)
            if receipt.get('session') != session or beat_number(receipt.get('beat')) != beat:
                raise BusinessError('receipt_wrong_beat', 'A receipt belongs to another guarded beat', 409)
            validate_terminal(receipt)
            terminals[side] = receipt
        return terminals

    @staticmethod
    def _reports(session, beat, outcome, ledger, inbox, programs, proofs):
        decision_proof = ledger.read_pulse(session, beat)['decision']['proof']
        if outcome == 'switched':
            proof = decision_proof
        else:
            plan = programs.read_program(session)
            previous = previous_planned_beat(plan['beats'], beat)
            review = reconcile_actuals(session, previous, inbox.read_sides(session, previous))
            if review.status != 'reconciled':
                raise BusinessError('previous_beat_pending',
                                    f'The preceding beat {previous} has not been reconciled yet', 202)
            proof = review.proof
        reports = {}
        for side in SIDES:
            page = proofs.read_page(proof, side)
            reports[side] = {'session': session, 'beat': beat, 'side': side,
                             'origin': page.origin.as_dict()}
        return reports


def handle_guarded_close(body, closes, ledger, inbox, programs, proofs):
    session, beat, receipts = fields(body, 'session', 'beat', 'receipts')
    identifier(session, 'session')
    beat_number(beat)
    if not isinstance(receipts, dict) or set(receipts) - set(SIDES):
        raise BusinessError('invalid_receipts', 'receipts must be keyed by left and right')
    result, status = closes.close_beat(session, beat, receipts, ledger, inbox, programs, proofs)
    return {'status': status, **result}
