"""Quick calc: evaluate arithmetic written in the text (Edit > Calculate, Ctrl+Alt+=).

Selection: replaced by its result.  No selection: the expression at the end of the line gets
" = result" appended (an existing "= old" is recomputed), so notes like "rent 12*8+3" or
"total: (45+30)/2 =" work. Safe: parsed with ast, never eval().

Operators + - * / // % ** (^ also means power) & | << >> ~, parentheses, 0x1f / 0b101 / 1_000 / 1e3,
constants pi e tau, functions sqrt sin cos tan asin acos atan log (base 10) ln exp abs round floor ceil min max.
"""
import ast
import math
import operator
import re

BINARY = {
    ast.Add: operator.add, ast.Sub: operator.sub, ast.Mult: operator.mul,
    ast.Div: operator.truediv, ast.FloorDiv: operator.floordiv, ast.Mod: operator.mod,
    ast.Pow: operator.pow, ast.BitAnd: operator.and_, ast.BitOr: operator.or_,
    ast.LShift: operator.lshift, ast.RShift: operator.rshift,
}
UNARY = {ast.UAdd: operator.pos, ast.USub: operator.neg, ast.Invert: operator.invert}
CONSTANTS = {"pi": math.pi, "e": math.e, "tau": math.tau}
FUNCTIONS = {
    "sqrt": math.sqrt, "sin": math.sin, "cos": math.cos, "tan": math.tan,
    "asin": math.asin, "acos": math.acos, "atan": math.atan, "log": math.log10,
    "ln": math.log, "exp": math.exp, "abs": abs, "round": round, "floor": math.floor,
    "ceil": math.ceil, "min": min, "max": max,
}
MAX_EXPONENT = 10000


class CalcError(Exception):
    pass


def _walk(node):
    """-> (value, uses_an_operator_or_function)"""
    if isinstance(node, ast.Expression):
        return _walk(node.body)
    if isinstance(node, ast.Constant):
        if isinstance(node.value, (int, float)) and not isinstance(node.value, bool):
            return node.value, False
        raise CalcError("only numbers are allowed")
    if isinstance(node, ast.Name):
        if node.id in CONSTANTS:
            return CONSTANTS[node.id], False
        raise CalcError(f"unknown name {node.id}")
    if isinstance(node, ast.UnaryOp) and type(node.op) in UNARY:
        value, _ = _walk(node.operand)
        return UNARY[type(node.op)](value), True
    if isinstance(node, ast.BinOp) and type(node.op) in BINARY:
        left, _ = _walk(node.left)
        right, _ = _walk(node.right)
        if isinstance(node.op, ast.Pow) and abs(right) > MAX_EXPONENT:
            raise CalcError("exponent too large")
        if isinstance(node.op, ast.LShift) and right > MAX_EXPONENT:
            raise CalcError("shift too large")
        try:
            return BINARY[type(node.op)](left, right), True
        except (ZeroDivisionError, TypeError, ValueError, OverflowError) as exc:
            raise CalcError("division by zero" if isinstance(exc, ZeroDivisionError)
                            else "can't calculate that") from None
    if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) \
            and node.func.id in FUNCTIONS and not node.keywords:
        args = [_walk(a)[0] for a in node.args]
        try:
            return FUNCTIONS[node.func.id](*args), True
        except (ValueError, TypeError, OverflowError, ZeroDivisionError):
            raise CalcError(f"{node.func.id}() can't take that") from None
    raise CalcError("not an arithmetic expression")


def evaluate(text):
    """-> (value, uses_an_operator_or_function). Raises CalcError."""
    cleaned = text.strip().replace("×", "*").replace("÷", "/").replace("^", "**")
    if not cleaned or len(cleaned) > 300:
        raise CalcError("nothing to calculate")
    try:
        tree = ast.parse(cleaned, mode="eval")
    except (SyntaxError, ValueError, MemoryError, RecursionError):
        raise CalcError("not an arithmetic expression") from None
    try:
        return _walk(tree)
    except RecursionError:
        raise CalcError("too deeply nested") from None


def fmt(value):
    if isinstance(value, bool):
        value = int(value)
    if isinstance(value, int):
        try:
            return str(value)
        except ValueError:                       # Python refuses to print 4300+ digit integers
            raise CalcError("result is too large") from None
    if isinstance(value, float):
        if math.isnan(value) or math.isinf(value):
            raise CalcError("result is not a number")
        if value == int(value) and abs(value) < 1e15:
            return str(int(value))
        return f"{value:.12g}"
    return str(value)


def extras(value):
    """Handy alternative forms of a whole-number result, for the status bar."""
    if isinstance(value, float) and value == int(value):
        value = int(value)
    if isinstance(value, int) and value >= 0 and value > 9:
        return f"hex {value:#x}  bin {value:#b}"
    return ""


def calculate_text(text):
    """Selection mode -> result text."""
    value, _ = evaluate(text)
    return fmt(value)


_EQ_TAIL = re.compile(r"^(.*[^=<>!])=\s*([-+0-9.,_eE]*)\s*$", re.S)


def calculate_line(line):
    """Line mode. -> (new_line, expression, result text, value) or raises CalcError.
    Finds the longest expression at the end of the line (before an optional trailing '=')."""
    body = line.rstrip()
    match = _EQ_TAIL.match(body)
    head = match.group(1) if match else body
    if match and match.group(2).strip():           # "a * b = 5": keep only if 5 is just a number
        try:
            evaluate(match.group(2))
        except CalcError:
            head, match = body, None
    for start in range(len(head)):
        if start and head[start - 1] not in " \t:,;([{=|":
            continue
        candidate = head[start:]
        if not candidate.strip():
            break
        try:
            value, used_operator = evaluate(candidate)
        except CalcError:
            continue
        if not used_operator:
            continue
        result = fmt(value)
        prefix = head[:start]
        kept = head.rstrip()
        return f"{kept} = {result}", candidate.strip(), result, value
    raise CalcError("no calculation found on this line")
