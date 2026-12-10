"""Conservative, non-destructive upgrades for installed declarative modules."""

from __future__ import annotations

from typing import Any

from core.blueprint import Blueprint, BlueprintModule
from core.module_registry import ModuleManifest, ModuleRegistry, ModuleRegistryError
from core.validation import errors, is_publishable, validate
from runtime.modules import active_runtime_blueprint


class ModuleUpgradeError(ValueError):
    """An upgrade would overwrite edits, break dependencies, or remove schema."""


class ModuleActivationError(ValueError):
    """A module cannot be enabled or disabled without breaking the application."""


class ModuleDetachError(ValueError):
    """A module cannot be detached without orphaning an installed dependency."""


class ModuleConfigurationError(ValueError):
    """A module setting cannot be applied without overwriting an unreviewed edit."""


def _find_component_nodes(root: dict[str, Any], component_id: str) -> list[dict[str, Any]]:
    found = [root] if root.get("id") == component_id else []
    for child in root.get("children", []):
        if isinstance(child, dict):
            found.extend(_find_component_nodes(child, component_id))
    return found


def prepare_module_configuration(
    blueprint: Blueprint,
    registry: ModuleRegistry,
    module_id: str,
    configuration: dict[str, object],
) -> tuple[Blueprint, dict[str, Any]]:
    """Apply validated settings only to trusted, manifest-declared component properties."""
    pin_index = next(
        (index for index, pin in enumerate(blueprint.modules) if pin.id == module_id),
        None,
    )
    if pin_index is None:
        raise ModuleConfigurationError(f"Moduł {module_id} nie jest przypięty do projektu.")
    pin = blueprint.modules[pin_index]
    manifest = registry.get(pin.id, pin.version)
    if manifest is None or registry.fingerprint(manifest) != pin.manifest_sha256:
        raise ModuleConfigurationError("Nie można zweryfikować dokładnego manifestu modułu.")
    registry.validate_configuration(manifest, configuration)
    normalized = {
        name: configuration.get(name, field.default)
        for name, field in manifest.configuration.items()
        if name in configuration or field.default is not None
    }
    if normalized == pin.configuration:
        return blueprint, {"module_id": module_id, "changed": False, "properties": []}

    old_exports = manifest.configured_exports(pin.configuration)
    new_exports = manifest.configured_exports(normalized)
    old_pages = {page.id: page.model_dump(mode="json") for page in old_exports.pages}
    new_pages = {page.id: page.model_dump(mode="json") for page in new_exports.pages}
    document = blueprint.model_dump(mode="json")
    current_pages = {page["id"]: page for page in document["pages"]}
    changed_properties: list[dict[str, str]] = []

    for config_name, binding in manifest.configuration_bindings.items():
        old_page = old_pages[binding.page_id]
        new_page = new_pages[binding.page_id]
        old_nodes = _find_component_nodes(old_page["root"], binding.component_id)
        new_nodes = _find_component_nodes(new_page["root"], binding.component_id)
        current_page = current_pages.get(binding.page_id)
        current_nodes = (
            _find_component_nodes(current_page["root"], binding.component_id)
            if current_page is not None
            else []
        )
        if len(old_nodes) != 1 or len(new_nodes) != 1 or len(current_nodes) != 1:
            raise ModuleConfigurationError(
                f"Nie można jednoznacznie znaleźć celu konfiguracji {config_name!r}."
            )
        old_props = old_nodes[0].get("props", {})
        new_props = new_nodes[0].get("props", {})
        current_props = current_nodes[0].get("props", {})
        if any(
            not isinstance(props, dict) for props in (old_props, new_props, current_props)
        ):
            raise ModuleConfigurationError(
                "Właściwości celu konfiguracji nie są poprawnym obiektem."
            )
        if current_props.get(binding.prop) != old_props.get(binding.prop):
            raise ModuleConfigurationError(
                f"Właściwość {binding.page_id}.{binding.component_id}.{binding.prop} "
                "została zmieniona ręcznie. Zapisz lub rozwiąż ją przed konfiguracją."
            )
        current_nodes[0].setdefault("props", {})[binding.prop] = new_props.get(binding.prop)
        changed_properties.append(
            {"page_id": binding.page_id, "component_id": binding.component_id, "prop": binding.prop}
        )

    document["modules"][pin_index]["configuration"] = normalized
    try:
        candidate = Blueprint.model_validate(document)
    except (TypeError, ValueError) as error:
        raise ModuleConfigurationError(str(error)) from error
    problems = errors(validate(candidate))
    if problems:
        issue = problems[0]
        raise ModuleConfigurationError(
            f"Blueprint po zmianie konfiguracji jest nieprawidłowy ({issue.where}): {issue.message}"
        )
    return candidate, {
        "module_id": module_id,
        "changed": True,
        "properties": changed_properties,
    }


