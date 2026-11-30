import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event
from urllib.parse import urlencode

from exhibit import SIDES, BusinessError, Database, encode
from show.runtime import Exhibition, LocalService, request_json


SAMPLE = Path(__file__).resolve().parents[1] / 'samples' / 'day.json'


class Workflow:
    def __init__(self):
        self.temporary = TemporaryDirectory(prefix='exhibition-')
        self.root = Path(self.temporary.name)
        self.stack = Exhibition(self.root)
        self.sample = json.loads(SAMPLE.read_text(encoding='utf-8'))
        self.session = self.sample['session']
        self.proofs = {}
        try:
            for role in (*SIDES, 'desk'):
                self.stack.start(role)
        except BaseException:
            self.close()
            raise

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()

    def close(self):
        try:
            self.stack.close()
        finally:
            self.temporary.cleanup()

    def call(self, role, method, path, body=None, *, status=200, query=None):
        if query is not None:
            path += '?' + urlencode(query)
        result_status, result = request_json(self.stack.services[role].port, method, path, body)
        if result_status != status:
            raise AssertionError(f'{role} {method} {path}: expected HTTP {status}, got {result_status}: {result}')
        return result

    def desk(self, method, path, body=None, **options):
        return self.call('desk', method, path, body, **options)

    def register_proofs(self):
        for banner in self.sample['banners']:
            self.proofs[banner['revision']] = self.desk('POST', '/proofs', banner)

    def proof(self, scene):
        return self.proofs[scene]['proof']

    def origin(self, scene, side):
        return self.proofs[scene]['pages'][side]['origin']

    def opening(self, beats=None, scenes=None):
        if not self.proofs:
            self.register_proofs()
        beats = self.sample['beats'] if beats is None else list(beats)
        scenes = self.sample['scenes'] if scenes is None else scenes
        return {'session': self.session, 'opening': self.proof(self.sample['opening']),
                'scenes': [self.proof(scene) for scene in scenes], 'beats': beats}

    def open(self, beats=None, scenes=None):
        return self.desk('POST', '/sessions', self.opening(beats, scenes))

    def stage(self, side, scene, beat=12, *, report=True, status=200):
        body = {'session': self.session, 'beat': beat, 'side': side, 'origin': self.origin(scene, side)}
        result = self.call(side, 'POST', '/stage', body, status=status)
        if report and status == 200:
            self.publish(result)
        return result

    def publish(self, stage_result):
        return self.desk('POST', '/preparations', stage_result['preparation'])

    def stage_pair(self, scene, beat=12):
        return {side: self.stage(side, scene, beat) for side in SIDES}

    def selection(self, scene='B', beat=12, request='r12'):
        return {'session': self.session, 'beat': beat, 'request': request, 'proof': self.proof(scene)}

    def select(self, scene='B', beat=12, request='r12', *, status=200):
        return self.desk('POST', '/selections', self.selection(scene, beat, request), status=status)

    def receipt(self, request='r12'):
        return self.desk('GET', '/selections', query={'request': request})

    def pulse(self, beat, *, deliver=True, status=200):
        return self.desk('POST', '/pulses', {'session': self.session, 'beat': beat, 'deliver': deliver}, status=status)

    def deliver(self, side, signal, *, status=200):
        return self.call(side, 'POST', '/public-pulse', signal, status=status)

    def lookup(self, path, beat, *, role='desk', status=200):
        return self.call(role, 'GET', path, query={'session': self.session, 'beat': beat}, status=status)

    def receive(self, report, *, status=200):
        return self.desk('POST', '/actuals', report, status=status)

    def restart(self, role):
        self.stack.stop(role)
        self.stack.start(role)

    def output_count(self, side, beat):
        db = Database(self.root / f'{side}.sqlite3')
        with db.read() as connection:
            return connection.execute('SELECT COUNT(*) FROM outputs WHERE session=? AND beat=?',
                                      (self.session, beat)).fetchone()[0]


