# ANTLR Calculator

A minimal calculator implemented with an ANTLR grammar and a Python visitor.

It supports:

- Addition, subtraction, multiplication, and division
- Unary `+` and `-`
- Parentheses
- Integer and decimal numbers
- Operator precedence and left associativity

## EBNF

Extended Backus-Naur Form (EBNF) is a notation for describing the syntax of a language. It defines a set of rules; each rule gives the allowed sequence and combinations of symbols for a grammar construct.

The expressions in this project's [Calculator.g4](Calculator.g4) are written using ANTLR 4 syntax, which is closely based on EBNF.

### Core notation

| EBNF / ANTLR notation | Meaning | Example |
| --- | --- | --- |
| `name` | Reference to another rule | `multiplicativeExpression` |
| `A B` | Match `A`, followed by `B` | `NUMBER '.' DIGIT` |
| `A \| B` | Match either `A` or `B` | `'+' \| '-'` |
| `(...)` | Group alternatives or subexpressions | `( '+' \| '-' )` |
| `A?` | Match `A` zero or one time | `('.' DIGIT+)?` |
| `A*` | Match `A` zero or more times | `(( '*' \| '/' ) unaryExpression)*` |
| `A+` | Match `A` one or more times | `DIGIT+` |
| `'+'` | Literal terminal character or string | `'+'` |
| `[0-9]` | Character set range | `[0-9]` |
| `EOF` | End of input | `additiveExpression EOF` |

ANTLR uses some names differently from traditional EBNF:

- ANTLR rule names usually start with a lowercase letter, such as `expression`.
- Lexer rule names usually start with an uppercase letter, such as `NUMBER`.
- `-> skip` discards matched text instead of creating a token.
- `fragment` defines a reusable lexer fragment that does not become an independent token.

### Grammar rules

The calculator grammar has both parser rules and lexer rules.

```g4
expression
    : additiveExpression EOF
    ;
```

This is the starting rule. It accepts one additive expression and requires the parser to reach the end of the input.

```g4
additiveExpression
    : multiplicativeExpression (('+' | '-') multiplicativeExpression)*
    ;
```

The rule means:

```text
multiplicativeExpression
( '+' or '-' multiplicativeExpression )*
```

It requires one multiplicative expression first, followed by zero or more pairs of an addition/subtraction operator and another multiplicative expression. `*` implements repetition, so `1 + 2 - 3` and `1 - 2 + 3` are both allowed.

The same repetition pattern in the next rule defines multiplication and division:

```g4
multiplicativeExpression
    : unaryExpression (('*' | '/') unaryExpression)*
    ;
```

The nesting of parser rules encodes operator precedence:

```text
additiveExpression
  -> multiplicativeExpression
       -> unaryExpression
            -> primaryExpression
```

Therefore, `1 + 2 * 3` is parsed as `1 + (2 * 3)`, not `(1 + 2) * 3`.

The unary rule uses recursion to support signs:

```g4
unaryExpression
    : ('+' | '-') unaryExpression
    | primaryExpression
    ;
```

Each repetition of `*` or `+` is usually left-associative. For example, the additive repetition handles `8 - 3 - 2` from left to right. Recursion is used for constructs that depend on themselves, such as nested unary signs or expressions in parentheses.

The remaining primary-expression choices accept a number or a parenthesized additive expression:

```g4
primaryExpression
    : NUMBER
    | '(' additiveExpression ')'
    ;
```

### Tokens and lexer rules

Lexer rules describe how input characters become tokens:

```g4
NUMBER
    : DIGIT+ ('.' DIGIT+)?
    ;

fragment DIGIT
    : [0-9]
    ;
```

Here, `DIGIT+` means one or more digits, and `('.' DIGIT+)?` means an optional decimal point followed by at least one digit. Consequently, `123`, `3.14`, and `0.5` are valid numbers.

```g4
WS
    : [ \t\r\n]+ -> skip
    ;
```

This rule consumes whitespace characters and prevents them from appearing in the parser input.

## Other small grammar examples

EBNF can describe many kinds of small languages. The examples below illustrate progressively richer grammar concepts.

### Comma-separated names

```ebnf
nameList ::= name ("," name)*;
name     ::= letter (letter | digit | "_")*;
```

ANTLR 4 representation:

```g4
nameList
    : NAME (',' NAME)*
    ;

NAME
    : [a-zA-Z_] [a-zA-Z0-9_]*
    ;
```

This accepts `alice`, `alice,bob`, and `player_1,player_2`. It rejects trailing commas and repeated commas.

### Configuration assignments

```text
PORT=8080
MODE=release
DEBUG=true
```

```ebnf
configuration ::= assignment+;
assignment    ::= identifier "=" value newline;
identifier    ::= letter (letter | digit | "_")*;
value         ::= character+;
```

ANTLR 4 representation:

