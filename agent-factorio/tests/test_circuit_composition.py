from __future__ import annotations

import pytest

from runtime.__main__ import main
from runtime.circuit import (
    CircuitBuildContext,
    CircuitCompositionError,
    CircuitDrivePolicy,
    CircuitNet,
    CircuitPortContract,
    CircuitPortRef,
    CircuitSimulator,
    CircuitSubagent,
    CircuitUnitCatalog,
    CircuitUnitContract,
    CircuitUnitInstance,
    CircuitUnitRef,
    CircuitUnitRequest,
    CircuitUnitSelector,
    CircuitUnitRegistration,
    CircuitValidationResult,
    CompoundCircuitBody,
    CompoundCircuitDefinition,
    PortDirection,
    PortValueKind,
    build_default_circuit_catalog,
    decode_blueprint,
    make_one_shot_timer,
)


def _port(
    name: str,
    direction: PortDirection,
    signal: str,
    value_kind: PortValueKind = PortValueKind.LEVEL,
) -> CircuitPortContract:
    return CircuitPortContract(
        name=name,
        direction=direction,
        value_kind=value_kind,
        default_signal=signal,
    )


def _self(name: str) -> CircuitPortRef:
    return CircuitPortRef(port_name=name)


def _child(instance: str, port: str) -> CircuitPortRef:
    return CircuitPortRef(instance_id=instance, port_name=port)


def test_catalog_exposes_versioned_variants_and_defaults() -> None:
    catalog = build_default_circuit_catalog()

    refs = {contract.ref.key for contract in catalog.contracts()}
    assert refs == {
        "counter/up-wrap@1",
        "delayed-latch/standard@1",
        "sr-flip-flop/reset-priority@1",
        "timer/one-shot@1",
        "timer/repeating@1",
    }
    assert (
        catalog.resolve(CircuitUnitSelector(kind="timer")).contract.ref.variant
        == "repeating"
    )
    assert (
        catalog.resolve(
            CircuitUnitSelector(kind="timer", variant="one-shot", version=1)
        ).body_kind
        == "primitive"
    )


def test_one_shot_timer_fires_once_and_disarms() -> None:
    design = make_one_shot_timer(duration_ticks=3)
    simulation = CircuitSimulator().simulate(
        design,
        ticks=10,
        input_events={0: {"trigger": 1}, 1: {"trigger": 0}},
    )

    assert [tick.outputs["elapsed"] for tick in simulation.ticks] == [
        0,
        0,
        1,
        2,
        3,
        0,
        0,
        0,
        0,
        0,
    ]
    assert [tick.outputs["done"] for tick in simulation.ticks] == [
        0,
        0,
        0,
        0,
        0,
        1,
        0,
        0,
        0,
        0,
    ]


def test_delayed_latch_resolves_flattens_validates_and_compiles() -> None:
    request = CircuitUnitRequest(
        unit_kind="delayed-latch",
        name="three-tick-latch",
        duration_ticks=3,
    )
    subagent = CircuitSubagent()

    result = subagent.design_and_validate(request)
    artifact = subagent.design_blueprint(request)

    assert result.validation.valid
    assert result.design.unit_ref == CircuitUnitRef(
        kind="delayed-latch",
        variant="standard",
        version=1,
    )
    assert result.design.implementation_id == "compound-v1"
    assert result.design.latency_ticks == 2
    assert [node.id for node in result.design.combinators] == [
        "delay/active-memory",
        "delay/enabled-tick",
        "delay/elapsed-memory",
        "delay/done-pulse",
        "memory/memory",
    ]
    assert result.design.resolution_lock is not None
    assert [
        instance.implementation.unit.key
        for instance in result.design.resolution_lock.instances
    ] == ["timer/one-shot@1", "sr-flip-flop/reset-priority@1"]
    assert set(result.design.source_map) == {
        node.id for node in result.design.combinators
    }
    assert artifact.unit_ref == result.design.unit_ref
    assert artifact.resolution_lock == result.design.resolution_lock
    assert artifact.validation.valid
    assert len(artifact.blueprint_json["blueprint"]["entities"]) == 8
    assert decode_blueprint(artifact.blueprint_string) == artifact.blueprint_json


