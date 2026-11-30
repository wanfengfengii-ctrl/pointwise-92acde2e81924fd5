from dataclasses import dataclass

from exhibit import BusinessError, fields, identifier, screen_side


@dataclass(frozen=True)
class PageOrigin:
    proof: str
    revision: str
    side: str
    start: int
    stop: int

    def as_dict(self):
        return {'proof': self.proof, 'revision': self.revision, 'side': self.side,
                'start': self.start, 'stop': self.stop}

    @classmethod
    def from_dict(cls, body):
        proof, revision, side, start, stop = fields(body, 'proof', 'revision', 'side', 'start', 'stop')
        identifier(proof, 'proof')
        identifier(revision, 'revision', limit=64)
        screen_side(side)
        if type(start) is not int or type(stop) is not int or not 0 <= start < stop:
            raise BusinessError('invalid_columns', 'Expected a nonempty half-open column range')
        return cls(proof, revision, side, start, stop)


def page_identity(origin):
    return origin.proof, origin.revision, origin.side, origin.start, origin.stop


def same_proof_pair(left, right):
    return (left.side == 'left' and right.side == 'right'
            and left.proof == right.proof and left.revision == right.revision
            and left.start == 0 and left.stop == right.start)
