from __future__ import annotations

from dataclasses import dataclass, field

from .domain import Capability, Model


class CatalogError(ValueError):
    pass


@dataclass
class ModelCatalog:
    models: dict[str, Model] = field(default_factory=dict)
    aliases: dict[str, str] = field(default_factory=dict)
    defaults: dict[Capability, str] = field(default_factory=dict)

    def add(self, model: Model) -> None:
        if model.id in self.models:
            raise CatalogError("model_id_in_use")
        self.models[model.id] = model

    def set_alias(self, alias: str, model_id: str) -> None:
        value = alias.strip()
        if not value or "/" in value or " " in value:
            raise CatalogError("alias_invalid")
        if model_id not in self.models:
            raise CatalogError("model_not_found")
        self.aliases[value] = model_id

    def resolve(self, identifier: str) -> Model:
        model_id = self.aliases.get(identifier.strip(), identifier.strip())
        if model_id not in self.models:
            raise CatalogError("model_not_found")
        return self.models[model_id]

    def set_default(self, capability: Capability, identifier: str) -> None:
        model = self.resolve(identifier)
        if capability not in model.capabilities:
            raise CatalogError("default_capability_mismatch")
        if not model.enabled or not model.license_reviewed or model.rollout_percent <= 0:
            raise CatalogError("default_model_not_eligible")
        self.defaults[capability] = model.id

    def default(self, capability: Capability) -> Model:
        model_id = self.defaults.get(capability)
        if not model_id:
            raise CatalogError("default_not_configured")
        return self.resolve(model_id)
