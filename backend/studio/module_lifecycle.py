"""Conservative, non-destructive upgrades for installed declarative modules."""

from __future__ import annotations

from typing import Any

from core.blueprint import Blueprint, BlueprintModule
from core.module_registry import ModuleManifest, ModuleRegistry, ModuleRegistryError
from core.validation import errors, is_publishable, validate


class ModuleUpgradeError(ValueError):
    """An upgrade would overwrite edits, break dependencies, or remove schema."""


def prepare_module_upgrade(
    blueprint: Blueprint,
    registry: ModuleRegistry,
    module_id: str,
    target_version: str,
) -> tuple[Blueprint, dict[str, Any]]:
    """Build an additive candidate and an inspectable change summary without saving it."""
    pins = {pin.id: pin for pin in blueprint.modules}
    current_pin = pins.get(module_id)
    if current_pin is None:
        raise ModuleUpgradeError(f"Moduł {module_id} nie jest przypięty do projektu.")
    current_manifest = registry.get(module_id, current_pin.version)
    target_manifest = registry.get(module_id, target_version)
    if current_manifest is None:
        raise ModuleUpgradeError(
            f"Brakuje zaufanego manifestu przypiętej wersji {module_id}@{current_pin.version}."
        )
    if target_manifest is None:
        raise ModuleUpgradeError(f"Nie znaleziono wersji docelowej {module_id}@{target_version}.")
    if not registry.is_newer_version(target_version, current_pin.version):
        raise ModuleUpgradeError("Aktualizacja wymaga nowszej wersji modułu.")
    if registry.fingerprint(current_manifest) != current_pin.manifest_sha256:
        raise ModuleUpgradeError(
            "Manifest przypiętej wersji różni się od zapisanej wersji. "
            "Aktualizacja została zablokowana."
        )
    incompatibility = registry.compatibility_error(target_manifest)
    if incompatibility:
        raise ModuleUpgradeError(incompatibility)

    try:
        current_plan = registry.dependency_plan(module_id, current_pin.version)
        target_plan = registry.dependency_plan(module_id, target_version)
        current_dependencies = {
            item.id: item.version for item in current_plan if item.id != module_id
        }
        target_dependencies = {
            item.id: item.version for item in target_plan if item.id != module_id
        }
    except ModuleRegistryError as error:
        raise ModuleUpgradeError(str(error)) from error
    if current_dependencies != target_dependencies:
        raise ModuleUpgradeError(
            "Aktualizacja zmienia dokładne wersje zależności. "
            "Najpierw przygotuj osobną aktualizację grafu modułów."
        )

    for dependency in target_plan:
        if dependency.id == module_id:
            continue
        dependency_pin = pins.get(dependency.id)
        if (
            dependency_pin is None
            or dependency_pin.version != dependency.version
            or dependency_pin.manifest_sha256 != registry.fingerprint(dependency)
        ):
            raise ModuleUpgradeError(
                f"Zależność {dependency.id}@{dependency.version} nie jest przypięta w projekcie."
            )

    for other_pin in blueprint.modules:
        if other_pin.id == module_id:
            continue
        try:
            other_plan = registry.dependency_plan(other_pin.id, other_pin.version)
        except ModuleRegistryError as error:
            raise ModuleUpgradeError(str(error)) from error
        if any(item.id == module_id and item.version == current_pin.version for item in other_plan):
            raise ModuleUpgradeError(
                f"Moduł {other_pin.id}@{other_pin.version} zależy od starej wersji {module_id}."
            )

    try:
        registry.validate_configuration(target_manifest, current_pin.configuration)
    except ModuleRegistryError as error:
        raise ModuleUpgradeError(
            "Konfiguracja przypiętego modułu nie jest zgodna z wersją docelową; "
            "niczego nie zmieniono."
        ) from error

    _require_exact_contributions(blueprint, current_manifest, target_manifest)
    candidate = _apply_additive_upgrade(
        blueprint, current_pin, current_manifest, target_manifest, registry
    )
    problems = errors(validate(candidate))
    if not is_publishable(problems):
        issue = problems[0]
        raise ModuleUpgradeError(
            f"Blueprint po aktualizacji nie przechodzi walidacji ({issue.where}): {issue.message}"
        )
    return candidate, _change_summary(current_manifest, target_manifest)


