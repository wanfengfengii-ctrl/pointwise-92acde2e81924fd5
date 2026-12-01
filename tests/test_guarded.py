import os

from exhibit import SIDES
from guarded_fixture import prepare_cut
from tests.workflow import Workflow, WorkflowCase


def cut_body(pulse, request, action, evidence=None):
    body = {'pulse': pulse, 'request': request, 'action': action}
    if evidence is not None:
        body['evidence'] = evidence
    return body


class GuardedCutCase(WorkflowCase):
    def setUp(self):
        super().setUp()
        prepare_cut(self.app)
        self.pulse = self.app.desk('POST', '/pulses', {
            'session': self.app.session, 'beat': 12, 'deliver': False, 'guarded': True})['pulse']

    def guarded(self, side, request, action, evidence=None, *, status=200):
        return self.app.call(side, 'POST', '/guarded-cut',
                             cut_body(self.pulse, request, action, evidence), status=status)

    def inspect(self, side, request='q'):
        return self.guarded(side, request, 'inspect')

    def cover(self):
        return self.guarded('left', 'r-cover', 'cover')['receipt']

    def switch_right(self, cover_receipt):
        return self.guarded('right', 'r-switch-r', 'switch', [cover_receipt])['receipt']

    def restore_left(self, right_terminal):
        return self.guarded('left', 'r-restore-l', 'restore', [right_terminal])['receipt']

    def close(self, left_terminal, right_terminal, *, status=200):
        return self.app.desk('POST', '/guarded-close', {
            'session': self.app.session, 'beat': 12,
            'receipts': {'left': left_terminal, 'right': right_terminal}}, status=status)

class GuardedIssueTests(WorkflowCase):
    def setUp(self):
        super().setUp()
        self.app.open(beats=(11, 12, 14))
        self.app.pulse(11)
        self.app.stage_pair('B')
        self.app.select()

    def reconcile(self, beat):
        for side in SIDES:
            self.app.receive(self.app.lookup('/local-actual', beat, role=side)['report'])

    def test_guard_needs_reconciled_previous_beat(self):
        pending = self.app.desk('POST', '/pulses', {
            'session': self.app.session, 'beat': 12, 'deliver': False, 'guarded': True}, status=202)
        self.assertEqual(pending['error']['code'], 'previous_beat_pending')
        self.assertEqual(pending['error']['review']['missing'], ['left', 'right'])
        self.reconcile(11)
        issued = self.app.desk('POST', '/pulses', {
            'session': self.app.session, 'beat': 12, 'deliver': False, 'guarded': True})
        self.assertEqual(issued['delivery'], {})
        self.assertTrue(issued['pulse']['guarded'])
        self.assertEqual(issued['pulse']['decision']['proof'], self.app.proof('B'))
        # Readback and re-post return the same original signal.
        self.assertEqual(self.app.lookup('/pulses', 12)['pulse'], issued['pulse'])
        replayed = self.app.desk('POST', '/pulses', {
            'session': self.app.session, 'beat': 12, 'deliver': False, 'guarded': True})
        self.assertEqual(replayed, issued)

    def test_guard_requires_deliver_false_and_confirmation(self):
        self.reconcile(11)
        bad_delivery = self.app.desk('POST', '/pulses', {
            'session': self.app.session, 'beat': 12, 'deliver': True, 'guarded': True}, status=400)
        self.assertEqual(bad_delivery['error']['code'], 'invalid_delivery')
        # An unconfirmed beat cannot be guarded.
        early = self.app.desk('POST', '/pulses', {
            'session': self.app.session, 'beat': 14, 'deliver': False, 'guarded': True}, status=409)
        self.assertEqual(early['error']['code'], 'cut_not_confirmed')

    def test_one_guard_per_session_and_mode_conflicts(self):
        self.reconcile(11)
        self.app.desk('POST', '/pulses', {
            'session': self.app.session, 'beat': 12, 'deliver': False, 'guarded': True})
        # Ordinary pulse while the guard is unresolved -> 202.
        blocked = self.app.pulse(14, deliver=False, status=202)
        self.assertEqual(blocked['error']['code'], 'guard_unresolved')
        self.assertEqual(blocked['error']['guarded_beat'], 12)
        # Re-issuing the same beat as ordinary -> 409 mode conflict.
        mode = self.app.pulse(12, deliver=False, status=409)
        self.assertEqual(mode['error']['code'], 'pulse_mode_conflict')
        # A second guarded beat also stays blocked.
        second = self.app.desk('POST', '/pulses', {
            'session': self.app.session, 'beat': 14, 'deliver': False, 'guarded': True}, status=202)
        self.assertEqual(second['error']['code'], 'guard_unresolved')

    def test_ordinary_then_guarded_mode_conflict(self):
        self.reconcile(11)
        self.app.pulse(12, deliver=False)
        guarded = self.app.desk('POST', '/pulses', {
            'session': self.app.session, 'beat': 12, 'deliver': False, 'guarded': True}, status=409)
        self.assertEqual(guarded['error']['code'], 'pulse_mode_conflict')

    def test_guarded_signal_rejected_by_public_pulse(self):
        self.reconcile(11)
        pulse = self.app.desk('POST', '/pulses', {
            'session': self.app.session, 'beat': 12, 'deliver': False, 'guarded': True})['pulse']
        for side in SIDES:
            refused = self.app.deliver(side, pulse, status=409)
            self.assertEqual(refused['error']['code'], 'guarded_signal_blocked')


