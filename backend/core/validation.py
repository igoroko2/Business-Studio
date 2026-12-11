"""Walidacja powiązań w App Blueprint.

Pydantic sprawdza kształt dokumentu. Ten moduł sprawdza, czy części
do siebie pasują — czy relacja wskazuje na istniejącą encję, czy tabela
w widoku używa pól, które naprawdę są w encji, czy rola nie odwołuje się
do strony, której nie ma.

Zasada: Builder zapisuje Blueprint tylko wtedy, gdy nie ma błędów (`error`).
Ostrzeżenia (`warning`) są pokazywane, ale nie blokują — służą do spraw
ryzykownych, nie niepoprawnych.
"""

from __future__ import annotations

import json
import math
import re
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from typing import Any, Literal
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from core.blueprint import (
    PAGE_RESERVED_PATH_PREFIXES,
    REPORT_COMPLETED_PARAMETERS,
    RESERVED_ENTITY_PREFIX,
    RESERVED_FIELD_NAMES,
    Action,
    Blueprint,
    BranchStep,
    CreateRecordStep,
    DeleteRecordStep,
    Entity,
    FieldType,
    ForEachStep,
    IntegrationCallStep,
    QueryRecordsStep,
    Scope,
    SetVariableStep,
    TryCatchStep,
    UpdateRecordStep,
    ViewNode,
    Workflow,
    WorkflowStep,
    WorkflowValueReference,
)
from core.components import ComponentCatalog, load_catalog
from core.regex_safety import has_exponential_backtracking
from core.tags import normalize_tags

_REPEAT_OPS = {"MAX_REPEAT", "MIN_REPEAT", "POSSESSIVE_REPEAT"}
GLOBAL_SELECT_FILTER_MAX_OPTIONS = 100
GLOBAL_SELECT_FILTER_MAX_OPTION_LENGTH = 1000


def _iter_view_nodes(root: ViewNode):
    yield root
    for child in root.children:
        yield from _iter_view_nodes(child)


def has_nested_quantifier(pattern: str) -> bool:
    """Wykrywa powtórzenie wewnątrz powtórzenia (np. (a+)+), typowe źródło ReDoS."""
    try:
        from re import _parser as sre_parse  # Python 3.11+

        parsed = sre_parse.parse(pattern)
    except Exception:  # niepoprawne wyrażenia zgłasza osobna reguła
        return False

    def walk(items: Any, in_repeat: bool) -> bool:
        for op, av in items:
            name = getattr(op, "name", str(op))
            if name in _REPEAT_OPS:
                _low, high, child = av
                repeats = high > 1
                if repeats and in_repeat:
                    return True
                if walk(child, in_repeat or repeats):
                    return True
            elif name == "SUBPATTERN":
                if walk(av[-1], in_repeat):
                    return True
            elif name == "BRANCH":
                if any(walk(branch, in_repeat) for branch in av[1]):
                    return True
            elif name in {"ASSERT", "ASSERT_NOT"}:
                if walk(av[1], in_repeat):
                    return True
            elif name == "ATOMIC_GROUP":
                if walk(av, in_repeat):
                    return True
        return False

    return walk(parsed, False)


def _guaranteed_workflow_variables(steps: list[WorkflowStep]) -> set[str]:
    """Return variables assigned on every path after this sequence completes."""
    guaranteed: set[str] = set()
    for step in steps:
        if isinstance(step, SetVariableStep):
            guaranteed.add(step.name)
        elif isinstance(step, QueryRecordsStep):
            guaranteed.add(step.variable)
        elif isinstance(step, IntegrationCallStep) and step.result_variable:
            guaranteed.add(step.result_variable)
        elif isinstance(step, BranchStep):
            guaranteed.update(
                _guaranteed_workflow_variables(step.then_steps)
                & _guaranteed_workflow_variables(step.else_steps)
            )
        elif isinstance(step, TryCatchStep):
            guaranteed.update(
                _guaranteed_workflow_variables(step.try_steps)
                & _guaranteed_workflow_variables(step.catch_steps)
            )
        # A loop may run zero times, so variables assigned inside it are not guaranteed.
    return guaranteed


def _workflow_non_scalar_variables(
    steps: list[WorkflowStep], *, inside_loop: bool = False
) -> set[str]:
    """Return outputs known to be collections/unknown integration data or loop-local."""
    non_scalar: set[str] = set()
    for step in steps:
        if isinstance(step, QueryRecordsStep):
            non_scalar.add(step.variable)
        elif isinstance(step, IntegrationCallStep) and step.result_variable:
            non_scalar.add(step.result_variable)
        elif isinstance(step, SetVariableStep):
            if inside_loop or (
                isinstance(step.value, WorkflowValueReference)
                and step.value.ref.startswith("variables.")
                and step.value.ref.split(".", 2)[1] in non_scalar
            ):
                non_scalar.add(step.name)
        elif isinstance(step, ForEachStep):
            non_scalar.add(step.item_variable)
            non_scalar.update(_workflow_non_scalar_variables(step.steps, inside_loop=True))
        elif isinstance(step, BranchStep):
            non_scalar.update(
                _workflow_non_scalar_variables(step.then_steps, inside_loop=inside_loop)
            )
            non_scalar.update(
                _workflow_non_scalar_variables(step.else_steps, inside_loop=inside_loop)
            )
        elif isinstance(step, TryCatchStep):
            non_scalar.update(
                _workflow_non_scalar_variables(step.try_steps, inside_loop=inside_loop)
            )
            non_scalar.update(
                _workflow_non_scalar_variables(step.catch_steps, inside_loop=inside_loop)
            )
    return non_scalar


def _workflow_query_record_entities(steps: list[WorkflowStep]) -> dict[str, set[str]]:
    """Map variables assigned directly from query_records to their possible entities."""
    sources: dict[str, set[str]] = {}
    for step in steps:
        if isinstance(step, QueryRecordsStep):
            sources.setdefault(step.variable, set()).add(step.entity)
        elif isinstance(step, IntegrationCallStep) and step.result_variable:
            sources.setdefault(step.result_variable, set()).add("")
        elif isinstance(step, SetVariableStep):
            # A reassignment could replace a collection with an arbitrary scalar or object.
            sources.setdefault(step.name, set()).add("")
        elif isinstance(step, ForEachStep):
            sources.setdefault(step.item_variable, set()).add("")
            nested = _workflow_query_record_entities(step.steps)
            for name, entities in nested.items():
                sources.setdefault(name, set()).update(entities)
        elif isinstance(step, BranchStep):
            for branch in (step.then_steps, step.else_steps):
                for name, entities in _workflow_query_record_entities(branch).items():
                    sources.setdefault(name, set()).update(entities)
        elif isinstance(step, TryCatchStep):
            for branch in (step.try_steps, step.catch_steps):
                for name, entities in _workflow_query_record_entities(branch).items():
                    sources.setdefault(name, set()).update(entities)
    return sources


Severity = Literal["error", "warning"]

# Agregaty, które wymagają pola liczbowego ("count" działa bez pola).
NUMERIC_AGGREGATES = frozenset({"sum", "avg", "min", "max"})
NUMERIC_FIELD_TYPES = frozenset({FieldType.INTEGER, FieldType.DECIMAL})
REPORT_TEXT_FILTER_TYPES = frozenset(
    {FieldType.TEXT, FieldType.LONG_TEXT, FieldType.EMAIL, FieldType.PHONE}
)
MAX_REPORT_FILTERS = 12
INDEXABLE_FIELD_TYPES = frozenset(
    {
        FieldType.TEXT,
        FieldType.INTEGER,
        FieldType.DECIMAL,
        FieldType.BOOLEAN,
        FieldType.DATE,
        FieldType.DATETIME,
        FieldType.EMAIL,
        FieldType.PHONE,
        FieldType.ENUM,
    }
)
STRING_FIELD_TYPES = frozenset(
    {FieldType.TEXT, FieldType.LONG_TEXT, FieldType.EMAIL, FieldType.PHONE, FieldType.ENUM}
)


@dataclass(frozen=True)
class Problem:
    """Jeden problem w Blueprincie. `where` to ścieżka do miejsca w dokumencie."""

    severity: Severity
    where: str
    message: str


