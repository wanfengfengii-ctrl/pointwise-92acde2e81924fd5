import json
import re
import sqlite3
from contextlib import closing, contextmanager
from pathlib import Path

SIDES = ('left', 'right')
MAX_BEAT = 2**63 - 1


class BusinessError(Exception):
    def __init__(self, code, message, status=400, extra=None):
        super().__init__(message)
        self.code = code
        self.status = status
        self.extra = extra or {}

    def as_dict(self):
        return {'code': self.code, 'message': str(self)}


def fields(body, *names):
    if not isinstance(body, dict):
        raise BusinessError('invalid_input', 'Expected a JSON object')
    for name in names:
        if name not in body:
            raise BusinessError('invalid_input', f'Missing field: {name}')
    return tuple(body[name] for name in names)


def identifier(value, field, limit=96):
    if not isinstance(value, str) or not 1 <= len(value) <= limit:
        raise BusinessError('invalid_id', f'Invalid {field}')
    if not re.fullmatch(r'[A-Za-z0-9_-]+', value):
        raise BusinessError('invalid_id', f'Invalid {field}')
    return value


def screen_side(value):
    if value not in SIDES:
        raise BusinessError('invalid_side', 'Expected left or right')
    return value


def beat_number(value):
    if type(value) is not int or not 1 <= value <= MAX_BEAT:
        raise BusinessError('invalid_beat', 'Expected a positive 64-bit beat number')
    return value


def query_beat(value):
    if not isinstance(value, str) or len(value) > 19 or not re.fullmatch(r'[0-9]+', value):
        raise BusinessError('invalid_beat', 'Expected a decimal beat number')
    return beat_number(int(value))


def encode(value):
    return json.dumps(value, ensure_ascii=True, sort_keys=True, separators=(',', ':'))


def decode(value):
    return json.loads(value)


class Database:
    def __init__(self, path):
        self.path = Path(path).resolve()

    @contextmanager
    def read(self):
        uri = self.path.as_uri() + '?mode=ro'
        with closing(sqlite3.connect(uri, uri=True, timeout=5)) as connection:
            connection.row_factory = sqlite3.Row
            yield connection

    def initialize(self, schema):
        with closing(sqlite3.connect(self.path, timeout=5)) as connection:
            connection.executescript(schema)

    @contextmanager
    def write(self):
        with closing(sqlite3.connect(self.path, isolation_level=None, timeout=5)) as connection:
            connection.row_factory = sqlite3.Row
            connection.execute('BEGIN IMMEDIATE')
            try:
                yield connection
                connection.commit()
            except BaseException:
                connection.rollback()
                raise
