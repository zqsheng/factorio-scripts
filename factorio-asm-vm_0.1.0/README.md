# Factorio Assembly VM

A minimal Factorio 2.1 mod that parses and runs a small assembly language in the mod's Lua runtime. It is a virtual CPU, not a combinator-based CPU or a blueprint generator.

> Architecture status: this is an earlier synchronous accumulator prototype. It does not yet implement the general-register, recursive, tick-driven VM described in [ARCHITECTURE.md](./ARCHITECTURE.md). The architecture document is the target; this README describes only the current prototype.

## Run in Factorio

Copy this directory into Factorio's `mods` directory, keeping the folder name `factorio-asm-vm_0.1.0`, then enable the mod and load a game.

Run the built-in example:

```text
/fcpu-example
```

Run a program directly:

```text
/fcpu-run LDI 7 | ADDI 5 | OUT | HLT
```

The expected result is `OUT=12`. Use `/fcpu-help` for a short in-game reference. The MVP uses chat/console commands rather than a GUI editor.

## Assembly

Each instruction occupies one zero-based address. Instructions can be separated by `|` in a command or placed on separate lines in source text. A semicolon starts a comment through the end of that line.

| Instruction | Behavior |
|---|---|
| `LDI n` | Load `n` into `ACC`; update `Z` |
| `ADDI n` | Add `n` to `ACC`; update `Z` |
| `SUBI n` | Subtract `n` from `ACC`; update `Z` |
| `JMP addr` | Jump to address `addr` |
| `JZ addr` | Jump to `addr` if `Z` is set |
| `OUT` | Copy `ACC` to the output |
| `HLT` | Halt without advancing `PC` |

Immediate values are signed 32-bit integers. Jump addresses are nonnegative and must refer to an instruction in the program. Programs are limited to 256 instructions and 10,000 executed instructions per run. Arithmetic overflow, invalid instructions, invalid addresses, and programs that run past their end are reported as errors.

`LDI`, `ADDI`, and `SUBI` set `Z` when the resulting accumulator is zero. Other instructions preserve the flag. `OUT` preserves the accumulator. The last `OUT` value is reported when the program halts.

## Development

The VM and assembler are plain Lua modules so they can be tested without launching Factorio:

```sh
cd factorio-asm-vm_0.1.0
lua tests/run.lua
```

The mod registers `/fcpu-run`, `/fcpu-example`, and `/fcpu-help` in `control.lua`.
