from exhibit import BusinessError, beat_number, identifier


def read_beat_schedule(programs, session):
    return programs.read_program(identifier(session, 'session'))['beats']


def require_program_beat(programs, session, beat):
    beat_number(beat)
    program = programs.read_program(identifier(session, 'session'))
    if beat not in program['beats']:
        raise BusinessError('unknown_beat', f'Beat {beat} is outside the session schedule', 404)
    return program


def require_program_scene(programs, session, beat, proof):
    program = require_program_beat(programs, session, beat)
    if identifier(proof, 'proof') not in program['scenes']:
        raise BusinessError('scene_not_programmed', 'The proof is not programmed for the session', 409)
    return program