def prepare_module_detach(
    blueprint: Blueprint,
    registry: ModuleRegistry,
    module_id: str,
) -> tuple[Blueprint, dict[str, Any]]:
    """Remove a registry pin while retaining all Blueprint contributions and data."""
    pin_index = next(
        (index for index, pin in enumerate(blueprint.modules) if pin.id == module_id),
        None,
    )
    if pin_index is None:
        raise ModuleDetachError(f"Moduł {module_id} nie jest przypięty do projektu.")
    pin = blueprint.modules[pin_index]
    if not pin.enabled:
        raise ModuleDetachError(
            "Najpierw włącz moduł. Odłączenie nie może po cichu przywrócić ukrytych stron "
            "ani funkcji Runtime."
        )

    manifest = registry.get(pin.id, pin.version)
    if manifest is None or registry.fingerprint(manifest) != pin.manifest_sha256:
        raise ModuleDetachError(
            "Brakuje dokładnego zaufanego manifestu; odłączenie jest zablokowane."
        )

    for other_pin in blueprint.modules:
        if other_pin.id == module_id:
            continue
        other_manifest = registry.get(other_pin.id, other_pin.version)
        if (
            other_manifest is None
            or registry.fingerprint(other_manifest) != other_pin.manifest_sha256
        ):
            raise ModuleDetachError(
                f"Nie można zweryfikować modułu {other_pin.id}; odłączenie zostało zablokowane."
            )
        try:
            dependencies = registry.dependency_plan(other_pin.id, other_pin.version)
        except ModuleRegistryError as error:
            raise ModuleDetachError(str(error)) from error
        if any(item.id == module_id and item.version == pin.version for item in dependencies):
            raise ModuleDetachError(
                f"Moduł {other_pin.id} zależy od {module_id}; najpierw zmień zależność."
            )

    document = blueprint.model_dump(mode="json")
    del document["modules"][pin_index]
    try:
        candidate = Blueprint.model_validate(document)
    except (ValueError, TypeError) as error:
        raise ModuleDetachError(str(error)) from error
    problems = errors(validate(candidate))
    if problems:
        issue = problems[0]
        raise ModuleDetachError(
            "Blueprint po odłączeniu nie przechodzi walidacji "
            f"({issue.where}): {issue.message}"
        )

    ownership_known = pin.contributions is not None
    contributions = (
        pin.contributions.model_dump(mode="json") if pin.contributions is not None else None
    )
    return candidate, {
        "module_id": module_id,
        "version": pin.version,
        "changed": True,
        "retained_contributions": contributions,
        "retained_entities": contributions["entities"] if contributions is not None else [],
        "ownership_known": ownership_known,
        "data_preserved": True,
        "requires_confirmation": True,
    }