class GuardedSwitchTests(GuardedCutCase):
    def test_visibility_invariants_throughout_the_cut(self):
        proof_a, proof_b = self.app.proof('A'), self.app.proof('B')
        # Both visible and identical before the cover.
        visible = {side: self.inspect(side)['visible'] for side in SIDES}
        self.assertEqual(visible, {'left': proof_a, 'right': proof_a})
        self.cover()
        # At least one screen stays visible; the covered screen shows null.
        covered = {side: self.inspect(side)['visible'] for side in SIDES}
        self.assertIsNone(covered['left'])
        self.assertEqual(covered['right'], proof_a)
        right_terminal = self.switch_right(self.cover())
        mid = {side: self.inspect(side)['visible'] for side in SIDES}
        self.assertIsNone(mid['left'])
        self.assertEqual(mid['right'], proof_b)
        self.restore_left(right_terminal)
        final = {side: self.inspect(side)['visible'] for side in SIDES}
        self.assertEqual(final, {'left': proof_b, 'right': proof_b})

    def test_full_switch_flow(self):
        # Right screen cannot switch before the left is covered.
        pending = self.guarded('right', 'r-early', 'switch', status=202)
        self.assertEqual(pending['error']['code'], 'evidence_missing')
        self.assertEqual(pending['error']['visible'], self.app.proof('A'))
        for side in SIDES:
            self.assertEqual(self.inspect(side)['visible'], self.app.proof('A'))
        cover_receipt = self.cover()
        self.assertEqual(self.inspect('left')['visible'], None)
        self.assertEqual(self.inspect('right')['visible'], self.app.proof('A'))
        self.assertIsNotNone(self.inspect('left')['bulletin']['abort_deadline'])
        # Cover is only valid on the left screen.
        self.assertEqual(self.guarded('right', 'r-bad', 'cover', status=409)['error']['code'],
                         'action_screen_mismatch')
        right_terminal = self.switch_right(cover_receipt)
        self.assertEqual(right_terminal['outcome'], 'switched')
        self.assertEqual(self.inspect('right')['visible'], self.app.proof('B'))
        left_terminal = self.restore_left(right_terminal)
        self.assertEqual(left_terminal['outcome'], 'switched')
        self.assertEqual(self.inspect('left')['visible'], self.app.proof('B'))
        for side in SIDES:
            actual = self.app.lookup('/local-actual', 12, role=side)
            self.assertEqual(actual['actual']['origin']['proof'], self.app.proof('B'))
        closed = self.close(left_terminal, right_terminal)
        self.assertEqual(closed['outcome'], 'switched')
        again = self.close(left_terminal, right_terminal)
        self.assertEqual(again['status'], 'duplicate')
        self.assertEqual(again['reports'], closed['reports'])
        for side in SIDES:
            self.app.receive(closed['reports'][side])
        review = self.app.lookup('/reviews', 12)
        self.assertEqual((review['status'], review['proof']),
                         ('reconciled', self.app.proof('B')))
        # The following beat can now air and continues showing B.
        following = self.app.pulse(14)
        for side in SIDES:
            self.assertEqual(following['delivery'][side]['actual']['origin']['proof'],
                             self.app.proof('B'))

    def test_replay_reclaims_receipts_and_conflicts_on_changed_params(self):
        cover_receipt = self.cover()
        replayed = self.guarded('left', 'r-cover', 'cover')
        self.assertEqual(replayed['receipt'], cover_receipt)
        changed = self.guarded('left', 'r-cover', 'switch', status=409)
        self.assertEqual(changed['error']['code'], 'request_conflict')
        right_terminal = self.switch_right(cover_receipt)
        # Same request and body on the right reclaims its receipt.
        replayed_right = self.guarded('right', 'r-switch-r', 'switch', [cover_receipt])
        self.assertEqual(replayed_right['receipt'], right_terminal)
        left_terminal = self.restore_left(right_terminal)
        # A finished beat rejects further terminal actions.
        late = self.guarded('left', 'r-late', 'abort', status=409)
        self.assertEqual(late['error']['code'], 'terminal_conflict')
        self.close(left_terminal, right_terminal)

    def test_cross_screen_evidence_is_verified(self):
        self.cover()
        tampered = dict(self.cover())
        tampered['side'] = 'right'
        refused = self.guarded('right', 'r-tampered', 'switch', [tampered], status=409)
        self.assertEqual(refused['error']['code'], 'receipt_tampered')
        foreign = {**self.cover(), 'beat': 14}
        # Re-sign the altered object so its own token is valid, but it no longer matches the beat.
        from guarded.receipts import sign
        foreign = sign(foreign)
        wrong_beat = self.guarded('right', 'r-foreign', 'switch', [foreign], status=409)
        self.assertEqual(wrong_beat['error']['code'], 'receipt_wrong_beat')

    def test_screens_finish_with_desk_stopped(self):
        cover_receipt = self.cover()
        self.app.stack.stop('desk')
        try:
            right_terminal = self.switch_right(cover_receipt)
            left_terminal = self.restore_left(right_terminal)
        finally:
            self.app.stack.start('desk')
        closed = self.close(left_terminal, right_terminal)
        self.assertEqual(closed['outcome'], 'switched')

    def test_screen_restart_preserves_guarded_progress(self):
        cover_receipt = self.cover()
        right_terminal = self.switch_right(cover_receipt)
        self.app.restart('left')
        self.assertEqual(self.inspect('left')['visible'], None)
        left_terminal = self.restore_left(right_terminal)
        self.app.restart('right')
        self.assertEqual(self.inspect('right')['visible'], self.app.proof('B'))
        self.close(left_terminal, right_terminal)


