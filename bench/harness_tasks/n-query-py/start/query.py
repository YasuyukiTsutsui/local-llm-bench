"""検索式。仕様は SPEC.md。今は「項目:値」を空白で並べるだけの試作。"""


class QueryError(Exception):
    def __init__(self, code, pos):
        super().__init__(f"{code} at {pos}")
        self.code = code
        self.pos = pos


def search(records, query):
    terms = [t.split(":", 1) for t in query.split()]
    return [r for r in records if all(value.lower() in str(r.get(field, "")).lower() for field, value in terms)]
