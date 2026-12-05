local isa = require("scripts.isa")

local M = {}

local MAX_INSTRUCTIONS = 256
local MIN_INTEGER = -2147483648
local MAX_INTEGER = 2147483647

local function trim(value)
  return value:match("^%s*(.-)%s*$")
end

local function parse_integer(value, line_number)
  if not value:match("^%-?%d+$") then
    return nil, string.format("line %d: expected an integer operand", line_number)
  end

  local number = tonumber(value)
  if number < MIN_INTEGER or number > MAX_INTEGER then
    return nil, string.format("line %d: integer is outside the signed 32-bit range", line_number)
  end

  return number
end

function M.parse(source)
  if type(source) ~= "string" then
    return nil, "source must be a string"
  end

  source = source:gsub("\r\n", "\n"):gsub("\r", "\n")

  local instructions = {}
  local line_number = 0

  for raw_line in (source .. "\n"):gmatch("(.-)\n") do
    line_number = line_number + 1

    local line_without_comment = raw_line
    local comment_start = line_without_comment:find(";", 1, true)
    if comment_start then
      line_without_comment = line_without_comment:sub(1, comment_start - 1)
    end

    for raw_instruction in (line_without_comment .. "|"):gmatch("(.-)|") do
      local line = trim(raw_instruction)
      if line ~= "" then
        local opcode, operand = line:match("^(%S+)%s*(.-)%s*$")
        opcode = opcode:upper()
        operand = trim(operand)

        local operand_kind = isa.get_operand_kind(opcode)
        if not operand_kind then
          return nil, string.format("line %d: unknown instruction '%s'", line_number, opcode)
        end

        local parsed_operand
        if operand_kind == "none" then
          if operand ~= "" then
            return nil, string.format("line %d: %s does not take an operand", line_number, opcode)
          end
        else
          if operand == "" then
            return nil, string.format("line %d: %s requires an operand", line_number, opcode)
          end

          local err
          parsed_operand, err = parse_integer(operand, line_number)
          if parsed_operand == nil then
            return nil, err
          end

          if operand_kind == "address" and parsed_operand < 0 then
            return nil, string.format("line %d: jump address cannot be negative", line_number)
          end
        end

        instructions[#instructions + 1] = {
          opcode = opcode,
          operand = parsed_operand,
          source_line = line_number
        }

        if #instructions > MAX_INSTRUCTIONS then
          return nil, string.format("program exceeds the %d-instruction limit", MAX_INSTRUCTIONS)
        end
      end
    end
  end

  if #instructions == 0 then
    return nil, "program contains no instructions"
  end

  for _, instruction in ipairs(instructions) do
    if (instruction.opcode == "JMP" or instruction.opcode == "JZ")
      and instruction.operand >= #instructions then
      return nil, string.format(
        "line %d: jump address %d is outside the program",
        instruction.source_line,
        instruction.operand
      )
    end
  end

  return { instructions = instructions }
end

return M
