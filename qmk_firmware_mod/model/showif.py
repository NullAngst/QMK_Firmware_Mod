# SPDX-License-Identifier: GPL-3.0-only
"""Evaluator for VIA menu "showIf" expressions.

Grammar: {id} references, integers, == != < > <= >=, && || !, parentheses.
Anything malformed evaluates to True (show the control) rather than hiding
settings by accident. No eval().
"""

from __future__ import annotations

import re

_TOKEN = re.compile(r"\s*(\{[A-Za-z0-9_]+\}|\d+|==|!=|<=|>=|&&|\|\||[<>!()])")


class ShowIfError(ValueError):
    pass


def _tokenize(expr: str) -> list[str]:
    pos = 0
    tokens = []
    while pos < len(expr):
        if expr[pos].isspace():
            pos += 1
            continue
        m = _TOKEN.match(expr, pos)
        if not m:
            raise ShowIfError(f"bad character at {pos}: {expr[pos:pos + 8]!r}")
        tokens.append(m.group(1))
        pos = m.end()
    return tokens


def evaluate_strict(expr: str, values: dict[str, int]) -> bool:
    tokens = _tokenize(expr)
    pos = 0

    def peek():
        return tokens[pos] if pos < len(tokens) else None

    def take():
        nonlocal pos
        if pos >= len(tokens):
            raise ShowIfError("unexpected end")
        tok = tokens[pos]
        pos += 1
        return tok

    def primary() -> int:
        tok = take()
        if tok == "(":
            value = or_expr()
            if take() != ")":
                raise ShowIfError("missing )")
            return value
        if tok == "!":
            return int(not primary())
        if tok.startswith("{"):
            name = tok[1:-1]
            return int(values.get(name, 0))
        if tok.isdigit():
            return int(tok)
        raise ShowIfError(f"unexpected {tok!r}")

    def comparison() -> int:
        left = primary()
        while peek() in ("==", "!=", "<", ">", "<=", ">="):
            op = take()
            right = primary()
            left = int(
                {
                    "==": left == right,
                    "!=": left != right,
                    "<": left < right,
                    ">": left > right,
                    "<=": left <= right,
                    ">=": left >= right,
                }[op]
            )
        return left

    def and_expr() -> int:
        left = comparison()
        while peek() == "&&":
            take()
            right = comparison()
            left = int(bool(left) and bool(right))
        return left

    def or_expr() -> int:
        left = and_expr()
        while peek() == "||":
            take()
            right = and_expr()
            left = int(bool(left) or bool(right))
        return left

    result = or_expr()
    if pos != len(tokens):
        raise ShowIfError(f"trailing {tokens[pos]!r}")
    return bool(result)


def evaluate(expr: str | None, values: dict[str, int]) -> bool:
    if not expr:
        return True
    try:
        return evaluate_strict(expr, values)
    except ShowIfError:
        return True
