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
