from art.intake import BannerRevision
from art.layout import ProofPage, split_banner
from exhibit import BusinessError, Database, decode, encode, screen_side


class ProofStore:
    def __init__(self, path, *, initialize=True):
        self.db = Database(path)
        if initialize:
            self.db.initialize('''
                CREATE TABLE IF NOT EXISTS proofs (
                    proof TEXT PRIMARY KEY,
                    revision_input TEXT NOT NULL,
                    pages TEXT NOT NULL
                );
            ''')

    def freeze(self, revision: BannerRevision):
        proof = f'p-{revision.revision}'
        signature = encode(revision.as_dict())
        with self.db.write() as connection:
            row = connection.execute('SELECT * FROM proofs WHERE proof=?', (proof,)).fetchone()
            if row is not None:
                if row['revision_input'] != signature:
                    raise BusinessError('revision_conflict', 'The revision already has other content', 409)
                return self._pages(row)
            pages = split_banner(revision, proof)
            payload = encode({side: page.as_dict() for side, page in pages.items()})
            connection.execute('INSERT INTO proofs VALUES (?, ?, ?)', (proof, signature, payload))
            return pages

    def read_pair(self, proof):
        with self.db.read() as connection:
            row = connection.execute('SELECT pages FROM proofs WHERE proof=?', (proof,)).fetchone()
        if row is None:
            raise BusinessError('unknown_proof', f'Unknown proof {proof}', 404)
        return self._pages(row)

    def read_page(self, proof, side):
        return self.read_pair(proof)[screen_side(side)]

    @staticmethod
    def _pages(row):
        return {side: ProofPage.from_dict(page) for side, page in decode(row['pages']).items()}
