from exhibit import fields, query_beat
from review.history import read_beat_review
from review.reports import receive_actual


def handle_receive(body, programs, proofs, inbox):
    status, result = receive_actual(body, programs, proofs, inbox)
    return {'status': status, 'review': result.as_dict()}


def handle_read(query, programs, inbox):
    session, beat = fields(query, 'session', 'beat')
    return read_beat_review(programs, inbox, session, query_beat(beat)).as_dict()