def prepare_module_activation(
    blueprint: Blueprint,
    registry: ModuleRegistry,
    module_id: str,
    enabled: bool,
) -> tuple[Blueprint, dict[str, Any]]:
    """Prepare a reversible Runtime visibility change while retaining saved schema/data."""
    pin_index = next(
        (index for index, pin in enumerate(blueprint.modules) if pin.id == module_id),
        None,
    )
    if pin_index is None:
        raise ModuleActivationError(f"Moduł {module_id} nie jest przypięty do projektu.")
    pin = blueprint.modules[pin_index]
    # Verify pin identity before any decision, including a no-op: a tampered pin must
    # never be reported as safe merely because its enabled flag already matches.
    if pin.contributions is None:
        raise ModuleActivationError(
            "Nie można zmienić stanu starszego modułu bez zaufanego spisu jego wkładów. "
            "Nie wywnioskujemy ownership z nazw."
        )

    manifest = registry.get(pin.id, pin.version)
    if manifest is None or registry.fingerprint(manifest) != pin.manifest_sha256:
        raise ModuleActivationError(
            "Brakuje dokładnego zaufanego manifestu modułu; zmiana stanu jest zablokowana."
        )
    if pin.contributions != manifest.blueprint_contributions():
        raise ModuleActivationError(
            "Spis wkładów modułu nie odpowiada zaufanemu manifestowi; "
            "zmiana stanu jest zablokowana."
        )

    if pin.enabled == enabled:
        return blueprint, {
            "module_id": module_id,
            "enabled": enabled,
            "changed": False,
            "contributions": pin.contributions.model_dump(mode="json"),
            "retained_entities": [],
            "data_preserved": True,
            "requires_confirmation": False,
        }

    if enabled:
        try:
            dependency_plan = registry.dependency_plan(module_id, pin.version)
        except ModuleRegistryError as error:
            raise ModuleActivationError(str(error)) from error
        installed = {item.id: item for item in blueprint.modules}
        for dependency in dependency_plan:
            if dependency.id == module_id:
                continue
            dependency_pin = installed.get(dependency.id)
            if (
                dependency_pin is None
                or not dependency_pin.enabled
                or dependency_pin.version != dependency.version
                or dependency_pin.manifest_sha256 != registry.fingerprint(dependency)
            ):
                raise ModuleActivationError(
                    f"Zależność {dependency.id}@{dependency.version} musi być aktywna "
                    "w dokładnie tej wersji przed włączeniem modułu."
                )
    else:
        # Fail closed if any active pin cannot be inspected: its manifest may depend on
        # the module being disabled, so the relationship cannot safely be ruled out.
        for other_pin in blueprint.modules:
            if other_pin.id == module_id or not other_pin.enabled:
                continue
            other_manifest = registry.get(other_pin.id, other_pin.version)
            if (
                other_manifest is None
                or registry.fingerprint(other_manifest) != other_pin.manifest_sha256
            ):
                raise ModuleActivationError(
                    f"Nie można zweryfikować zależności aktywnego modułu {other_pin.id}; "
                    "dezaktywacja została zablokowana."
                )
            try:
                other_plan = registry.dependency_plan(other_pin.id, other_pin.version)
            except ModuleRegistryError as error:
                raise ModuleActivationError(str(error)) from error
            if any(item.id == module_id and item.version == pin.version for item in other_plan):
                raise ModuleActivationError(
                    f"Aktywny moduł {other_pin.id} zależy od {module_id}; "
                    "najpierw przygotuj bezpieczną zmianę zależności."
                )

    document = blueprint.model_dump(mode="json")
    document["modules"][pin_index]["enabled"] = enabled
    try:
        candidate = Blueprint.model_validate(document)
        runtime_candidate = active_runtime_blueprint(candidate)
    except (ValueError, TypeError) as error:
        raise ModuleActivationError(str(error)) from error

    problems = errors(validate(runtime_candidate))
    if problems:
        references = [
            {"where": issue.where, "message": issue.message} for issue in problems[:25]
        ]
        raise ModuleActivationError(
            "Zmiana pozostawiłaby nieprawidłowe odwołania w aktywnym Runtime: "
            + "; ".join(f"{item['where']}: {item['message']}" for item in references[:5])
        )
    if not enabled and not any(role.admin for role in runtime_candidate.roles):
        raise ModuleActivationError(
            "Dezaktywacja pozostawiłaby Runtime bez aktywnej roli administratora."
        )

    contributions = pin.contributions.model_dump(mode="json")
    return candidate, {
        "module_id": module_id,
        "enabled": enabled,
        "changed": True,
        "contributions": contributions,
        "retained_entities": contributions["entities"] if not enabled else [],
        "data_preserved": True,
        "requires_confirmation": True,
    }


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

    old_exports = current_manifest.configured_exports(current_pin.configuration)
    target_exports = target_manifest.configured_exports(current_pin.configuration)
    preserved_customizations = _require_safe_contributions(
        blueprint,
        current_pin,
        current_manifest,
        target_manifest,
        old_exports,
        target_exports,
    )
    candidate = _apply_additive_upgrade(
        blueprint,
        current_pin,
        target_manifest,
        old_exports,
        target_exports,
        registry,
        preserved_customizations,
    )
    problems = errors(validate(candidate))
    if not is_publishable(problems):
        issue = problems[0]
        raise ModuleUpgradeError(
            f"Blueprint po aktualizacji nie przechodzi walidacji ({issue.where}): {issue.message}"
        )
    return candidate, _change_summary(
        old_exports,
        target_exports,
        current_manifest,
        target_manifest,
        preserved_customizations,
    )