```g4
configuration
    : (assignment NEWLINE)* assignment NEWLINE* EOF
    ;

assignment
    : IDENTIFIER '=' VALUE
    ;

IDENTIFIER
    : [a-zA-Z_] [a-zA-Z0-9_]*
    ;

VALUE
    : ~[\r\n \t]+
    ;

NEWLINE
    : '\r'? '\n'
    ;

WS
    : [ \t]+ -> skip
    ;
```

This is useful for practicing multiline input, line endings, and assignments.

### Simple commands

```text
move 10
take copper-plate
stop
```

```ebnf
command ::= moveCommand | takeCommand | stopCommand;
moveCommand ::= "move" number;
takeCommand ::= "take" identifier;
stopCommand ::= "stop";
```

ANTLR 4 representation:

```g4
command
    : MOVE NUMBER EOF
    | TAKE NAME EOF
    | STOP EOF
    ;

MOVE: 'move';
TAKE: 'take';
STOP: 'stop';

NUMBER
    : [0-9]+
    ;

NAME
    : [a-zA-Z][a-zA-Z0-9_-]*
    ;

WS
    : [ \t\r\n]+ -> skip
    ;
```

It is nonrecursive and suitable for a small game console or robot control language.

### Boolean expressions

```text
true
!false
a and b
a or b and c
(a or b) and c
```

```ebnf
expression  ::= orExpression;
orExpression ::= andExpression ("or" andExpression)*;
andExpression ::= notExpression ("and" notExpression)*;
notExpression ::= "not" notExpression | primary;
primary ::= "true" | "false" | identifier | "(" expression ")";
```

Operator precedence is:

```text
parentheses
not
and
or
```

Thus, `a or b and c` is parsed as `a or (b and c)`. This grammar follows the same structure as the calculator's precedence rules.

### Search queries

```text
status = active AND level >= 3
name LIKE "iron"
```

```ebnf
query     ::= condition (("AND" | "OR") condition)*;
condition ::= identifier operator value;
operator  ::= "=" | "!=" | ">" | ">=" | "<" | "<=" | "LIKE";
value     ::= string | number | identifier;
```

This pattern is useful for management consoles, data filters, and configuration systems. Lexical keywords such `"AND"`, `"OR"`, and `"LIKE"` must be recognized in the lexer or disambiguated in parser rules.

### JSON

```ebnf
json   ::= value;
value  ::= object | array | string | number | "true" | "false" | "null";
object ::= "{" [pair ("," pair)*] "}";
array  ::= "[" [value ("," value)*] "]";
pair   ::= string ":" value;
```

JSON introduces direct recursion: an object may contain arrays, and arrays may contain objects. For example:

```json
{
  "name": "Factorio",
  "enabled": true,
  "price": 12.5,
  "tags": ["automation", "game"]
}
```

A complete ANTLR 4 implementation is available in [JSON.g4](JSON.g4):

```g4
grammar JSON;

json
    : value EOF
    ;

value
    : object
    | array
    | STRING
    | NUMBER
    | 'true'
    | 'false'
    | 'null'
    ;

object
    : '{' (pair (',' pair)*)? '}'
    ;

pair
    : STRING ':' value
    ;

array
    : '[' (value (',' value)*)? ']'
    ;

STRING
    : '"' (ESCAPE | SAFECODEPOINT)* '"'
    ;

NUMBER
    : '-'? ('0' | [1-9] [0-9]*)
      ('.' [0-9]+)?
      ([eE] [+-]? [0-9]+)?
    ;

WS
    : [ \t\r\n]+ -> skip
    ;

fragment ESCAPE
    : '\\' (
        '"'
        | '\\'
        | '/'
        | 'b'
        | 'f'
        | 'n'
        | 'r'
        | 't'
        | 'u' HEX HEX HEX HEX
      )
    ;

fragment SAFECODEPOINT
    : ~["\\\u0000-\u001F]
    ;

fragment HEX
    : [0-9a-fA-F]
    ;
```

Generate the Python lexer and parser with:

```sh
antlr4 -Dlanguage=Python3 -visitor JSON.g4
```

### SQL-like subset

```text
SELECT name, amount
FROM inventory
WHERE amount >= 10;
```

```ebnf
selectStatement ::= "SELECT" columnList "FROM" identifier whereClause? ";";
columnList      ::= "*" | identifier ("," identifier)*;
whereClause     ::= "WHERE" expression;
```

This combines keyword tokens, comma-separated lists, optional clauses, and nested expressions. It is a good next step after command and configuration grammars.

### Date and time

```ebnf
date ::= year "-" month "-" day;
time ::= hour ":" minute (":" second)?;
year ::= digit digit digit digit;
month ::= digit digit;
day ::= digit digit;
```

It accepts values such as `2026-12-05`, `14:30`, and `14:30:45`. Fixed-width rules can validate syntax; semantic checks, such as rejecting February 30, still belong in validation code or parser actions.

## Suggested learning sequence

```text
comma-separated names
  -> configuration assignments
  -> simple commands
  -> boolean expressions
  -> calculator
  -> search queries
  -> JSON
  -> SQL-like subset
```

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
