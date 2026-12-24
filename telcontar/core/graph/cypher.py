"""The allow-list checker for ``graph_query``: one read-only Cypher statement, or a refusal.

Pure: no engine, no file. The model sends Cypher text; this module decides whether it may reach
the engine, and appends a ``LIMIT`` when the text has none. The check is the read-only boundary
(Relate's ``EXPLAIN`` gate comes second, for the engines that can classify). It works on tokens,
so a keyword inside a string or after a ``.`` (a property name) is never mistaken for a clause.

Refusals are ``invalid_argument`` with ``data.reason`` in ``write_clause``, ``not_read_only``,
``stacked``, ``syntax``, ``depth`` or ``unknown_function``.

# shortcut: a quantified path pattern written ``((a)-->(b))+`` has no bound the checker can see;
# only the 2 s statement timeout stops it. Reject it here if the timeout proves too loose.
"""

from __future__ import annotations

from dataclasses import dataclass

from telcontar.core.errors import ErrorCode, TctError

MAX_DEPTH = 4
"""The longest path a statement may ask for, in relationships."""

START_WORDS = frozenset({"MATCH", "OPTIONAL", "WITH", "UNWIND", "RETURN"})

WRITE_WORDS = frozenset(
    {"CREATE", "MERGE", "SET", "DELETE", "DETACH", "REMOVE", "DROP", "ALTER", "FOREACH", "INSERT"}
)
OTHER_DENIED = frozenset(
    {
        "LOAD", "COPY", "EXPORT", "IMPORT", "INSTALL", "ATTACH", "CALL", "USE", "SHOW", "YIELD",
        "TERMINATE", "GRANT", "DENY", "REVOKE", "START", "STOP", "PROFILE", "EXPLAIN",
    }
)  # fmt: skip

# Words that may stand right before "(" without being a function call.
_BEFORE_PAREN = frozenset(
    {
        "MATCH", "OPTIONAL", "WHERE", "WITH", "RETURN", "AND", "OR", "NOT", "XOR", "IN", "AS",
        "UNWIND", "BY", "SKIP", "LIMIT", "CASE", "WHEN", "THEN", "ELSE", "UNION", "ALL", "ANY",
        "DISTINCT", "SHORTEST", "IS", "NULL", "EXISTS", "STARTS", "ENDS", "CONTAINS", "ORDER",
    }
)  # fmt: skip
FUNCTIONS = frozenset(
    {
        "count", "collect", "sum", "avg", "min", "max", "size", "length", "nodes", "relationships",
        "rels", "labels", "type", "label", "coalesce", "head", "last", "tail", "range", "keys",
        "properties", "tostring", "tointeger", "tofloat", "toboolean", "tolower", "toupper",
        "lower", "upper", "trim", "ltrim", "rtrim", "replace", "substring", "left", "right",
        "split", "reverse", "abs", "ceil", "floor", "round", "sign", "sqrt", "exists", "isempty",
        "startnode", "endnode", "shortestpath", "allshortestpaths", "none", "single", "date",
        "datetime", "id",
    }
)  # fmt: skip
_PATH_MODES = frozenset({"SHORTEST", "ALL", "ACYCLIC", "TRAIL", "SIMPLE"})


@dataclass(frozen=True)
class Checked:
    """A statement that passed. ``text`` may carry the ``LIMIT`` that was added."""

    text: str
    limit_added: bool


@dataclass(frozen=True)
class Token:
    kind: str  # WORD STRING PARAM NUMBER PUNCT
    text: str


def refuse(reason: str, message: str, hint: str) -> TctError:
    return TctError(ErrorCode.invalid_argument, message, hint, {"reason": reason})


def _syntax(message: str) -> TctError:
    return refuse("syntax", message, "Send one Cypher statement without comments.")


def _is_word_char(char: str, first: bool) -> bool:
    return char == "_" or char.isalpha() or (not first and char.isdigit())


