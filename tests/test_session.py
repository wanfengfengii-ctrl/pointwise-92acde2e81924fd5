from tests.workflow import WorkflowCase


class SessionTests(WorkflowCase):
    def test_reopen_original_program(self):
        opening = self.app.opening([11, 12], ['B'])
        original = self.app.desk('POST', '/sessions', opening)
        self.app.desk('POST', '/arrangements', {'session': 'S', 'beats': [13], 'scenes': ['p-C']})
        self.app.restart('desk')
        self.assertEqual(self.app.desk('POST', '/sessions', opening), original)
        program = self.app.desk('GET', '/sessions', query={'session': 'S'})
        self.assertEqual(program['beats'], [11, 12, 13])
        self.assertEqual(program['scenes'], ['p-A', 'p-B', 'p-C'])
        self.app.pulse(11)
        self.app.pulse(12)
        self.app.stage_pair('C', 13)
        self.assertEqual(self.app.select('C', 13, 'r13')['status'], 'confirmed')
        self.assert_scene(self.app.pulse(13)['delivery'], 'C')
        self.assertEqual(self.app.desk('POST', '/sessions', opening), original)
        self.app.desk('POST', '/arrangements', {'session': 'S', 'beats': [15], 'scenes': []})
        self.assert_scene(self.app.pulse(15)['delivery'], 'C')

    def test_partial_install_can_be_completed(self):
        opening = self.app.opening([11])
        self.app.stack.stop('right')
        response = self.app.desk('POST', '/sessions', opening, status=503)
        self.assertEqual(response['error']['code'], 'opening_incomplete')
        self.assertEqual(self.app.desk('GET', '/sessions', query={'session': 'S'})['beats'], [11])
        self.app.stack.start('right')
        receipt = self.app.desk('POST', '/sessions', opening)
        self.assertEqual(receipt['opening'], 'p-A')
        self.assert_scene(self.app.pulse(11)['delivery'], 'A')

    def test_invalid_opening_and_conflicting_arrangement(self):
        opening = self.app.opening([11, 12])
        self.app.desk('POST', '/sessions', {**opening, 'opening': 'p-missing'}, status=404)
        self.app.desk('GET', '/sessions', query={'session': 'S'}, status=404)
        self.app.desk('POST', '/sessions', {**opening, 'beats': [12, 11]}, status=400)
        original = self.app.desk('POST', '/sessions', opening)
        self.app.desk('POST', '/sessions', {**opening, 'beats': [11, 12, 13]}, status=409)
        self.app.desk('POST', '/arrangements', {'session': 'S', 'beats': [12, 13], 'scenes': []}, status=409)
        self.assertEqual(self.app.desk('GET', '/sessions', query={'session': 'S'}), original)
