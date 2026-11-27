"""Deterministic analysis of observed Factorio circuit topology."""

from __future__ import annotations

from typing import Literal

from pydantic import Field

from ..context import CircuitEnvironmentSnapshot
from ..models import FrozenModel


class CircuitNetworkFinding(FrozenModel):
    severity: Literal["info", "warning"]
    code: str = Field(min_length=1)
    message: str = Field(min_length=1)
    color: Literal["red", "green"] | None = None
    network_id: int | None = Field(default=None, gt=0)


class CircuitNetworkAnalysis(FrozenModel):
    network_count: int = Field(ge=0)
    connection_count: int = Field(ge=0)
    signal_count: int = Field(ge=0)
    boundary_connection_count: int = Field(ge=0)
    incomplete: bool
    findings: tuple[CircuitNetworkFinding, ...] = ()


class CircuitNetworkAnalyzer:
    """Summarize evidence and surface structural uncertainty without guessing intent."""

    def analyze(self, snapshot: CircuitEnvironmentSnapshot) -> CircuitNetworkAnalysis:
        findings: list[CircuitNetworkFinding] = []
        known_networks = {
            (network.color, network.network_id) for network in snapshot.networks
        }
        referenced_networks = {
            (connection.color, connection.network_id)
            for connection in snapshot.connections
        }
        boundary_count = sum(
            not (connection.source.in_scope and connection.target.in_scope)
            for connection in snapshot.connections
        )

        if not snapshot.networks and not snapshot.connections:
            findings.append(
                CircuitNetworkFinding(
                    severity="info",
                    code="NO_CIRCUIT_NETWORK",
                    message="no red or green circuit network is visible in the requested area",
                )
            )
        if boundary_count:
            findings.append(
                CircuitNetworkFinding(
                    severity="info",
                    code="BOUNDARY_CONNECTION",
                    message=(
                        f"{boundary_count} connection(s) cross the requested area boundary"
                    ),
                )
            )
        for color, network_id in sorted(referenced_networks - known_networks):
            findings.append(
                CircuitNetworkFinding(
                    severity="warning",
                    code="NETWORK_METADATA_MISSING",
                    message="wire connection is present but its network metadata was truncated",
                    color=color,
                    network_id=network_id,
                )
            )
        if snapshot.networks_truncated:
            findings.append(
                CircuitNetworkFinding(
                    severity="warning",
                    code="NETWORKS_TRUNCATED",
                    message="the network limit was reached; topology analysis is incomplete",
                )
            )
        if snapshot.connections_truncated:
            findings.append(
                CircuitNetworkFinding(
                    severity="warning",
                    code="CONNECTIONS_TRUNCATED",
                    message="the connection limit was reached; topology analysis is incomplete",
                )
            )
        truncated_signal_networks = [
            network for network in snapshot.networks if network.signals_truncated
        ]
        for network in truncated_signal_networks:
            findings.append(
                CircuitNetworkFinding(
                    severity="warning",
                    code="SIGNALS_TRUNCATED",
                    message="the signal limit was reached for this network",
                    color=network.color,
                    network_id=network.network_id,
                )
            )

        return CircuitNetworkAnalysis(
            network_count=len(snapshot.networks),
            connection_count=len(snapshot.connections),
            signal_count=sum(len(network.signals) for network in snapshot.networks),
            boundary_connection_count=boundary_count,
            incomplete=(
                snapshot.networks_truncated
                or snapshot.connections_truncated
                or bool(truncated_signal_networks)
                or bool(referenced_networks - known_networks)
            ),
            findings=tuple(findings),
        )
