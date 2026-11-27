"""Live smoke test for Factorio player spacetime perception.

Run explicitly with ``FACTORIO_INTEGRATION=1``. The test creates all state in
pytest's temporary directory and never opens an existing user save.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import time
from pathlib import Path

import pytest

from runtime import SinglePlayerBridgeConfig, SinglePlayerEventBridge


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
                f"Factorio fixture process exited with status {return_code} before saving"
            )
        time.sleep(0.2)
    raise AssertionError(f"Factorio did not create the single-player snapshot: {path}")


def wait_for_environment(
    bridge: SinglePlayerEventBridge,
    process: subprocess.Popen,
    timeout_seconds: float = 60,
):
    deadline = time.monotonic() + timeout_seconds
    last_error = None
    while time.monotonic() < deadline:
        try:
            observation = bridge.observe_player_environment()
            inventory = {item.name: item.count for item in observation.inventory.items}
            entity_names = {entity.name for entity in observation.entities}
            resource_names = {resource.name for resource in observation.resources}
            if (
                inventory.get("iron-plate") == 42
                and "stone-furnace" in entity_names
                and "iron-ore" in resource_names
                and len(observation.circuit.networks) >= 1
                and len(observation.circuit.connections) >= 1
            ):
                return observation
        except Exception as exc:  # The fixture may be between atomic event exports.
            last_error = exc
        return_code = process.poll()
        if return_code is not None:
            raise AssertionError(
                f"Factorio fixture exited with status {return_code}: {last_error}"
            )
        time.sleep(0.2)
    raise AssertionError(f"Factorio did not export the environment: {last_error}")


@pytest.mark.skipif(
    os.environ.get("FACTORIO_INTEGRATION") != "1",
    reason="set FACTORIO_INTEGRATION=1 to start an isolated single-player game",
)
def test_live_player_spacetime_coordinates(tmp_path: Path) -> None:
    factorio_binary = Path(
        os.environ.get("FACTORIO_BINARY", str(DEFAULT_FACTORIO_BINARY))
    )
    if not factorio_binary.is_file():
        pytest.skip(f"Factorio executable not found: {factorio_binary}")

    contents_dir = factorio_binary.parents[1]
    read_data = contents_dir / "data"
    write_data = tmp_path / "single-player-data"
    mods_dir = tmp_path / "mods"
    snapshot_path = (
        write_data / "script-output/agent-factorio/player-spacetime.json"
    )
    environment_path = (
        write_data / "script-output/agent-factorio/player-environment.json"
    )
    config_path = tmp_path / "single-player-config.ini"

    write_data.mkdir()
    shutil.copytree(PROJECT_DIR / "factorio-mod", mods_dir)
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
    fixture_environment = {
        **os.environ,
        "SteamAppId": "427520",
        "SteamGameId": "427520",
    }
    fixture_log_path = tmp_path / "factorio-fixture.log"
    with fixture_log_path.open("w", encoding="utf-8") as fixture_log:
        fixture = subprocess.Popen(
            [
                *common_arguments,
                "--test-scenario",
                "agent-factorio-bridge/coordinate-fixture",
                "--test-ticks",
                "600",
                "--disable-audio",
            ],
            stdout=fixture_log,
            stderr=subprocess.STDOUT,
            text=True,
            cwd=tmp_path,
            env=fixture_environment,
        )
        try:
            wait_for_file(snapshot_path, fixture)
            bridge = SinglePlayerEventBridge(
                SinglePlayerBridgeConfig(
                    snapshot_path,
                    max_age_seconds=5,
                    environment_state_path=environment_path,
                )
            )
            changes = bridge.iter_player_spacetime_changes(timeout_seconds=5)
            observation = next(changes)
            while observation.space.position.x != pytest.approx(12.5):
                observation = next(changes)
            changes.close()
            environment = wait_for_environment(bridge, fixture)
        finally:
            fixture.terminate()
            try:
                fixture.wait(timeout=15)
            except subprocess.TimeoutExpired:
                fixture.kill()
                fixture.wait(timeout=5)

    assert observation.time.tick >= 0
    assert observation.observed_at_tick == observation.time.tick
    assert observation.space.surface_name == "nauvis"
    assert observation.space.surface_index == 1
    assert observation.space.position.x == pytest.approx(12.5)
    assert observation.space.position.y == pytest.approx(-8.25)
    assert environment.inventory.total_count == 42
    assert any(entity.name == "stone-furnace" for entity in environment.entities)
    assert any(resource.name == "iron-ore" for resource in environment.resources)
    assert any(
        network.color == "red" for network in environment.circuit.networks
    )
    assert any(
        connection.color == "red"
        for connection in environment.circuit.connections
    )
