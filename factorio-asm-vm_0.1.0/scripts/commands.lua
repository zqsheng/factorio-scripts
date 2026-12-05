local assembler = require("scripts.assembler")
local Cpu = require("scripts.cpu")

local M = {}
local STEP_LIMIT = 10000
local EXAMPLE = "LDI 7 | ADDI 5 | OUT | HLT"

local function report(command, message)
  local player = command.player_index and game.get_player(command.player_index)
  if player then
    player.print(message)
  else
    log(message)
  end
end

local function run_program(command, source)
  local program, parse_error = assembler.parse(source)
  if not program then
    report(command, "[fCPU] Assembly error: " .. parse_error)
    return
  end

  local cpu, cpu_error = Cpu.new(program)
  if not cpu then
    report(command, "[fCPU] CPU error: " .. cpu_error)
    return
  end

  local state, run_error = cpu:run(STEP_LIMIT)
  if not state then
    report(command, "[fCPU] Execution error: " .. run_error)
    return
  end

  local output = state.output == nil and "none" or tostring(state.output)
  report(command, string.format(
    "[fCPU] Halted after %d instructions. PC=%d ACC=%d Z=%s OUT=%s",
    state.steps,
    state.pc,
    state.acc,
    state.zero and "true" or "false",
    output
  ))
end

function M.register()
  commands.add_command(
    "fcpu-run",
    "Run assembly. Separate instructions with '|' (example: /fcpu-run LDI 7 | ADDI 5 | OUT | HLT).",
    function(command)
      if not command.parameter or command.parameter:match("^%s*$") then
        report(command, "[fCPU] Provide assembly source. Try /fcpu-example or /fcpu-help.")
        return
      end

      run_program(command, command.parameter)
    end
  )

  commands.add_command(
    "fcpu-example",
    "Run the built-in fCPU example.",
    function(command)
      run_program(command, EXAMPLE)
    end
  )

  commands.add_command(
    "fcpu-help",
    "Show fCPU instructions and usage.",
    function(command)
      report(command, "[fCPU] /fcpu-run LDI 7 | ADDI 5 | OUT | HLT")
      report(command, "[fCPU] Instructions: LDI n, ADDI n, SUBI n, JMP addr, JZ addr, OUT, HLT.")
      report(command, "[fCPU] Addresses start at 0. Semicolon begins a comment. Values are signed 32-bit integers.")
    end
  )
end

return M
