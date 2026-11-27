"""Transport-neutral validation for Factorio runtime observations."""

from __future__ import annotations

from pydantic import ValidationError

from .context import PlayerEnvironmentObservation, PlayerEnvironmentResponse
from .models import PlayerSpacetimeObservation, PlayerSpacetimeResponse


class FactorioBridgeError(RuntimeError):
    """Raised when a game observation is unavailable or invalid."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(f"{code}: {message}")
        self.code = code
        self.message = message


def parse_player_spacetime_payload(
    payload: object, *, protocol_version: str = "1"
) -> PlayerSpacetimeObservation:
    """Validate a bridge payload independently of its transport."""
    try:
        response = PlayerSpacetimeResponse.model_validate(payload)
    except ValidationError as exc:
        raise FactorioBridgeError(
            "INVALID_RESPONSE", f"bridge response failed validation: {exc}"
        ) from exc
    if response.protocol_version != protocol_version:
        raise FactorioBridgeError(
            "PROTOCOL_MISMATCH",
            f"expected {protocol_version}, got {response.protocol_version}",
        )
    if not response.ok:
        assert response.error is not None
        raise FactorioBridgeError(response.error.code, response.error.message)
    assert response.data is not None
    return response.data


def parse_player_environment_payload(
    payload: object, *, protocol_version: str = "1"
) -> PlayerEnvironmentObservation:
    """Validate a typed environment payload independently of its transport."""
    try:
        response = PlayerEnvironmentResponse.model_validate(payload)
    except ValidationError as exc:
        raise FactorioBridgeError(
            "INVALID_RESPONSE", f"bridge response failed validation: {exc}"
        ) from exc
    if response.protocol_version != protocol_version:
        raise FactorioBridgeError(
            "PROTOCOL_MISMATCH",
            f"expected {protocol_version}, got {response.protocol_version}",
        )
    if not response.ok:
        assert response.error is not None
        raise FactorioBridgeError(response.error.code, response.error.message)
    assert response.data is not None
    return response.data
