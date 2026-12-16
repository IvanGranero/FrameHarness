"""A Polars expression written as text, built by walking its syntax tree. Nothing is executed as Python: only the
operations listed here exist, a method can only be called (never passed around), and there is no way to name a
function, file or object outside the list."""

from __future__ import annotations

import ast
import operator

import polars as pl

from frameharness.core import ActionError, ascii_text

MAX_CHARS, MAX_NODES = 2000, 300

FUNCTIONS = ("col", "lit", "len", "element", "all", "exclude", "when", "coalesce", "concat_str", "concat_list",
             "max_horizontal", "min_horizontal", "sum_horizontal", "mean_horizontal", "all_horizontal",
             "any_horizontal")
DTYPES = ("Int8", "Int16", "Int32", "Int64", "UInt8", "UInt16", "UInt32", "UInt64", "Float32", "Float64", "String",
          "Boolean", "Binary", "Date", "Datetime", "Time", "Categorical")
METHODS = {
    "expr": """abs add alias all any arg_max arg_min arg_sort backward_fill bottom_k cast ceil clip count cum_count
        cum_max cum_min cum_sum cut diff drop_nulls eq exp fill_nan fill_null filter first floor forward_fill ge gt
        implode is_between is_duplicated is_first_distinct is_in is_last_distinct is_nan is_not_null is_null is_unique
        last le len log lt max mean median min mode n_unique ne not_ null_count over pct_change product quantile rank
        replace replace_strict reverse rle_id rolling_max rolling_mean rolling_median rolling_min rolling_std
        rolling_sum round shift sign slice sort sort_by sqrt std sum top_k unique unique_counts var head tail
        value_counts""",
    "str": """contains contains_any count_matches decode encode ends_with extract extract_all find head join
        len_bytes len_chars replace replace_all reverse slice split starts_with strip_chars strip_chars_start
        strip_chars_end strip_prefix strip_suffix tail to_datetime to_date to_integer to_lowercase to_uppercase""",
    "bin": "contains decode encode ends_with get head reinterpret size slice starts_with tail",
    "list": """contains count_matches eval first get head join last len max mean min n_unique slice sort sum tail
        unique""",
    "dt": "date day epoch hour microsecond millisecond minute month second strftime time total_seconds "
          "total_milliseconds truncate weekday year",
    "when": "then otherwise when",
}
METHODS = {kind: frozenset(names.split()) for kind, names in METHODS.items()}
_NAMESPACES = {type(getattr(pl.col("x"), n)): n for n in ("str", "bin", "list", "dt")}
_WHEN = tuple({type(pl.when(True)), type(pl.when(True).then(1)), type(pl.when(True).then(1).when(True)),
               type(pl.when(True).then(1).when(True).then(1))})
_BINARY = {ast.Add: operator.add, ast.Sub: operator.sub, ast.Mult: operator.mul, ast.Div: operator.truediv,
           ast.FloorDiv: operator.floordiv, ast.Mod: operator.mod, ast.BitAnd: operator.and_,
           ast.BitOr: operator.or_, ast.BitXor: operator.xor}
_COMPARE = {ast.Eq: operator.eq, ast.NotEq: operator.ne, ast.Lt: operator.lt, ast.LtE: operator.le,
            ast.Gt: operator.gt, ast.GtE: operator.ge}


def _ascii(value: pl.Expr) -> pl.Expr:
    """``ascii(expression)``: bytes as text, one character per byte, unprintable ones as dots."""
    return value.map_batches(
        lambda s: pl.Series(s.name, [None if v is None else ascii_text(v) for v in s], dtype=pl.String),
        return_dtype=pl.String)


def _printable_count(value: pl.Expr) -> pl.Expr:
    """``printable_count(expression)``: how many bytes of each value are printable ASCII (a dot byte included)."""
    return value.map_batches(
        lambda s: pl.Series(s.name, [None if v is None else sum(0x20 <= b <= 0x7E for b in v) for v in s],
                            dtype=pl.UInt32), return_dtype=pl.UInt32)


_HELPERS = {"ascii": _ascii, "printable_count": _printable_count}


def _kind(value) -> str:
    if isinstance(value, pl.Expr):
        return "when" if isinstance(value, _WHEN) else "expr"
    if isinstance(value, _WHEN):
        return "when"
    return _NAMESPACES.get(type(value), "")


