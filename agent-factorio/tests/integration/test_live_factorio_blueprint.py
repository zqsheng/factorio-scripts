"""Import a generated circuit blueprint into an isolated Factorio 2.1 process."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import time
from pathlib import Path

import pytest

from runtime.circuit import (
    CircuitSubagent,
    CircuitUnitKind,
    CircuitUnitRequest,
    decode_blueprint,
)

DEFAULT_FACTORIO_BINARY = Path(
    "/Users/zhangqishang/Library/Application Support/Steam/steamapps/common/"
    "Factorio/factorio.app/Contents/MacOS/factorio"
)
PROJECT_DIR = Path(__file__).resolve().parents[2]


def wait_for_file(
    path: Path, process: subprocess.Popen, timeout_seconds: float = 60
) -> None:
    deadline = time.monotonic() + timeout_seconds
    while time.monotonic() < deadline:
        if path.is_file() and path.stat().st_size > 0:
            return
        return_code = process.poll()
        if return_code is not None:
            raise AssertionError(
                f"Factorio exited with status {return_code} before blueprint validation"
            )
        time.sleep(0.2)
    raise AssertionError(f"Factorio did not validate the blueprint: {path}")


@pytest.mark.skipif(
    os.environ.get("FACTORIO_INTEGRATION") != "1",
    reason="set FACTORIO_INTEGRATION=1 to start isolated Factorio",
)
def test_generated_circuit_blueprints_import_in_factorio(tmp_path: Path) -> None:
    factorio_binary = Path(
        os.environ.get("FACTORIO_BINARY", str(DEFAULT_FACTORIO_BINARY))
    )
    if not factorio_binary.is_file():
        pytest.skip(f"Factorio executable not found: {factorio_binary}")

    specifications = (
        (CircuitUnitKind.SR_FLIP_FLOP, None, 3, 3),
        (CircuitUnitKind.COUNTER, None, 4, 5),
        (CircuitUnitKind.TIMER, None, 6, 8),
        (CircuitUnitKind.TIMER, "one-shot", 7, 12),
        ("delayed-latch", None, 8, 15),
    )
    artifacts = [
        CircuitSubagent().design_blueprint(
            CircuitUnitRequest(
                unit_kind=kind,
                variant=variant,
                name=f"integration-{kind}-{variant or 'default'}",
                duration_ticks=180,
            )
        )
        for kind, variant, _, _ in specifications
    ]
    contents_dir = factorio_binary.parents[1]
    read_data = contents_dir / "data"
    write_data = tmp_path / "single-player-data"
    mods_dir = tmp_path / "mods"
    result_path = write_data / "script-output/agent-factorio/blueprint-validation.json"
    config_path = tmp_path / "single-player-config.ini"

    write_data.mkdir()
    shutil.copytree(PROJECT_DIR / "factorio-mod", mods_dir)
    scenario_dir = (
        mods_dir
        / "agent-factorio-bridge_0.1.0/scenarios/blueprint-validation"
    )
    scenario_dir.mkdir()
    scenario_dir.joinpath("control.lua").write_text(
        "local blueprint_strings = {\n  "
        + ",\n  ".join(json.dumps(item.blueprint_string) for item in artifacts)
        + "\n}"
        + "\n\n"
        + "script.on_init(function()\n"
        + "  local inventory = game.create_inventory(#blueprint_strings)\n"
        + "  local results = {}\n"
        + "  for index, blueprint_string in ipairs(blueprint_strings) do\n"
        + "    local stack = inventory[index]\n"
        + "    local import_result = stack.import_stack(blueprint_string)\n"
        + "    results[index] = {\n"
        + "      import_result = import_result,\n"
        + "      entity_count = stack.get_blueprint_entity_count(),\n"
        + "      entities = stack.get_blueprint_entities() or {},\n"
        + "      exported = stack.export_stack()\n"
        + "    }\n"
        + "  end\n"
        + "  helpers.write_file(\n"
        + '    "agent-factorio/blueprint-validation.json",\n'
        + "    helpers.table_to_json(results),\n"
        + "    false\n"
        + "  )\n"
        + "end)\n",
        encoding="utf-8",
    )
    config_path.write_text(
        f"[path]\nread-data={read_data}\nwrite-data={write_data}\n\n[general]\n",
        encoding="utf-8",
    )

    common_arguments = [
        str(factorio_binary),
        "--config",
        str(config_path),
        "--mod-directory",
        str(mods_dir),
    ]
    (tmp_path / "steam_appid.txt").write_text("427520\n", encoding="ascii")
    environment = {
        **os.environ,
        "SteamAppId": "427520",
        "SteamGameId": "427520",
    }
    log_path = tmp_path / "factorio-blueprint-validation.log"
    with log_path.open("w", encoding="utf-8") as log:
        process = subprocess.Popen(
            [
                *common_arguments,
                "--test-scenario",
                "agent-factorio-bridge/blueprint-validation",
                "--test-ticks",
                "600",
                "--disable-audio",
            ],
            stdout=log,
            stderr=subprocess.STDOUT,
            text=True,
            cwd=tmp_path,
            env=environment,
        )
        try:
            wait_for_file(result_path, process)
        finally:
            process.terminate()
            try:
                process.wait(timeout=15)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait(timeout=5)

    results = json.loads(result_path.read_text(encoding="utf-8"))

    assert len(results) == len(specifications)
    for result, (_, _, entity_count, wire_count) in zip(results, specifications):
        imported = decode_blueprint(result["exported"])
        assert result["import_result"] == 0
        assert result["entity_count"] == entity_count
        assert len(result["entities"]) == entity_count
        assert len(imported["blueprint"]["wires"]) == wire_count
