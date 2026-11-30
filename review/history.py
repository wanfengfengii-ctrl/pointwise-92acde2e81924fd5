from review.reconcile import reconcile_actuals
from session.queries import require_program_beat


def read_beat_review(programs, inbox, session, beat):
    require_program_beat(programs, session, beat)
    return reconcile_actuals(session, beat, inbox.read_sides(session, beat))