def _require_exact_contributions(
    blueprint: Blueprint,
    old: ModuleManifest,
    target: ModuleManifest,
) -> None:
    categories = (
        (
            "entities",
            blueprint.entities,
            old.exports.entities,
            target.exports.entities,
            lambda item: item.name,
        ),
        ("pages", blueprint.pages, old.exports.pages, target.exports.pages, lambda item: item.id),
        ("roles", blueprint.roles, old.exports.roles, target.exports.roles, lambda item: item.name),
        (
            "workflows",
            blueprint.workflows,
            old.exports.workflows,
            target.exports.workflows,
            lambda item: item.id,
        ),
    )
    for label, current_values, old_values, target_values, identify in categories:
        current_by_id = {identify(item): item for item in current_values}
        old_by_id = {identify(item): item for item in old_values}
        target_by_id = {identify(item): item for item in target_values}
        for item_id, old_item in old_by_id.items():
            current_item = current_by_id.get(item_id)
            if current_item != old_item:
                raise ModuleUpgradeError(
                    f"Wkład modułu {label} „{item_id}” został zmieniony albo usunięty w Builderze. "
                    "Zapisz lub ręcznie rozwiąż te zmiany przed aktualizacją."
                )
            if item_id not in target_by_id:
                raise ModuleUpgradeError(
                    f"Wersja docelowa usuwa {label} „{item_id}”. "
                    "Usuwanie wkładu modułu jest zablokowane."
                )

        for item_id in target_by_id.keys() - old_by_id.keys():
            if item_id in current_by_id:
                raise ModuleUpgradeError(
                    f"Nowy wkład modułu {label} „{item_id}” koliduje z elementem projektu."
                )

    old_entities = {item.name: item for item in old.exports.entities}
    target_entities = {item.name: item for item in target.exports.entities}
    for entity_name, old_entity in old_entities.items():
        new_entity = target_entities[entity_name]
        old_fields = {field.name: field for field in old_entity.fields}
        new_fields = {field.name: field for field in new_entity.fields}
        for field_name, old_field in old_fields.items():
            new_field = new_fields.get(field_name)
            if new_field is None:
                raise ModuleUpgradeError(
                    f"Aktualizacja usuwa pole {entity_name}.{field_name}; "
                    "operacja schematu jest zablokowana."
                )
            old_shape = old_field.model_dump(mode="json")
            new_shape = new_field.model_dump(mode="json")
            old_shape.pop("label", None)
            new_shape.pop("label", None)
            if old_shape != new_shape:
                raise ModuleUpgradeError(
                    f"Aktualizacja zmienia ograniczenia pola {entity_name}.{field_name}; "
                    "wymaga to oddzielnej migracji schematu."
                )
        for field_name, new_field in new_fields.items():
            if field_name not in old_fields and new_field.required:
                raise ModuleUpgradeError(
                    f"Nowe pole {entity_name}.{field_name} musi być opcjonalne "
                    "w bezpiecznej aktualizacji."
                )

    # Keep role permissions and workflows fixed until dedicated review tools exist.
    old_roles = {item.name: item for item in old.exports.roles}
    target_roles = {item.name: item for item in target.exports.roles}
    for role_name, old_role in old_roles.items():
        if target_roles[role_name] != old_role:
            raise ModuleUpgradeError(
                f"Aktualizacja zmienia uprawnienia roli „{role_name}”; "
                "wymaga to osobnego przeglądu RBAC."
            )
    old_workflows = {item.id: item for item in old.exports.workflows}
    target_workflows = {item.id: item for item in target.exports.workflows}
    for workflow_id, old_workflow in old_workflows.items():
        if target_workflows[workflow_id] != old_workflow:
            raise ModuleUpgradeError(
                f"Aktualizacja zmienia workflow „{workflow_id}”; "
                "wymaga to osobnego przeglądu automatyzacji."
            )


def _apply_additive_upgrade(
    blueprint: Blueprint,
    current_pin: BlueprintModule,
    old: ModuleManifest,
    target: ModuleManifest,
    registry: ModuleRegistry,
) -> Blueprint:
    document = blueprint.model_dump(mode="json")
    categories = (
        (
            "entities",
            blueprint.entities,
            old.exports.entities,
            target.exports.entities,
            lambda item: item.name,
        ),
        ("pages", blueprint.pages, old.exports.pages, target.exports.pages, lambda item: item.id),
        ("roles", blueprint.roles, old.exports.roles, target.exports.roles, lambda item: item.name),
        (
            "workflows",
            blueprint.workflows,
            old.exports.workflows,
            target.exports.workflows,
            lambda item: item.id,
        ),
    )
    for key, current_values, old_values, target_values, identify in categories:
        target_by_id = {identify(item): item for item in target_values}
        current_ids = {identify(item) for item in current_values}
        for item in old_values:
            item_id = identify(item)
            index = next(
                i for i, current in enumerate(current_values) if identify(current) == item_id
            )
            document[key][index] = target_by_id[item_id].model_dump(mode="json")
        for item in target_values:
            if identify(item) not in current_ids:
                document[key].append(item.model_dump(mode="json"))

    for index, pin in enumerate(blueprint.modules):
        if pin.id == current_pin.id:
            document["modules"][index]["version"] = target.version
            document["modules"][index]["manifest_sha256"] = registry.fingerprint(target)
            document["modules"][index]["contributions"] = (
                target.blueprint_contributions().model_dump(mode="json")
            )
            break
    return Blueprint.model_validate(document)


def _change_summary(old: ModuleManifest, target: ModuleManifest) -> dict[str, Any]:
    old_entities = {item.name: item for item in old.exports.entities}
    new_entities = {item.name: item for item in target.exports.entities}
    entity_updates = []
    for name in old_entities.keys() & new_entities.keys():
        old_entity = old_entities[name]
        new_entity = new_entities[name]
        old_fields = {field.name: field for field in old_entity.fields}
        new_fields = {field.name: field for field in new_entity.fields}
        added_fields = sorted(new_fields.keys() - old_fields.keys())
        if old_entity != new_entity:
            entity_updates.append({"name": name, "added_fields": added_fields})
    old_pages = {item.id: item for item in old.exports.pages}
    new_pages = {item.id: item for item in target.exports.pages}
    updated_pages = sorted(
        page_id
        for page_id in old_pages.keys() & new_pages.keys()
        if old_pages[page_id] != new_pages[page_id]
    )
    return {
        "module_id": old.id,
        "from_version": old.version,
        "to_version": target.version,
        "added": {
            "entities": sorted(new_entities.keys() - old_entities.keys()),
            "pages": sorted(
                {item.id for item in target.exports.pages} - {item.id for item in old.exports.pages}
            ),
            "roles": sorted(
                {item.name for item in target.exports.roles}
                - {item.name for item in old.exports.roles}
            ),
            "workflows": sorted(
                {item.id for item in target.exports.workflows}
                - {item.id for item in old.exports.workflows}
            ),
        },
        "updated": {
            "entities": sorted(entity_updates, key=lambda item: item["name"]),
            "pages": updated_pages,
        },
        "removed": {"entities": [], "pages": [], "roles": [], "workflows": []},
        "destructive_schema_changes": False,
        "requires_confirmation": True,
    }