class Validator:
    def __init__(
        self,
        blueprint: Blueprint,
        catalog: ComponentCatalog | None = None,
        *,
        allow_legacy_runtime_patterns: bool = False,
    ) -> None:
        self.bp = blueprint
        self.catalog = catalog if catalog is not None else load_catalog()
        self.allow_legacy_runtime_patterns = allow_legacy_runtime_patterns
        self.problems: list[Problem] = []

    # ------------------------------------------------------------- pomocnicze

    def _error(self, where: str, message: str) -> None:
        self.problems.append(Problem("error", where, message))

    def _warn(self, where: str, message: str) -> None:
        self.problems.append(Problem("warning", where, message))

    # ------------------------------------------------------------- wejście

    def validate(self) -> list[Problem]:
        if not self.bp.is_supported():
            self._error(
                "format_version",
                f"Nieobsługiwana wersja formatu: {self.bp.format_version}.",
            )
            return self.problems

        self._check_entities()
        self._check_pages()
        self._check_roles()
        self._check_workflows()
        return self.problems

    # ------------------------------------------------------------- encje

    def _check_entities(self) -> None:
        seen: set[str] = set()
        for index, entity in enumerate(self.bp.entities):
            where = f"entities[{index}]:{entity.name}"
            if entity.name in seen:
                self._error(where, f"Encja {entity.name!r} jest zdefiniowana dwa razy.")
            seen.add(entity.name)
            if entity.name.startswith(RESERVED_ENTITY_PREFIX):
                self._error(
                    where,
                    f"Nazwa encji {entity.name!r} jest zarezerwowana — prefiks "
                    f"{RESERVED_ENTITY_PREFIX!r} zajmują tabele pomocnicze Runtime.",
                )
            self._check_entity_fields(entity, where)
            self._check_display_field(entity, where)

    def _check_entity_fields(self, entity: Entity, where: str) -> None:
        seen: set[str] = set()
        for f in entity.fields:
            field_where = f"{where}.{f.name}"
            if f.name in seen:
                self._error(field_where, f"Pole {f.name!r} jest zdefiniowane dwa razy.")
            seen.add(f.name)

            if f.name in RESERVED_FIELD_NAMES:
                self._error(
                    field_where,
                    f"Nazwa {f.name!r} jest zarezerwowana — Runtime dodaje tę kolumnę sam.",
                )

            if f.type is FieldType.ENUM:
                if not f.options:
                    self._error(field_where, "Pole typu enum wymaga listy options.")
                elif len(set(f.options)) != len(f.options):
                    self._error(field_where, "Lista options zawiera powtórzone wartości.")

            if f.type is FieldType.TAGS and f.unique:
                self._error(field_where, "Pole tagów nie obsługuje ograniczenia unique.")
            if f.indexed and f.type not in INDEXABLE_FIELD_TYPES:
                self._error(
                    field_where,
                    "Indeks można włączyć dla pól tekstowych, liczbowych, dat, wartości "
                    "Tak/Nie i list wyboru. "
                    "Relacje i pola tagów nie obsługują tej opcji.",
                )
            if f.indexed and f.type in {FieldType.TEXT, FieldType.EMAIL, FieldType.PHONE}:
                if (f.max_length or 255) > 500:
                    self._error(
                        field_where,
                        "Indeksowane pole tekstowe może mieć maksymalnie 500 znaków.",
                    )
            if f.indexed and f.type is FieldType.ENUM:
                if any(len(option) > 500 for option in f.options or []):
                    self._error(
                        field_where,
                        "Wartość indeksowanego pola listy wyboru może mieć maksymalnie 500 znaków.",
                    )
            if f.type is FieldType.TAGS and f.options is not None:
                self._error(field_where, "Lista options jest dostępna tylko dla pól enum.")
            if f.type is FieldType.TAGS and f.default is not None:
                try:
                    normalize_tags(f.default, required=f.required)
                except ValueError as error:
                    self._error(field_where, f"Wartość domyślna tagów jest nieprawidłowa: {error}.")

            if f.type is FieldType.RELATION:
                if not f.target:
                    self._error(field_where, "Relacja wymaga pola target (nazwa encji).")
                elif self.bp.entity(f.target) is None:
                    self._error(
                        field_where, f"Relacja wskazuje na nieistniejącą encję {f.target!r}."
                    )
            elif f.target:
                self._error(field_where, "Pole target ma sens tylko dla relacji.")
            if f.type is FieldType.RELATION and f.required and f.on_delete.value == "set_null":
                self._error(field_where, "Wymagana relacja nie może używać on_delete=set_null.")

            if f.max_length is not None and f.type not in STRING_FIELD_TYPES:
                self._error(field_where, "max_length jest dostępne tylko dla pól tekstowych.")
            if (f.min is not None or f.max is not None) and f.type not in NUMERIC_FIELD_TYPES:
                self._error(field_where, "min i max są dostępne tylko dla pól liczbowych.")
            if f.pattern is not None:
                if f.type not in STRING_FIELD_TYPES - {FieldType.ENUM}:
                    self._error(field_where, "pattern jest dostępny tylko dla pól tekstowych.")
                else:
                    try:
                        re.compile(f.pattern)
                    except re.error:
                        self._error(
                            field_where,
                            "pattern nie jest poprawnym wyrażeniem regularnym.",
                        )
                    else:
                        if has_nested_quantifier(f.pattern):
                            message = (
                                "pattern zawiera zagnieżdżone kwantyfikatory (np. (a+)+), "
                                "które mogą zawiesić serwer (ReDoS). Uprość wyrażenie."
                            )
                            report = (
                                self._warn
                                if self.allow_legacy_runtime_patterns
                                else self._error
                            )
                            report(
                                field_where,
                                message
                                + (
                                    " Wdrożony Runtime dopuszcza je wyłącznie w trybie zgodności; "
                                    "każde dopasowanie ma limit 50 ms."
                                    if self.allow_legacy_runtime_patterns
                                    else ""
                                ),
                            )
                        elif has_exponential_backtracking(f.pattern):
                            message = (
                                "pattern jest niejednoznaczny (np. (a|aa)+, (a?a?)+ albo "
                                "\\d*\\d*\\d*) i może zawiesić serwer (ReDoS). Uprość "
                                "wyrażenie, tak aby każdy znak pasował tylko w jeden sposób."
                            )
                            report = (
                                self._warn
                                if self.allow_legacy_runtime_patterns
                                else self._error
                            )
                            report(
                                field_where,
                                message
                                + (
                                    " Wdrożony Runtime dopuszcza je wyłącznie w trybie zgodności; "
                                    "każde dopasowanie ma limit 50 ms."
                                    if self.allow_legacy_runtime_patterns
                                    else ""
                                ),
                            )

            for bound_name, bound in (("min", f.min), ("max", f.max)):
                if bound is not None and not math.isfinite(bound):
                    self._error(field_where, f"Wartość {bound_name} musi być skończona.")

            if f.min is not None and f.max is not None and f.min > f.max:
                self._error(field_where, "Wartość min jest większa niż max.")

            if f.required and f.unique and f.default is not None:
                self._warn(
                    field_where,
                    "Pole unikalne z wartością domyślną pozwoli zapisać tylko jeden rekord.",
                )

    def _check_display_field(self, entity: Entity, where: str) -> None:
        names = {f.name for f in entity.fields}
        if entity.display_field is None:
            self._warn(
                where,
                "Brak display_field — rekordy będą pokazywane jako identyfikator.",
            )
        elif entity.display_field not in names:
            self._error(
                where,
                f"display_field {entity.display_field!r} nie jest polem tej encji.",
            )
        elif (
            next(f for f in entity.fields if f.name == entity.display_field).type
            is FieldType.TAGS
        ):
            self._error(
                where,
                "display_field musi wskazywać pojedynczą wartość, a nie listę tagów.",
            )

    # ------------------------------------------------------------- strony

    def _check_pages(self) -> None:
        ids: set[str] = set()
        paths: set[str] = set()
        for index, page in enumerate(self.bp.pages):
            where = f"pages[{index}]:{page.id}"
            if page.id in ids:
                self._error(where, f"Strona o id {page.id!r} jest zdefiniowana dwa razy.")
            ids.add(page.id)
            if page.path in paths:
                self._error(where, f"Ścieżka {page.path!r} jest użyta przez inną stronę.")
            paths.add(page.path)
            if any(
                page.path == prefix or page.path.startswith(f"{prefix}/")
                for prefix in PAGE_RESERVED_PATH_PREFIXES
            ):
                self._error(
                    where,
                    f"Ścieżka {page.path!r} jest zarezerwowana przez endpointy Studio/Runtime.",
                )
            date_filter_count = sum(
                node.type == "date_filter" for node in _iter_view_nodes(page.root)
            )
            if date_filter_count > 1:
                self._error(
                    f"{where}.root",
                    "Strona może zawierać tylko jeden globalny komponent zakresu dat.",
                )
            self._check_node(page.root, f"{where}.root", seen_ids=set(), page_root=page.root)

        pages_by_id = {page.id: page for page in self.bp.pages}
        for index, page in enumerate(self.bp.pages):
            parent_id = page.menu_parent_id
            if parent_id is None:
                continue
            where = f"pages[{index}]:{page.id}"
            parent = pages_by_id.get(parent_id)
            if parent is None:
                self._error(
                    where,
                    f"Menu odwołuje się do nieistniejącej strony nadrzędnej {parent_id!r}.",
                )
            elif parent_id == page.id:
                self._error(where, "Strona nie może być własną stroną nadrzędną w menu.")
            elif not parent.in_menu:
                self._warn(
                    where,
                    "Strona nadrzędna jest ukryta w menu; jej podstrony będą pokazane "
                    "na poziomie głównym.",
                )

        reported_cycles: set[frozenset[str]] = set()
        for page in self.bp.pages:
            chain: list[str] = []
            positions: dict[str, int] = {}
            current = page
            while current.menu_parent_id:
                if current.id in positions:
                    cycle = frozenset(chain[positions[current.id] :])
                    if cycle not in reported_cycles:
                        reported_cycles.add(cycle)
                        self._error(
                            f"pages:{page.id}",
                            "Zagnieżdżenie menu zawiera cykl. Każda strona może mieć "
                            "najwyżej jednego rodzica bez cykli.",
                        )
                    break
                positions[current.id] = len(chain)
                chain.append(current.id)
                parent = pages_by_id.get(current.menu_parent_id)
                if parent is None:
                    break
                current = parent

        if self.bp.entities and not self.bp.pages:
            self._warn("pages", "Aplikacja ma encje, ale nie ma żadnej strony.")

    def _check_node(
        self,
        node: ViewNode,
        where: str,
        seen_ids: set[str],
        page_root: ViewNode,
    ) -> None:
        if node.id in seen_ids:
            self._error(where, f"Identyfikator węzła {node.id!r} powtarza się na tej stronie.")
        seen_ids.add(node.id)

        if node.component_version != 1:
            self._error(
                where,
                f"Wersja komponentu {node.type!r} ({node.component_version}) nie jest obsługiwana.",
            )

        definition = self.catalog.get(node.type)
        if definition is None:
            self._error(where, f"Nieznany komponent {node.type!r}.")
            return

        if node.children and not definition.container:
            self._error(
                where,
                f"Komponent {node.type!r} nie może zawierać innych komponentów.",
            )

        self._check_props(node, definition, where, page_root)

        for i, child in enumerate(node.children):
            self._check_node(child, f"{where}.children[{i}]:{child.id}", seen_ids, page_root)

    def _check_props(self, node: ViewNode, definition, where: str, page_root: ViewNode) -> None:
        for name in node.props:
            if name not in definition.props:
                self._error(where, f"Komponent {node.type!r} nie ma właściwości {name!r}.")

        entity: Entity | None = None
        entity_prop = node.props.get("entity")
        if "entity" in definition.props and entity_prop is not None:
            if not isinstance(entity_prop, str):
                self._error(f"{where}.entity", "Nazwa encji musi być tekstem.")
            else:
                entity = self.bp.entity(entity_prop)
                if entity is None:
                    self._error(f"{where}.entity", f"Nieistniejąca encja {entity_prop!r}.")

        if node.type == "global_select_filter" and entity is not None:
            field_name = node.props.get("field")
            field = next((item for item in entity.fields if item.name == field_name), None)
            if field is not None and field.type is FieldType.ENUM and field.options:
                if len(field.options) > GLOBAL_SELECT_FILTER_MAX_OPTIONS:
                    self._error(
                        f"{where}.field",
                        "Globalny filtr wyboru może udostępniać najwyżej "
                        f"{GLOBAL_SELECT_FILTER_MAX_OPTIONS} opcji.",
                    )
                elif any(
                    not option.strip()
                    or option != option.strip()
                    or len(option) > GLOBAL_SELECT_FILTER_MAX_OPTION_LENGTH
                    for option in field.options
                ):
                    self._error(
                        f"{where}.field",
                        "Opcje globalnego filtra muszą być niepuste, bez spacji "
                        "brzegowych i mieć najwyżej 1000 znaków.",
                    )

        for name, prop in definition.props.items():
            if name not in node.props:
                continue
            value = node.props[name]
            prop_where = f"{where}.{name}"

            if prop.type == "string" and not isinstance(value, str):
                self._error(prop_where, "Wartość musi być tekstem.")
            elif prop.type == "number" and (
                isinstance(value, bool) or not isinstance(value, int | float)
            ):
                self._error(prop_where, "Wartość musi być liczbą.")
            elif prop.type == "number" and not math.isfinite(value):
                self._error(prop_where, "Wartość musi być liczbą skończoną.")
            elif prop.type == "number" and prop.minimum is not None and value < prop.minimum:
                self._error(prop_where, f"Wartość nie może być mniejsza niż {prop.minimum}.")
            elif prop.type == "number" and prop.maximum is not None and value > prop.maximum:
                self._error(prop_where, f"Wartość nie może być większa niż {prop.maximum}.")
            elif prop.type == "boolean" and not isinstance(value, bool):
                self._error(prop_where, "Wartość musi być prawdą albo fałszem.")
            elif prop.type == "enum" and value not in prop.options:
                self._error(
                    prop_where,
                    f"Wartość {value!r} poza dozwolonymi: {', '.join(prop.options)}.",
                )
            elif prop.type in {"field", "field_list"}:
                self._check_field_reference(
                    prop.type,
                    value,
                    entity,
                    entity_prop,
                    prop_where,
                    prop.field_types,
                )
            elif prop.type == "analytics_filters":
                self._check_analytics_filters(value, node, entity, prop_where)
            elif prop.type == "workflow_defaults":
                self._check_workflow_defaults(value, node, entity, prop_where)
            elif prop.type == "workflow_bindings":
                self._check_workflow_bindings(value, node, page_root, prop_where)
            elif prop.type == "workflow":
                if not isinstance(value, str):
                    self._error(prop_where, "Identyfikator workflow musi być tekstem.")
                elif not any(
                    workflow.id == value and workflow.enabled and workflow.trigger.event == "manual"
                    for workflow in self.bp.workflows
                ):
                    self._error(prop_where, "Wskaż aktywny workflow z wyzwalaczem ręcznym.")

        self._check_component_rules(node, entity, where, page_root)

    def _check_workflow_bindings(
        self,
        value: object,
        node: ViewNode,
        page_root: ViewNode,
        where: str,
    ) -> None:
        """Validate manual workflow parameters bound to fields in forms on this page."""
        if node.type != "button":
            self._error(where, "Powiązania parametrów workflow dotyczą tylko przycisku.")
            return
        if not isinstance(value, dict):
            self._error(
                where,
                "Powiązania parametrów muszą być mapą nazw parametrów na pola formularzy.",
            )
            return
        if len(value) > 25:
            self._error(where, "Przycisk może mieć najwyżej 25 powiązań parametrów.")
            return
        if node.props.get("action") != "run_workflow":
            if value:
                self._error(where, "Powiązania wymagają akcji uruchomienia workflow.")
            return

        workflow_id = node.props.get("workflow_id")
        workflow = next(
            (item for item in self.bp.workflows if item.id == workflow_id), None
        ) if isinstance(workflow_id, str) else None
        if workflow is None or not workflow.enabled or workflow.trigger.event != "manual":
            if value:
                self._error(
                    where,
                    "Powiązania wymagają aktywnego workflow ręcznego przypisanego do przycisku.",
                )
            return
        parameters = {parameter.name: parameter for parameter in workflow.trigger.parameters}
        forms: dict[str, ViewNode] = {}

        def collect_forms(current: ViewNode) -> None:
            if current.type == "form":
                forms[current.id] = current
            for child in current.children:
                collect_forms(child)

        collect_forms(page_root)
        compatible_field_types = {
            "text": {"text", "long_text", "email", "phone", "enum"},
            "number": {"integer", "decimal"},
            "boolean": {"boolean"},
            "date": {"date"},
        }
        for parameter_name, raw_binding in value.items():
            binding_where = f"{where}.{parameter_name}"
            parameter = parameters.get(parameter_name) if isinstance(parameter_name, str) else None
            if parameter is None:
                self._error(
                    binding_where,
                    "Parametr nie jest zadeklarowany przez wybrany workflow.",
                )
                continue
            if not isinstance(raw_binding, dict) or set(raw_binding) != {"form_id", "field"}:
                self._error(binding_where, "Powiązanie wymaga tylko form_id i field.")
                continue
            form_id = raw_binding.get("form_id")
            field_name = raw_binding.get("field")
            if not isinstance(form_id, str) or not isinstance(field_name, str):
                self._error(binding_where, "Wskaż formularz i jego pole.")
                continue
            form = forms.get(form_id)
            if form is None:
                self._error(binding_where, "Źródłem musi być formularz z tej samej strony.")
                continue
            form_entity_name = form.props.get("entity")
            form_entity = (
                self.bp.entity(form_entity_name)
                if isinstance(form_entity_name, str)
                else None
            )
            selected_fields = form.props.get("fields")
            if not isinstance(selected_fields, list) or field_name not in selected_fields:
                self._error(binding_where, "Pole musi być wybrane w formularzu źródłowym.")
                continue
            field = (
                next((item for item in form_entity.fields if item.name == field_name), None)
                if form_entity
                else None
            )
            if field is None:
                self._error(binding_where, "Powiązanie wskazuje nieistniejące pole formularza.")
                continue
            allowed = compatible_field_types.get(parameter.type, set())
            if field.type.value not in allowed:
                self._error(
                    binding_where,
                    f"Pole typu {field.type.value} nie pasuje do parametru typu {parameter.type}.",
                )

    def _check_workflow_defaults(
        self,
        value: object,
        node: ViewNode,
        entity: Entity | None,
        where: str,
    ) -> None:
        """Validate form defaults against declared scalar workflow outputs."""
        if node.type != "form":
            self._error(where, "Powiązania wyników workflow dotyczą tylko formularza.")
            return
        if not isinstance(value, dict):
            self._error(where, "Wyniki workflow muszą być mapą nazw pól na powiązania.")
            return
        if len(value) > 100:
            self._error(where, "Formularz może mieć najwyżej 100 powiązań workflow.")
            return

        selected_fields = node.props.get("fields")
        if not isinstance(selected_fields, list) or any(
            not isinstance(name, str) for name in selected_fields
        ):
            self._error(where, "Najpierw wybierz prawidłowe pola formularza.")
            return
        selected = set(selected_fields)

        for field_name, raw_binding in value.items():
            binding_where = f"{where}.{field_name}"
            if not isinstance(field_name, str) or field_name not in selected:
                self._error(binding_where, "Powiązanie musi wskazywać pole wybrane w formularzu.")
                continue
            if entity is None:
                self._error(binding_where, "Powiązanie wymaga istniejącej encji formularza.")
                continue
            field = next((item for item in entity.fields if item.name == field_name), None)
            if field is None:
                self._error(binding_where, "Powiązanie wskazuje nieistniejące pole encji.")
                continue
            if not isinstance(raw_binding, dict) or set(raw_binding) != {"workflow_id", "output"}:
                self._error(binding_where, "Powiązanie wymaga tylko workflow_id i output.")
                continue
            workflow_id = raw_binding.get("workflow_id")
            output_name = raw_binding.get("output")
            if not isinstance(workflow_id, str) or not isinstance(output_name, str):
                self._error(binding_where, "Wskaż workflow i jego zadeklarowany wynik.")
                continue

            workflow = next((item for item in self.bp.workflows if item.id == workflow_id), None)
            if workflow is None or not workflow.enabled or workflow.trigger.event != "manual":
                self._error(binding_where, "Wskaż aktywny workflow ręczny.")
                continue
            output = next((item for item in workflow.outputs if item.name == output_name), None)
            if output is None:
                self._error(binding_where, "Wskaż wynik zadeklarowany przez wybrany workflow.")
                continue

            allowed_types = {
                "text": {"text"},
                "long_text": {"text"},
                "email": {"text"},
                "phone": {"text"},
                "enum": {"text"},
                "integer": {"number"},
                "decimal": {"number"},
                "boolean": {"boolean"},
                "date": {"date"},
                "datetime": {"datetime"},
                # A relation output is an ID candidate; Runtime confirms the
                # target record is readable by the active role before use.
                "relation": {"text", "number"},
            }
            expected = allowed_types.get(field.type.value, set())
            if output.value_type not in expected:
                self._error(
                    binding_where,
                    f"Wynik typu {output.value_type} nie pasuje do pola typu {field.type.value}; "
                    "obsługiwane są zgodne pola tekstowe, liczbowe, logiczne i daty/czasu.",
                )

    def _check_field_reference(
        self,
        prop_type: str,
        value: object,
        entity: Entity | None,
        entity_name: object,
        where: str,
        allowed_types: tuple[str, ...] = (),
    ) -> None:
        """Sprawdza, czy właściwość wskazuje na pole istniejące w encji."""
        names = [value] if prop_type == "field" else value
        if prop_type == "field_list" and not isinstance(value, list):
            self._error(where, "Wartość musi być listą nazw pól.")
            return

        if entity is None:
            # Encji nie ustawiono lub nie istnieje — tam już jest błąd, nie dublujemy go.
            if entity_name is None:
                self._error(where, "Najpierw wybierz encję, z której pochodzą pola.")
            return

        available = {f.name for f in entity.fields} | RESERVED_FIELD_NAMES
        for name in names:  # type: ignore[union-attr]
            if not isinstance(name, str):
                self._error(where, "Nazwa pola musi być tekstem.")
            elif name not in available:
                self._error(where, f"Encja {entity.name!r} nie ma pola {name!r}.")
            elif prop_type == "field" and allowed_types:
                target = next((field for field in entity.fields if field.name == name), None)
                system_type = {
                    "id": "integer",
                    "created_at": "datetime",
                    "updated_at": "datetime",
                    "created_by": "integer",
                }.get(name)
                field_type = target.type.value if target is not None else system_type
                if field_type not in allowed_types:
                    if set(allowed_types) == {"integer", "decimal"}:
                        self._error(
                            where,
                            f"Pole {name!r} ma typ {field_type} — potrzebne jest pole liczbowe.",
                        )
                    else:
                        allowed = ", ".join(allowed_types)
                        self._error(where, f"Pole {name!r} musi mieć jeden z typów: {allowed}.")

    def _check_component_rules(
        self, node: ViewNode, entity: Entity | None, where: str, page_root: ViewNode
    ) -> None:
        """Reguły zależne od konkretnego komponentu."""
        if node.type in {"table", "form", "chart"} and "entity" not in node.props:
            self._error(where, f"Komponent {node.type!r} wymaga wskazania encji.")

        uses_workflow_output = (
            node.type == "text" and node.props.get("content_source") == "workflow_output"
        ) or (node.type == "stat" and node.props.get("value_source") == "workflow_output")
        if uses_workflow_output:
            workflow_id = node.props.get("workflow_id")
            output_name = node.props.get("workflow_output")
            workflow = next(
                (item for item in self.bp.workflows if item.id == workflow_id), None
            ) if isinstance(workflow_id, str) else None
            if workflow is None or not workflow.enabled or workflow.trigger.event != "manual":
                self._error(
                    f"{where}.workflow_id",
                    "Wskaż aktywny workflow ręczny z zadeklarowanym wynikiem.",
                )
            else:
                output = next(
                    (item for item in workflow.outputs if item.name == output_name), None
                ) if isinstance(output_name, str) else None
                if output is None:
                    self._error(
                        f"{where}.workflow_output",
                        "Wybierz wynik zadeklarowany w wybranym workflow.",
                    )
                elif node.type == "stat" and output.value_type != "number":
                    self._error(
                        f"{where}.workflow_output",
                        "Wskaźnik wymaga wyniku workflow zadeklarowanego jako liczba.",
                    )

        uses_record_output = (
            node.type in {"table", "chart"}
            and node.props.get("data_source", "entity") == "workflow_output"
        )
        if uses_record_output:
            workflow_id = node.props.get("workflow_id")
            output_name = node.props.get("workflow_output")
            workflow = next(
                (item for item in self.bp.workflows if item.id == workflow_id), None
            ) if isinstance(workflow_id, str) else None
            if workflow is None or not workflow.enabled or workflow.trigger.event != "manual":
                self._error(
                    f"{where}.workflow_id",
                    "Wskaż aktywny workflow ręczny z wynikiem rekordów.",
                )
            else:
                output = next(
                    (item for item in workflow.outputs if item.name == output_name), None
                ) if isinstance(output_name, str) else None
                if output is None or output.value_type != "records":
                    self._error(
                        f"{where}.workflow_output",
                        "Wybierz kolekcję rekordów zadeklarowaną w wybranym workflow.",
                    )
                else:
                    if output.entity != node.props.get("entity"):
                        self._error(
                            f"{where}.entity",
                            "Encja komponentu musi odpowiadać encji wybranej kolekcji.",
                        )
                    available_fields = set(output.fields)
                    if node.type == "table":
                        for field_name in node.props.get("columns", []):
                            if field_name not in available_fields:
                                self._error(
                                    f"{where}.columns",
                                    f"Pole {field_name!r} nie jest udostępnione "
                                    "przez wynik workflow.",
                                )
                        for prop_name in ("filter_field", "sort_field"):
                            field_name = node.props.get(prop_name)
                            if field_name is not None and field_name not in available_fields:
                                self._error(
                                    f"{where}.{prop_name}",
                                    f"Pole {field_name!r} nie jest udostępnione "
                                    "przez wynik workflow.",
                                )
                        if node.props.get("filter_interactive") is True:
                            self._error(
                                f"{where}.filter_interactive",
                                "Interaktywny filtr relacji nie działa dla wyników workflow.",
                            )
                    elif node.props.get("group_by") not in available_fields:
                        self._error(
                            f"{where}.group_by",
                            "Pole grupowania musi być udostępnione przez wynik workflow.",
                        )
                    if node.type == "chart" and node.props.get("kind") == "stacked":
                        if node.props.get("series_field") not in available_fields:
                            self._error(
                                f"{where}.series_field",
                                "Pole podziału serii musi być udostępnione przez wynik workflow.",
                            )
                    if (
                        node.type == "chart"
                        and node.props.get("aggregate", "sum") in NUMERIC_AGGREGATES
                    ):
                        value_field = node.props.get("value_field")
                        if value_field not in available_fields:
                            self._error(
                                f"{where}.value_field",
                                "Pole wartości musi być udostępnione przez wynik workflow.",
                            )

        if node.type == "button" and node.props.get("action") == "run_workflow":
            if not node.props.get("workflow_id"):
                self._error(where, "Akcja przycisku wymaga wskazania workflow_id.")

        if (
            node.type == "table"
            and node.props.get("filter_interactive") is True
            and not uses_record_output
        ):
            filter_field_name = node.props.get("filter_field")
            filter_field = next(
                (field for field in entity.fields if field.name == filter_field_name),
                None,
            ) if entity is not None else None
            if (
                filter_field is None
                or filter_field.type is not FieldType.RELATION
                or not filter_field.target
            ):
                self._error(
                    f"{where}.filter_interactive",
                    "Interaktywny filtr wymaga pola relacji z encją docelową.",
                )

        if node.type == "table" and node.props.get("filter_required") is True:
            if node.props.get("filter_interactive") is not True:
                self._error(
                    f"{where}.filter_required",
                    "Wymagany wybór rekordu wymaga włączonego interaktywnego filtra relacji.",
                )

        if node.type == "table" and entity is not None:
            filter_field_name = node.props.get("filter_field")
            filter_field = next(
                (item for item in entity.fields if item.name == filter_field_name), None
            ) if isinstance(filter_field_name, str) else None
            if filter_field is not None and filter_field.type is FieldType.TAGS:
                if node.props.get("filter_operator", "contains") != "contains":
                    self._error(
                        f"{where}.filter_operator",
                        "Pole tagów wymaga warunku zawierającego dokładny tag.",
                    )

            sort_field_name = node.props.get("sort_field")
            sort_field = next(
                (item for item in entity.fields if item.name == sort_field_name), None
            ) if isinstance(sort_field_name, str) else None
            if sort_field is not None and sort_field.type is FieldType.TAGS:
                self._error(
                    f"{where}.sort_field",
                    "Pola tagów nie można użyć do sortowania tabeli.",
                )

        global_filter_id = node.props.get("global_filter_id")
        if (
            node.type in {"stat", "chart", "table", "report"}
            and isinstance(global_filter_id, str)
            and global_filter_id
        ):
            if (
                (node.type == "stat" and node.props.get("value_source") == "workflow_output")
                or (
                    node.type in {"chart", "table"}
                    and node.props.get("data_source") == "workflow_output"
                )
            ):
                self._error(
                    f"{where}.global_filter_id",
                    "Globalny filtr wyboru wymaga źródła danych wskazującego encję.",
                )
            selector = next(
                (
                    item
                    for item in _iter_view_nodes(page_root)
                    if item.id == global_filter_id and item.type == "global_select_filter"
                ),
                None,
            )
            if selector is None:
                self._error(
                    f"{where}.global_filter_id",
                    "Dodaj na tej stronie komponent „Filtr wyboru” o wskazanym identyfikatorze.",
                )
            else:
                selector_entity = selector.props.get("entity")
                selector_field = selector.props.get("field")
                if not isinstance(selector_entity, str) or not selector_entity:
                    self._error(
                        f"{where}.global_filter_id",
                        "Wskaż encję i pole wyboru albo relację w powiązanym filtrze.",
                    )
                elif selector_entity != node.props.get("entity"):
                    self._error(
                        f"{where}.global_filter_id",
                        "Globalny filtr wyboru i komponent danych muszą korzystać "
                        "z tej samej encji.",
                    )
                else:
                    selector_definition = self.bp.entity(selector_entity)
                    selected_field = next(
                        (
                            field
                            for field in selector_definition.fields
                            if field.name == selector_field
                        ),
                        None,
                    ) if selector_definition is not None else None
                    if selected_field is None or selected_field.type not in {
                        FieldType.ENUM,
                        FieldType.BOOLEAN,
                        FieldType.RELATION,
                    }:
                        self._error(
                            f"{where}.global_filter_id",
                            "Powiązany filtr musi wskazywać pole typu enum, Tak/Nie "
                            "albo relację tej encji.",
                        )

        global_date_field = node.props.get("global_date_field")
        if (
            node.type in {"stat", "chart", "table", "report"}
            and isinstance(global_date_field, str)
            and global_date_field
        ):
            if (
                (node.type == "stat" and node.props.get("value_source") == "workflow_output")
                or (
                    node.type in {"chart", "table"}
                    and node.props.get("data_source") == "workflow_output"
                )
            ):
                self._error(
                    f"{where}.global_date_field",
                    "Globalny zakres dat wymaga źródła danych wskazującego encję.",
                )
            elif not any(item.type == "date_filter" for item in _iter_view_nodes(page_root)):
                self._error(
                    f"{where}.global_date_field",
                    "Dodaj na stronie komponent „Zakres dat”, aby użyć globalnego zakresu.",
                )
            if (
                node.type == "stat"
                and node.props.get("comparison_enabled") is True
                and node.props.get("comparison_date_field") == global_date_field
            ):
                self._error(
                    f"{where}.global_date_field",
                    "Globalny zakres i porównanie okresów nie mogą używać tego samego pola daty.",
                )

        if node.type == "stat":
            aggregate = node.props.get("aggregate", "count")
            if aggregate != "count":
                if "entity" not in node.props:
                    self._error(where, f"Agregat {aggregate!r} wymaga wskazania encji.")
                if not node.props.get("value_field"):
                    self._error(where, f"Agregat {aggregate!r} wymaga pola value_field.")
                elif entity is not None and aggregate in NUMERIC_AGGREGATES:
                    self._check_numeric_field(node, entity, "value_field", where)

            if node.props.get("value_source") == "formula":
                self._check_stat_formula(node, entity, where)

            if node.props.get("comparison_enabled") is True:
                if node.props.get("value_source") == "formula":
                    self._error(
                        f"{where}.comparison_enabled",
                        "Porównanie okresów nie jest dostępne dla metryki wyliczanej.",
                    )
                if node.props.get("value_source") == "workflow_output":
                    self._error(
                        f"{where}.comparison_enabled",
                        "Porównanie okresów wymaga źródła danych wskazującego encję.",
                    )
                date_field_name = node.props.get("comparison_date_field")
                date_field = next(
                    (item for item in entity.fields if item.name == date_field_name), None
                ) if entity is not None and isinstance(date_field_name, str) else None
                if entity is None:
                    self._error(
                        f"{where}.comparison_enabled",
                        "Porównanie okresów wymaga wskazania encji.",
                    )
                elif date_field is None or date_field.type not in {
                    FieldType.DATE,
                    FieldType.DATETIME,
                }:
                    self._error(
                        f"{where}.comparison_date_field",
                        "Wskaż istniejące pole daty albo daty i czasu.",
                    )
                else:
                    filters = node.props.get("analytics_filters", [])
                    if isinstance(filters, list) and any(
                        isinstance(rule, dict) and rule.get("field") == date_field_name
                        for rule in filters
                    ):
                        self._error(
                            f"{where}.analytics_filters",
                            "Pole daty porównania nie może być równocześnie filtrem analitycznym.",
                        )
                timezone_name = node.props.get("comparison_timezone", "UTC")
                if isinstance(timezone_name, str):
                    try:
                        ZoneInfo(timezone_name)
                    except (ZoneInfoNotFoundError, ValueError):
                        self._error(
                            f"{where}.comparison_timezone",
                            "Podaj prawidłową strefę czasową IANA, np. Europe/Warsaw.",
                        )

        if node.type == "chart":
            aggregate = node.props.get("aggregate")
            chart_kind = node.props.get("kind", "bar")
            series_field = node.props.get("series_field")
            if chart_kind == "stacked":
                if not isinstance(series_field, str) or not series_field:
                    self._error(
                        f"{where}.series_field",
                        "Wykres skumulowany wymaga wskazania pola podziału serii.",
                    )
                elif series_field == node.props.get("group_by"):
                    self._error(
                        f"{where}.series_field",
                        "Pola grupowania i podziału serii muszą być różne.",
                    )
                if aggregate not in {None, "count", "sum"}:
                    self._error(
                        f"{where}.aggregate",
                        "Wykres skumulowany obsługuje agregację liczby rekordów albo sumy.",
                    )
            elif chart_kind == "funnel" and aggregate not in {None, "count", "sum"}:
                self._error(
                    f"{where}.aggregate",
                    "Wykres lejkowy obsługuje agregację liczby rekordów albo sumy.",
                )
            elif chart_kind == "combo" and series_field is not None:
                self._error(
                    f"{where}.series_field",
                    "Wykres kombinowany nie obsługuje podziału serii.",
                )
            elif series_field is not None:
                self._error(
                    f"{where}.series_field",
                    "Pole podziału serii jest dostępne wyłącznie dla wykresu skumulowanego.",
                )
            if aggregate is not None and aggregate != "count":
                if not node.props.get("value_field"):
                    self._error(where, f"Agregat wykresu {aggregate!r} wymaga pola value_field.")
                elif entity is not None and aggregate in NUMERIC_AGGREGATES:
                    self._check_numeric_field(node, entity, "value_field", where)
            # Combo charts draw a second, line metric over the same groups and filters.
            line_aggregate = node.props.get("line_aggregate")
            line_value_field = node.props.get("line_value_field")
            if chart_kind != "combo":
                for line_prop in ("line_aggregate", "line_value_field"):
                    value = node.props.get(line_prop)
                    # Charts created before the catalog dropped the default carry an inert
                    # line_aggregate "count"; only a configured line metric is an error.
                    if line_prop == "line_aggregate" and value == "count" and (
                        node.props.get("line_value_field") is None
                    ):
                        continue
                    if value is not None:
                        self._error(
                            f"{where}.{line_prop}",
                            "Metryka linii jest dostępna wyłącznie dla wykresu kombinowanego.",
                        )
            else:
                if node.props.get("data_source") == "workflow_output":
                    self._error(
                        f"{where}.kind",
                        "Wykres kombinowany wymaga danych encji; "
                        "wynik workflow nie jest obsługiwany.",
                    )
                if line_aggregate not in {None, "count"}:
                    if not line_value_field:
                        self._error(
                            f"{where}.line_value_field",
                            f"Agregat linii {line_aggregate!r} wymaga pola wartości linii.",
                        )
                    elif entity is not None:
                        self._check_numeric_field(node, entity, "line_value_field", where)
                elif line_value_field is not None:
                    self._error(
                        f"{where}.line_value_field",
                        "Liczba rekordów linii nie używa pola wartości.",
                    )
            # Month/quarter/year buckets match the Runtime API: an entity date group field only.
            group_interval = node.props.get("group_interval", "day")
            if group_interval != "day":
                group_field = (
                    next(
                        (item for item in entity.fields if item.name == node.props.get("group_by")),
                        None,
                    )
                    if entity is not None
                    else None
                )
                if node.props.get("data_source") == "workflow_output" or (
                    group_field is None or group_field.type != FieldType.DATE
                ):
                    self._error(
                        f"{where}.group_interval",
                        "Przedział dat wymaga grupowania po polu typu Data w encji.",
                    )

        if node.type == "report":
            if entity is None:
                self._error(f"{where}.entity", "Raport wymaga wskazania encji.")
            group_by = node.props.get("group_by")
            if not isinstance(group_by, str) or not group_by:
                self._error(f"{where}.group_by", "Raport wymaga wskazania pola grupującego.")
            series_field = node.props.get("series_field")
            if series_field is not None and series_field == group_by:
                self._error(
                    f"{where}.series_field",
                    "Dodatkowe pole grupowania musi różnić się od głównego.",
                )
            aggregate = node.props.get("aggregate", "count")
            if aggregate != "count":
                if not node.props.get("value_field"):
                    self._error(
                        f"{where}.value_field",
                        f"Agregat raportu {aggregate!r} wymaga pola wartości.",
                    )
                elif entity is not None and aggregate in NUMERIC_AGGREGATES:
                    self._check_numeric_field(node, entity, "value_field", where)
            if node.props.get("group_interval", "day") != "day":
                group_field = (
                    next((item for item in entity.fields if item.name == group_by), None)
                    if entity is not None
                    else None
                )
                if group_field is None or group_field.type != FieldType.DATE:
                    self._error(
                        f"{where}.group_interval",
                        "Przedział dat wymaga grupowania po polu typu Data w encji.",
                    )
            self._check_report_reader_filters(node, entity, where)

    def _check_report_reader_filters(
        self, node: ViewNode, entity: Entity | None, where: str
    ) -> None:
        """#240: text and number-range filters a reader or schedule fills in at Runtime.

        Each must name a real entity field (no system columns), and every filter the
        report can send must still fit the 12-condition analytics limit.
        """
        reserved = 0
        for prop_name, allowed, size in (
            ("global_text_field", REPORT_TEXT_FILTER_TYPES, 1),
            ("global_number_field", NUMERIC_FIELD_TYPES, 2),
        ):
            name = node.props.get(prop_name)
            if name is None:
                continue
            target = (
                next((item for item in entity.fields if item.name == name), None)
                if entity is not None and isinstance(name, str)
                else None
            )
            if target is None or target.type not in allowed:
                self._error(
                    f"{where}.{prop_name}",
                    "Wskaż pole tej encji o zgodnym typie (pola systemowe są niedozwolone).",
                )
            reserved += size
        if not reserved:
            return
        if isinstance(node.props.get("global_filter_id"), str):
            reserved += 1
        if node.props.get("global_date_field"):
            reserved += 2
        filters = node.props.get("analytics_filters", [])
        if isinstance(filters, list) and len(filters) + reserved > MAX_REPORT_FILTERS:
            self._error(
                f"{where}.analytics_filters",
                f"Filtry raportu razem z filtrami globalnymi przekraczają limit "
                f"{MAX_REPORT_FILTERS} warunków.",
            )

    def _check_stat_formula(self, node: ViewNode, entity: Entity | None, where: str) -> None:
        """A computed stat combines two aggregates of one entity (Runtime formula API)."""
        if entity is None:
            self._error(where, "Metryka wyliczana wymaga wskazania encji.")
            return
        for side, label in (("left", "lewego"), ("right", "prawego")):
            aggregate = node.props.get(
                f"formula_{side}_aggregate", "sum" if side == "left" else "count"
            )
            field_prop = f"formula_{side}_field"
            if aggregate == "count":
                continue
            if not node.props.get(field_prop):
                self._error(
                    f"{where}.{field_prop}",
                    f"Agregat {aggregate!r} {label} argumentu wymaga pola liczbowego.",
                )
            else:
                self._check_numeric_field(node, entity, field_prop, where)
        scale = node.props.get("formula_scale", 2)
        if isinstance(scale, bool) or not isinstance(scale, int) or not 0 <= scale <= 10:
            self._error(
                f"{where}.formula_scale",
                "Liczba miejsc po przecinku musi być liczbą całkowitą od 0 do 10.",
            )

    def _check_numeric_field(
        self, node: ViewNode, entity: Entity, prop_name: str, where: str
    ) -> None:
        name = node.props.get(prop_name)
        if not isinstance(name, str):
            return
        target = next((f for f in entity.fields if f.name == name), None)
        if target is not None and target.type not in NUMERIC_FIELD_TYPES:
            self._error(
                f"{where}.{prop_name}",
                f"Pole {name!r} ma typ {target.type.value} — potrzebne jest pole liczbowe.",
            )

    def _check_analytics_filters(
        self, value: object, node: ViewNode, entity: Entity | None, where: str
    ) -> None:
        """Validate the persisted form of the bounded Runtime analytics filters."""
        if not isinstance(value, list):
            self._error(where, "Filtry analityczne muszą być listą warunków.")
            return
        reserved_filters = (
            (2 if node.props.get("global_date_field") else 0)
            + (1 if node.props.get("global_filter_id") else 0)
        )
        max_filters = 12 - reserved_filters
        if len(value) > max_filters:
            self._error(
                where,
                f"Można dodać najwyżej {max_filters} filtrów ręcznych po uwzględnieniu "
                "globalnych filtrów tej strony."
                if reserved_filters
                else "Można dodać najwyżej 12 filtrów analitycznych.",
            )
            return
        try:
            total_length = sum(
                len(json.dumps(rule, ensure_ascii=False, separators=(",", ":")))
                for rule in value
            )
        except (TypeError, ValueError):
            self._error(where, "Filtry analityczne mają nieprawidłowy format.")
            return
        if total_length > 4096:
            self._error(where, "Łączny rozmiar filtrów analitycznych przekracza 4096 znaków.")
            return
        if value and (
            (node.type == "chart" and node.props.get("data_source") == "workflow_output")
            or (node.type == "stat" and node.props.get("value_source") == "workflow_output")
        ):
            self._error(where, "Filtry analityczne wymagają źródła danych wskazującego encję.")
            return

        fields = {field.name: field for field in entity.fields} if entity else {}
        text_types = {FieldType.TEXT, FieldType.LONG_TEXT, FieldType.EMAIL, FieldType.PHONE}
        ordered_types = {
            FieldType.INTEGER,
            FieldType.DECIMAL,
            FieldType.DATE,
            FieldType.DATETIME,
        }
        for index, rule in enumerate(value):
            rule_where = f"{where}[{index}]"
            if not isinstance(rule, dict) or set(rule) != {"field", "operator", "value"}:
                self._error(rule_where, "Warunek musi zawierać tylko pola field, operator i value.")
                continue
            field_name = rule.get("field")
            operator = rule.get("operator")
            raw_value = rule.get("value")
            if not isinstance(field_name, str) or not re.fullmatch(
                r"[A-Za-z][A-Za-z0-9_]{0,62}", field_name
            ):
                self._error(f"{rule_where}.field", "Wskaż prawidłowe pole encji.")
                continue
            if not isinstance(operator, str) or operator not in {
                "equals", "contains", "gt", "gte", "lt", "lte"
            }:
                self._error(f"{rule_where}.operator", "Wybrano nieobsługiwany operator filtra.")
                continue
            if not isinstance(raw_value, str) or not raw_value.strip() or len(raw_value) > 1000:
                self._error(
                    f"{rule_where}.value",
                    "Wartość filtra musi zawierać od 1 do 1000 znaków.",
                )
                continue
            try:
                encoded_length = len(json.dumps(rule, ensure_ascii=False, separators=(",", ":")))
            except (TypeError, ValueError):
                encoded_length = 1401
            if encoded_length > 1400:
                self._error(rule_where, "Definicja pojedynczego filtra przekracza 1400 znaków.")
                continue
            if entity is None:
                continue
            field = fields.get(field_name)
            if field is None or field.type in {FieldType.RELATION, FieldType.TAGS}:
                self._error(f"{rule_where}.field", "Filtr wskazuje na nieobsługiwane pole encji.")
                continue

            allowed_operators = {"equals"}
            if field.type in text_types:
                allowed_operators.add("contains")
            if field.type in ordered_types:
                allowed_operators.update({"gt", "gte", "lt", "lte"})
            if operator not in allowed_operators:
                self._error(
                    f"{rule_where}.operator",
                    f"Operator {operator!r} nie jest obsługiwany dla pola typu {field.type.value}.",
                )
                continue

            normalized = raw_value.strip()
            try:
                if field.type is FieldType.INTEGER:
                    if re.fullmatch(r"[+-]?[0-9]+", normalized) is None:
                        raise ValueError
                    number = int(normalized)
                    if not -(2**31) <= number <= 2**31 - 1:
                        raise ValueError
                    if (
                        (field.min is not None and number < Decimal(str(field.min)))
                        or (field.max is not None and number > Decimal(str(field.max)))
                    ):
                        raise ValueError
                elif field.type is FieldType.DECIMAL:
                    number = Decimal(normalized)
                    if not number.is_finite() or abs(number) >= Decimal(10) ** 14:
                        raise ValueError
                    if field.min is not None and number < Decimal(str(field.min)):
                        raise ValueError
                    if field.max is not None and number > Decimal(str(field.max)):
                        raise ValueError
                elif (
                    field.type is FieldType.BOOLEAN
                    and normalized.lower() not in {"true", "false"}
                ):
                    raise ValueError
                elif field.type is FieldType.ENUM and normalized not in (field.options or []):
                    raise ValueError
                elif field.type is FieldType.DATE:
                    date.fromisoformat(normalized)
                elif field.type is FieldType.DATETIME:
                    datetime.fromisoformat(normalized.replace("Z", "+00:00"))
                elif field.type in text_types:
                    limit = field.max_length
                    if limit is None and field.type in {
                        FieldType.TEXT,
                        FieldType.EMAIL,
                        FieldType.PHONE,
                    }:
                        limit = 255
                    if limit is not None and len(normalized) > limit:
                        raise ValueError
                    if field.type is FieldType.EMAIL and operator == "equals" and not re.fullmatch(
                        r"[^@\s]+@[^@\s]+\.[^@\s]+", normalized
                    ):
                        raise ValueError
            except (ValueError, InvalidOperation, OverflowError):
                self._error(
                    f"{rule_where}.value",
                    f"Wartość nie pasuje do pola {field.label!r} typu {field.type.value}.",
                )

    # ------------------------------------------------------------- role

    def _cascading_targets(self) -> dict[str, list[str]]:
        """Encje, których usunięcie zmienia rekordy innych encji w bazie (cascade/set_null)."""
        result: dict[str, list[str]] = {}
        for entity in self.bp.entities:
            for f in entity.fields:
                if (
                    f.type is FieldType.RELATION
                    and f.target
                    and f.on_delete.value in {"cascade", "set_null"}
                ):
                    result.setdefault(f.target, []).append(f"{entity.name}.{f.name}")
        return result

    def _check_roles(self) -> None:
        page_ids = {p.id for p in self.bp.pages}
        cascading = self._cascading_targets()
        seen: set[str] = set()
        for index, role in enumerate(self.bp.roles):
            where = f"roles[{index}]:{role.name}"
            if role.name in seen:
                self._error(where, f"Rola {role.name!r} jest zdefiniowana dwa razy.")
            seen.add(role.name)

            for permission in role.permissions:
                if self.bp.entity(permission.entity) is None:
                    self._error(
                        where,
                        f"Uprawnienie wskazuje na nieistniejącą encję {permission.entity!r}.",
                    )
                dependants = cascading.get(permission.entity)
                if (
                    not role.admin
                    and dependants
                    and permission.scope is Scope.OWN
                    and Action.DELETE in permission.actions
                ):
                    self._error(
                        where,
                        f"Rola {role.name!r} usuwa własne rekordy encji {permission.entity!r}, "
                        f"a relacja {', '.join(sorted(dependants))} (cascade/set_null) "
                        "zmieniłaby też cudze rekordy. Daj zakres all albo użyj restrict.",
                    )

            for page_id in role.pages or []:
                if page_id not in page_ids:
                    self._error(where, f"Rola odwołuje się do nieistniejącej strony {page_id!r}.")

        if self.bp.roles and not any(r.admin for r in self.bp.roles):
            self._warn(
                "roles",
                "Żadna rola nie jest administratorem — nikt nie zarządza aplikacją.",
            )

    # ------------------------------------------------------------- workflow

    def _check_workflows(self) -> None:
        seen: set[str] = set()
        seen_webhook_ids: set[str] = set()
        for index, workflow in enumerate(self.bp.workflows):
            where = f"workflows[{index}]:{workflow.id}"
            if workflow.id in seen:
                self._error(where, f"Workflow o id {workflow.id!r} jest zdefiniowany dwa razy.")
            seen.add(workflow.id)
            trigger_entity = workflow.trigger.entity
            trigger_parameters = {parameter.name for parameter in workflow.trigger.parameters}
            if workflow.trigger.event == "report.completed":
                trigger_parameters = set(REPORT_COMPLETED_PARAMETERS)
            elif workflow.trigger.report_id is not None or workflow.trigger.page_id is not None:
                self._error(
                    f"{where}.trigger.report_id",
                    "page_id i report_id są dozwolone tylko dla wyzwalacza report.completed.",
                )
            declared_names = {parameter.name for parameter in workflow.trigger.parameters}
            if len(declared_names) != len(workflow.trigger.parameters):
                self._error(
                    f"{where}.trigger.parameters", "Nazwy parametrów workflow muszą być unikalne."
                )
            if workflow.outputs:
                if workflow.trigger.event != "manual":
                    self._error(where, "Wyniki są dostępne tylko dla workflow manual.")
                guaranteed = _guaranteed_workflow_variables(workflow.steps)
                non_scalar = _workflow_non_scalar_variables(workflow.steps)
                query_record_entities = _workflow_query_record_entities(workflow.steps)
                output_names: set[str] = set()
                for output_index, output in enumerate(workflow.outputs):
                    output_where = f"{where}.outputs[{output_index}]"
                    if output.name in output_names:
                        self._error(
                            output_where,
                            f"Wynik {output.name!r} jest zadeklarowany dwa razy.",
                        )
                    output_names.add(output.name)
                    if output.name not in guaranteed:
                        self._error(
                            f"{output_where}.name",
                            f"Zmienna {output.name!r} nie jest ustawiana na każdej ścieżce "
                            "workflow.",
                        )
                    if output.value_type == "records":
                        if output.entity is None:
                            self._error(
                                f"{output_where}.entity",
                                "Wynik rekordów wymaga wskazania encji zapytania.",
                            )
                        elif self.bp.entity(output.entity) is None:
                            self._error(
                                f"{output_where}.entity",
                                f"Encja wyniku {output.entity!r} nie istnieje.",
                            )
                        else:
                            output_entity = self.bp.entity(output.entity)
                            assert output_entity is not None
                            entity_fields = {field.name for field in output_entity.fields}
                            if not output.fields:
                                self._error(
                                    f"{output_where}.fields",
                                    "Wynik rekordów wymaga co najmniej jednego wybranego pola.",
                                )
                            if len(set(output.fields)) != len(output.fields):
                                self._error(
                                    f"{output_where}.fields",
                                    "Pola wyniku rekordów muszą być unikalne.",
                                )
                            for field_name in output.fields:
                                if field_name not in entity_fields:
                                    self._error(
                                        f"{output_where}.fields",
                                        f"Encja {output.entity!r} nie ma pola {field_name!r}.",
                                    )
                        if query_record_entities.get(output.name) != {output.entity}:
                            self._error(
                                f"{output_where}.name",
                                "Wynik rekordów musi wskazywać zmienną query_records dla tej samej "
                                "encji, "
                                "ustawianą bezpośrednio poza pętlą.",
                            )
                    elif output.entity is not None or output.fields:
                        self._error(
                            output_where,
                            "Encja i pola są dozwolone tylko dla wyniku typu records.",
                        )
                    elif output.name in non_scalar:
                        self._error(
                            f"{output_where}.name",
                            f"Zmienna {output.name!r} może zawierać kolekcję, dane integracji lub "
                            "wartość z pętli; wybierz zmienną skalarną.",
                        )
            if workflow.trigger.event == "manual":
                if (
                    trigger_entity is not None
                    or workflow.trigger.webhook_id is not None
                    or workflow.trigger.interval_seconds is not None
                    or workflow.trigger.daily_time is not None
                    or workflow.trigger.timezone is not None
                ):
                    self._error(
                        f"{where}.trigger",
                        "Wyzwalacz manual nie może mieć encji, webhook_id ani ustawień "
                        "harmonogramu.",
                    )
                if workflow.run_as_role is not None:
                    self._error(
                        where,
                        "run_as_role jest dostępne tylko dla workflow scheduled lub webhook.",
                    )
            elif workflow.trigger.event == "scheduled":
                if workflow.trigger.parameters:
                    self._error(
                        f"{where}.trigger.parameters",
                        "Parametry są dostępne tylko dla workflow manual.",
                    )
                if trigger_entity is not None or workflow.trigger.webhook_id is not None:
                    self._error(
                        f"{where}.trigger",
                        "Wyzwalacz scheduled nie może wskazywać encji ani webhook_id.",
                    )
                has_interval = workflow.trigger.interval_seconds is not None
                has_daily_time = workflow.trigger.daily_time is not None
                if has_interval == has_daily_time:
                    self._error(
                        f"{where}.trigger",
                        "Harmonogram scheduled wymaga jednego ustawienia: interval_seconds "
                        "albo daily_time.",
                    )
                if has_daily_time and workflow.trigger.timezone is None:
                    self._error(
                        f"{where}.trigger.timezone",
                        "Codzienny harmonogram wymaga strefy czasowej IANA.",
                    )
                elif workflow.trigger.timezone is not None:
                    if not has_daily_time:
                        self._error(
                            f"{where}.trigger.timezone",
                            "Strefa czasowa jest dozwolona tylko dla harmonogramu daily_time.",
                        )
                    else:
                        try:
                            ZoneInfo(workflow.trigger.timezone)
                        except (ZoneInfoNotFoundError, ValueError):
                            self._error(
                                f"{where}.trigger.timezone",
                                "Podaj prawidłową strefę czasową IANA, np. Europe/Warsaw.",
                            )
                if workflow.run_as_role is None:
                    self._error(where, "Workflow scheduled wymaga jawnego run_as_role.")
                elif not any(role.name == workflow.run_as_role for role in self.bp.roles):
                    self._error(where, f"Nieznana rola run_as_role {workflow.run_as_role!r}.")
            elif workflow.trigger.event == "webhook":
                if (
                    trigger_entity is not None
                    or workflow.trigger.interval_seconds is not None
                    or workflow.trigger.daily_time is not None
                    or workflow.trigger.timezone is not None
                ):
                    self._error(
                        f"{where}.trigger",
                        "Wyzwalacz webhook nie może wskazywać encji ani ustawień harmonogramu.",
                    )
                if workflow.trigger.webhook_id is None:
                    self._error(f"{where}.trigger", "Wyzwalacz webhook wymaga webhook_id.")
                elif workflow.trigger.webhook_id in seen_webhook_ids:
                    self._error(
                        f"{where}.trigger.webhook_id",
                        "Identyfikator webhooka musi być unikalny wśród workflow.",
                    )
                else:
                    seen_webhook_ids.add(workflow.trigger.webhook_id)
                if workflow.run_as_role is None:
                    self._error(where, "Workflow webhook wymaga jawnego run_as_role.")
                elif not any(role.name == workflow.run_as_role for role in self.bp.roles):
                    self._error(where, f"Nieznana rola run_as_role {workflow.run_as_role!r}.")
            elif workflow.trigger.event == "report.completed":
                self._check_report_completed_trigger(workflow, where)
            else:
                if workflow.trigger.parameters or workflow.trigger.webhook_id is not None:
                    self._error(
                        f"{where}.trigger",
                        "Zdarzenie rekordu nie może mieć parametrów ani webhook_id.",
                    )
                if (
                    workflow.trigger.interval_seconds is not None
                    or workflow.trigger.daily_time is not None
                    or workflow.trigger.timezone is not None
                ):
                    self._error(f"{where}.trigger", "Zdarzenie rekordu nie może mieć harmonogramu.")
                if trigger_entity is None:
                    self._error(f"{where}.trigger", "Wyzwalacz rekordu wymaga wskazania encji.")
                elif self.bp.entity(trigger_entity) is None:
                    self._error(f"{where}.trigger", f"Nieistniejąca encja {trigger_entity!r}.")
            if workflow.condition:
                self._check_workflow_reference(
                    workflow.condition.ref,
                    trigger_entity,
                    f"{where}.condition.ref",
                    trigger_parameters,
                )
                if isinstance(workflow.condition.value, WorkflowValueReference):
                    self._check_workflow_reference(
                        workflow.condition.value.ref,
                        trigger_entity,
                        f"{where}.condition.value.ref",
                        trigger_parameters,
                    )
            self._check_workflow_steps(
                workflow.steps,
                trigger_entity,
                f"{where}.steps",
                trigger_parameters=trigger_parameters,
            )

    def _check_report_completed_trigger(self, workflow: Workflow, where: str) -> None:
        """#242: a workflow started by a finished scheduled run of one report."""
        trigger = workflow.trigger
        if (
            trigger.entity is not None
            or trigger.webhook_id is not None
            or trigger.parameters
            or trigger.interval_seconds is not None
            or trigger.daily_time is not None
            or trigger.timezone is not None
        ):
            self._error(
                f"{where}.trigger",
                "Wyzwalacz report.completed nie może mieć encji, webhook_id, parametrów "
                "ani harmonogramu.",
            )
        if workflow.run_as_role is not None:
            self._error(
                where,
                "Workflow report.completed działa jako właściciel harmonogramu raportu; "
                "usuń run_as_role.",
            )
        # Node ids are unique only within a page; the page pins one report.
        report_found = trigger.report_id is not None and any(
            node.id == trigger.report_id and node.type == "report"
            for page in self.bp.pages
            if page.id == trigger.page_id
            for node in _iter_view_nodes(page.root)
        )
        if not report_found:
            self._error(
                f"{where}.trigger.report_id",
                "Wyzwalacz report.completed musi wskazywać istniejący raport na stronie "
                "page_id.",
            )

    def _check_workflow_steps(
        self,
        steps: list[WorkflowStep],
        trigger_entity: str | None,
        where: str,
        depth: int = 0,
        trigger_parameters: set[str] | None = None,
    ) -> None:
        if depth > 8:
            self._error(where, "Zagnieżdżenie kroków workflow przekracza limit 8.")
            return
        for index, step in enumerate(steps):
            step_where = f"{where}[{index}]"
            if isinstance(step, (CreateRecordStep, UpdateRecordStep)):
                entity = self.bp.entity(step.entity)
                if entity is None:
                    self._error(step_where, f"Nieistniejąca encja {step.entity!r}.")
                else:
                    allowed = {field.name for field in entity.fields}
                    unknown = step.values.keys() - allowed
                    for field_name in sorted(unknown):
                        self._error(
                            step_where,
                            f"Encja {step.entity!r} nie ma pola {field_name!r}.",
                        )
                for value in step.values.values():
                    if isinstance(value, WorkflowValueReference):
                        self._check_workflow_reference(
                            value.ref,
                            trigger_entity,
                            f"{step_where}.values",
                            trigger_parameters,
                        )
                if isinstance(step, UpdateRecordStep) and isinstance(
                    step.record_id, WorkflowValueReference
                ):
                    self._check_workflow_reference(
                        step.record_id.ref,
                        trigger_entity,
                        f"{step_where}.record_id",
                        trigger_parameters,
                    )
            elif isinstance(step, DeleteRecordStep):
                if self.bp.entity(step.entity) is None:
                    self._error(step_where, f"Nieistniejąca encja {step.entity!r}.")
                if isinstance(step.record_id, WorkflowValueReference):
                    self._check_workflow_reference(
                        step.record_id.ref,
                        trigger_entity,
                        f"{step_where}.record_id",
                        trigger_parameters,
                    )
            elif isinstance(step, SetVariableStep) and isinstance(
                step.value, WorkflowValueReference
            ):
                self._check_workflow_reference(
                    step.value.ref,
                    trigger_entity,
                    f"{step_where}.value",
                    trigger_parameters,
                )
            elif isinstance(step, QueryRecordsStep):
                entity = self.bp.entity(step.entity)
                if entity is None:
                    self._error(step_where, f"Nieistniejąca encja {step.entity!r}.")
                else:
                    fields = {field.name: field for field in entity.fields}
                    text_types = {
                        FieldType.TEXT,
                        FieldType.LONG_TEXT,
                        FieldType.EMAIL,
                        FieldType.PHONE,
                        FieldType.ENUM,
                    }
                    comparable_types = {
                        FieldType.INTEGER,
                        FieldType.DECIMAL,
                        FieldType.DATE,
                        FieldType.DATETIME,
                    }
                    for filter_index, rule in enumerate(step.filters):
                        filter_where = f"{step_where}.filters[{filter_index}]"
                        field = fields.get(rule.field)
                        if field is None:
                            self._error(
                                filter_where,
                                f"Encja {step.entity!r} nie ma pola {rule.field!r}.",
                            )
                        elif (
                            field.type is FieldType.TAGS
                            or (rule.operator == "contains" and field.type not in text_types)
                            or (
                                rule.operator in {"gt", "gte", "lt", "lte"}
                                and field.type not in comparable_types
                            )
                        ):
                            self._error(
                                filter_where,
                                f"Operator {rule.operator!r} nie jest obsługiwany "
                                f"dla pola {rule.field!r}.",
                            )
                        if isinstance(rule.value, WorkflowValueReference):
                            self._check_workflow_reference(
                                rule.value.ref,
                                trigger_entity,
                                f"{filter_where}.value",
                                trigger_parameters,
                            )
            elif isinstance(step, ForEachStep):
                if isinstance(step.items, WorkflowValueReference):
                    self._check_workflow_reference(
                        step.items.ref,
                        trigger_entity,
                        f"{step_where}.items",
                        trigger_parameters,
                    )
                self._check_workflow_steps(
                    step.steps,
                    trigger_entity,
                    f"{step_where}.steps",
                    depth + 1,
                    trigger_parameters,
                )
            elif isinstance(step, TryCatchStep):
                self._check_workflow_steps(
                    step.try_steps,
                    trigger_entity,
                    f"{step_where}.try_steps",
                    depth + 1,
                    trigger_parameters,
                )
                self._check_workflow_steps(
                    step.catch_steps,
                    trigger_entity,
                    f"{step_where}.catch_steps",
                    depth + 1,
                    trigger_parameters,
                )
            elif isinstance(step, IntegrationCallStep):
                # Blueprint nie deklaruje integracji, a walidator nie zna rejestru hosta,
                # więc nie może potwierdzić istnienia — krok zakończy się błędem w Runtime.
                self._warn(
                    step_where,
                    f"Integracja {step.integration!r} musi być skonfigurowana przez hosta "
                    "Runtime. Jeśli jej nie ma, krok zakończy się błędem podczas wykonania.",
                )
                for value in step.payload.values():
                    if isinstance(value, WorkflowValueReference):
                        self._check_workflow_reference(
                            value.ref,
                            trigger_entity,
                            f"{step_where}.payload",
                            trigger_parameters,
                        )
            elif isinstance(step, BranchStep):
                self._check_workflow_reference(
                    step.condition.ref,
                    trigger_entity,
                    f"{step_where}.condition.ref",
                    trigger_parameters,
                )
                if isinstance(step.condition.value, WorkflowValueReference):
                    self._check_workflow_reference(
                        step.condition.value.ref,
                        trigger_entity,
                        f"{step_where}.condition.value.ref",
                        trigger_parameters,
                    )
                self._check_workflow_steps(
                    step.then_steps,
                    trigger_entity,
                    f"{step_where}.then_steps",
                    depth + 1,
                    trigger_parameters,
                )
                self._check_workflow_steps(
                    step.else_steps,
                    trigger_entity,
                    f"{step_where}.else_steps",
                    depth + 1,
                    trigger_parameters,
                )

    def _check_workflow_reference(
        self,
        ref: str,
        trigger_entity: str | None,
        where: str,
        trigger_parameters: set[str] | None = None,
    ) -> None:
        parameter_prefix = "trigger.params."
        if ref.startswith(parameter_prefix):
            parameter_name = ref.removeprefix(parameter_prefix)
            if parameter_name not in (trigger_parameters or set()):
                self._error(where, f"Parametr workflow {parameter_name!r} nie jest zadeklarowany.")
            return
        prefix = "trigger.record."
        if not ref.startswith(prefix):
            return
        field_name = ref.removeprefix(prefix)
        entity = self.bp.entity(trigger_entity) if trigger_entity else None
        available = (
            {field.name for field in entity.fields} | RESERVED_FIELD_NAMES if entity else set()
        )
        if entity is None or field_name not in available:
            self._error(where, f"Odwołanie {ref!r} nie istnieje w encji wyzwalacza.")


def validate(
    blueprint: Blueprint,
    catalog: ComponentCatalog | None = None,
    *,
    allow_legacy_runtime_patterns: bool = False,
) -> list[Problem]:
    """Zwraca listę problemów. Pusta lista oznacza Blueprint gotowy do publikacji."""
    return Validator(
        blueprint,
        catalog,
        allow_legacy_runtime_patterns=allow_legacy_runtime_patterns,
    ).validate()


def errors(problems: list[Problem]) -> list[Problem]:
    return [p for p in problems if p.severity == "error"]


def is_publishable(problems: list[Problem]) -> bool:
    """Publikacja jest możliwa, gdy nie ma błędów. Ostrzeżenia nie blokują."""
    return not errors(problems)
