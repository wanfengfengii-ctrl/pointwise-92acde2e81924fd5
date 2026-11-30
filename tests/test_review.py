from tests.workflow import WorkflowCase


class ReviewTests(WorkflowCase):
    def setUp(self):
        super().setUp()
        self.app.open()
        self.app.pulse(11)
        self.app.stage_pair('B')
        self.confirmed = self.app.select()
        self.assertEqual(self.confirmed['status'], 'confirmed')
        airing = self.app.pulse(12)
        self.reports = {side: airing['delivery'][side]['report'] for side in ('left', 'right')}

    def test_partial_then_complete(self):
        first = self.app.receive(self.reports['right'])
        duplicate = self.app.receive(self.reports['right'])
        self.assertEqual(first['status'], 'accepted')
        self.assertEqual(duplicate['status'], 'duplicate')
        self.assertEqual(duplicate['review'], first['review'])
        pending = self.app.lookup('/reviews', 12)
        self.assertEqual(pending['status'], 'pending')
        self.assertEqual(pending['missing'], ['left'])
        self.assertEqual(pending['actuals'], {'right': self.reports['right']})
        self.assertIsNone(pending['proof'])
        done = self.app.receive(self.reports['left'])['review']
        self.assertEqual(done['status'], 'reconciled')
        self.assertEqual(done['actuals'], self.reports)
        self.assertEqual(done['proof'], 'p-B')

    def test_same_side_conflict(self):
        self.app.receive(self.reports['right'])
        conflict = {**self.reports['right'], 'origin': self.app.origin('C', 'right')}
        self.assertEqual(self.app.receive(conflict, status=409)['error']['code'], 'actual_conflict')
        self.assertEqual(self.app.lookup('/reviews', 12)['actuals'], {'right': self.reports['right']})
        done = self.app.receive(self.reports['left'])['review']
        self.assertEqual(done['status'], 'reconciled')
        self.assertEqual(done['actuals'], self.reports)

    def test_incompatible_pair(self):
        # Exercise the inbox with two individually valid, incompatible origins.
        other_left = {**self.reports['left'], 'origin': self.app.origin('C', 'left')}
        self.app.receive(self.reports['right'])
        self.app.receive(other_left)
        result = self.app.lookup('/reviews', 12)
        self.assertEqual(result['status'], 'pending')
        self.assertEqual(result['reason'], 'incompatible')
        self.assertEqual(result['missing'], [])
        self.assertIsNone(result['proof'])
        self.assertEqual(result['actuals'], {'left': other_left, 'right': self.reports['right']})
        self.assertEqual(self.app.receipt(), self.confirmed)

    def test_reopen_and_repeat_receipt(self):
        for report in self.reports.values():
            self.app.receive(report)
        reviewed = self.app.lookup('/reviews', 12)
        for role in ('desk', 'left', 'right'):
            self.app.restart(role)
        self.assertEqual(self.app.receipt(), self.confirmed)
        self.assertEqual(self.app.select(), self.confirmed)
        self.assertEqual(self.app.select('C', status=409)['error']['code'], 'request_conflict')
        self.assertEqual(self.app.lookup('/reviews', 12), reviewed)
        for side, report in self.reports.items():
            self.assertEqual(self.app.lookup('/local-actual', 12, role=side)['report'], report)

    def test_unknown_beat(self):
        self.assertEqual(self.app.lookup('/reviews', 99, status=404)['error']['code'], 'unknown_beat')
        response = self.app.desk('GET', '/reviews', query={'session': 'missing', 'beat': 12}, status=404)
        self.assertEqual(response['error']['code'], 'unknown_session')

    def test_wrong_origin_does_not_create_review_fact(self):
        actual = self.reports['right']
        invalid = {**actual, 'origin': {**actual['origin'], 'stop': 6}}
        self.assertEqual(self.app.receive(invalid, status=409)['error']['code'], 'wrong_origin')
        self.assertEqual(self.app.lookup('/reviews', 12)['actuals'], {})
