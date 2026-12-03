"""Tool-face tests for the production quantification specialist."""

from __future__ import annotations

import json
from pathlib import Path

from agent import plan_production, search_production_recipes

from test_production_plan import fixture_payload


def _write_game_data(tmp_path: Path, monkeypatch) -> Path:
    path = tmp_path / "game-data.json"
    path.write_text(json.dumps(fixture_payload()), encoding="utf-8")
    monkeypatch.setenv("FACTORIO_GAME_DATA", str(path))
    return path


def test_plan_production_tool_returns_valid_plan(
    tmp_path: Path, monkeypatch
) -> None:
    _write_game_data(tmp_path, monkeypatch)

    result = plan_production.invoke(
        {"outputs": ["iron-plate=30"], "inputs": ["iron-ore=60"]}
    )

    assert result["valid"] is True
    assert result["lines"][0]["machine"] == "electric-furnace"
    assert result["lines"][0]["machine_count"] == 48
    assert result["raw_inputs"] == {"iron-ore": 30.0}


def test_plan_production_tool_reports_unresolved(
    tmp_path: Path, monkeypatch
) -> None:
    _write_game_data(tmp_path, monkeypatch)

    result = plan_production.invoke({"outputs": ["wood=5"]})

    assert result["valid"] is False
    assert result["unresolved"][0]["reason"] == "no_recipe"


def test_plan_production_tool_reports_missing_game_data(
    tmp_path: Path, monkeypatch
) -> None:
    monkeypatch.setenv("FACTORIO_GAME_DATA", str(tmp_path / "missing.json"))

    result = plan_production.invoke({"outputs": ["iron-plate=30"]})

    assert "error" in result
    assert "not found" in result["error"]


def test_search_production_recipes_matches_products(
    tmp_path: Path, monkeypatch
) -> None:
    _write_game_data(tmp_path, monkeypatch)

    result = search_production_recipes.invoke({"query": "plastic"})

    matches = {match["recipe"] for match in result["matches"]}
    assert matches == {"plastic-bar-coal", "plastic-bar-gas"}


def test_search_production_recipes_reports_no_match(
    tmp_path: Path, monkeypatch
) -> None:
    _write_game_data(tmp_path, monkeypatch)

    result = search_production_recipes.invoke({"query": "spaceship"})

    assert "error" in result
    assert "no exported recipe" in result["error"]
