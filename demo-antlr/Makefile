PYTHON ?= python3
VENV := .venv
VENV_PYTHON := $(VENV)/bin/python
ANTLR := $(VENV)/bin/antlr4
GRAMMAR := Calculator.g4
GENERATED := CalculatorLexer.py CalculatorParser.py CalculatorVisitor.py CalculatorListener.py

.PHONY: all setup generate run test clean

all: generate

setup: $(VENV_PYTHON)

$(VENV_PYTHON): requirements.txt
	$(PYTHON) -m venv $(VENV)
	$(VENV_PYTHON) -m pip install -r requirements.txt
	$(VENV_PYTHON) -m pip install antlr4-tools

generate: setup $(GENERATED)

$(GENERATED): $(GRAMMAR) $(ANTLR)
	$(ANTLR) -Dlanguage=Python3 -visitor $(GRAMMAR)

run: generate
	$(VENV_PYTHON) calculator.py $(EXPR)

test: generate
	$(VENV_PYTHON) calculator.py '2 + 3 * (4 - 1)'
	printf '%s\n' '-2.5 / 0.5' | $(VENV_PYTHON) calculator.py

clean:
	rm -rf $(VENV) __pycache__
	rm -f Calculator.interp Calculator.tokens CalculatorLexer.interp CalculatorLexer.tokens
	rm -f $(GENERATED)