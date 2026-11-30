from dataclasses import dataclass

from exhibit import BusinessError, fields, identifier


@dataclass(frozen=True)
class BannerRevision:
    revision: str
    rows: tuple[tuple[int, ...], ...]
    seam: int

    @property
    def width(self):
        return len(self.rows[0])

    def as_dict(self):
        return {'revision': self.revision, 'rows': [list(row) for row in self.rows], 'seam': self.seam}


def parse_revision(body):
    revision, rows, seam = fields(body, 'revision', 'rows', 'seam')
    identifier(revision, 'revision', limit=64)
    if not isinstance(rows, list) or not rows or not isinstance(rows[0], list) or not rows[0]:
        raise BusinessError('invalid_grid', 'Expected a nonempty rectangular grid')
    width = len(rows[0])
    for row in rows:
        if not isinstance(row, list) or len(row) != width:
            raise BusinessError('invalid_grid', 'All rows must have the same positive width')
        if any(type(pixel) is not int for pixel in row):
            raise BusinessError('invalid_pixel', 'Pixels must be integers')
    if type(seam) is not int or not 0 < seam < width:
        raise BusinessError('invalid_seam', 'The seam must be an internal column boundary')
    return BannerRevision(revision, tuple(tuple(row) for row in rows), seam)