def test_nested_compound_flattens_with_stable_namespaces() -> None:
    definition = CompoundCircuitDefinition(
        id="nested",
        ref=CircuitUnitRef(kind="nested-delayed", variant="standard", version=1),
        implementation_id="compound-v1",
        name="nested",
        ports=(
            _port("start", PortDirection.INPUT, "signal-S", PortValueKind.PULSE),
            _port("reset", PortDirection.INPUT, "signal-R"),
            _port("q", PortDirection.OUTPUT, "signal-Q"),
        ),
        body=CompoundCircuitBody(
            instances=(
                CircuitUnitInstance(
                    id="inner",
                    unit=CircuitUnitSelector(kind="delayed-latch"),
                    parameters={"duration_ticks": 2},
                ),
            ),
            nets=(
                CircuitNet(
                    id="start",
                    signal="signal-S",
                    endpoints=(_self("start"), _child("inner", "start")),
                ),
                CircuitNet(
                    id="reset",
                    signal="signal-R",
                    endpoints=(_self("reset"), _child("inner", "reset")),
                ),
                CircuitNet(
                    id="state",
                    signal="signal-Q",
                    endpoints=(_child("inner", "q"), _self("q")),
                ),
            ),
        ),
        parameters={"duration_ticks": 2},
    )

    flattened = CircuitSubagent().flatten_composition(definition)

    assert [node.id for node in flattened.flat_design.combinators] == [
        "inner/delay/active-memory",
        "inner/delay/enabled-tick",
        "inner/delay/elapsed-memory",
        "inner/delay/done-pulse",
        "inner/memory/memory",
    ]
    assert [instance.path for instance in flattened.resolution_lock.instances] == [
        "nested/inner",
        "nested/inner/delay",
        "nested/inner/memory",
    ]
    simulation = CircuitSimulator().simulate(
        flattened.flat_design,
        ticks=8,
        input_events={0: {"start": 1}, 1: {"start": 0}},
    )
    assert [tick.outputs["q"] for tick in simulation.ticks] == [
        0,
        0,
        0,
        0,
        0,
        1,
        1,
        1,
    ]


def _two_latch_compound(
    drive_policy: CircuitDrivePolicy,
) -> CompoundCircuitDefinition:
    instances = tuple(
        CircuitUnitInstance(
            id=f"memory-{index}",
            unit=CircuitUnitSelector(kind="sr-flip-flop"),
        )
        for index in (1, 2)
    )
    return CompoundCircuitDefinition(
        id="two-latches",
        ref=CircuitUnitRef(kind="two-latches", variant="standard", version=1),
        implementation_id="compound-v1",
        name="two-latches",
        ports=(
            _port("set", PortDirection.INPUT, "signal-S"),
            _port("reset", PortDirection.INPUT, "signal-R"),
            _port("q", PortDirection.OUTPUT, "signal-Q"),
        ),
        body=CompoundCircuitBody(
            instances=instances,
            nets=(
                CircuitNet(
                    id="set",
                    signal="signal-S",
                    endpoints=(
                        _self("set"),
                        _child("memory-1", "set"),
                        _child("memory-2", "set"),
                    ),
                ),
                CircuitNet(
                    id="reset",
                    signal="signal-R",
                    endpoints=(
                        _self("reset"),
                        _child("memory-1", "reset"),
                        _child("memory-2", "reset"),
                    ),
                ),
                CircuitNet(
                    id="state",
                    signal="signal-Q",
                    endpoints=(
                        _child("memory-1", "q"),
                        _child("memory-2", "q"),
                        _self("q"),
                    ),
                    drive_policy=drive_policy,
                ),
            ),
        ),
    )


def test_single_driver_net_rejects_multiple_child_outputs() -> None:
    with pytest.raises(CircuitCompositionError, match="has 2 drivers"):
        CircuitSubagent().flatten_composition(
            _two_latch_compound(CircuitDrivePolicy.SINGLE)
        )


def test_sum_net_explicitly_accepts_multiple_child_outputs() -> None:
    flattened = CircuitSubagent().flatten_composition(
        _two_latch_compound(CircuitDrivePolicy.SUM)
    )
    simulation = CircuitSimulator().simulate(
        flattened.flat_design,
        ticks=3,
        input_events={0: {"set": 1}, 1: {"set": 0}},
    )

    assert flattened.flat_design.latency_ticks == 1
    assert [tick.outputs["q"] for tick in simulation.ticks] == [0, 2, 2]


def test_compound_rejects_signal_binding_conflict() -> None:
    definition = _two_latch_compound(CircuitDrivePolicy.SUM)
    bad_instance = definition.body.instances[0].model_copy(
        update={"signal_bindings": {"set": "signal-X"}}
    )
    bad_body = definition.body.model_copy(
        update={"instances": (bad_instance, definition.body.instances[1])}
    )

    with pytest.raises(CircuitCompositionError, match="but net requires"):
        CircuitSubagent().flatten_composition(
            definition.model_copy(update={"body": bad_body})
        )


