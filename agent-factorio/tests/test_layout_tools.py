"""Tool-face tests for the layout specialist."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from agent import (
    build_default_tools,
    plan_belt_layout,
    search_buildings,
)

from test_production_plan import fixture_payload


@pytest.fixture(autouse=True)
def _game_data(tmp_path: Path, monkeypatch) -> None:
    path = tmp_path / "game-data.json"
    path.write_text(json.dumps(fixture_payload()), encoding="utf-8")
    monkeypatch.setenv("FACTORIO_GAME_DATA", str(path))


def test_plan_belt_layout_routes_and_renders() -> None:
    result = plan_belt_layout.invoke(
        {
            "width": 10,
            "height": 3,
            "links": ["0,1->9,1=red@main"],
        }
    )

    assert result["valid"] is True
    assert result["metrics"]["total_length"] == 9
    assert result["metrics"]["bottleneck_capacity"] == 30.0
    assert result["paths"][0]["turns"] == 0
    assert result["paths"][0]["tier"] == "red"
    assert result["paths"][0]["path"][0] == [0, 1]
    assert result["paths"][0]["path"][-1] == [9, 1]
    assert "S" in result["render"] and "T" in result["render"]


def test_plan_belt_layout_routes_around_building_footprint() -> None:
    result = plan_belt_layout.invoke(
        {
            "width": 8,
            "height": 6,
            "links": ["0,3->7,3"],
            "labs": ["2,1=5x5@biolab"],
        }
    )

    assert result["valid"] is True
    path = result["paths"][0]
    assert path["length"] == 13  # 7 horizontal + 3 up + 3 down around the 5x5 lab
    biolab_tiles = {
        (x, y) for x in range(2, 7) for y in range(1, 6)
    }
    for x, y in path["path"]:
        assert (x, y) not in biolab_tiles


def test_plan_belt_layout_reports_unroutable() -> None:
    result = plan_belt_layout.invoke(
        {
            "width": 4,
            "height": 3,
            "links": ["0,1->3,1"],
            "obstacles": ["1,0", "1,1", "1,2", "2,0", "2,1", "2,2"],
        }
    )

    assert "error" in result
    assert "No path found" in result["error"]


def test_search_buildings_reads_exported_prototypes(
    tmp_path: Path, monkeypatch
) -> None:
    payload = fixture_payload()
    payload["buildings"] = {
        "lab": {"width": 3, "height": 3, "module_slots": 2},
        "biolab": {"width": 5, "height": 5, "module_slots": 4},
    }
    path = tmp_path / "game-data.json"
    path.write_text(json.dumps(payload), encoding="utf-8")
    monkeypatch.setenv("FACTORIO_GAME_DATA", str(path))

    result = search_buildings.invoke({"query": "biolab"})

    assert result["matches"] == [
        {"name": "biolab", "width": 5, "height": 5, "module_slots": 4}
    ]
    assert "game-data.json" in result["source"]


def test_search_buildings_reports_no_match(tmp_path: Path, monkeypatch) -> None:
    path = tmp_path / "game-data.json"
    path.write_text(json.dumps(fixture_payload()), encoding="utf-8")
    monkeypatch.setenv("FACTORIO_GAME_DATA", str(path))

    result = search_buildings.invoke({"query": "spaceship"})

    assert "error" in result
    assert "no exported building" in result["error"]


def test_layout_domain_allowlists_deterministic_tools() -> None:
    names = {tool.name for tool in build_default_tools()["layout"]}

    assert {
        "plan_belt_layout",
        "search_buildings",
        "search_production_recipes",
        "plan_production",
    } <= names
