local M = {}

local instructions = {
  LDI = "immediate",
  ADDI = "immediate",
  SUBI = "immediate",
  JMP = "address",
  JZ = "address",
  OUT = "none",
  HLT = "none"
}

function M.get_operand_kind(opcode)
  return instructions[opcode]
end

return M
