from exhibit import BusinessError, beat_number


def validate_beat_order(values):
    if not isinstance(values, (list, tuple)) or not values:
        raise BusinessError('invalid_schedule', 'A schedule must contain at least one beat')
    beats = [beat_number(value) for value in values]
    if any(a >= b for a, b in zip(beats, beats[1:])):
        raise BusinessError('invalid_schedule', 'Scheduled beats must strictly increase')
    return beats


def extend_beat_order(current, added):
    extra = validate_beat_order(added)
    if extra[0] <= current[-1]:
        raise BusinessError('schedule_conflict', 'New beats must follow the current schedule', 409)
    return list(current) + extra


def next_unissued_beat(beats, issued):
    return next((beat for beat in beats if beat not in issued), None)


def previous_planned_beat(beats, beat):
    position = beats.index(beat)
    return beats[position - 1] if position else None
