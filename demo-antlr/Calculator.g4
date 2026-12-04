grammar Calculator;

expression
    : additiveExpression EOF
    ;

additiveExpression
    : multiplicativeExpression (operator+=('+' | '-') multiplicativeExpression)*
    ;

multiplicativeExpression
    : unaryExpression (operator+=('*' | '/') unaryExpression)*
    ;

unaryExpression
    : operator=('+' | '-') unaryExpression
    | primaryExpression
    ;

primaryExpression
    : NUMBER
    | '(' additiveExpression ')'
    ;

NUMBER
    : DIGIT+ ('.' DIGIT+)?
    ;

WS
    : [ \t\r\n]+ -> skip
    ;

fragment DIGIT
    : [0-9]
    ;