def tokenize(text: str) -> list[Token]:
    """The tokens of a statement. Comments, control characters and open strings are refused."""
    tokens: list[Token] = []
    position, size = 0, len(text)
    while position < size:
        char = text[position]
        if char in " \t\r\n":
            position += 1
        elif char == "/" and text[position + 1 : position + 2] in ("/", "*"):
            raise _syntax("comments are not allowed")
        elif char in "'\"":
            end = position + 1
            while end < size and text[end] != char:
                end += 2 if text[end] == "\\" else 1
            if end >= size:
                raise _syntax("a string is not closed")
            tokens.append(Token("STRING", text[position + 1 : end]))
            position = end + 1
        elif char == "`":
            end = text.find("`", position + 1)
            if end < 0:
                raise _syntax("a quoted name is not closed")
            tokens.append(Token("QUOTED", text[position + 1 : end]))
            position = end + 1
        elif char == "$":
            end = position + 1
            while end < size and _is_word_char(text[end], False):
                end += 1
            if end == position + 1:
                raise _syntax("a parameter has no name")
            tokens.append(Token("PARAM", text[position + 1 : end]))
            position = end
        elif char.isdigit():
            end = position
            while end < size and text[end].isdigit():
                end += 1
            if text[end : end + 1] == "." and text[end + 1 : end + 2].isdigit():
                end += 1
                while end < size and text[end].isdigit():
                    end += 1
            if text[end : end + 1] in ("e", "E") and (
                text[end + 1 : end + 2].isdigit()
                or (text[end + 1 : end + 2] in "+-" and text[end + 2 : end + 3].isdigit())
            ):
                end += 2
                while end < size and text[end].isdigit():
                    end += 1
            tokens.append(Token("NUMBER", text[position:end]))
            position = end
        elif _is_word_char(char, True):
            end = position
            while end < size and _is_word_char(text[end], False):
                end += 1
            tokens.append(Token("WORD", text[position:end]))
            position = end
        elif char == "." and text[position + 1 : position + 2] == ".":
            tokens.append(Token("PUNCT", ".."))
            position += 2
        elif char in "()[]{},:.|*+-/%^=<>!~;&@":
            tokens.append(Token("PUNCT", char))
            position += 1
        else:
            raise _syntax(f"the character {char!r} is not allowed here")
    return tokens


def _punct(token: Token | None, *values: str) -> bool:
    return token is not None and token.kind == "PUNCT" and token.text in values


def _word(token: Token | None) -> str:
    return token.text.upper() if token is not None and token.kind == "WORD" else ""


def _number(token: Token | None) -> int | None:
    if token is not None and token.kind == "NUMBER" and token.text.isdigit():
        return int(token.text)
    return None


def _too_deep(bound: int | None) -> TctError:
    return refuse(
        "depth",
        f"a variable-length pattern needs an upper bound of at most {MAX_DEPTH}",
        f"Write the bound explicitly, for example [*1..{MAX_DEPTH}] or {{1,{MAX_DEPTH}}}.",
    )


def _check_bound(low: int | None, high: int | None) -> None:
    if high is None or high > MAX_DEPTH or (low is not None and low > high):
        raise _too_deep(high)


