"""検索式。仕様は SPEC.md。"""
import re


class QueryError(Exception):
    def __init__(self, code, pos):
        super().__init__(f"{code} at {pos}")
        self.code = code
        self.pos = pos


TOKEN = re.compile(r'(?P<space>\s+)|(?P<op>!=|<=|>=|[=<>:])|(?P<paren>[()])|(?P<word>[^\s()"=!<>:]+)')
NAME = r"[A-Za-z_][A-Za-z0-9_]*"
NUMBER = re.compile(r"-?\d+(\.\d+)?")


def lex(q):
    out, i = [], 0
    while i < len(q):
        if q[i] == '"':
            j, text = i + 1, ""
            while True:
                if j >= len(q):
                    raise QueryError("E_STRING", i)
                if q[j] == '"':
                    break
                if q[j] == "\\":
                    if j + 1 >= len(q):
                        raise QueryError("E_STRING", i)
                    if q[j + 1] not in '"\\':
                        raise QueryError("E_STRING", j)
                    j += 1
                text += q[j]
                j += 1
            out.append(("str", text, i))
            i = j + 1
            continue
        m = TOKEN.match(q, i)
        if not m:
            raise QueryError("E_CHAR", i)
        if m.lastgroup != "space":
            out.append((m.lastgroup, m.group(), i))
        i = m.end()
    return out


def keyword(t):
    return t[1].upper() if t[0] == "word" and t[1].upper() in ("AND", "OR", "NOT") else None


class Parser:
    def __init__(self, q):
        self.tokens = lex(q)
        self.tokens.append(("end", "", len(q)))
        self.i = 0

    def peek(self):
        return self.tokens[self.i]

    def take(self):
        t = self.tokens[self.i]
        self.i += 1
        return t

    def fail(self, t):
        raise QueryError("E_SYNTAX", t[2])

    def parse(self):
        if self.peek()[0] == "end":
            return lambda r: True
        node = self.either()
        if self.peek()[0] != "end":
            self.fail(self.peek())
        return node

    def either(self):
        parts = [self.both()]
        while keyword(self.peek()) == "OR":
            self.take()
            parts.append(self.both())
        return lambda r: any(p(r) for p in parts)

    def both(self):
        parts = [self.unary()]
        while True:
            t = self.peek()
            if keyword(t) == "AND":
                self.take()
            elif t[0] == "end" or t[1] == ")" and t[0] == "paren" or keyword(t) == "OR":
                return lambda r: all(p(r) for p in parts)
            parts.append(self.unary())

    def unary(self):
        t = self.peek()
        if keyword(t) == "NOT":
            self.take()
            return self.negate(self.unary())
        if t[0] == "word" and t[1].startswith("-"):
            if t[1] == "-":
                self.take()
            else:
                self.tokens[self.i] = ("word", t[1][1:], t[2] + 1)
            return self.negate(self.unary())
        return self.term()

    def negate(self, node):
        return lambda r: not node(r)

    def term(self):
        t = self.take()
        if t[0] == "paren" and t[1] == "(":
            node = self.either()
            close = self.take()
            if close[1] != ")" or close[0] != "paren":
                self.fail(close)
            return node
        if t[0] not in ("word", "str") or keyword(t):
            self.fail(t)
        if self.peek()[0] != "op":
            return lambda r: any(t[1].lower() in s.lower() for s in strings(r))
        if t[0] != "word" or not re.fullmatch(rf"{NAME}(\.{NAME})*", t[1]):
            raise QueryError("E_FIELD", t[2])
        op = self.take()[1]
        value = self.take()
        if value[0] not in ("word", "str") or keyword(value):
            self.fail(value)
        return lambda r: condition(r, t[1].split("."), op, value[1], value[0] == "str")


def strings(v):
    if isinstance(v, str):
        yield v
    elif isinstance(v, dict):
        for x in v.values():
            yield from strings(x)
    elif isinstance(v, list):
        for x in v:
            yield from strings(x)


def one(v, op, want, quoted, in_list):
    if isinstance(v, str):
        a, b = v.lower(), want.lower()
        if op == ":" and not in_list:
            return b in a
        return {"=": a == b, ":": a == b, "<": a < b, "<=": a <= b, ">": a > b, ">=": a >= b}[op]
    if quoted:
        return False
    if isinstance(v, bool):
        return op in ("=", ":") and want.lower() == ("true" if v else "false")
    if isinstance(v, (int, float)):
        if not NUMBER.fullmatch(want):
            return False
        b = float(want) if "." in want else int(want)
        return {"=": v == b, ":": v == b, "<": v < b, "<=": v <= b, ">": v > b, ">=": v >= b}[op]
    if v is None:
        return op in ("=", ":") and want.lower() == "null"
    return False


def condition(record, path, op, want, quoted):
    v = record
    for key in path:
        if not isinstance(v, dict) or key not in v:
            return False
        v = v[key]
    items = v if isinstance(v, list) else [v]
    negate = op == "!="
    hit = any(one(x, "=" if negate else op, want, quoted, isinstance(v, list)) for x in items)
    return hit != negate


def search(records, query):
    test = Parser(query).parse()
    return [r for r in records if test(r)]
