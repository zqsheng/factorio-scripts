"""Versioned registry for circuit behavior variants and implementations."""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import Literal

from .library import (
    make_counter,
    make_one_shot_timer,
    make_sr_flip_flop,
    make_timer,
)
from .models import (
    CircuitImplementationRef,
    CircuitNet,
    CircuitParameterDefinition,
    CircuitParameterType,
    CircuitPortContract,
    CircuitPortRef,
    CircuitUnitContract,
    CircuitUnitDesign,
    CircuitUnitInstance,
    CircuitUnitRef,
    CircuitUnitSelector,
    CompoundCircuitBody,
    CompoundCircuitDefinition,
    ParameterValue,
    PortDirection,
    PortValueKind,
)
from .validation import (
    CircuitBehaviorValidator,
    validate_counter,
    validate_delayed_latch,
    validate_one_shot_timer,
    validate_repeating_timer,
    validate_sr_flip_flop,
)

CircuitBodyKind = Literal["primitive", "compound"]
CircuitBuildResult = CircuitUnitDesign | CompoundCircuitDefinition


@dataclass(frozen=True)
class CircuitBuildContext:
    name: str
    implementation: CircuitImplementationRef
    parameters: Mapping[str, ParameterValue]
    signals: Mapping[str, str]


CircuitUnitBuilder = Callable[[CircuitBuildContext], CircuitBuildResult]


@dataclass(frozen=True)
class CircuitUnitRegistration:
    contract: CircuitUnitContract
    implementation_id: str
    body_kind: CircuitBodyKind
    builder: CircuitUnitBuilder
    validator: CircuitBehaviorValidator
    optimization_tags: tuple[str, ...] = ()

    @property
    def implementation(self) -> CircuitImplementationRef:
        return CircuitImplementationRef(
            unit=self.contract.ref,
            implementation_id=self.implementation_id,
        )


@dataclass(frozen=True)
class MaterializedCircuitUnit:
    registration: CircuitUnitRegistration
    parameters: dict[str, ParameterValue]
    signal_bindings: dict[str, str]
    design: CircuitBuildResult