def _require_safe_contributions(
    blueprint: Blueprint,
    pin: BlueprintModule,
    old: ModuleManifest,
    target: ModuleManifest,
    old_exports: Any,
    target_exports: Any,
) -> dict[str, Any]:
    """Reject ambiguous/destructive upgrades and report customizations that will survive."""
    if pin.contributions is None or pin.contributions != old.blueprint_contributions():
        raise ModuleUpgradeError(
            "Nie można zweryfikować własności wkładów przypiętej wersji. "
            "Najpierw odtwórz zaufany spis wkładów; aktualizacja jest zablokowana."
        )

    preserved: dict[str, Any] = {"entities": [], "pages": []}
    current_by_kind = {
        "entities": blueprint.entities,
        "pages": blueprint.pages,
        "roles": blueprint.roles,
        "workflows": blueprint.workflows,
    }
    exports_by_kind = {
        "entities": (old_exports.entities, target_exports.entities, lambda item: item.name),
        "pages": (old_exports.pages, target_exports.pages, lambda item: item.id),
        "roles": (old_exports.roles, target_exports.roles, lambda item: item.name),
        "workflows": (old_exports.workflows, target_exports.workflows, lambda item: item.id),
    }
    for label, current_values in current_by_kind.items():
        old_values, target_values, identify = exports_by_kind[label]
        current_by_id = {identify(item): item for item in current_values}
        old_by_id = {identify(item): item for item in old_values}
        target_by_id = {identify(item): item for item in target_values}
        for item_id, old_item in old_by_id.items():
            current_item = current_by_id.get(item_id)
            if current_item is None:
                raise ModuleUpgradeError(
                    f"Wkład modułu {label} „{item_id}” został usunięty w Builderze. "
                    "Odtwórz go przed aktualizacją."
                )
            if item_id not in target_by_id:
                raise ModuleUpgradeError(
                    f"Wersja docelowa usuwa {label} „{item_id}”. "
                    "Usuwanie wkładu modułu jest zablokowane."
                )
            if label == "pages" and current_item != old_item:
                preserved["pages"].append(item_id)
            elif label in {"roles", "workflows"} and current_item != old_item:
                raise ModuleUpgradeError(
                    f"Wkład modułu {label} „{item_id}” został zmieniony w Builderze. "
                    "Zmiany ról i workflow wymagają osobnego przeglądu przed aktualizacją."
                )

        for item_id in target_by_id.keys() - old_by_id.keys():
            if item_id in current_by_id:
                raise ModuleUpgradeError(
                    f"Nowy wkład modułu {label} „{item_id}” koliduje z elementem projektu."
                )

    old_entities = {item.name: item for item in old_exports.entities}
    target_entities = {item.name: item for item in target_exports.entities}
    current_entities = {item.name: item for item in blueprint.entities}
    for entity_name, old_entity in old_entities.items():
        target_entity = target_entities[entity_name]
        current_entity = current_entities[entity_name]
        old_fields = {field.name: field for field in old_entity.fields}
        target_fields = {field.name: field for field in target_entity.fields}
        current_fields = {field.name: field for field in current_entity.fields}

        for field_name, old_field in old_fields.items():
            target_field = target_fields.get(field_name)
            if target_field is None:
                raise ModuleUpgradeError(
                    f"Aktualizacja usuwa pole {entity_name}.{field_name}; "
                    "operacja schematu jest zablokowana."
                )
            old_shape = old_field.model_dump(mode="json")
            target_shape = target_field.model_dump(mode="json")
            old_shape.pop("label", None)
            target_shape.pop("label", None)
            if old_shape != target_shape:
                raise ModuleUpgradeError(
                    f"Aktualizacja zmienia ograniczenia pola {entity_name}.{field_name}; "
                    "wymaga to oddzielnej migracji schematu."
                )

            current_field = current_fields.get(field_name)
            if current_field is None:
                raise ModuleUpgradeError(
                    f"Wkład modułu pola {entity_name}.{field_name} został usunięty w Builderze. "
                    "Odtwórz go przed aktualizacją."
                )
            current_shape = current_field.model_dump(mode="json")
            old_shape = old_field.model_dump(mode="json")
            current_shape.pop("label", None)
            old_shape.pop("label", None)
            if current_shape != old_shape:
                raise ModuleUpgradeError(
                    f"Ograniczenia pola {entity_name}.{field_name} zostały zmienione w Builderze; "
                    "wymagają osobnej migracji schematu."
                )

        for field_name, target_field in target_fields.items():
            if field_name not in old_fields and target_field.required:
                raise ModuleUpgradeError(
                    f"Nowe pole {entity_name}.{field_name} musi być opcjonalne "
                    "w bezpiecznej aktualizacji."
                )
            if field_name not in old_fields and field_name in current_fields:
                raise ModuleUpgradeError(
                    f"Nowe pole modułu {entity_name}.{field_name} koliduje z polem projektu."
                )

        custom_fields = sorted(current_fields.keys() - old_fields.keys())
        customized_field_labels = sorted(
            field_name
            for field_name, old_field in old_fields.items()
            if current_fields[field_name].label != old_field.label
        )
        customized_properties = [
            property_name
            for property_name in ("label", "label_plural", "display_field")
            if getattr(current_entity, property_name) != getattr(old_entity, property_name)
        ]
        old_order = [field.name for field in old_entity.fields]
        current_module_order = [name for name in current_fields if name in old_fields]
        field_order_preserved = current_module_order != old_order
        if (
            custom_fields
            or customized_field_labels
            or customized_properties
            or field_order_preserved
        ):
            preserved["entities"].append(
                {
                    "name": entity_name,
                    "custom_fields": custom_fields,
                    "customized_field_labels": customized_field_labels,
                    "customized_properties": customized_properties,
                    "field_order_preserved": field_order_preserved,
                }
            )

    # Keep role permissions and workflows fixed until dedicated review tools exist.
    old_roles = {item.name: item for item in old_exports.roles}
    target_roles = {item.name: item for item in target_exports.roles}
    for role_name, old_role in old_roles.items():
        if target_roles[role_name] != old_role:
            raise ModuleUpgradeError(
                f"Aktualizacja zmienia uprawnienia roli „{role_name}”; "
                "wymaga to osobnego przeglądu RBAC."
            )
    old_workflows = {item.id: item for item in old_exports.workflows}
    target_workflows = {item.id: item for item in target_exports.workflows}
    for workflow_id, old_workflow in old_workflows.items():
        if target_workflows[workflow_id] != old_workflow:
            raise ModuleUpgradeError(
                f"Aktualizacja zmienia workflow „{workflow_id}”; "
                "wymaga to osobnego przeglądu automatyzacji."
            )
    return preserved


