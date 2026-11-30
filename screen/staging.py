from dataclasses import dataclass

from art.layout import ProofPage
from art.origin import PageOrigin, page_identity
from exhibit import BusinessError, screen_side
from screen.readiness import PreparationRef
from session.queries import require_program_scene


@dataclass(frozen=True)
class StageResult:
    preparation: PreparationRef
    page: ProofPage

    def as_dict(self):
        return {'status': 'staged', 'preparation': self.preparation.as_dict(), 'page': self.page.as_dict()}


def stage_page(proofs, programs, pages, session, beat, side, source):
    screen_side(side)
    origin = PageOrigin.from_dict(source)
    if side != pages.side or origin.side != side:
        raise BusinessError('wrong_screen', 'Send the page to its designated screen', 409)
    require_program_scene(programs, session, beat, origin.proof)
    page = proofs.read_page(origin.proof, side)
    if page_identity(page.origin) != page_identity(origin):
        raise BusinessError('wrong_origin', 'The supplied origin differs from the frozen page', 409)
    reference = pages.replace_candidate(session, beat, page)
    return StageResult(PreparationRef.from_dict(reference), page)