class GuardedAbortTests(GuardedCutCase):
    def test_abort_keeps_old_proof_on_both_screens(self):
        cover_receipt = self.cover()
        left_terminal = self.guarded('left', 'r-abort-l', 'abort')['receipt']
        self.assertEqual(left_terminal['outcome'], 'aborted')
        self.assertEqual(self.inspect('left')['visible'], self.app.proof('A'))
        # A switch after the abort decision is rejected.
        conflict = self.guarded('right', 'r-switch-late', 'switch',
                                [cover_receipt, left_terminal], status=409)
        self.assertEqual(conflict['error']['code'], 'terminal_conflict')
        right_terminal = self.guarded('right', 'r-abort-r', 'abort', [left_terminal])['receipt']
        self.assertEqual(self.inspect('right')['visible'], self.app.proof('A'))
        closed = self.close(left_terminal, right_terminal)
        self.assertEqual(closed['outcome'], 'aborted')
        for side in SIDES:
            self.assertEqual(closed['reports'][side]['origin']['proof'], self.app.proof('A'))
            self.app.receive(closed['reports'][side])
        review = self.app.lookup('/reviews', 12)
        self.assertEqual((review['status'], review['proof']),
                         ('reconciled', self.app.proof('A')))

    def test_held_switch_settles_after_abort_outcome(self):
        cover_receipt = self.cover()
        # The right screen holds a switch request before the left aborts.
        held = self.guarded('right', 'r-held', 'switch', status=202)
        self.assertEqual(held['error']['code'], 'evidence_missing')
        left_terminal = self.guarded('left', 'r-abort-l', 'abort')['receipt']
        # Replaying the held request without the abort receipt still waits.
        again = self.guarded('right', 'r-held', 'switch', status=202)
        self.assertEqual(again['error']['code'], 'action_pending')
        # Presenting the abort decision alongside the cover blocks the switch.
        blocked = self.guarded('right', 'r-held-2', 'switch',
                               [cover_receipt, left_terminal], status=409)
        self.assertEqual(blocked['error']['code'], 'terminal_conflict')
        right_terminal = self.guarded('right', 'r-abort-r', 'abort', [left_terminal])['receipt']
        self.close(left_terminal, right_terminal)

    def test_abort_requires_cover_and_deadline(self):
        no_cover = self.guarded('left', 'r-abort-l', 'abort', status=409)
        self.assertEqual(no_cover['error']['code'], 'screen_not_covered')
        self.cover()
        deadline = self.inspect('left')['bulletin']['abort_deadline']
        self.guarded('left', 'r-abort-l', 'abort')
        # The same screen cannot decide twice.
        duplicate = self.guarded('left', 'r-abort-again', 'switch', status=409)
        self.assertEqual(duplicate['error']['code'], 'terminal_conflict')
        self.assertIn('Z', deadline)

    def test_abort_after_cutoff_is_refused(self):
        previous = os.environ.get('GUARDED_ABORT_WINDOW_SECONDS')
        os.environ['GUARDED_ABORT_WINDOW_SECONDS'] = '0'
        try:
            with Workflow() as app:
                prepare_cut(app)
                pulse = app.desk('POST', '/pulses', {
                    'session': app.session, 'beat': 12, 'deliver': False,
                    'guarded': True})['pulse']
                app.call('left', 'POST', '/guarded-cut', cut_body(pulse, 'r-cover', 'cover'))
                late = app.call('left', 'POST', '/guarded-cut',
                                cut_body(pulse, 'r-abort-l', 'abort'), status=409)
                self.assertEqual(late['error']['code'], 'abort_deadline_passed')
        finally:
            if previous is None:
                del os.environ['GUARDED_ABORT_WINDOW_SECONDS']
            else:
                os.environ['GUARDED_ABORT_WINDOW_SECONDS'] = previous