class CircuitUnitCatalog:
    """Resolve selectors and build typed, version-locked circuit units."""

    def __init__(self, *, revision: str = "core-v1") -> None:
        self.revision = revision
        self._registrations: dict[
            tuple[str, str, int, str], CircuitUnitRegistration
        ] = {}
        self._defaults: dict[str, CircuitUnitRef] = {}

    def register(
        self,
        registration: CircuitUnitRegistration,
        *,
        default_for_kind: bool = False,
    ) -> None:
        ref = registration.contract.ref
        key = (
            ref.kind,
            ref.variant,
            ref.version,
            registration.implementation_id,
        )
        if key in self._registrations:
            raise ValueError(
                "duplicate circuit implementation: "
                f"{registration.implementation.key}"
            )
        self._registrations[key] = registration
        if default_for_kind:
            if ref.kind in self._defaults:
                raise ValueError(f"duplicate default circuit variant: {ref.kind}")
            self._defaults[ref.kind] = ref

    def kinds(self) -> tuple[str, ...]:
        return tuple(sorted({key[0] for key in self._registrations}))

    def contracts(self) -> tuple[CircuitUnitContract, ...]:
        contracts = {
            registration.contract.ref.key: registration.contract
            for registration in self._registrations.values()
        }
        return tuple(contracts[key] for key in sorted(contracts))

    def resolve(self, selector: CircuitUnitSelector) -> CircuitUnitRegistration:
        default = self._defaults.get(selector.kind)
        variant = selector.variant or (default.variant if default else None)
        version = selector.version or (default.version if default else None)
        if variant is None or version is None:
            raise ValueError(
                f"circuit unit requires an explicit variant and version: {selector.kind}"
            )

        candidates = [
            registration
            for key, registration in self._registrations.items()
            if key[0] == selector.kind
            and key[1] == variant
            and key[2] == version
        ]
        if not candidates:
            raise ValueError(
                f"unknown circuit unit: {selector.kind}/{variant}@{version}"
            )

        implementation_id = (
            selector.implementation_id
            or candidates[0].contract.default_implementation
        )
        key = (selector.kind, variant, version, implementation_id)
        try:
            return self._registrations[key]
        except KeyError as exc:
            raise ValueError(
                "unknown circuit implementation: "
                f"{selector.kind}/{variant}@{version}#{implementation_id}"
            ) from exc

    def materialize(
        self,
        selector: CircuitUnitSelector,
        *,
        name: str,
        parameters: Mapping[str, ParameterValue] | None = None,
        signal_bindings: Mapping[str, str] | None = None,
    ) -> MaterializedCircuitUnit:
        registration = self.resolve(selector)
        resolved_parameters = self._validate_parameters(
            registration.contract,
            parameters or {},
        )
        resolved_signals = self._validate_signals(
            registration.contract,
            signal_bindings or {},
        )
        context = CircuitBuildContext(
            name=name,
            implementation=registration.implementation,
            parameters=resolved_parameters,
            signals=resolved_signals,
        )
        design = registration.builder(context)
        if isinstance(design, CircuitUnitDesign):
            design = design.model_copy(
                update={
                    "unit_ref": registration.contract.ref,
                    "implementation_id": registration.implementation_id,
                    "source_map": {
                        node.id: f"{name}/{node.id}" for node in design.combinators
                    },
                }
            )
        elif (
            design.ref != registration.contract.ref
            or design.implementation_id != registration.implementation_id
        ):
            raise ValueError(
                f"builder returned the wrong implementation for {registration.implementation.key}"
            )
        return MaterializedCircuitUnit(
            registration=registration,
            parameters=resolved_parameters,
            signal_bindings=resolved_signals,
            design=design,
        )

    def _validate_parameters(
        self,
        contract: CircuitUnitContract,
        supplied: Mapping[str, ParameterValue],
    ) -> dict[str, ParameterValue]:
        definitions = {parameter.name: parameter for parameter in contract.parameters}
        unknown = set(supplied) - set(definitions)
        if unknown:
            raise ValueError(
                f"unknown parameters for {contract.ref.key}: {sorted(unknown)}"
            )

        result: dict[str, ParameterValue] = {}
        for definition in contract.parameters:
            if definition.name in supplied:
                value = supplied[definition.name]
            elif definition.default is not None:
                value = definition.default
            elif definition.required:
                raise ValueError(
                    f"missing parameter for {contract.ref.key}: {definition.name}"
                )
            else:
                continue
            self._validate_parameter_value(contract, definition, value)
            result[definition.name] = value
        return result

    def _validate_parameter_value(
        self,
        contract: CircuitUnitContract,
        definition: CircuitParameterDefinition,
        value: ParameterValue,
    ) -> None:
        expected = {
            CircuitParameterType.INTEGER: int,
            CircuitParameterType.STRING: str,
            CircuitParameterType.BOOLEAN: bool,
        }[definition.value_type]
        if type(value) is not expected:
            raise ValueError(
                f"parameter {definition.name} for {contract.ref.key} must be "
                f"{definition.value_type.value}"
            )
        if isinstance(value, int) and not isinstance(value, bool):
            if definition.minimum is not None and value < definition.minimum:
                raise ValueError(
                    f"parameter {definition.name} must be >= {definition.minimum}"
                )
            if definition.maximum is not None and value > definition.maximum:
                raise ValueError(
                    f"parameter {definition.name} must be <= {definition.maximum}"
                )

    def _validate_signals(
        self,
        contract: CircuitUnitContract,
        supplied: Mapping[str, str],
    ) -> dict[str, str]:
        ports = {port.name: port for port in contract.ports}
        unknown = set(supplied) - set(ports)
        if unknown:
            raise ValueError(
                f"unknown signal bindings for {contract.ref.key}: {sorted(unknown)}"
            )
        result = {port.name: port.default_signal for port in contract.ports}
        for name, signal in supplied.items():
            if not signal:
                raise ValueError(f"signal binding cannot be empty: {name}")
            port = ports[name]
            if not port.rebindable and signal != port.default_signal:
                raise ValueError(f"port signal is fixed: {contract.ref.key}.{name}")
            if port.value_kind is PortValueKind.SIGNAL_BUS:
                raise ValueError("signal bus composition is not implemented")
            result[name] = signal
        return result


def _ref(kind: str, variant: str) -> CircuitUnitRef:
    return CircuitUnitRef(kind=kind, variant=variant, version=1)


def _port(
    name: str,
    direction: PortDirection,
    value_kind: PortValueKind,
    signal: str,
) -> CircuitPortContract:
    return CircuitPortContract(
        name=name,
        direction=direction,
        value_kind=value_kind,
        default_signal=signal,
    )


def _duration_parameter() -> CircuitParameterDefinition:
    return CircuitParameterDefinition(
        name="duration_ticks",
        value_type=CircuitParameterType.INTEGER,
        default=60,
        minimum=1,
    )


def _build_sr(context: CircuitBuildContext) -> CircuitUnitDesign:
    return make_sr_flip_flop(
        name=context.name,
        state_signal=context.signals["q"],
        set_signal=context.signals["set"],
        reset_signal=context.signals["reset"],
    )