def _apply_additive_upgrade(
    blueprint: Blueprint,
    current_pin: BlueprintModule,
    target: ModuleManifest,
    old_exports: Any,
    target_exports: Any,
    registry: ModuleRegistry,
    preserved_customizations: dict[str, Any],
) -> Blueprint:
    document = blueprint.model_dump(mode="json")
    preserved_pages = set(preserved_customizations["pages"])
    old_entities = {item.name: item for item in old_exports.entities}
    target_entities = {item.name: item for item in target_exports.entities}
    current_entities = {item.name: item for item in blueprint.entities}
    entity_indexes = {item.name: index for index, item in enumerate(blueprint.entities)}
    for entity_name, target_entity in target_entities.items():
        old_entity = old_entities.get(entity_name)
        current_entity = current_entities.get(entity_name)
        if old_entity is None or current_entity is None:
            document["entities"].append(target_entity.model_dump(mode="json"))
            continue

        merged_entity = target_entity.model_dump(mode="json")
        for property_name in ("label", "label_plural", "display_field"):
            if getattr(current_entity, property_name) != getattr(old_entity, property_name):
                merged_entity[property_name] = getattr(current_entity, property_name)

        old_fields = {field.name: field for field in old_entity.fields}
        target_fields = {field.name: field for field in target_entity.fields}
        current_fields = {field.name: field for field in current_entity.fields}
        merged_fields: list[dict[str, Any]] = []
        for current_field in current_entity.fields:
            target_field = target_fields.get(current_field.name)
            if target_field is None:
                merged_fields.append(current_field.model_dump(mode="json"))
                continue
            field_document = target_field.model_dump(mode="json")
            old_field = old_fields.get(current_field.name)
            if old_field is not None and current_field.label != old_field.label:
                field_document["label"] = current_field.label
            merged_fields.append(field_document)
        for target_field in target_entity.fields:
            if target_field.name not in current_fields:
                merged_fields.append(target_field.model_dump(mode="json"))
        merged_entity["fields"] = merged_fields
        document["entities"][entity_indexes[entity_name]] = merged_entity

    categories = (
        ("pages", blueprint.pages, old_exports.pages, target_exports.pages, lambda item: item.id),
        ("roles", blueprint.roles, old_exports.roles, target_exports.roles, lambda item: item.name),
        (
            "workflows",
            blueprint.workflows,
            old_exports.workflows,
            target_exports.workflows,
            lambda item: item.id,
        ),
    )
    for key, current_values, old_values, target_values, identify in categories:
        target_by_id = {identify(item): item for item in target_values}
        current_ids = {identify(item) for item in current_values}
        for item in old_values:
            item_id = identify(item)
            if key == "pages" and item_id in preserved_pages:
                continue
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


def _change_summary(
    old_exports: Any,
    target_exports: Any,
    old: ModuleManifest,
    target: ModuleManifest,
    preserved_customizations: dict[str, Any],
) -> dict[str, Any]:
    old_entities = {item.name: item for item in old_exports.entities}
    new_entities = {item.name: item for item in target_exports.entities}
    entity_updates = []
    for name in old_entities.keys() & new_entities.keys():
        old_entity = old_entities[name]
        new_entity = new_entities[name]
        old_fields = {field.name: field for field in old_entity.fields}
        new_fields = {field.name: field for field in new_entity.fields}
        added_fields = sorted(new_fields.keys() - old_fields.keys())
        if old_entity != new_entity:
            entity_updates.append({"name": name, "added_fields": added_fields})
    old_pages = {item.id: item for item in old_exports.pages}
    new_pages = {item.id: item for item in target_exports.pages}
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
        "preserved_customizations": preserved_customizations,
        "removed": {"entities": [], "pages": [], "roles": [], "workflows": []},
        "destructive_schema_changes": False,
        "requires_confirmation": True,
    }