class GuardedCloseTests(GuardedCutCase):
    def _switched_terminals(self):
        cover_receipt = self.cover()
        right_terminal = self.switch_right(cover_receipt)
        left_terminal = self.restore_left(right_terminal)
        return left_terminal, right_terminal

    def test_missing_receipt_returns_202(self):
        _, right_terminal = self._switched_terminals()
        missing = self.app.desk('POST', '/guarded-close', {
            'session': self.app.session, 'beat': 12,
            'receipts': {'right': right_terminal}}, status=202)
        self.assertEqual(missing['error']['code'], 'guard_receipt_missing')

    def test_receipts_must_match_their_screen_and_beat(self):
        left_terminal, right_terminal = self._switched_terminals()
        swapped = self.app.desk('POST', '/guarded-close', {
            'session': self.app.session, 'beat': 12,
            'receipts': {'left': right_terminal, 'right': left_terminal}}, status=409)
        self.assertEqual(swapped['error']['code'], 'receipt_wrong_screen')
        other_beat = {**left_terminal, 'beat': 14}
        from guarded.receipts import sign
        other_beat = sign(other_beat)
        wrong = self.close(other_beat, right_terminal, status=409)
        self.assertEqual(wrong['error']['code'], 'receipt_wrong_beat')

    def test_conflicting_outcomes_are_rejected(self):
        cover_receipt = self.cover()
        right_terminal = self.switch_right(cover_receipt)
        left_abort = self.guarded('left', 'r-abort-l', 'abort')['receipt']
        # Locally the left can abort even though the right switched only if no
        # conflicting evidence is presented; close must then reject the mismatch.
        conflict = self.close(left_abort, right_terminal, status=409)
        self.assertEqual(conflict['error']['code'], 'terminal_conflict')

    def test_unknown_or_ordinary_beat_close(self):
        left_terminal, right_terminal = self._switched_terminals()
        unknown = self.app.desk('POST', '/guarded-close', {
            'session': self.app.session, 'beat': 99,
            'receipts': {'left': left_terminal, 'right': right_terminal}}, status=404)
        self.assertEqual(unknown['error']['code'], 'pulse_not_issued')


class SecondGuardTests(GuardedCutCase):
    def test_a_new_guard_is_allowed_after_closeout(self):
        cover_receipt = self.cover()
        right_terminal = self.switch_right(cover_receipt)
        left_terminal = self.restore_left(right_terminal)
        self.close(left_terminal, right_terminal)
        for side in SIDES:
            self.app.receive(self.app.lookup('/local-actual', 12, role=side)['report'])
        # Beat 14 continues B; stage and confirm a C scene for a second guarded cut.
        self.app.stage_pair('C', 14)
        selection = self.app.select('C', 14, 'r14')
        self.assertEqual(selection['status'], 'confirmed')
        second = self.app.desk('POST', '/pulses', {
            'session': self.app.session, 'beat': 14, 'deliver': False, 'guarded': True})
        self.assertTrue(second['pulse']['guarded'])
        self.assertEqual(second['pulse']['previous'], 12)