def _build_counter(context: CircuitBuildContext) -> CircuitUnitDesign:
    return make_counter(
        name=context.name,
        count_signal=context.signals["count"],
        pulse_signal=context.signals["pulse"],
        reset_signal=context.signals["reset"],
        step=int(context.parameters["step"]),
    )


def _build_repeating_timer(context: CircuitBuildContext) -> CircuitUnitDesign:
    return make_timer(
        name=context.name,
        elapsed_signal=context.signals["elapsed"],
        enable_signal=context.signals["enable"],
        reset_signal=context.signals["reset"],
        done_signal=context.signals["done"],
        duration_ticks=int(context.parameters["duration_ticks"]),
    )


def _build_one_shot_timer(context: CircuitBuildContext) -> CircuitUnitDesign:
    return make_one_shot_timer(
        name=context.name,
        elapsed_signal=context.signals["elapsed"],
        trigger_signal=context.signals["trigger"],
        reset_signal=context.signals["reset"],
        done_signal=context.signals["done"],
        duration_ticks=int(context.parameters["duration_ticks"]),
    )


def _internal_signal(excluded: set[str]) -> str:
    for candidate in ("signal-D", "signal-I", "signal-X", "signal-Z"):
        if candidate not in excluded:
            return candidate
    raise ValueError("unable to allocate an internal delayed-latch signal")


def _self(port_name: str) -> CircuitPortRef:
    return CircuitPortRef(port_name=port_name)


def _child(instance_id: str, port_name: str) -> CircuitPortRef:
    return CircuitPortRef(instance_id=instance_id, port_name=port_name)


def _build_delayed_latch(context: CircuitBuildContext) -> CompoundCircuitDefinition:
    start_signal = context.signals["start"]
    reset_signal = context.signals["reset"]
    state_signal = context.signals["q"]
    done_signal = _internal_signal({start_signal, reset_signal, state_signal})
    duration = int(context.parameters["duration_ticks"])
    return CompoundCircuitDefinition(
        id=context.name,
        ref=context.implementation.unit,
        implementation_id=context.implementation.implementation_id,
        name=context.name,
        description="Set a latch after a triggered one-shot delay; reset clears both units.",
        ports=(
            _port("start", PortDirection.INPUT, PortValueKind.PULSE, start_signal),
            _port("reset", PortDirection.INPUT, PortValueKind.LEVEL, reset_signal),
            _port("q", PortDirection.OUTPUT, PortValueKind.LEVEL, state_signal),
        ),
        body=CompoundCircuitBody(
            instances=(
                CircuitUnitInstance(
                    id="delay",
                    unit=CircuitUnitSelector(
                        kind="timer",
                        variant="one-shot",
                        version=1,
                    ),
                    parameters={"duration_ticks": duration},
                    signal_bindings={
                        "trigger": start_signal,
                        "reset": reset_signal,
                        "done": done_signal,
                    },
                ),
                CircuitUnitInstance(
                    id="memory",
                    unit=CircuitUnitSelector(
                        kind="sr-flip-flop",
                        variant="reset-priority",
                        version=1,
                    ),
                    signal_bindings={
                        "set": done_signal,
                        "reset": reset_signal,
                        "q": state_signal,
                    },
                ),
            ),
            nets=(
                CircuitNet(
                    id="start",
                    signal=start_signal,
                    endpoints=(_self("start"), _child("delay", "trigger")),
                ),
                CircuitNet(
                    id="reset",
                    signal=reset_signal,
                    endpoints=(
                        _self("reset"),
                        _child("delay", "reset"),
                        _child("memory", "reset"),
                    ),
                ),
                CircuitNet(
                    id="expired",
                    signal=done_signal,
                    endpoints=(
                        _child("delay", "done"),
                        _child("memory", "set"),
                    ),
                ),
                CircuitNet(
                    id="state",
                    signal=state_signal,
                    endpoints=(_child("memory", "q"), _self("q")),
                ),
            ),
        ),
        parameters={"duration_ticks": duration},
        assumptions=("start is a pulse; reset has priority",),
        invariants=(
            "q remains zero until the configured delay expires",
            "q remains one after expiry until reset",
            "reset clears the timer and q",
        ),
    )


