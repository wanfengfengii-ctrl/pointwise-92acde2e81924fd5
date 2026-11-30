from art.origin import page_identity
from exhibit import SIDES, BusinessError, fields, identifier
from screen.readiness import PreparationRef, ReadyClaim
from session.queries import require_program_scene


def receive_preparation(body, proofs, programs, ledger):
    reference = PreparationRef.from_dict(body)
    origin = reference.origin
    require_program_scene(programs, reference.session, reference.beat, origin.proof)
    page = proofs.read_page(origin.proof, origin.side)
    if page_identity(origin) != page_identity(page.origin):
        raise BusinessError('wrong_origin', 'The preparation has an invalid frozen page origin', 409)
    return {'status': ledger.record_preparation(reference.as_dict())}


def select_scene(body, proofs, programs, ledger, request_claim):
    request, session, beat, proof = fields(body, 'request', 'session', 'beat', 'proof')
    identifier(request, 'request')
    require_program_scene(programs, session, beat, proof)
    pair = proofs.read_pair(proof)
    receipt = ledger.record_request(request, session, beat, proof)
    if receipt['status'] != 'pending':
        return receipt

    references = ledger.read_preparations(session, beat, proof)
    if set(references) != set(SIDES):
        return ledger.read_receipt(request)
    claims = {}
    for side in SIDES:
        preparation = PreparationRef.from_dict(references[side])
        if page_identity(preparation.origin) != page_identity(pair[side].origin):
            return ledger.read_receipt(request)
        expected = ReadyClaim(request, preparation).as_dict()
        try:
            reply = request_claim(side, expected)
        except BusinessError as error:
            if error.status != 503:
                raise
            return ledger.read_receipt(request)
        if reply['claim'] != expected:
            return ledger.read_receipt(request)
        claims[side] = reply['claim']
    return ledger.confirm_scene(request, claims)


def read_selection_receipt(ledger, request):
    return ledger.read_receipt(identifier(request, 'request'))
