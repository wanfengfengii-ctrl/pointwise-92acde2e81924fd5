from dataclasses import dataclass

from art.layout import ProofPage
from exhibit import fields, identifier
from session.program import scene_list
from session.schedule import validate_beat_order


@dataclass(frozen=True)
class OpeningRegistration:
    receipt: dict
    pages: dict[str, ProofPage]


def open_session(body, programs, proofs):
    session, opening, scenes, beats = fields(body, 'session', 'opening', 'scenes', 'beats')
    identifier(session, 'session')
    identifier(opening, 'opening proof')
    scenes = scene_list(scenes)
    beats = validate_beat_order(beats)
    pages = proofs.read_pair(opening)
    for proof in scenes:
        if proof != opening:
            proofs.read_pair(proof)
    opening_input = {'session': session, 'opening': opening, 'scenes': scenes, 'beats': beats}
    receipt = programs.register_opening(opening_input)
    return OpeningRegistration(receipt, pages)
