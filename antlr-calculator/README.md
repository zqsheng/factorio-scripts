# ANTLR Calculator

A minimal calculator implemented with an ANTLR grammar and a Python visitor.

It supports:

- Addition, subtraction, multiplication, and division
- Unary `+` and `-`
- Parentheses
- Integer and decimal numbers
- Operator precedence and left associativity

## Run

The Makefile manages the virtual environment and parser generation:

```sh
make setup
make generate
make run EXPR='2 + 3 * (4 - 1)'
# 11

make test
```

`make run` accepts an expression through `EXPR`. For piped input, use the virtual-environment Python directly:

Create an environment and install the runtime:

```sh
python3 -m venv .venv
. .venv/bin/activate
python -m pip install -r requirements.txt
```

The generated ANTLR files are intentionally kept out of the source listing. Generate them with the ANTLR tool:

```sh
antlr4 -Dlanguage=Python3 -visitor Calculator.g4
```

Then evaluate an expression:

```sh
python calculator.py '2 + 3 * (4 - 1)'
# 11

printf '%s\n' '-2.5 / 0.5' | python calculator.py
# -5
```

Install the ANTLR tool with `pip install antlr4-tools` if the `antlr4` command is not already available. Java is required by the ANTLR tool.
