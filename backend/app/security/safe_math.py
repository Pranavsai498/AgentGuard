"""Safe, AST-only arithmetic evaluator (ZERO eval/exec, strict bounds).

Used to answer and verify pure numeric expressions accurately in <1 ms instead
of wasting LLM calls or flagging valid computed results as numeric drift.
"""

from __future__ import annotations

import ast
import math
import operator
import re
from collections.abc import Callable
from typing import Any

_ARITH_EXPR_RE = re.compile(
    r"^\s*(?:what\s+is\s+|calculate\s+|compute\s+|solve\s+)?"
    r"([\-0-9][0-9\s+\-*/().%^]*[0-9)])\s*[=?]?\s*$",
    re.IGNORECASE,
)
_INLINE_EXPR_RE = re.compile(
    r"(?<![A-Za-z0-9\-])(-?\d+(?:\.\d+)?(?:\s*[+\-*/]\s*\d+(?:\.\d+)?){1,12})(?![A-Za-z0-9\-])"
)
_ISO_DATE_LIKE_RE = re.compile(r"^\d{4}-\d{1,2}-\d{1,2}$")
_PHONE_LIKE_RE = re.compile(r"^\d{3}-\d{3,4}-\d{4}$")
_DATE_RANGE_RE = re.compile(r"^(?:19|20)\d{2}\s*[-/]\s*(?:\d{2}|\d{4})$")
_MONTH_DAY_PAIR_RE = re.compile(r"^(?:0?[1-9]|1[0-2])\s*/\s*(?:0?[1-9]|[12]\d|3[01])$")
_TIGHT_RANGE_RE = re.compile(r"^\d+\s*[-/]\s*\d+$")


def _looks_like_date_or_range(raw_expr: str) -> bool:
    return bool(
        _ISO_DATE_LIKE_RE.match(raw_expr)
        or _PHONE_LIKE_RE.match(raw_expr)
        or _DATE_RANGE_RE.match(raw_expr)
        or _MONTH_DAY_PAIR_RE.match(raw_expr)
    )


_BIN_OPS: dict[type[ast.operator], Callable[[float, float], float]] = {
    ast.Add: operator.add,
    ast.Sub: operator.sub,
    ast.Mult: operator.mul,
    ast.Div: operator.truediv,
    ast.Mod: operator.mod,
    ast.Pow: operator.pow,
}
_UNARY_OPS: dict[type[ast.unaryop], Callable[[float], float]] = {
    ast.UAdd: operator.pos,
    ast.USub: operator.neg,
}
MAX_AST_NODES = 40
MAX_EXPONENT = 12.0


def _eval_node(node: ast.AST, counter: list[int]) -> float:
    counter[0] += 1
    if counter[0] > MAX_AST_NODES:
        raise ValueError("Expression too complex.")
    if isinstance(node, ast.Expression):
        return _eval_node(node.body, counter)
    if isinstance(node, ast.Constant) and isinstance(node.value, (int, float)):
        if isinstance(node.value, bool):
            raise ValueError("Booleans are not allowed.")
        val = float(node.value)
        if not math.isfinite(val) or abs(val) > 1e15:
            raise ValueError("Numeric literal out of bounds.")
        return val
    if isinstance(node, ast.UnaryOp) and type(node.op) in _UNARY_OPS:
        return _UNARY_OPS[type(node.op)](_eval_node(node.operand, counter))
    if isinstance(node, ast.BinOp) and type(node.op) in _BIN_OPS:
        left = _eval_node(node.left, counter)
        right = _eval_node(node.right, counter)
        if isinstance(node.op, ast.Pow) and abs(right) > MAX_EXPONENT:
            raise ValueError("Exponent too large.")
        if isinstance(node.op, (ast.Div, ast.Mod)) and abs(right) < 1e-12:
            raise ValueError("Division by zero.")
        result = _BIN_OPS[type(node.op)](left, right)
        if isinstance(result, complex):
            raise ValueError("Complex numbers are not supported.")
        f_res = float(result)
        if not math.isfinite(f_res) or abs(f_res) > 1e15:
            raise ValueError("Result out of bounds.")
        return f_res
    raise ValueError("Unsupported syntax in arithmetic expression.")


def safe_eval_arithmetic(expr: str) -> float | None:
    """Safely evaluate a pure arithmetic expression using ast.parse, or return None."""
    normalized = expr.strip().replace("^", "**")
    if not normalized or len(normalized) > 120:
        return None
    try:
        tree: Any = ast.parse(normalized, mode="eval")
        val = _eval_node(tree, [0])
        return round(val, 6)
    except (SyntaxError, ValueError, TypeError, ZeroDivisionError, OverflowError):
        return None


def extract_pure_arithmetic_task(task_text: str) -> tuple[str, float] | None:
    """Return (expr, value) when task_text is strictly a pure arithmetic calculation."""
    m = _ARITH_EXPR_RE.match(task_text)
    if m is None:
        return None
    expr = " ".join(m.group(1).split())
    if _looks_like_date_or_range(expr):
        return None
    if not any(op in expr for op in ("+", "-", "*", "/", "%", "^")):
        return None
    val = safe_eval_arithmetic(expr)
    if val is None:
        return None
    return expr, val


def evaluate_inline_expressions(text: str) -> list[float]:
    """Evaluate simple arithmetic expressions found inside source text."""
    results: list[float] = []
    for match in _INLINE_EXPR_RE.finditer(text):
        raw_expr = match.group(1).strip()
        if _looks_like_date_or_range(raw_expr):
            continue
        # Reject tight unspaced '-' or '/' pairs (e.g. "10-20", "12/28") unless adjacent to '='.
        if _TIGHT_RANGE_RE.match(raw_expr) and ("-" in raw_expr or "/" in raw_expr):
            before = text[max(0, match.start() - 4) : match.start()]
            after = text[match.end() : min(len(text), match.end() + 4)]
            if "=" not in before and "=" not in after and " " not in raw_expr:
                continue
        val = safe_eval_arithmetic(raw_expr)
        if val is not None:
            results.append(val)
    return results


def format_numeric_result(value: float) -> str:
    """Format integers without '.0' and floats concisely."""
    if value.is_integer():
        return str(int(value))
    return f"{value:.6g}"
