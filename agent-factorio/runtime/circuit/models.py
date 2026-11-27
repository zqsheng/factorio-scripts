"""Typed intermediate representation for reusable Factorio circuit units."""

from __future__ import annotations

from enum import StrEnum
from typing import Annotated, Literal

from pydantic import Field, model_validator

from ..models import FrozenModel


class CircuitUnitKind(StrEnum):
    SR_FLIP_FLOP = "sr-flip-flop"
    COUNTER = "counter"
    TIMER = "timer"


class PortDirection(StrEnum):
    INPUT = "input"
    OUTPUT = "output"


class PortValueKind(StrEnum):
    LEVEL = "level"
    PULSE = "pulse"
    COUNT = "count"
    VALUE = "value"
    SIGNAL_BUS = "signal-bus"


class CircuitDrivePolicy(StrEnum):
    SINGLE = "single"
    SUM = "sum"


class CircuitParameterType(StrEnum):
    INTEGER = "integer"
    STRING = "string"
    BOOLEAN = "boolean"


class Comparator(StrEnum):
    EQUAL = "="
    NOT_EQUAL = "!="
    LESS_THAN = "<"
    LESS_OR_EQUAL = "<="
    GREATER_THAN = ">"
    GREATER_OR_EQUAL = ">="


class ArithmeticOperator(StrEnum):
    ADD = "+"
    SUBTRACT = "-"
    MULTIPLY = "*"
    DIVIDE = "/"
    MODULO = "%"
    BITWISE_AND = "AND"
    BITWISE_OR = "OR"
    BITWISE_XOR = "XOR"
    LEFT_SHIFT = "<<"
    RIGHT_SHIFT = ">>"


ParameterValue = str | int | bool


class CircuitUnitRef(FrozenModel):
    kind: str = Field(min_length=1)
    variant: str = Field(min_length=1)
    version: int = Field(default=1, ge=1)

    @property
    def key(self) -> str:
        return f"{self.kind}/{self.variant}@{self.version}"


class CircuitImplementationRef(FrozenModel):
    unit: CircuitUnitRef
    implementation_id: str = Field(min_length=1)

    @property
    def key(self) -> str:
        return f"{self.unit.key}#{self.implementation_id}"


class CircuitPortContract(FrozenModel):
    name: str = Field(min_length=1)
    direction: PortDirection
    value_kind: PortValueKind = PortValueKind.VALUE
    default_signal: str = Field(min_length=1)
    rebindable: bool = True
    required: bool = True
    description: str = ""


class CircuitParameterDefinition(FrozenModel):
    name: str = Field(min_length=1)
    value_type: CircuitParameterType
    default: ParameterValue | None = None
    required: bool = False
    minimum: int | None = None
    maximum: int | None = None

    @model_validator(mode="after")
    def validate_range(self) -> "CircuitParameterDefinition":
        if (
            self.minimum is not None
            and self.maximum is not None
            and self.minimum > self.maximum
        ):
            raise ValueError("parameter minimum cannot exceed maximum")
        if self.required and self.default is not None:
            raise ValueError("required parameters cannot define a default")
        return self


class CircuitUnitContract(FrozenModel):
    ref: CircuitUnitRef
    ports: tuple[CircuitPortContract, ...] = Field(min_length=1)
    parameters: tuple[CircuitParameterDefinition, ...] = ()
    assumptions: tuple[str, ...] = ()
    invariants: tuple[str, ...] = ()
    default_implementation: str = Field(min_length=1)

    @model_validator(mode="after")
    def validate_names(self) -> "CircuitUnitContract":
        port_names = [port.name for port in self.ports]
        if len(port_names) != len(set(port_names)):
            raise ValueError("contract port names must be unique")
        parameter_names = [parameter.name for parameter in self.parameters]
        if len(parameter_names) != len(set(parameter_names)):
            raise ValueError("contract parameter names must be unique")
        return self


class CircuitUnitSelector(FrozenModel):
    kind: str = Field(min_length=1)
    variant: str | None = None
    version: int | None = Field(default=None, ge=1)
    implementation_id: str | None = None
    objective: str = Field(default="balanced", min_length=1)


class CircuitUnitInstance(FrozenModel):
    id: str = Field(min_length=1)
    unit: CircuitUnitSelector
    parameters: dict[str, ParameterValue] = Field(default_factory=dict)
    signal_bindings: dict[str, str] = Field(default_factory=dict)