class _Builder:
    def build(self, node: ast.AST):
        if isinstance(node, ast.Constant):
            if node.value is None or isinstance(node.value, (bool, str, bytes, float)):
                return node.value
            if isinstance(node.value, int) and abs(node.value) < 2**63:
                return node.value
        elif isinstance(node, (ast.List, ast.Tuple)):
            return [self.build(item) for item in node.elts]
        elif isinstance(node, ast.UnaryOp):
            value = self.build(node.operand)
            if isinstance(node.op, ast.USub) and (isinstance(value, (int, float, pl.Expr))):
                return -value
            if isinstance(node.op, ast.Invert) and isinstance(value, pl.Expr):
                return ~value
        elif isinstance(node, ast.BinOp) and type(node.op) in _BINARY:
            return self._operate(_BINARY[type(node.op)], self.build(node.left), self.build(node.right))
        elif isinstance(node, ast.Compare) and len(node.ops) == 1 and type(node.ops[0]) in _COMPARE:
            return self._operate(_COMPARE[type(node.ops[0])], self.build(node.left), self.build(node.comparators[0]))
        elif isinstance(node, ast.Call):
            return self._call(node)
        elif isinstance(node, ast.Attribute):
            if isinstance(node.value, ast.Name) and node.value.id == "pl" and node.attr in DTYPES:
                return getattr(pl, node.attr)
            owner = self.build(node.value)
            if node.attr in ("str", "bin", "list", "dt") and _kind(owner) == "expr":
                return getattr(owner, node.attr)
            raise ActionError(f"'{node.attr}' is not available here")
        elif isinstance(node, ast.BoolOp):
            raise ActionError("Use & and | between conditions in brackets, and ~ for not")
        raise ActionError(f"Not allowed in an expression: {ast.unparse(node)[:80]}")

    def _operate(self, function, left, right):
        # Only with an expression on a side: two plain values would be computed here, however large.
        if not (isinstance(left, pl.Expr) or isinstance(right, pl.Expr)):
            raise ActionError("Arithmetic and comparisons need a column or pl.lit(...) on one side")
        return function(left, right)

    def _call(self, node: ast.Call):
        target = node.func
        if any(isinstance(a, ast.Starred) for a in node.args) or any(k.arg is None for k in node.keywords):
            raise ActionError("* and ** are not available")
        if isinstance(target, ast.Name) and target.id in _HELPERS:
            function = _HELPERS[target.id]
        elif isinstance(target, ast.Attribute) and isinstance(target.value, ast.Name) and target.value.id == "pl":
            if target.attr not in FUNCTIONS:
                raise ActionError(f"pl.{target.attr} is not available. Functions: {', '.join(FUNCTIONS)}")
            function = getattr(pl, target.attr)
        elif isinstance(target, ast.Attribute):
            owner = self.build(target.value)
            kind = _kind(owner)
            if target.attr not in METHODS.get(kind, ()) or not hasattr(owner, target.attr):
                raise ActionError(f"The method '{target.attr}' is not available{f' on .{kind}' if kind else ''}")
            function = getattr(owner, target.attr)
        else:
            raise ActionError(f"{ast.unparse(target)[:60]}(...) cannot be called: only ascii(...), printable_count(...), "
                              "pl functions such as pl.len() and expression methods such as .sum()")
        arguments = [self.build(a) for a in node.args]
        return function(*arguments, **{k.arg: self.build(k.value) for k in node.keywords})


def expression(text: str) -> pl.Expr:
    if len(text) > MAX_CHARS:
        raise ActionError(f"The expression is longer than {MAX_CHARS:,} characters")
    try:
        tree = ast.parse(text.strip(), mode="eval")
        if sum(1 for _ in ast.walk(tree)) > MAX_NODES:
            raise ActionError("The expression is too long")
        result = _Builder().build(tree.body)
    except ActionError:
        raise
    except SyntaxError as exc:
        raise ActionError(f"Not a valid expression: {exc.msg}") from None
    except Exception as exc:  # noqa: BLE001 - Polars rejecting arguments, or nesting too deep
        raise ActionError(f"Cannot build the expression: {type(exc).__name__}: {str(exc)[:200]}") from None
    if not isinstance(result, pl.Expr):
        raise ActionError("That is a value, not an expression over columns")
    return result
