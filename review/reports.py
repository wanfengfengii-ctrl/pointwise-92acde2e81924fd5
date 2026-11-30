from art.origin import page_identity
from exhibit import BusinessError
from review.inbox import ReportedActual
from review.reconcile import reconcile_actuals
from session.queries import require_program_beat


def receive_actual(body, programs, proofs, inbox):
    actual = ReportedActual.from_dict(body)
    require_program_beat(programs, actual.session, actual.beat)
    if actual.side != actual.origin.side:
        raise BusinessError('wrong_screen', 'The origin belongs to a different side', 409)
    page = proofs.read_page(actual.origin.proof, actual.side)
    if page_identity(page.origin) != page_identity(actual.origin):
        raise BusinessError('wrong_origin', 'The report does not match the frozen page', 409)
    status = inbox.accept(actual)
    actuals = inbox.read_sides(actual.session, actual.beat)
    return status, reconcile_actuals(actual.session, actual.beat, actuals)
