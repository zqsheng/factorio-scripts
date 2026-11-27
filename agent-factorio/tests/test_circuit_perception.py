"""Tests for deterministic analysis of observed circuit topology."""

from __future__ import annotations

from runtime import CircuitNetworkAnalyzer, PlayerEnvironmentObservation
from test_single_player_bridge import environment_state_payload


def circuit_snapshot():
    observation = PlayerEnvironmentObservation.model_validate(
        environment_state_payload()["data"]
    )
    return observation.circuit


def test_circuit_analyzer_counts_observed_topology() -> None:
    result = CircuitNetworkAnalyzer().analyze(circuit_snapshot())

    assert result.network_count == 1
    assert result.connection_count == 1
    assert result.signal_count == 1
    assert result.boundary_connection_count == 0
    assert result.incomplete is False


def test_circuit_analyzer_marks_boundary_and_truncation() -> None:
    snapshot = circuit_snapshot()
    connection = snapshot.connections[0]
    snapshot = snapshot.model_copy(
        update={
            "connections": (
                connection.model_copy(
                    update={
                        "target": connection.target.model_copy(
                            update={"in_scope": False}
                        )
                    }
                ),
            ),
            "connections_truncated": True,
        }
    )

    result = CircuitNetworkAnalyzer().analyze(snapshot)

    assert result.boundary_connection_count == 1
    assert result.incomplete is True
    assert {finding.code for finding in result.findings} >= {
        "BOUNDARY_CONNECTION",
        "CONNECTIONS_TRUNCATED",
    }
