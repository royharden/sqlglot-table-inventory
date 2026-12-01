"""Static physical-table inventory for one restricted SQLite SELECT.

The input is screened, tokenized, and parsed. A query is accepted only when
the token stream and the AST describe the same restricted shape.
"""

from __future__ import annotations

import json
import logging
import re
import sys

logging.getLogger("sqlglot").setLevel(logging.CRITICAL)
import sqlglot
from sqlglot import exp
from sqlglot.errors import ErrorLevel
from sqlglot.tokens import TokenType

MAX_BYTES = 2048
MAX_JOINS = 10
IDENT_RE = re.compile(r"[A-Za-z_][A-Za-z0-9_]{0,31}\Z")
MARKERS = ("--", "/*", "*/")
FORBIDDEN = frozenset("'\"`;()[]`\\")
ALLOWED_NODES = (
    exp.Select,
    exp.Column,
    exp.From,
    exp.Join,
    exp.Identifier,
    exp.Table,
    exp.TableAlias,
    exp.EQ,
    exp.Literal,
)
WHITESPACE = frozenset("\t\n\r\f\v ")


class Invalid(Exception):
    """Input is outside the restricted grammar. The message is never the SQL."""


def inventory(raw: bytes) -> dict[str, list[str] | str]:
    try:
        return {"tables": extract(raw)}
    except Exception:
        return {"error": "INVALID_INPUT"}


def extract(raw: bytes) -> list[str]:
    text = _screen(raw)
    try:
        tokens = sqlglot.tokenize(text, read="sqlite")
    except Exception:
        raise Invalid from None
    token_shape = _shape_from_tokens(tokens, text)
    try:
        trees = sqlglot.parse(text, read="sqlite", error_level=ErrorLevel.IMMEDIATE)
    except Exception:
        raise Invalid from None
    if len(trees) != 1 or not isinstance(trees[0], exp.Select):
        raise Invalid
    if _shape_from_ast(trees[0]) != token_shape:
        raise Invalid
    return sorted({name.lower() for name, _alias in token_shape["tables"]})


def _screen(raw: bytes) -> str:
    if not isinstance(raw, (bytes, bytearray)) or not raw or len(raw) > MAX_BYTES:
        raise Invalid
    try:
        text = bytes(raw).decode("ascii")
    except UnicodeDecodeError:
        raise Invalid from None
    if any(marker in text for marker in MARKERS):
        raise Invalid
    if any(char in FORBIDDEN for char in text):
        raise Invalid
    if any(char not in WHITESPACE and not (32 <= ord(char) <= 126) for char in text):
        raise Invalid
    return text


def _shape_from_tokens(tokens: list, text: str) -> dict:
    cursor = {"i": 0}

    def peek():
        index = cursor["i"]
        return tokens[index] if index < len(tokens) else None

    def take(kind: TokenType):
        token = peek()
        if token is None or token.token_type != kind or token.comments:
            raise Invalid
        cursor["i"] += 1
        return token

    def name() -> str:
        token = peek()
        if (
            token is None
            or token.token_type != TokenType.VAR
            or token.comments
            or IDENT_RE.fullmatch(token.text) is None
        ):
            raise Invalid
        cursor["i"] += 1
        return token.text

    def reference() -> tuple[str, str]:
        qualifier = name()
        take(TokenType.DOT)
        return qualifier, name()

    def table() -> tuple[str, str | None]:
        table_name = name()
        alias = None
        if peek() is not None and peek().token_type == TokenType.ALIAS:
            take(TokenType.ALIAS)
            alias = name()
        return table_name, alias

    take(TokenType.SELECT)
    columns: list[tuple[str, str]] = []
    literal = False
    current = peek()
    if current is not None and current.token_type == TokenType.NUMBER:
        token = take(TokenType.NUMBER)
        if token.text != "1" or text[token.start : token.end + 1] != "1":
            raise Invalid
        literal = True
    else:
        columns.append(reference())
        while peek() is not None and peek().token_type == TokenType.COMMA:
            take(TokenType.COMMA)
            columns.append(reference())
    tables: list[tuple[str, str | None]] = []
    if peek() is not None and peek().token_type == TokenType.FROM:
        if literal:
            raise Invalid
        take(TokenType.FROM)
        tables.append(table())
        while peek() is not None and peek().token_type == TokenType.JOIN:
            if len(tables) > MAX_JOINS:
                raise Invalid
            take(TokenType.JOIN)
            tables.append(table())
            take(TokenType.ON)
            columns.append(reference())
            equals = take(TokenType.EQ)
            if equals.text != "=" or text[equals.start : equals.end + 1] != "=":
                raise Invalid
            columns.append(reference())
    elif not literal:
        raise Invalid
    if peek() is not None:
        raise Invalid
    return {"literal": literal, "tables": tuple(tables), "columns": tuple(columns)}


