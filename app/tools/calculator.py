import ast
import operator


OPERATORS = {
    ast.Add: operator.add,
    ast.Sub: operator.sub,
    ast.Mult: operator.mul,
    ast.Div: operator.truediv,
    ast.FloorDiv: operator.floordiv,
    ast.Mod: operator.mod,
    ast.Pow: operator.pow,
    ast.USub: operator.neg,
    ast.UAdd: operator.pos,
}


def evaluate(node):
    if isinstance(node, ast.Constant):
        if type(node.value) in (int, float):
            if abs(node.value) > 10**12:
                raise ValueError("Number too large")
            return node.value

    if isinstance(node, ast.BinOp):
        operation = OPERATORS.get(type(node.op))

        if operation is None:
            raise ValueError("Unsupported operator")

        left = evaluate(node.left)
        right = evaluate(node.right)

        if isinstance(node.op, ast.Pow):
            if abs(right) > 12:
                raise ValueError("Exponent too large")

        result = operation(left, right)

        if type(result) not in (int, float):
            raise ValueError("Unsupported result")

        if abs(result) > 10**100:
            raise ValueError("Result too large")

        return result

    if isinstance(node, ast.UnaryOp):
        operation = OPERATORS.get(type(node.op))

        if operation:
            return operation(evaluate(node.operand))

    raise ValueError("Invalid mathematical expression")


def calculate(expression):
    try:
        if len(expression) > 200:
            raise ValueError("Expression too long")

        expression = expression.replace("^", "**")

        tree = ast.parse(expression, mode="eval")

        result = evaluate(tree.body)

        return f"Result: {result}"

    except Exception as error:
        return f"Calculation error: {error}"