"""Validate and deterministically flatten hierarchical circuit compositions."""

from __future__ import annotations

from dataclasses import dataclass

from .catalog import CircuitUnitCatalog, MaterializedCircuitUnit
from .models import (
    ArithmeticCombinator,
    CircuitDrivePolicy,
    CircuitFlattenResult,
    CircuitImplementationRef,
    CircuitNet,
    CircuitPort,
    CircuitPortContract,
    CircuitResolutionLock,
    CircuitUnitDesign,
    CompoundCircuitDefinition,
    DeciderCombinator,
    PortDirection,
    PortValueKind,
    ResolvedCircuitUnitInstance,
)


class CircuitCompositionError(ValueError):
    """Raised when a compound circuit cannot be safely flattened."""


class _UnionFind:
    def __init__(self) -> None:
        self._parent: dict[str, str] = {}

    def add(self, value: str) -> None:
        self._parent.setdefault(value, value)

    def find(self, value: str) -> str:
        parent = self._parent[value]
        if parent != value:
            self._parent[value] = self.find(parent)
        return self._parent[value]

    def union(self, left: str, right: str) -> None:
        left_root = self.find(left)
        right_root = self.find(right)
        if left_root == right_root:
            return
        keep, merge = sorted((left_root, right_root))
        self._parent[merge] = keep

    def groups(self) -> dict[str, set[str]]:
        result: dict[str, set[str]] = {}
        for value in self._parent:
            result.setdefault(self.find(value), set()).add(value)
        return result


@dataclass(frozen=True)
class _ChildDesign:
    materialized: MaterializedCircuitUnit
    design: CircuitUnitDesign
    contract_ports: dict[str, CircuitPortContract]
    nested_instances: tuple[ResolvedCircuitUnitInstance, ...]


@dataclass(frozen=True)
class _FlattenedDefinition:
    design: CircuitUnitDesign
    instances: tuple[ResolvedCircuitUnitInstance, ...]


