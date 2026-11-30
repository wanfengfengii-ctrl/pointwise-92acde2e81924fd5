from tests.workflow import WorkflowCase


class ProofTests(WorkflowCase):
    def test_split_rejoins_source(self):
        source = [[1, 2, 3, 4], [5, 6, 7, 8]]
        proof = self.app.desk('POST', '/proofs', {'revision': 'A', 'rows': source, 'seam': 2})
        left, right = (proof['pages'][side] for side in ('left', 'right'))
        self.assertEqual(left['pixels'], [[1, 2], [5, 6]])
        self.assertEqual(right['pixels'], [[3, 4], [7, 8]])
        self.assertEqual([a + b for a, b in zip(left['pixels'], right['pixels'])], source)
        self.assertEqual(left['origin'], {'proof': 'p-A', 'revision': 'A', 'side': 'left', 'start': 0, 'stop': 2})
        self.assertEqual(right['origin'], {'proof': 'p-A', 'revision': 'A', 'side': 'right', 'start': 2, 'stop': 4})

    def test_asymmetric_split(self):
        self.app.register_proofs()
        proof = self.app.proofs['B']
        left, right = (proof['pages'][side] for side in ('left', 'right'))
        self.assertEqual(left['pixels'], [[10, 20], [60, 70]])
        self.assertEqual(right['pixels'], [[30, 40, 50], [80, 90, 100]])
        self.assertEqual((left['origin']['start'], left['origin']['stop']), (0, 2))
        self.assertEqual((right['origin']['start'], right['origin']['stop']), (2, 5))

    def test_empty_page_rejected(self):
        body = {'revision': 'edge', 'rows': [[1, 2]], 'seam': 0}
        self.assertEqual(self.app.desk('POST', '/proofs', body, status=400)['error']['code'], 'invalid_seam')
        self.app.desk('GET', '/proofs', query={'proof': 'p-edge'}, status=404)

    def test_ragged_input(self):
        cases = [([[1, 2], [3]], 1, 'invalid_grid'), ([], 1, 'invalid_grid'),
                 ([[]], 1, 'invalid_grid'), ([[None, 2]], 1, 'invalid_pixel'),
                 ([[True, 2]], 1, 'invalid_pixel'), ([[1, 2]], True, 'invalid_seam'),
                 ([[1, 2]], 2, 'invalid_seam')]
        for rows, seam, code in cases:
            with self.subTest(rows=rows, seam=seam):
                body = {'revision': 'bad', 'rows': rows, 'seam': seam}
                error = self.app.desk('POST', '/proofs', body, status=400)['error']
                self.assertEqual(error['code'], code)
                self.app.desk('GET', '/proofs', query={'proof': 'p-bad'}, status=404)

    def test_equal_pixels_distinct_sources(self):
        self.app.register_proofs()
        b, c = (self.app.proofs[scene] for scene in ('B', 'C'))
        self.assertNotEqual(b['proof'], c['proof'])
        for side in ('left', 'right'):
            self.assertEqual(b['pages'][side]['pixels'], c['pages'][side]['pixels'])
            self.assertEqual(b['pages'][side]['origin']['revision'], 'B')
            self.assertEqual(c['pages'][side]['origin']['revision'], 'C')
            self.assertNotEqual(b['pages'][side]['origin'], c['pages'][side]['origin'])
        for banner in self.app.sample['banners']:
            self.assertEqual(self.app.desk('POST', '/proofs', banner), self.app.proofs[banner['revision']])
        different_seam = {'revision': 'B', 'rows': self.app.sample['banners'][1]['rows'], 'seam': 3}
        self.assertEqual(self.app.desk('POST', '/proofs', different_seam, status=409)['error']['code'],
                         'revision_conflict')
        self.assertEqual(self.app.desk('GET', '/proofs', query={'proof': 'p-B'}), b)