class CircuitPortRef(FrozenModel):
    instance_id: str | None = None
    port_name: str = Field(min_length=1)

    @property
    def key(self) -> str:
        return f"{self.instance_id or '$self'}.{self.port_name}"


class CircuitNet(FrozenModel):
    id: str = Field(min_length=1)
    signal: str = Field(min_length=1)
    endpoints: tuple[CircuitPortRef, ...] = Field(min_length=2)
    drive_policy: CircuitDrivePolicy = CircuitDrivePolicy.SINGLE

    @model_validator(mode="after")
    def validate_endpoints(self) -> "CircuitNet":
        keys = [endpoint.key for endpoint in self.endpoints]
        if len(keys) != len(set(keys)):
            raise ValueError("circuit net endpoints must be unique")
        return self


class CompoundCircuitBody(FrozenModel):
    kind: Literal["compound"] = "compound"
    instances: tuple[CircuitUnitInstance, ...] = Field(min_length=1)
    nets: tuple[CircuitNet, ...] = Field(min_length=1)

    @model_validator(mode="after")
    def validate_ids(self) -> "CompoundCircuitBody":
        instance_ids = [instance.id for instance in self.instances]
        if len(instance_ids) != len(set(instance_ids)):
            raise ValueError("compound instance ids must be unique")
        net_ids = [net.id for net in self.nets]
        if len(net_ids) != len(set(net_ids)):
            raise ValueError("compound net ids must be unique")
        return self


class CompoundCircuitDefinition(FrozenModel):
    id: str = Field(min_length=1)
    ref: CircuitUnitRef
    implementation_id: str = Field(min_length=1)
    name: str = Field(min_length=1)
    description: str = ""
    ports: tuple[CircuitPortContract, ...] = Field(min_length=1)
    body: CompoundCircuitBody
    parameters: dict[str, ParameterValue] = Field(default_factory=dict)
    assumptions: tuple[str, ...] = ()
    invariants: tuple[str, ...] = ()

    @model_validator(mode="after")
    def validate_ports(self) -> "CompoundCircuitDefinition":
        names = [port.name for port in self.ports]
        if len(names) != len(set(names)):
            raise ValueError("compound port names must be unique")
        return self


class ResolvedCircuitUnitInstance(FrozenModel):
    path: str = Field(min_length=1)
    implementation: CircuitImplementationRef
    parameters: dict[str, ParameterValue] = Field(default_factory=dict)
    signal_bindings: dict[str, str] = Field(default_factory=dict)


class CircuitResolutionLock(FrozenModel):
    catalog_revision: str = Field(min_length=1)
    root: CircuitImplementationRef
    instances: tuple[ResolvedCircuitUnitInstance, ...] = ()


class CircuitPort(FrozenModel):
    name: str = Field(min_length=1)
    direction: PortDirection
    network: str = Field(min_length=1)
    signal: str = Field(min_length=1)
    description: str = ""


class Comparison(FrozenModel):
    first_signal: str = Field(min_length=1)
    comparator: Comparator
    second_signal: str | None = None
    constant: int | None = None

    @model_validator(mode="after")
    def validate_right_operand(self) -> "Comparison":
        if (self.second_signal is None) == (self.constant is None):
            raise ValueError("comparison requires exactly one right operand")
        return self


class ConditionClause(FrozenModel):
    """An AND group of comparisons."""

    comparisons: tuple[Comparison, ...] = Field(min_length=1)


class ConditionExpression(FrozenModel):
    """Disjunctive normal form: any clause may pass; every term in it must pass."""

    clauses: tuple[ConditionClause, ...] = Field(min_length=1)


class ArithmeticCombinator(FrozenModel):
    kind: Literal["arithmetic"] = "arithmetic"
    id: str = Field(min_length=1)
    input_networks: tuple[str, ...] = Field(min_length=1)
    output_network: str = Field(min_length=1)
    left_signal: str = Field(min_length=1)
    operator: ArithmeticOperator
    right_signal: str | None = None
    right_constant: int | None = None
    output_signal: str = Field(min_length=1)

    @model_validator(mode="after")
    def validate_right_operand(self) -> "ArithmeticCombinator":
        if (self.right_signal is None) == (self.right_constant is None):
            raise ValueError("arithmetic combinator requires exactly one right operand")
        return self


