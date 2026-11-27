"""Catalog-backed circuit synthesis, composition, validation, and blueprints."""

from __future__ import annotations

from .blueprint import CircuitBlueprintArtifact, CircuitBlueprintCompiler
from .catalog import CircuitUnitCatalog, build_default_circuit_catalog
from .composition import CircuitCompositionCompiler
from .models import (
    CircuitDesignResult,
    CircuitFlattenResult,
    CircuitImplementationRef,
    CircuitResolutionLock,
    CircuitUnitDesign,
    CircuitUnitRequest,
    CircuitUnitSelector,
    CircuitValidationResult,
    CompoundCircuitDefinition,
)
from .simulator import CircuitSimulator


class CircuitSubagent:
    """Resolve a unit variant, synthesize flat IR, and validate its behavior."""

    def __init__(
        self,
        simulator: CircuitSimulator | None = None,
        blueprint_compiler: CircuitBlueprintCompiler | None = None,
        catalog: CircuitUnitCatalog | None = None,
    ) -> None:
        self._simulator = simulator or CircuitSimulator()
        self._blueprint_compiler = blueprint_compiler or CircuitBlueprintCompiler()
        self._catalog = catalog or build_default_circuit_catalog()
        self._composition_compiler = CircuitCompositionCompiler(self._catalog)

    @property
    def catalog(self) -> CircuitUnitCatalog:
        return self._catalog

    def design(self, request: CircuitUnitRequest) -> CircuitUnitDesign:
        selector = CircuitUnitSelector(
            kind=str(request.unit_kind),
            variant=request.variant,
            version=request.version,
            implementation_id=request.implementation_id,
        )
        registration = self._catalog.resolve(selector)
        parameter_names = {
            parameter.name for parameter in registration.contract.parameters
        }
        parameter_candidates = {
            "step": request.step,
            "duration_ticks": request.duration_ticks,
        }
        parameters = {
            name: value
            for name, value in parameter_candidates.items()
            if name in parameter_names
        }
        signal_candidates = {
            "set": request.set_signal,
            "reset": request.reset_signal,
            "pulse": request.pulse_signal,
            "trigger": request.trigger_signal,
            "start": request.trigger_signal,
            "enable": request.enable_signal,
            "done": request.done_signal,
        }
        if request.state_signal is not None:
            signal_candidates.update(
                {
                    "q": request.state_signal,
                    "count": request.state_signal,
                    "elapsed": request.state_signal,
                }
            )
        port_names = {port.name for port in registration.contract.ports}
        signal_bindings = {
            name: signal
            for name, signal in signal_candidates.items()
            if name in port_names
        }
        materialized = self._catalog.materialize(
            selector,
            name=request.name,
            parameters=parameters,
            signal_bindings=signal_bindings,
        )
        if isinstance(materialized.design, CompoundCircuitDefinition):
            return self._composition_compiler.flatten(
                materialized.design
            ).flat_design

        lock = CircuitResolutionLock(
            catalog_revision=self._catalog.revision,
            root=CircuitImplementationRef(
                unit=registration.contract.ref,
                implementation_id=registration.implementation_id,
            ),
        )
        return materialized.design.model_copy(update={"resolution_lock": lock})

    def flatten_composition(
        self,
        definition: CompoundCircuitDefinition,
    ) -> CircuitFlattenResult:
        return self._composition_compiler.flatten(definition)

    def validate(self, design: CircuitUnitDesign) -> CircuitValidationResult:
        selector = CircuitUnitSelector(
            kind=design.unit_ref.kind if design.unit_ref else str(design.unit_kind),
            variant=design.unit_ref.variant if design.unit_ref else None,
            version=design.unit_ref.version if design.unit_ref else None,
            implementation_id=design.implementation_id,
        )
        registration = self._catalog.resolve(selector)
        return registration.validator(design, self._simulator)

    def design_and_validate(self, request: CircuitUnitRequest) -> CircuitDesignResult:
        design = self.design(request)
        return CircuitDesignResult(design=design, validation=self.validate(design))

    def design_blueprint(
        self, request: CircuitUnitRequest
    ) -> CircuitBlueprintArtifact:
        result = self.design_and_validate(request)
        if not result.validation.valid:
            raise ValueError(
                "circuit behavior validation failed: "
                + "; ".join(result.validation.messages)
            )
        return self._blueprint_compiler.compile(result.design)
