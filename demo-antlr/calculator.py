#!/usr/bin/env python3

"""Evaluate arithmetic expressions parsed by ANTLR."""

import argparse
import sys

from antlr4 import CommonTokenStream, InputStream
from antlr4.error.ErrorListener import ErrorListener
from CalculatorLexer import CalculatorLexer
from CalculatorParser import CalculatorParser
from CalculatorVisitor import CalculatorVisitor


class CalculatorErrorListener(ErrorListener):
    """Collect syntax errors so the CLI can report them consistently."""

    def __init__(self):
        super().__init__()
        self.errors = []

    def syntaxError(self, recognizer, offendingSymbol, line, column, msg, e):
        self.errors.append(f"line {line}:{column}: {msg}")


class Evaluator(CalculatorVisitor):
    def visitExpression(self, ctx):
        return self.visit(ctx.additiveExpression())

    def visitAdditiveExpression(self, ctx):
        result = self.visit(ctx.multiplicativeExpression(0))
        for index, operator in enumerate(ctx.operator or []):
            value = self.visit(ctx.multiplicativeExpression(index + 1))
            result = result + value if operator.text == "+" else result - value
        return result

    def visitMultiplicativeExpression(self, ctx):
        result = self.visit(ctx.unaryExpression(0))
        for index, operator in enumerate(ctx.operator or []):
            value = self.visit(ctx.unaryExpression(index + 1))
            if operator.text == "*":
                result *= value
            else:
                if value == 0:
                    raise ZeroDivisionError("division by zero")
                result /= value
        return result

    def visitUnaryExpression(self, ctx):
        if ctx.primaryExpression():
            return self.visit(ctx.primaryExpression())
        value = self.visit(ctx.unaryExpression())
        return value if ctx.operator.text == "+" else -value

    def visitPrimaryExpression(self, ctx):
        if ctx.NUMBER():
            return float(ctx.NUMBER().getText())
        return self.visit(ctx.additiveExpression())


def evaluate(expression):
    error_listener = CalculatorErrorListener()
    lexer = CalculatorLexer(InputStream(expression))
    lexer.removeErrorListeners()
    lexer.addErrorListener(error_listener)

    parser = CalculatorParser(CommonTokenStream(lexer))
    parser.removeErrorListeners()
    parser.addErrorListener(error_listener)
    tree = parser.expression()

    if error_listener.errors:
        raise ValueError("; ".join(error_listener.errors))
    return Evaluator().visit(tree)


def format_result(value):
    return str(int(value)) if value.is_integer() else str(value)


def main():
    argument_parser = argparse.ArgumentParser(
        description="Evaluate an arithmetic expression with ANTLR."
    )
    argument_parser.add_argument("expression", nargs="*", help="Expression to evaluate")
    arguments = argument_parser.parse_args()
    expression = (
        " ".join(arguments.expression)
        if arguments.expression
        else sys.stdin.read().strip()
    )

    if not expression:
        argument_parser.error("provide an expression or pipe one on stdin")

    try:
        print(format_result(evaluate(expression)))
    except (ValueError, ZeroDivisionError) as error:
        print(f"error: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