class HeldClaimReply:
    def __init__(self, workflow, side):
        self.workflow = workflow
        self.side = side
        self.arrived = Event()
        self.release = Event()
        self.reply = None
        self.target = workflow.stack.screen_ports[side]

    def __enter__(self):
        self.proxy = LocalService({('POST', '/claim'): self.forward})
        self.workflow.stack.screen_ports[self.side] = self.proxy.port
        return self

    def __exit__(self, *exc):
        self.release.set()
        self.workflow.stack.screen_ports[self.side] = self.target
        self.proxy.close()

    def forward(self, body):
        status, self.reply = request_json(self.target, 'POST', '/claim', body)
        self.arrived.set()
        if not self.release.wait(10):
            raise BusinessError('relay_timeout', 'The test relay was not released', 503)
        if status != 200:
            error = self.reply['error']
            raise BusinessError(error['code'], error['message'], status)
        return self.reply


class WorkflowCase(unittest.TestCase):
    def setUp(self):
        self.app = Workflow()
        self.addCleanup(self.app.close)

    def assert_scene(self, delivery, expected):
        for side in SIDES:
            with self.subTest(side=side):
                self.assertEqual(delivery[side]['actual']['origin'], self.app.origin(expected, side))


def _view(page):
    origin = page['origin']
    return {'columns': [origin['start'], origin['stop']], 'pixels': page['pixels']}


def _scenario(case_id, inputs, expected, actual, downstream_expected, downstream_actual, paths, oracle):
    if expected != actual or downstream_expected != downstream_actual:
        raise AssertionError(f'{case_id}: expected {expected}, {downstream_expected}, got {actual}, {downstream_actual}')
    print('POINTWISE_SCENARIO ' + encode({'case_id': case_id, 'input': inputs, 'expected': expected,
          'actual': actual, 'downstream_expected': downstream_expected, 'downstream_actual': downstream_actual,
          'code_paths': paths, 'oracle': oracle}))


def main():
    with Workflow() as app:
        opening = app.open()
        app.pulse(11)
        app.stage_pair('B')
        receipt = app.select()
        aired = app.pulse(12)['delivery']
        b = next(banner for banner in app.sample['banners'] if banner['revision'] == 'B')
        expected = {'left': {'columns': [0, 2], 'pixels': [[10, 20], [60, 70]]},
                    'right': {'columns': [2, 5], 'pixels': [[30, 40, 50], [80, 90, 100]]}}
        _scenario('v1.asymmetric_split', b, expected,
                  {side: _view(app.proofs['B']['pages'][side]) for side in SIDES}, expected,
                  {side: _view(aired[side]['actual']) for side in SIDES},
                  ['art/layout.py', 'art/proofs.py', 'screen/staging.py', 'screen/output.py'],
                  '手取原图每行第 0–1 列和第 2–4 列，并在第 12 拍读取两屏实际像素。')
        first = app.receive(aired['right']['report'])
        complete = app.receive(aired['left']['report'])
        app.restart('desk')
        review = app.lookup('/reviews', 12)
        _scenario('v4', {'opening': opening['opening'], 'beat': 12, 'requested': 'p-B'},
                  {'status': 'confirmed', 'proof': 'p-B'},
                  {'status': receipt['status'], 'proof': receipt['proof']},
                  {'first': 'pending', 'final': 'reconciled', 'sources': ['B', 'B'], 'reclaimed': 'confirmed'},
                  {'first': first['review']['status'], 'final': review['status'],
                   'sources': [review['actuals'][side]['origin']['revision'] for side in SIDES],
                   'reclaimed': app.receipt()['status']},
                  ['show/selection.py', 'show/commitment.py', 'screen/output.py', 'review/reconcile.py'],
                  '原请求指定 B，右屏回报单到须待核，左右实际出处都到才核齐。')
        if complete['review'] != review:
            raise AssertionError('The review changed after reopening the desk')
        print(encode({'opening': opening, 'receipt': receipt, 'review': review}))


if __name__ == '__main__':
    main()
