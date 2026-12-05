local M = {}
local Cpu = {}
Cpu.__index = Cpu

local MIN_INTEGER = -2147483648
local MAX_INTEGER = 2147483647
local DEFAULT_STEP_LIMIT = 10000

function Cpu.new(program)
  if type(program) ~= "table" or type(program.instructions) ~= "table" then
    return nil, "program must contain an instructions table"
  end

  return setmetatable({
    program = program,
    state = {
      pc = 0,
      acc = 0,
      zero = false,
      output = nil,
      halted = false,
      steps = 0
    }
  }, Cpu)
end

function Cpu:step()
  local state = self.state
  if state.halted then
    return true
  end

  local instruction = self.program.instructions[state.pc + 1]
  if not instruction then
    return nil, string.format("program counter %d is outside the program", state.pc)
  end

  local next_pc = state.pc + 1
  local next_acc = state.acc
  local next_zero = state.zero
  local next_output = state.output
  local next_halted = state.halted

  if instruction.opcode == "LDI" then
    next_acc = instruction.operand
    next_zero = next_acc == 0
  elseif instruction.opcode == "ADDI" then
    next_acc = state.acc + instruction.operand
    next_zero = next_acc == 0
  elseif instruction.opcode == "SUBI" then
    next_acc = state.acc - instruction.operand
    next_zero = next_acc == 0
  elseif instruction.opcode == "JMP" then
    next_pc = instruction.operand
  elseif instruction.opcode == "JZ" then
    if state.zero then
      next_pc = instruction.operand
    end
  elseif instruction.opcode == "OUT" then
    next_output = state.acc
  elseif instruction.opcode == "HLT" then
    next_pc = state.pc
    next_halted = true
  else
    return nil, string.format("unsupported instruction '%s'", tostring(instruction.opcode))
  end

  if instruction.opcode == "LDI"
    or instruction.opcode == "ADDI"
    or instruction.opcode == "SUBI" then
    if next_acc < MIN_INTEGER or next_acc > MAX_INTEGER then
      return nil, string.format(
        "signed 32-bit overflow at address %d",
        state.pc
      )
    end
  end

  state.pc = next_pc
  state.acc = next_acc
  state.zero = next_zero
  state.output = next_output
  state.halted = next_halted
  state.steps = state.steps + 1

  return true
end

function Cpu:run(step_limit)
  step_limit = step_limit or DEFAULT_STEP_LIMIT
  if type(step_limit) ~= "number"
    or step_limit < 1
    or step_limit % 1 ~= 0 then
    return nil, "step limit must be a positive integer"
  end

  local executed = 0
  while not self.state.halted do
    if executed >= step_limit then
      return nil, string.format("execution exceeded the %d-instruction limit", step_limit)
    end

    local ok, err = self:step()
    if not ok then
      return nil, err
    end
    executed = executed + 1
  end

  return self.state
end

M.new = Cpu.new

return M