def _occupied(node: exp.Expression) -> set[str]:
    found = set()
    for key, value in node.args.items():
        if value is None or value is False or value == [] or value == "":
            continue
        found.add(key)
    return found


def _identifier(node: object) -> str:
    if type(node) is not exp.Identifier or _occupied(node) != {"this"}:
        raise Invalid
    if node.args.get("quoted") not in (None, False):
        raise Invalid
    text = node.this
    if not isinstance(text, str) or IDENT_RE.fullmatch(text) is None:
        raise Invalid
    return text


def _physical(node: object) -> tuple[str, str | None]:
    if type(node) is not exp.Table:
        raise Invalid
    keys = _occupied(node)
    if keys not in ({"this"}, {"this", "alias"}):
        raise Invalid
    table_name = _identifier(node.args.get("this"))
    alias = None
    if "alias" in keys:
        alias_node = node.args.get("alias")
        if type(alias_node) is not exp.TableAlias or _occupied(alias_node) != {"this"}:
            raise Invalid
        alias = _identifier(alias_node.args.get("this"))
    return table_name, alias


def _column(node: object, scopes: set[str]) -> tuple[str, str]:
    if type(node) is not exp.Column or _occupied(node) != {"this", "table"}:
        raise Invalid
    column_name = _identifier(node.args.get("this"))
    qualifier = _identifier(node.args.get("table"))
    if qualifier.lower() not in scopes:
        raise Invalid
    return qualifier, column_name


def _shape_from_ast(tree: exp.Select) -> dict:
    for node in tree.walk():
        if type(node) not in ALLOWED_NODES or getattr(node, "comments", None):
            raise Invalid
    keys = _occupied(tree)
    expressions = list(tree.args.get("expressions") or [])
    if keys == {"expressions"}:
        if len(expressions) != 1 or type(expressions[0]) is not exp.Literal:
            raise Invalid
        literal = expressions[0]
        if literal.args.get("is_string") is not False or literal.this != "1" or not literal.is_int:
            raise Invalid
        return {"literal": True, "tables": (), "columns": ()}
    if "from_" not in keys or not keys <= {"expressions", "from_", "joins"}:
        raise Invalid
    source = tree.args.get("from_")
    if type(source) is not exp.From or _occupied(source) != {"this"}:
        raise Invalid
    tables = [_physical(source.this)]
    joins = list(tree.args.get("joins") or [])
    if len(joins) > MAX_JOINS:
        raise Invalid
    pending: list[tuple[object, object]] = []
    for join in joins:
        if type(join) is not exp.Join or _occupied(join) != {"this", "on"}:
            raise Invalid
        tables.append(_physical(join.args.get("this")))
        condition = join.args.get("on")
        if type(condition) is not exp.EQ or _occupied(condition) != {"this", "expression"}:
            raise Invalid
        pending.append((condition.args.get("this"), condition.args.get("expression")))
    scopes: set[str] = set()
    for table_name, alias in tables:
        visible = (alias or table_name).lower()
        if visible in scopes:
            raise Invalid
        scopes.add(visible)
    columns = [_column(expression, scopes) for expression in expressions]
    for left, right in pending:
        columns.append(_column(left, scopes))
        columns.append(_column(right, scopes))
    if not columns:
        raise Invalid
    return {"literal": False, "tables": tuple(tables), "columns": tuple(columns)}


def _argument_class(argv: list[str]) -> str:
    if argv == ["--dialect", "sqlite"]:
        return "sqlite"
    if len(argv) == 2 and argv[0] == "--dialect":
        return "unsupported"
    return "bad"


def main(argv: list[str] | None = None, raw: bytes | None = None) -> int:
    if argv is None:
        argv = sys.argv[1:]
    if raw is None:
        raw = sys.stdin.buffer.read(MAX_BYTES + 1)
    kind = _argument_class(argv)
    if kind == "bad":
        payload: dict[str, list[str] | str] = {"error": "INVALID_INPUT"}
    elif kind == "unsupported":
        payload = {"error": "UNSUPPORTED_DIALECT"}
    else:
        payload = inventory(raw)
    sys.stdout.write(json.dumps(payload, separators=(",", ":")) + "\n")
    return 0 if "tables" in payload else 2


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except SystemExit:
        raise
    except Exception:
        sys.stdout.write('{"error":"INVALID_INPUT"}\n')
        raise SystemExit(2) from None
