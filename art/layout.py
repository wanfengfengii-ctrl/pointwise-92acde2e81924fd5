from dataclasses import dataclass

from art.intake import BannerRevision
from art.origin import PageOrigin
from exhibit import BusinessError, fields


@dataclass(frozen=True)
class ProofPage:
    origin: PageOrigin
    pixels: tuple[tuple[int, ...], ...]

    def as_dict(self):
        return {'origin': self.origin.as_dict(), 'pixels': [list(row) for row in self.pixels]}

    @classmethod
    def from_dict(cls, body):
        source, pixels = fields(body, 'origin', 'pixels')
        origin = PageOrigin.from_dict(source)
        width = origin.stop - origin.start
        if not isinstance(pixels, list) or not pixels:
            raise BusinessError('invalid_page', 'A page must contain pixel rows')
        for row in pixels:
            if not isinstance(row, list) or len(row) != width or any(type(pixel) is not int for pixel in row):
                raise BusinessError('invalid_page', 'Pixel rows must match the page column range')
        return cls(origin, tuple(tuple(row) for row in pixels))


def split_banner(revision: BannerRevision, proof: str) -> dict[str, ProofPage]:
    ranges = {'left': (0, revision.seam), 'right': (revision.seam, revision.width)}
    pages = {}
    for side, (start, stop) in ranges.items():
        origin = PageOrigin(proof, revision.revision, side, start, stop)
        pages[side] = ProofPage(origin, tuple(row[start:stop] for row in revision.rows))
    return pages