class DeciderOutput(FrozenModel):
    signal: str = Field(min_length=1)
    copy_count_from_input: bool = True
    constant: int = 1


class DeciderCombinator(FrozenModel):
    kind: Literal["decider"] = "decider"
    id: str = Field(min_length=1)
    input_networks: tuple[str, ...] = Field(min_length=1)
    output_network: str = Field(min_length=1)
    condition: ConditionExpression
    outputs: tuple[DeciderOutput, ...] = Field(min_length=1)


class ConstantSignal(FrozenModel):
    signal: str = Field(min_length=1)
    value: int


class ConstantCombinator(FrozenModel):
    kind: Literal["constant"] = "constant"
    id: str = Field(min_length=1)
    output_network: str = Field(min_length=1)
    signals: tuple[ConstantSignal, ...] = Field(min_length=1)


Combinator = Annotated[
    ArithmeticCombinator | DeciderCombinator | ConstantCombinator,
    Field(discriminator="kind"),
]


class CircuitUnitDesign(FrozenModel):
    id: str = Field(min_length=1)
    unit_kind: CircuitUnitKind | str
    name: str = Field(min_length=1)
    description: str
    networks: tuple[str, ...] = Field(min_length=1)
    ports: tuple[CircuitPort, ...] = Field(min_length=1)
    combinators: tuple[Combinator, ...] = Field(min_length=1)
    latency_ticks: int = Field(ge=0)
    parameters: dict[str, str | int | bool] = Field(default_factory=dict)
    assumptions: tuple[str, ...] = ()
    invariants: tuple[str, ...] = ()
    unit_ref: CircuitUnitRef | None = None
    implementation_id: str | None = None
    source_map: dict[str, str] = Field(default_factory=dict)
    resolution_lock: CircuitResolutionLock | None = None

    @model_validator(mode="after")
    def validate_references(self) -> "CircuitUnitDesign":
        network_names = set(self.networks)
        if len(network_names) != len(self.networks):
            raise ValueError("network names must be unique")
        port_names = {port.name for port in self.ports}
        if len(port_names) != len(self.ports):
            raise ValueError("port names must be unique")
        combinator_ids = {node.id for node in self.combinators}
        if len(combinator_ids) != len(self.combinators):
            raise ValueError("combinator ids must be unique")
        for port in self.ports:
            if port.network not in network_names:
                raise ValueError(f"unknown port network: {port.network}")
        for node in self.combinators:
            if node.output_network not in network_names:
                raise ValueError(f"unknown output network: {node.output_network}")
            if isinstance(node, (ArithmeticCombinator, DeciderCombinator)):
                unknown = set(node.input_networks) - network_names
                if unknown:
                    raise ValueError(f"unknown input networks: {sorted(unknown)}")
        return self


class CircuitUnitRequest(FrozenModel):
    unit_kind: CircuitUnitKind | str
    variant: str | None = None
    version: int | None = Field(default=None, ge=1)
    implementation_id: str | None = None
    name: str = Field(default="circuit-unit", min_length=1)
    state_signal: str | None = None
    set_signal: str = "signal-S"
    reset_signal: str = "signal-R"
    pulse_signal: str = "signal-P"
    trigger_signal: str = "signal-S"
    enable_signal: str = "signal-E"
    done_signal: str = "signal-D"
    step: int = 1
    duration_ticks: int = Field(default=60, gt=0)


class CircuitTick(FrozenModel):
    tick: int = Field(ge=0)
    inputs: dict[str, int]
    outputs: dict[str, int]
    networks: dict[str, dict[str, int]]


class CircuitSimulation(FrozenModel):
    unit_id: str
    ticks: tuple[CircuitTick, ...]


class CircuitValidationResult(FrozenModel):
    valid: bool
    checks: dict[str, bool]
    messages: tuple[str, ...] = ()


class CircuitDesignResult(FrozenModel):
    design: CircuitUnitDesign
    validation: CircuitValidationResult


class CircuitFlattenResult(FrozenModel):
    hierarchical_design: CompoundCircuitDefinition
    flat_design: CircuitUnitDesign
    resolution_lock: CircuitResolutionLock
    source_map: dict[str, str]
