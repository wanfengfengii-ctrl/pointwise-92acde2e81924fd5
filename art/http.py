from art.intake import parse_revision
from exhibit import fields, identifier


def _proof_response(pages):
    origin = pages['left'].origin
    return {'proof': origin.proof, 'revision': origin.revision,
            'pages': {side: page.as_dict() for side, page in pages.items()}}


def handle_proof_create(body, proofs):
    return _proof_response(proofs.freeze(parse_revision(body)))


def handle_proof_read(query, proofs):
    proof, = fields(query, 'proof')
    return _proof_response(proofs.read_pair(identifier(proof, 'proof')))
