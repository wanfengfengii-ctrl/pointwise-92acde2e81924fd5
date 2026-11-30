from concurrent.futures import ThreadPoolExecutor

from exhibit import SIDES
from tests.workflow import HeldClaimReply, WorkflowCase


class ShowTests(WorkflowCase):
    def setUp(self):
        super().setUp()
        self.app.open()
        self.assert_scene(self.app.pulse(11)['delivery'], 'A')

    def test_both_pages_air_together(self):
        staged = self.app.stage_pair('B')
        receipt = self.app.select()
        self.assertEqual(receipt['status'], 'confirmed')
        self.assertEqual(receipt, self.app.receipt())
        for side in SIDES:
            self.assertEqual(receipt['decision']['claims'][side]['preparation'], staged[side]['preparation'])
        issued = self.app.pulse(12)
        self.assertEqual(issued['pulse']['decision'], receipt['decision'])
        self.assert_scene(issued['delivery'], 'B')
        left, right = (issued['delivery'][side]['actual']['pixels'] for side in SIDES)
        self.assertEqual([a + b for a, b in zip(left, right)], [[10, 20, 30, 40, 50], [60, 70, 80, 90, 100]])
        other = self.app.select('C', request='other')
        self.assertEqual(other['status'], 'not_aired')
        self.assertEqual(self.app.receipt(), receipt)

    def test_reject_skipped_beat(self):
        self.app.stage_pair('B')
        self.assertEqual(self.app.select()['status'], 'confirmed')
        rejected = self.app.pulse(13, status=409)
        self.assertEqual(rejected['error']['code'], 'beat_out_of_order')
        self.app.lookup('/pulses', 13, status=404)
        for side in SIDES:
            self.app.lookup('/local-actual', 13, role=side, status=404)
        self.assert_scene(self.app.pulse(12)['delivery'], 'B')
        self.assert_scene(self.app.pulse(13)['delivery'], 'B')

    def test_replaced_page_cannot_authorize(self):
        held = self.app.stage('left', 'B', report=False)
        self.app.stage('right', 'B')
        replacement = self.app.stage('left', 'C')
        self.assertEqual(held['page']['pixels'], replacement['page']['pixels'])
        self.assertNotEqual(held['preparation']['origin'], replacement['preparation']['origin'])
        self.assertEqual(self.app.publish(held)['status'], 'accepted')
        self.assertEqual(self.app.select()['status'], 'pending')
        self.assertEqual(self.app.receipt()['status'], 'pending')
        issued = self.app.pulse(12)
        self.assertIsNone(issued['pulse']['decision'])
        self.assert_scene(issued['delivery'], 'A')
        self.assertEqual(self.app.select()['status'], 'not_aired')

    def test_preparation_incarnation_must_match(self):
        first = self.app.stage('left', 'B')
        self.app.stage('right', 'B')
        new = self.app.stage('left', 'B', report=False)
        self.assertEqual(first['page'], new['page'])
        self.assertNotEqual(first['preparation']['generation'], new['preparation']['generation'])
        self.assertEqual(self.app.select()['status'], 'pending')
        self.app.publish(new)
        self.assertEqual(self.app.select()['status'], 'confirmed')
        self.assert_scene(self.app.pulse(12)['delivery'], 'B')

    def test_committed_scene_survives_reopen(self):
        staged = self.app.stage_pair('B')
        receipt = self.app.select()
        self.assertEqual(receipt['status'], 'confirmed')
        self.app.restart('left')
        competing = self.app.stage('left', 'C', status=409)
        self.assertEqual(competing['error']['code'], 'candidate_held')
        self.assertEqual(self.app.publish(staged['right'])['status'], 'duplicate')
        issued = self.app.pulse(12, deliver=False)
        self.assertEqual(issued['pulse'], self.app.lookup('/pulses', 12)['pulse'])
        self.app.stack.stop('desk')
        aired = {side: self.app.deliver(side, issued['pulse']) for side in SIDES}
        self.assert_scene(aired, 'B')
        for side in SIDES:
            self.assertEqual(self.app.deliver(side, issued['pulse']), aired[side])
            self.assertEqual(self.app.output_count(side, 12), 1)
        self.app.stack.start('desk')
        self.assertEqual(self.app.receipt(), receipt)

    def test_replay_after_later_beat(self):
        self.app.stage_pair('B')
        self.assertEqual(self.app.select()['status'], 'confirmed')
        aired_b = self.app.pulse(12)
        self.app.stage_pair('C', 13)
        self.assertEqual(self.app.select('C', 13, 'r13')['status'], 'confirmed')
        self.assert_scene(self.app.pulse(13)['delivery'], 'C')
        replay = self.app.pulse(12)
        self.assertEqual(replay, aired_b)
        for side in SIDES:
            self.assertEqual(self.app.output_count(side, 12), 1)
        self.assert_scene(self.app.pulse(14)['delivery'], 'C')

    def test_partial_claim_released_by_continue(self):
        self.app.stage_pair('B')
        self.app.stage('right', 'C')
        self.assertEqual(self.app.select()['status'], 'pending')
        self.assertEqual(self.app.stage('left', 'C', status=409)['error']['code'], 'candidate_held')
        self.assert_scene(self.app.pulse(12)['delivery'], 'A')
        self.app.stage_pair('C', 13)
        self.assertEqual(self.app.select('C', 13, 'r13')['status'], 'confirmed')
        self.assert_scene(self.app.pulse(13)['delivery'], 'C')

    def test_pulse_before_held_claim_reply(self):
        self.app.stage_pair('B')
        with HeldClaimReply(self.app, 'right') as relay, ThreadPoolExecutor(max_workers=1) as pool:
            selection = pool.submit(self.app.select)
            try:
                self.assertTrue(relay.arrived.wait(5))
                self.assertIsNotNone(relay.reply['claim'])
                self.assertEqual(self.app.receipt()['status'], 'pending')
                signal = self.app.pulse(12, deliver=False)['pulse']
                self.assertIsNone(signal['decision'])
                self.assert_scene({side: self.app.deliver(side, signal) for side in SIDES}, 'A')
            finally:
                relay.release.set()
            self.assertEqual(selection.result(timeout=5)['status'], 'not_aired')
        self.assertEqual(self.app.receipt()['status'], 'not_aired')
        self.assertEqual(self.app.lookup('/pulses', 12)['pulse'], signal)

    def test_screen_catches_up_in_order(self):
        early = self.app.pulse(12, deliver=False)['pulse']
        later = self.app.pulse(13, deliver=False)['pulse']
        refusal = self.app.deliver('left', later, status=409)
        self.assertEqual(refusal['error']['code'], 'screen_beat_order')
        self.app.lookup('/local-actual', 13, role='left', status=404)
        self.app.deliver('left', early)
        recorded = self.app.deliver('left', later)
        conflict = {**later, 'previous': 11}
        self.assertEqual(self.app.deliver('left', conflict, status=409)['error']['code'], 'pulse_conflict')
        self.assertEqual(self.app.lookup('/local-actual', 13, role='left'), recorded)

    def test_unavailable_screen_can_consume_replayed_signal(self):
        self.app.stage_pair('B')
        self.assertEqual(self.app.select()['status'], 'confirmed')
        self.app.stack.stop('left')
        issued = self.app.pulse(12)
        self.assertEqual(issued['delivery']['left']['error']['code'], 'screen_unavailable')
        self.assertEqual(issued['delivery']['right']['actual']['origin'], self.app.origin('B', 'right'))
        self.app.stack.start('left')
        replay = self.app.pulse(12)
        self.assertEqual(replay['pulse'], issued['pulse'])
        self.assert_scene(replay['delivery'], 'B')