def build_default_circuit_catalog() -> CircuitUnitCatalog:
    catalog = CircuitUnitCatalog(revision="core-v1")

    sr_contract = CircuitUnitContract(
        ref=_ref("sr-flip-flop", "reset-priority"),
        ports=(
            _port("set", PortDirection.INPUT, PortValueKind.LEVEL, "signal-S"),
            _port("reset", PortDirection.INPUT, PortValueKind.LEVEL, "signal-R"),
            _port("q", PortDirection.OUTPUT, PortValueKind.LEVEL, "signal-Q"),
        ),
        assumptions=("reset has priority when set and reset are active",),
        invariants=("q is zero or one",),
        default_implementation="compact-v1",
    )
    catalog.register(
        CircuitUnitRegistration(
            contract=sr_contract,
            implementation_id="compact-v1",
            body_kind="primitive",
            builder=_build_sr,
            validator=validate_sr_flip_flop,
            optimization_tags=("compact", "low-latency"),
        ),
        default_for_kind=True,
    )

    counter_contract = CircuitUnitContract(
        ref=_ref("counter", "up-wrap"),
        ports=(
            _port("pulse", PortDirection.INPUT, PortValueKind.PULSE, "signal-P"),
            _port("reset", PortDirection.INPUT, PortValueKind.LEVEL, "signal-R"),
            _port("count", PortDirection.OUTPUT, PortValueKind.COUNT, "signal-C"),
        ),
        parameters=(
            CircuitParameterDefinition(
                name="step",
                value_type=CircuitParameterType.INTEGER,
                default=1,
            ),
        ),
        invariants=("count uses signed 32-bit wraparound",),
        default_implementation="compact-v1",
    )
    catalog.register(
        CircuitUnitRegistration(
            contract=counter_contract,
            implementation_id="compact-v1",
            body_kind="primitive",
            builder=_build_counter,
            validator=validate_counter,
            optimization_tags=("compact",),
        ),
        default_for_kind=True,
    )

    repeating_contract = CircuitUnitContract(
        ref=_ref("timer", "repeating"),
        ports=(
            _port("enable", PortDirection.INPUT, PortValueKind.LEVEL, "signal-E"),
            _port("reset", PortDirection.INPUT, PortValueKind.LEVEL, "signal-R"),
            _port("elapsed", PortDirection.OUTPUT, PortValueKind.COUNT, "signal-T"),
            _port("done", PortDirection.OUTPUT, PortValueKind.PULSE, "signal-D"),
        ),
        parameters=(_duration_parameter(),),
        invariants=("done is a one-tick pulse for every completed period",),
        default_implementation="compact-v1",
    )
    catalog.register(
        CircuitUnitRegistration(
            contract=repeating_contract,
            implementation_id="compact-v1",
            body_kind="primitive",
            builder=_build_repeating_timer,
            validator=validate_repeating_timer,
            optimization_tags=("compact",),
        ),
        default_for_kind=True,
    )

    one_shot_contract = CircuitUnitContract(
        ref=_ref("timer", "one-shot"),
        ports=(
            _port("trigger", PortDirection.INPUT, PortValueKind.PULSE, "signal-S"),
            _port("reset", PortDirection.INPUT, PortValueKind.LEVEL, "signal-R"),
            _port("elapsed", PortDirection.OUTPUT, PortValueKind.COUNT, "signal-T"),
            _port("done", PortDirection.OUTPUT, PortValueKind.PULSE, "signal-D"),
        ),
        parameters=(_duration_parameter(),),
        assumptions=("triggers while active do not restart the timer",),
        invariants=("one trigger produces one done pulse",),
        default_implementation="compact-v1",
    )
    catalog.register(
        CircuitUnitRegistration(
            contract=one_shot_contract,
            implementation_id="compact-v1",
            body_kind="primitive",
            builder=_build_one_shot_timer,
            validator=validate_one_shot_timer,
            optimization_tags=("compact",),
        )
    )

    delayed_latch_contract = CircuitUnitContract(
        ref=_ref("delayed-latch", "standard"),
        ports=(
            _port("start", PortDirection.INPUT, PortValueKind.PULSE, "signal-S"),
            _port("reset", PortDirection.INPUT, PortValueKind.LEVEL, "signal-R"),
            _port("q", PortDirection.OUTPUT, PortValueKind.LEVEL, "signal-Q"),
        ),
        parameters=(_duration_parameter(),),
        assumptions=("start is a pulse; reset has priority",),
        invariants=("q sets after the delay and holds until reset",),
        default_implementation="compound-v1",
    )
    catalog.register(
        CircuitUnitRegistration(
            contract=delayed_latch_contract,
            implementation_id="compound-v1",
            body_kind="compound",
            builder=_build_delayed_latch,
            validator=validate_delayed_latch,
            optimization_tags=("readable", "reusable"),
        ),
        default_for_kind=True,
    )
    return catalog