class CircuitCompositionCompiler:
    """Compile compound unit graphs into the existing flat combinator IR."""

    def __init__(self, catalog: CircuitUnitCatalog) -> None:
        self._catalog = catalog

    def flatten(
        self,
        definition: CompoundCircuitDefinition,
    ) -> CircuitFlattenResult:
        root = CircuitImplementationRef(
            unit=definition.ref,
            implementation_id=definition.implementation_id,
        )
        flattened = self._flatten_definition(
            definition,
            path=definition.name,
            stack=(root.key,),
        )
        lock = CircuitResolutionLock(
            catalog_revision=self._catalog.revision,
            root=root,
            instances=flattened.instances,
        )
        design = flattened.design.model_copy(update={"resolution_lock": lock})
        return CircuitFlattenResult(
            hierarchical_design=definition,
            flat_design=design,
            resolution_lock=lock,
            source_map=design.source_map,
        )

    def _flatten_definition(
        self,
        definition: CompoundCircuitDefinition,
        *,
        path: str,
        stack: tuple[str, ...],
    ) -> _FlattenedDefinition:
        instances = {instance.id: instance for instance in definition.body.instances}
        parent_ports = {port.name: port for port in definition.ports}
        inferred_bindings: dict[str, dict[str, str]] = {
            instance_id: {} for instance_id in instances
        }
        endpoint_nets: dict[str, CircuitNet] = {}

        for net in definition.body.nets:
            for endpoint in net.endpoints:
                if endpoint.key in endpoint_nets:
                    other = endpoint_nets[endpoint.key]
                    raise CircuitCompositionError(
                        f"port {endpoint.key} is connected to both {other.id} and {net.id}"
                    )
                endpoint_nets[endpoint.key] = net
                if endpoint.instance_id is None:
                    if endpoint.port_name not in parent_ports:
                        raise CircuitCompositionError(
                            f"unknown compound port: {endpoint.port_name}"
                        )
                    continue
                if endpoint.instance_id not in instances:
                    raise CircuitCompositionError(
                        f"unknown circuit instance: {endpoint.instance_id}"
                    )
                inferred = inferred_bindings[endpoint.instance_id]
                previous = inferred.get(endpoint.port_name)
                if previous is not None and previous != net.signal:
                    raise CircuitCompositionError(
                        f"conflicting signals for {endpoint.key}: {previous}, {net.signal}"
                    )
                inferred[endpoint.port_name] = net.signal

        children: dict[str, _ChildDesign] = {}
        resolved_instances: list[ResolvedCircuitUnitInstance] = []
        for instance in definition.body.instances:
            bindings = dict(instance.signal_bindings)
            for port_name, signal in inferred_bindings[instance.id].items():
                explicit = bindings.get(port_name)
                if explicit is not None and explicit != signal:
                    raise CircuitCompositionError(
                        f"signal binding for {instance.id}.{port_name} is {explicit}, "
                        f"but net requires {signal}"
                    )
                bindings[port_name] = signal

            instance_path = f"{path}/{instance.id}"
            try:
                materialized = self._catalog.materialize(
                    instance.unit,
                    name=instance.id,
                    parameters=instance.parameters,
                    signal_bindings=bindings,
                )
            except ValueError as exc:
                raise CircuitCompositionError(
                    f"failed to resolve {instance_path}: {exc}"
                ) from exc
            implementation = materialized.registration.implementation
            if implementation.key in stack:
                chain = " -> ".join((*stack, implementation.key))
                raise CircuitCompositionError(
                    f"recursive circuit unit dependency: {chain}"
                )

            nested_instances: tuple[ResolvedCircuitUnitInstance, ...] = ()
            if isinstance(materialized.design, CompoundCircuitDefinition):
                nested = self._flatten_definition(
                    materialized.design,
                    path=instance_path,
                    stack=(*stack, implementation.key),
                )
                child_design = nested.design
                nested_instances = nested.instances
            else:
                child_design = materialized.design

            resolved_instances.append(
                ResolvedCircuitUnitInstance(
                    path=instance_path,
                    implementation=implementation,
                    parameters=materialized.parameters,
                    signal_bindings=materialized.signal_bindings,
                )
            )
            resolved_instances.extend(nested_instances)
            children[instance.id] = _ChildDesign(
                materialized=materialized,
                design=child_design,
                contract_ports={
                    port.name: port
                    for port in materialized.registration.contract.ports
                },
                nested_instances=nested_instances,
            )

        self._validate_connections(
            definition,
            children=children,
            endpoint_nets=endpoint_nets,
        )
        design = self._merge_designs(
            definition,
            children=children,
            path=path,
        )
        return _FlattenedDefinition(
            design=design,
            instances=tuple(resolved_instances),
        )

    def _validate_connections(
        self,
        definition: CompoundCircuitDefinition,
        *,
        children: dict[str, _ChildDesign],
        endpoint_nets: dict[str, CircuitNet],
    ) -> None:
        parent_ports = {port.name: port for port in definition.ports}
        for port in definition.ports:
            key = f"$self.{port.name}"
            if port.required and key not in endpoint_nets:
                raise CircuitCompositionError(
                    f"required compound port is not connected: {port.name}"
                )

        for instance_id, child in children.items():
            design_ports = {port.name: port for port in child.design.ports}
            for port in child.materialized.registration.contract.ports:
                if port.name not in design_ports:
                    raise CircuitCompositionError(
                        f"implementation is missing contract port: {instance_id}.{port.name}"
                    )
                key = f"{instance_id}.{port.name}"
                if (
                    port.direction is PortDirection.INPUT
                    and port.required
                    and key not in endpoint_nets
                ):
                    raise CircuitCompositionError(
                        f"required child input is not connected: {key}"
                    )

        for net in definition.body.nets:
            drivers = 0
            driver_kinds: list[PortValueKind] = []
            sink_kinds: list[PortValueKind] = []
            for endpoint in net.endpoints:
                if endpoint.instance_id is None:
                    contract_port = parent_ports[endpoint.port_name]
                    is_driver = contract_port.direction is PortDirection.INPUT
                    actual_signal = net.signal
                    if (
                        not contract_port.rebindable
                        and contract_port.default_signal != net.signal
                    ):
                        raise CircuitCompositionError(
                            f"compound port signal is fixed: {endpoint.key}"
                        )
                else:
                    child = children[endpoint.instance_id]
                    try:
                        contract_port = child.contract_ports[endpoint.port_name]
                        actual_port = next(
                            port
                            for port in child.design.ports
                            if port.name == endpoint.port_name
                        )
                    except (KeyError, StopIteration) as exc:
                        raise CircuitCompositionError(
                            f"unknown child port: {endpoint.key}"
                        ) from exc
                    is_driver = contract_port.direction is PortDirection.OUTPUT
                    actual_signal = actual_port.signal

                if actual_signal != net.signal:
                    raise CircuitCompositionError(
                        f"signal mismatch on {net.id}: {endpoint.key} uses "
                        f"{actual_signal}, expected {net.signal}"
                    )
                if contract_port.value_kind is PortValueKind.SIGNAL_BUS:
                    raise CircuitCompositionError(
                        f"signal bus composition is not implemented: {endpoint.key}"
                    )
                if is_driver:
                    drivers += 1
                    driver_kinds.append(contract_port.value_kind)
                else:
                    sink_kinds.append(contract_port.value_kind)

            if net.drive_policy is CircuitDrivePolicy.SINGLE and drivers != 1:
                raise CircuitCompositionError(
                    f"single-driver net {net.id} has {drivers} drivers"
                )
            if net.drive_policy is CircuitDrivePolicy.SUM and drivers < 1:
                raise CircuitCompositionError(f"sum net {net.id} has no drivers")
            for driver_kind in driver_kinds:
                for sink_kind in sink_kinds:
                    if not self._value_kinds_compatible(driver_kind, sink_kind):
                        raise CircuitCompositionError(
                            f"incompatible port semantics on {net.id}: "
                            f"{driver_kind.value} -> {sink_kind.value}"
                        )

    def _value_kinds_compatible(
        self,
        driver: PortValueKind,
        sink: PortValueKind,
    ) -> bool:
        if driver is sink:
            return True
        return driver is PortValueKind.PULSE and sink in {
            PortValueKind.LEVEL,
            PortValueKind.COUNT,
            PortValueKind.VALUE,
        }

    def _merge_designs(
        self,
        definition: CompoundCircuitDefinition,
        *,
        children: dict[str, _ChildDesign],
        path: str,
    ) -> CircuitUnitDesign:
        union = _UnionFind()
        parent_keys = {net.id: f"parent:{net.id}" for net in definition.body.nets}
        for key in parent_keys.values():
            union.add(key)

        child_network_keys: dict[tuple[str, str], str] = {}
        for instance_id, child in children.items():
            for network in child.design.networks:
                key = f"child:{instance_id}:{network}"
                child_network_keys[(instance_id, network)] = key
                union.add(key)

        self_port_nets: dict[str, CircuitNet] = {}
        for net in definition.body.nets:
            parent_key = parent_keys[net.id]
            for endpoint in net.endpoints:
                if endpoint.instance_id is None:
                    self_port_nets[endpoint.port_name] = net
                    continue
                child = children[endpoint.instance_id]
                port = next(
                    port
                    for port in child.design.ports
                    if port.name == endpoint.port_name
                )
                union.union(
                    parent_key,
                    child_network_keys[(endpoint.instance_id, port.network)],
                )

        groups = union.groups()
        group_names: dict[str, str] = {}
        for root, members in groups.items():
            parent_ids = sorted(
                member.removeprefix("parent:")
                for member in members
                if member.startswith("parent:")
            )
            if parent_ids:
                signal_owners: dict[str, list[str]] = {}
                for net_id in parent_ids:
                    net = next(net for net in definition.body.nets if net.id == net_id)
                    signal_owners.setdefault(net.signal, []).append(net.id)
                collisions = {
                    signal: net_ids
                    for signal, net_ids in signal_owners.items()
                    if len(net_ids) > 1
                }
                if collisions:
                    raise CircuitCompositionError(
                        f"logical signal collision after network merge: {collisions}"
                    )
                group_names[root] = "net:" + "+".join(parent_ids)
            else:
                first = min(members).removeprefix("child:")
                group_names[root] = first.replace(":", "/", 1)

        network_map = {
            key: group_names[union.find(key)] for key in child_network_keys.values()
        }
        combinators = []
        source_map: dict[str, str] = {}
        child_assumptions: list[str] = []

        for instance_id, child in children.items():
            child_assumptions.extend(
                f"{instance_id}: {assumption}"
                for assumption in child.design.assumptions
            )
            for node in child.design.combinators:
                node_id = f"{instance_id}/{node.id}"
                updates = {
                    "id": node_id,
                    "output_network": network_map[
                        child_network_keys[(instance_id, node.output_network)]
                    ],
                }
                if isinstance(node, (ArithmeticCombinator, DeciderCombinator)):
                    updates["input_networks"] = tuple(
                        network_map[child_network_keys[(instance_id, network)]]
                        for network in node.input_networks
                    )
                combinators.append(node.model_copy(update=updates))
                child_source = child.design.source_map.get(
                    node.id,
                    f"{path}/{instance_id}/{node.id}",
                )
                source_map[node_id] = child_source

        ports = []
        for contract_port in definition.ports:
            net = self_port_nets[contract_port.name]
            network = group_names[union.find(parent_keys[net.id])]
            ports.append(
                CircuitPort(
                    name=contract_port.name,
                    direction=contract_port.direction,
                    network=network,
                    signal=net.signal,
                    description=contract_port.description,
                )
            )

        return CircuitUnitDesign(
            id=definition.id,
            unit_kind=definition.ref.kind,
            name=definition.name,
            description=definition.description,
            networks=tuple(sorted(set(group_names.values()))),
            ports=tuple(ports),
            combinators=tuple(combinators),
            latency_ticks=self._compound_latency(definition, children),
            parameters=definition.parameters,
            assumptions=tuple((*definition.assumptions, *child_assumptions)),
            invariants=definition.invariants,
            unit_ref=definition.ref,
            implementation_id=definition.implementation_id,
            source_map=source_map,
        )

    def _compound_latency(
        self,
        definition: CompoundCircuitDefinition,
        children: dict[str, _ChildDesign],
    ) -> int:
        predecessors: dict[str, set[str]] = {
            instance_id: set() for instance_id in children
        }
        successors: dict[str, set[str]] = {
            instance_id: set() for instance_id in children
        }
        for net in definition.body.nets:
            drivers = [
                endpoint.instance_id
                for endpoint in net.endpoints
                if endpoint.instance_id is not None
                and children[endpoint.instance_id]
                .contract_ports[endpoint.port_name]
                .direction
                is PortDirection.OUTPUT
            ]
            sinks = [
                endpoint.instance_id
                for endpoint in net.endpoints
                if endpoint.instance_id is not None
                and children[endpoint.instance_id]
                .contract_ports[endpoint.port_name]
                .direction
                is PortDirection.INPUT
            ]
            for driver in drivers:
                for sink in sinks:
                    if driver == sink:
                        continue
                    predecessors[sink].add(driver)
                    successors[driver].add(sink)

        remaining = {
            instance_id: len(dependencies)
            for instance_id, dependencies in predecessors.items()
        }
        queue = sorted(
            instance_id for instance_id, count in remaining.items() if count == 0
        )
        longest = {
            instance_id: children[instance_id].design.latency_ticks
            for instance_id in children
        }
        visited = 0
        while queue:
            current = queue.pop(0)
            visited += 1
            for successor in sorted(successors[current]):
                longest[successor] = max(
                    longest[successor],
                    longest[current] + children[successor].design.latency_ticks,
                )
                remaining[successor] -= 1
                if remaining[successor] == 0:
                    queue.append(successor)
                    queue.sort()

        if visited != len(children):
            return max(
                (child.design.latency_ticks for child in children.values()),
                default=0,
            )
        return max(longest.values(), default=0)
