from exhibit import fields, identifier
from session.opening import open_session


def handle_session_open(body, programs, proofs, install_opening):
    registration = open_session(body, programs, proofs)
    install_opening(registration)
    return registration.receipt


def handle_program_read(query, programs):
    session, = fields(query, 'session')
    return programs.read_program(identifier(session, 'session'))


def handle_later_arrangement(body, programs):
    session, beats, scenes = fields(body, 'session', 'beats', 'scenes')
    return programs.register_later_arrangement(identifier(session, 'session'), beats, scenes)