def test_compound_rejects_unknown_child_port_with_instance_path() -> None:
    definition = _two_latch_compound(CircuitDrivePolicy.SUM)
    set_net = definition.body.nets[0].model_copy(
        update={
            "endpoints": (
                _self("set"),
                _child("memory-1", "missing"),
                _child("memory-2", "set"),
            )
        }
    )
    body = definition.body.model_copy(
        update={"nets": (set_net, *definition.body.nets[1:])}
    )

    with pytest.raises(
        CircuitCompositionError,
        match=r"two-latches/memory-1.*unknown signal bindings",
    ):
        CircuitSubagent().flatten_composition(
            definition.model_copy(update={"body": body})
        )


def test_compound_rejects_same_signal_after_implicit_network_merge() -> None:
    definition = CompoundCircuitDefinition(
        id="collision",
        ref=CircuitUnitRef(kind="collision", variant="standard", version=1),
        implementation_id="compound-v1",
        name="collision",
        ports=(
            _port("set", PortDirection.INPUT, "signal-S"),
            _port("reset", PortDirection.INPUT, "signal-S"),
            _port("q", PortDirection.OUTPUT, "signal-Q"),
        ),
        body=CompoundCircuitBody(
            instances=(
                CircuitUnitInstance(
                    id="memory",
                    unit=CircuitUnitSelector(kind="sr-flip-flop"),
                ),
            ),
            nets=(
                CircuitNet(
                    id="set",
                    signal="signal-S",
                    endpoints=(_self("set"), _child("memory", "set")),
                ),
                CircuitNet(
                    id="reset",
                    signal="signal-S",
                    endpoints=(_self("reset"), _child("memory", "reset")),
                ),
                CircuitNet(
                    id="state",
                    signal="signal-Q",
                    endpoints=(_child("memory", "q"), _self("q")),
                ),
            ),
        ),
    )

    with pytest.raises(CircuitCompositionError, match="signal collision"):
        CircuitSubagent().flatten_composition(definition)


def test_compound_rejects_recursive_unit_dependency() -> None:
    ref = CircuitUnitRef(kind="recursive", variant="standard", version=1)
    ports = (
        _port("input", PortDirection.INPUT, "signal-I"),
        _port("output", PortDirection.OUTPUT, "signal-O"),
    )
    contract = CircuitUnitContract(
        ref=ref,
        ports=ports,
        default_implementation="compound-v1",
    )

    def build_recursive(context: CircuitBuildContext) -> CompoundCircuitDefinition:
        return CompoundCircuitDefinition(
            id=context.name,
            ref=ref,
            implementation_id="compound-v1",
            name=context.name,
            ports=ports,
            body=CompoundCircuitBody(
                instances=(
                    CircuitUnitInstance(
                        id="again",
                        unit=CircuitUnitSelector(kind="recursive"),
                    ),
                ),
                nets=(
                    CircuitNet(
                        id="input",
                        signal="signal-I",
                        endpoints=(_self("input"), _child("again", "input")),
                    ),
                    CircuitNet(
                        id="output",
                        signal="signal-O",
                        endpoints=(_child("again", "output"), _self("output")),
                    ),
                ),
            ),
        )

    catalog = CircuitUnitCatalog(revision="recursive-test")
    catalog.register(
        CircuitUnitRegistration(
            contract=contract,
            implementation_id="compound-v1",
            body_kind="compound",
            builder=build_recursive,
            validator=lambda design, simulator: CircuitValidationResult(
                valid=True,
                checks={"not_reached": True},
            ),
        ),
        default_for_kind=True,
    )
    root = build_recursive(
        CircuitBuildContext(
            name="root",
            implementation=catalog.resolve(
                CircuitUnitSelector(kind="recursive")
            ).implementation,
            parameters={},
            signals={"input": "signal-I", "output": "signal-O"},
        )
    )

    with pytest.raises(CircuitCompositionError, match="recursive"):
        CircuitSubagent(catalog=catalog).flatten_composition(root)


def test_circuit_cli_lists_variants_and_generates_compound_blueprint(
    capsys: pytest.CaptureFixture[str],
) -> None:
    assert main(["list-circuit-units"]) == 0
    catalog_output = capsys.readouterr().out
    assert '"variant": "one-shot"' in catalog_output
    assert '"kind": "delayed-latch"' in catalog_output

    assert (
        main(
            [
                "generate-circuit-blueprint",
                "delayed-latch",
                "--name",
                "cli-delayed-latch",
                "--duration-ticks",
                "3",
            ]
        )
        == 0
    )
    blueprint = capsys.readouterr().out.strip()
    assert decode_blueprint(blueprint)["blueprint"]["label"] == "cli-delayed-latch"