def _check_statement(tokens: list[Token]) -> None:
    if not tokens:
        raise _syntax("the statement is empty")
    first = _word(tokens[0])
    if first in WRITE_WORDS:
        raise refuse(
            "write_clause",
            f"{first} would change the graph",
            "graph_query only reads. Use graph_upsert to write.",
        )
    if first not in START_WORDS:
        raise refuse(
            "not_read_only",
            f"a read-only statement starts with MATCH, OPTIONAL MATCH, WITH, UNWIND or RETURN, not {tokens[0].text!r}",
            "Only reading clauses are accepted.",
        )
    rel_brackets: list[bool] = []  # one flag per open "[": is it a relationship pattern?
    for index, token in enumerate(tokens):
        previous = tokens[index - 1] if index else None
        following = tokens[index + 1] if index + 1 < len(tokens) else None
        if token.kind == "QUOTED" and _punct(following, "("):  # `name`(...) would dodge the list
            raise refuse(
                "unknown_function",
                f"the quoted name {token.text!r} cannot be called",
                "Call a plain reading function without backquotes.",
            )
        if token.kind == "WORD":
            name = token.text.upper()
            if _punct(previous, "."):
                # A property name, or half of a namespaced call (db.x(...), apoc.x(...)).
                if _punct(following, "("):
                    raise refuse(
                        "unknown_function",
                        f"the call {token.text}(...) is not allowed",
                        "Namespaced functions are not available.",
                    )
                continue
            if name in WRITE_WORDS:
                raise refuse(
                    "write_clause",
                    f"{name} would change the graph",
                    "graph_query only reads. Use graph_upsert to write.",
                )
            if name in OTHER_DENIED:
                raise refuse(
                    "not_read_only",
                    f"{name} is not a reading clause",
                    "Only MATCH, OPTIONAL MATCH, WITH, UNWIND and RETURN are accepted.",
                )
            if _punct(following, "(") and name not in _BEFORE_PAREN:
                if token.text.lower() not in FUNCTIONS or _punct(previous, "."):
                    raise refuse(
                        "unknown_function",
                        f"the function {token.text}() is not allowed",
                        "Use count, collect, size, length, nodes, relationships, type, label, "
                        "coalesce, toString, toLower, shortestPath and the other plain reading functions.",
                    )
        elif token.kind == "PUNCT":
            if token.text == ";":
                if index != len(tokens) - 1:
                    raise refuse(
                        "stacked", "send one statement at a time", "Remove the extra statements."
                    )
            elif token.text == "[":
                rel_brackets.append(_punct(previous, "-"))
            elif token.text == "]":
                if rel_brackets:
                    rel_brackets.pop()
            elif token.text == "*":
                if rel_brackets and rel_brackets[-1]:
                    _check_star(tokens, index)
                elif _punct(previous, ">", "-"):
                    raise _too_deep(None)  # ->*(b): a quantifier with no bound
            elif token.text == "+" and _punct(previous, ">", "-"):
                raise _too_deep(None)
            elif token.text == "{" and (
                following is not None and (following.kind == "NUMBER" or _punct(following, ","))
            ):
                _check_quantifier(tokens, index)


def _check_star(tokens: list[Token], star: int) -> None:
    """``[*]``, ``[*3]``, ``[*1..3]``, ``[*..3]``, ``[* SHORTEST 1..3]``: the upper bound must be there."""
    position = star + 1
    while _word(tokens[position] if position < len(tokens) else None) in _PATH_MODES:
        position += 1
    nxt = tokens[position] if position < len(tokens) else None
    low = _number(nxt)
    if low is not None:
        position += 1
        nxt = tokens[position] if position < len(tokens) else None
        if not _punct(nxt, ".."):
            _check_bound(None, low)  # *3: exactly 3
            return
    if _punct(nxt, ".."):
        position += 1
        _check_bound(low, _number(tokens[position] if position < len(tokens) else None))
        return
    raise _too_deep(None)


def _check_quantifier(tokens: list[Token], brace: int) -> None:
    """``{3}``, ``{1,3}``, ``{,3}``: the upper bound must be there."""
    position = brace + 1
    low = _number(tokens[position])
    if low is not None:
        position += 1
    if position < len(tokens) and _punct(tokens[position], "}"):
        _check_bound(None, low)  # {3}: exactly 3
        return
    if position < len(tokens) and _punct(tokens[position], ","):
        high = _number(tokens[position + 1] if position + 1 < len(tokens) else None)
        _check_bound(low, high)
        return
    raise _syntax("a path quantifier is not well formed")


def check(cypher: str, *, limit: int) -> Checked:
    """Accept one read-only statement, or raise ``invalid_argument`` with ``data.reason``.

    A ``LIMIT limit+1`` is appended when the statement has no ``LIMIT`` (the caller reads one
    row more than it shows, to know whether the answer was cut).
    """
    tokens = tokenize(cypher)
    if tokens and _punct(tokens[-1], ";"):
        tokens.pop()
        cypher = cypher.rstrip()
        cypher = cypher[:-1] if cypher.endswith(";") else cypher
    for token in tokens:
        if _punct(token, ";"):
            raise refuse("stacked", "send one statement at a time", "Remove the extra statements.")
    _check_statement(tokens)
    text = cypher.strip()
    if any(_word(token) == "LIMIT" for token in tokens):
        return Checked(text, False)
    return Checked(f"{text} LIMIT {limit + 1}", True)
