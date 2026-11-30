from dataclasses import dataclass

from art.origin import same_proof_pair
from exhibit import SIDES
from review.inbox import ReportedActual


@dataclass(frozen=True)
class ReviewResult:
    session: str
    beat: int
    status: str
    proof: str | None
    actuals: dict[str, ReportedActual]
    missing: tuple[str, ...]
    reason: str | None

    def as_dict(self):
        return {'session': self.session, 'beat': self.beat, 'status': self.status, 'proof': self.proof,
                'actuals': {side: actual.as_dict() for side, actual in self.actuals.items()},
                'missing': list(self.missing), 'reason': self.reason}


def reconcile_actuals(session, beat, actuals):
    missing = tuple(side for side in SIDES if side not in actuals)
    if missing:
        return ReviewResult(session, beat, 'pending', None, actuals, missing, 'missing_sides')
    left, right = (actuals[side].origin for side in SIDES)
    if not same_proof_pair(left, right):
        return ReviewResult(session, beat, 'pending', None, actuals, (), 'incompatible')
    return ReviewResult(session, beat, 'reconciled', left.proof, actuals, (), None)
