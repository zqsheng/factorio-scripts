package.path = "./?.lua;" .. package.path

local assembler = require("scripts.assembler")
local Cpu = require("scripts.cpu")

local tests_run = 0

local function test(name, callback)
  callback()
  tests_run = tests_run + 1
  print("ok - " .. name)
end

local function parse(source)
  local program, err = assembler.parse(source)
  assert(program, err)
  return program
end

local function run(source, step_limit)
  local cpu, err = Cpu.new(parse(source))
  assert(cpu, err)
  local state, run_error = cpu:run(step_limit)
  return state, run_error, cpu
end

local function expect_parse_error(source, expected)
  local program, err = assembler.parse(source)
  assert(not program, "expected parsing to fail")
  assert(err:find(expected, 1, true), err)
end

test("parses pipe-separated instructions and comments", function()
  local program = parse("ldi 7 | addi 5 | OUT | HLT ; add more")
  assert(#program.instructions == 4)
  assert(program.instructions[1].opcode == "LDI")
  assert(program.instructions[2].operand == 5)
end)

test("rejects malformed source and invalid jump targets", function()
  expect_parse_error("", "no instructions")
  expect_parse_error("NOPE", "unknown instruction")
  expect_parse_error("OUT 1", "does not take an operand")
  expect_parse_error("LDI", "requires an operand")
  expect_parse_error("LDI 1.5", "expected an integer")
  expect_parse_error("JMP 2 | HLT", "outside the program")
end)

test("runs the arithmetic example", function()
  local state, err = run("LDI 7 | ADDI 5 | OUT | HLT")
  assert(state, err)
  assert(state.output == 12)
  assert(state.acc == 12)
  assert(state.steps == 4)
  assert(state.pc == 3)
  assert(state.halted)
end)

test("JZ branches when the zero flag is set", function()
  local state, err = run("LDI 0 | JZ 4 | LDI 99 | OUT | LDI 12 | OUT | HLT")
  assert(state, err)
  assert(state.output == 12)
end)

test("JZ falls through when the zero flag is clear", function()
  local state, err = run("LDI 1 | JZ 4 | LDI 9 | OUT | HLT")
  assert(state, err)
  assert(state.output == 9)
end)

test("JMP changes the next instruction address", function()
  local state, err = run("LDI 2 | JMP 3 | LDI 99 | OUT | HLT")
  assert(state, err)
  assert(state.output == 2)
end)

test("reports a program counter that runs past the program", function()
  local state, err = run("LDI 1")
  assert(not state)
  assert(err:find("outside the program", 1, true))
end)

test("limits loops and preserves state on arithmetic overflow", function()
  local state, err = run("JMP 0", 5)
  assert(not state)
  assert(err:find("execution exceeded", 1, true))

  local cpu
  state, err, cpu = run("LDI 2147483647 | ADDI 1 | HLT")
  assert(not state)
  assert(err:find("overflow", 1, true))
  assert(cpu.state.acc == 2147483647)
  assert(cpu.state.pc == 1)
end)

print(string.format("%d tests passed", tests_run))
