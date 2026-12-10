"""Statyczna analiza wzorców ``pattern`` z Blueprintu pod kątem ReDoS (SEC-03).

Silnik ``re`` w Pythonie cofa się (backtracking) i nie ma limitu czasu. Wzorzec,
w którym ten sam tekst można dopasować wykładniczo wieloma ścieżkami, potrafi
zawiesić worker nawet dla wejścia rzędu kilkudziesięciu znaków, np.
``(a|aa)+`` albo ``(a?a?)+``. Heurystyka zagnieżdżonych kwantyfikatorów
(``has_nested_quantifier``) takich przypadków nie wykrywa.

Ten moduł buduje automat Glushkova (bez przejść epsilon) z drzewa parsera
``re`` i sprawdza kryterium wykładniczej niejednoznaczności (EDA): wzorzec jest
groźny, jeśli w automacie istnieje stan ``q`` i dwie różne ścieżki ``q -> q``
czytające to samo słowo. W automacie iloczynowym oznacza to silnie spójną
składową zawierającą zarówno parę ``(q, q)``, jak i parę ``(p, p')`` z
``p != p'``.

Analiza jest konserwatywna (nadmiarowa): kotwice i asercje traktuje jako
puste przejścia, powtórzenia ograniczone ``{m,n}`` z ``n > 1`` jak
nieograniczone, a odwołania wsteczne jak dowolny znak. Może więc odrzucić
nieliczne bezpieczne, nietypowe wzorce.

Dodatkowo liczony jest stopień wielomianowej niejednoznaczności (IDA):
``\\d*\\d*`` (n**2) jest dopuszczalny przy limicie 1000 znaków wartości,
a ``\\d*\\d*\\d*`` (n**3, ok. 1 s CPU) i wyższe są odrzucane.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any

# Limit pracy analizy: wzorce, których automat iloczynowy jest zbyt duży,
# są odrzucane jako zbyt złożone, zamiast blokować walidację Blueprintu.
MAX_POSITIONS = 400
MAX_PRODUCT_STEPS = 2_000_000
# Wejście w Runtime ma maks. 1000 znaków (records.PATTERN_MATCH_MAX_LENGTH).
# Stopień 2 (n**2) to ok. milisekundy, stopień 3 już ok. 1 s CPU na żądanie,
# stopień 4 minuty, dlatego odrzucamy od stopnia 3.
MAX_POLYNOMIAL_DEGREE = 3

_REPEAT_OPS = {"MAX_REPEAT", "MIN_REPEAT", "POSSESSIVE_REPEAT"}
_EXTRA_PROBES = "ąćęłńóśźżĄĆĘŁŃÓŚŹŻ€ß中  \U0001f600"
_CATEGORY_PATTERNS = {
    "CATEGORY_DIGIT": r"\d",
    "CATEGORY_NOT_DIGIT": r"\D",
    "CATEGORY_SPACE": r"\s",
    "CATEGORY_NOT_SPACE": r"\S",
    "CATEGORY_WORD": r"\w",
    "CATEGORY_NOT_WORD": r"\W",
}


class PatternTooComplex(Exception):
    """Wzorzec przekracza budżet analizy."""


def _cap(count: int) -> int:
    # Liczymy ścieżki tylko do 2: wystarczy odróżnić „jedna” od „więcej niż jedna”.
    return min(count, 2)


def _add(target: dict[int, int], source: dict[int, int], factor: int = 1) -> None:
    if factor <= 0:
        return
    for position, count in source.items():
        target[position] = _cap(target.get(position, 0) + count * factor)


@dataclass
class _Fragment:
    """Fragment automatu z krotnościami ścieżek.

    ``nullable`` to liczba (maks. 2) różnych pustych ścieżek, a ``first``
    i ``last`` mapują pozycję na liczbę ścieżek, które do niej prowadzą.
    Krotności są potrzebne, bo np. ``(a|a)`` albo ``(a+)+`` dają jedną
    pozycję, ale dwie różne ścieżki tego samego przejścia.
    """

    nullable: int
    first: dict[int, int] = field(default_factory=dict)
    last: dict[int, int] = field(default_factory=dict)


class _Glushkov:
    def __init__(self, alphabet: list[str]) -> None:
        self.alphabet = alphabet
        self.full_mask = (1 << len(alphabet)) - 1
        self.labels: list[int] = []
        self.follow: list[dict[int, int]] = []
        self._category_masks = {
            name: self._mask(lambda ch, p=pattern: re.fullmatch(p, ch) is not None)
            for name, pattern in _CATEGORY_PATTERNS.items()
        }

    def _mask(self, predicate) -> int:
        mask = 0
        for index, ch in enumerate(self.alphabet):
            if predicate(ch):
                mask |= 1 << index
        return mask

    def _char_mask(self, code: int) -> int:
        # Porównanie bez rozróżniania wielkości liter jest nadmiarowe, ale
        # dzięki temu flaga (?i) nie ukrywa niejednoznaczności.
        ch = chr(code)
        variants = {ch, ch.lower(), ch.upper(), ch.casefold()}
        return self._mask(lambda candidate: candidate in variants)

    def _position(self, mask: int) -> _Fragment:
        if len(self.labels) >= MAX_POSITIONS:
            raise PatternTooComplex
        self.labels.append(mask)
        self.follow.append({})
        index = len(self.labels) - 1
        return _Fragment(nullable=0, first={index: 1}, last={index: 1})

    def _link(self, last: dict[int, int], first: dict[int, int]) -> None:
        for position, count in last.items():
            _add(self.follow[position], first, count)

    def _in_mask(self, items: Any) -> int:
        mask = 0
        negate = False
        for op, av in items:
            name = getattr(op, "name", str(op))
            if name == "NEGATE":
                negate = True
            elif name == "LITERAL":
                mask |= self._char_mask(av)
            elif name == "RANGE":
                low, high = av
                mask |= self._mask(
                    lambda ch, lo=low, hi=high: any(
                        lo <= ord(variant) <= hi
                        for variant in {ch, ch.lower(), ch.upper()}
                        if len(variant) == 1
                    )
                )
            elif name == "CATEGORY":
                mask |= self._category_masks.get(getattr(av, "name", str(av)), self.full_mask)
            else:
                mask = self.full_mask
        return (self.full_mask & ~mask) if negate else mask

    def sequence(self, items: Any) -> _Fragment:
        result = _Fragment(nullable=1)
        for item in items:
            part = self.node(item)
            self._link(result.last, part.first)
            first = dict(result.first)
            _add(first, part.first, result.nullable)
            last = dict(part.last)
            _add(last, result.last, part.nullable)
            result = _Fragment(_cap(result.nullable * part.nullable), first, last)
        return result

    def _union(self, parts: list[_Fragment]) -> _Fragment:
        result = _Fragment(nullable=0)
        for part in parts:
            result.nullable = _cap(result.nullable + part.nullable)
            _add(result.first, part.first)
            _add(result.last, part.last)
        return result

    def node(self, item: tuple[Any, Any]) -> _Fragment:
        op, av = item
        name = getattr(op, "name", str(op))
        if name == "LITERAL":
            return self._position(self._char_mask(av))
        if name == "NOT_LITERAL":
            return self._position(self.full_mask & ~self._char_mask(av))
        if name == "ANY":
            return self._position(self.full_mask)
        if name == "IN":
            return self._position(self._in_mask(av))
        if name == "CATEGORY":
            return self._position(self._category_masks.get(getattr(av, "name", ""), self.full_mask))
        if name in {"GROUPREF", "GROUPREF_IGNORE"}:
            return self._position(self.full_mask)
        if name == "SUBPATTERN":
            return self.sequence(av[-1])
        if name == "ATOMIC_GROUP":
            return self.sequence(av)
        if name == "BRANCH":
            return self._union([self.sequence(branch) for branch in av[1]])
        if name == "GROUPREF_EXISTS":
            _group, yes, no = av
            branches = [self.sequence(yes), self.sequence(no) if no else _Fragment(1)]
            return self._union(branches)
        if name in _REPEAT_OPS:
            low, high, child = av
            if high == 0:
                return _Fragment(nullable=1)
            body = self.sequence(child)
            if high > 1:
                self._link(body.last, body.first)
            nullable = _cap(body.nullable + (1 if low == 0 else 0))
            return _Fragment(nullable, dict(body.first), dict(body.last))
        # AT (kotwice), ASSERT, ASSERT_NOT i pozostałe: puste przejście.
        return _Fragment(nullable=1)


def _alphabet(pattern: str) -> list[str]:
    probes = {chr(code) for code in range(256)}
    probes.update(_EXTRA_PROBES)
    for ch in pattern:
        probes.update({ch, ch.lower(), ch.upper()})
    return sorted(probes)


def _strongly_connected_components(root, successors):
    """Iteracyjny algorytm Tarjana; zwraca składowe osiągalne z ``root``."""
    index_of: dict[Any, int] = {root: 0}
    lowlink: dict[Any, int] = {root: 0}
    on_stack = {root}
    stack = [root]
    counter = 1
    work = [(root, successors(root), 0)]
    while work:
        node, succ, position = work[-1]
        if position < len(succ):
            work[-1] = (node, succ, position + 1)
            child = succ[position]
            if child not in index_of:
                index_of[child] = lowlink[child] = counter
                counter += 1
                stack.append(child)
                on_stack.add(child)
                work.append((child, successors(child), 0))
            elif child in on_stack:
                lowlink[node] = min(lowlink[node], index_of[child])
            continue
        work.pop()
        if work:
            parent = work[-1][0]
            lowlink[parent] = min(lowlink[parent], lowlink[node])
        if lowlink[node] == index_of[node]:
            component = []
            while True:
                member = stack.pop()
                on_stack.discard(member)
                component.append(member)
                if member == node:
                    break
            yield component


def has_exponential_backtracking(pattern: str) -> bool:
    """Zwraca True, jeśli wzorzec może wymusić wykładniczy backtracking w ``re``.

    Niepoprawne wyrażenia zwracają False (zgłasza je osobna reguła). Wzorce
    przekraczające budżet analizy zwracają True: lepiej odrzucić bardzo złożony
    wzorzec, niż przepuścić potencjalny ReDoS.
    """
    try:
        from re import _parser as sre_parse  # Python 3.11+

        parsed = sre_parse.parse(pattern)
    except Exception:
        return False

    automaton = _Glushkov(_alphabet(pattern))
    try:
        root = automaton.sequence(parsed)
    except PatternTooComplex:
        return True

    start = len(automaton.labels)
    edges = [*automaton.follow, dict(root.first)]
    labels = [*automaton.labels, 0]
    follow = [sorted(targets) for targets in edges]

    # 1) Dwie równoległe ścieżki tego samego przejścia na cyklu, np. (a+)+,
    #    (a|a)+ albo (\w+\s?)+.
    for component in _strongly_connected_components(start, lambda state: follow[state]):
        members = set(component)
        for state in component:
            for target, count in edges[state].items():
                if count > 1 and target in members:
                    return True

    # 2) Dwie różne pozycje czytające to samo słowo na wspólnym cyklu,
    #    np. (a|aa)+ albo (a?a?)+: składowa automatu iloczynowego z parą
    #    (q, q) i parą (p, p') o p != p'.
    steps = 0

    def successors(pair: tuple[int, int]) -> list[tuple[int, int]]:
        nonlocal steps
        left, right = pair
        result = []
        for q1 in follow[left]:
            label = labels[q1]
            for q2 in follow[right]:
                steps += 1
                if steps > MAX_PRODUCT_STEPS:
                    raise PatternTooComplex
                if label & labels[q2]:
                    result.append((q1, q2))
        return result

    try:
        for component in _strongly_connected_components((start, start), successors):
            if len(component) > 1:
                has_diagonal = any(left == right for left, right in component)
                has_split = any(left != right for left, right in component)
                if has_diagonal and has_split:
                    return True
        return _polynomial_degree(start, follow, labels) >= MAX_POLYNOMIAL_DEGREE
    except PatternTooComplex:
        return True


def _polynomial_degree(start: int, follow: list[list[int]], labels: list[int]) -> int:
    r"""Stopień wielomianowej niejednoznaczności (IDA) automatu.

    Para ``p => q`` (p i q w różnych cyklicznych składowych) istnieje, gdy jedno
    słowo ``w`` prowadzi jednocześnie ``p -> p``, ``p -> q`` i ``q -> q``.
    Najdłuższy łańcuch ``p1 => p2 => ... => pk`` daje backtracking rzędu
    ``n ** k`` dla wejścia długości ``n``; np. ``\d*\d*\d*`` ma ``k = 3``.
    """
    component_of: dict[int, int] = {}
    cyclic: set[int] = set()
    for number, component in enumerate(
        _strongly_connected_components(start, lambda state: follow[state])
    ):
        for state in component:
            component_of[state] = number
        if len(component) > 1 or component[0] in follow[component[0]]:
            cyclic.update(component)

    def reachable(origin: int) -> set[int]:
        seen = {origin}
        queue = [origin]
        while queue:
            state = queue.pop()
            for target in follow[state]:
                if target not in seen:
                    seen.add(target)
                    queue.append(target)
        return seen

    steps = 0

    def related(p: int, q: int) -> bool:
        nonlocal steps
        origin = (p, p, q)
        goal = (p, q, q)
        seen = {origin}
        queue = [origin]
        while queue:
            a, b, c = queue.pop()
            for a2 in follow[a]:
                for b2 in follow[b]:
                    shared = labels[a2] & labels[b2]
                    if not shared:
                        continue
                    for c2 in follow[c]:
                        steps += 1
                        if steps > MAX_PRODUCT_STEPS:
                            raise PatternTooComplex
                        if not shared & labels[c2]:
                            continue
                        state = (a2, b2, c2)
                        if state == goal:
                            return True
                        if state not in seen:
                            seen.add(state)
                            queue.append(state)
        return False

    edges: dict[int, list[int]] = {state: [] for state in cyclic}
    for p in cyclic:
        for q in reachable(p):
            if q in cyclic and component_of[q] != component_of[p] and related(p, q):
                edges[p].append(q)

    # Relacja prowadzi zawsze do późniejszej składowej, więc graf jest acykliczny.
    longest: dict[int, int] = {}

    def chain(state: int) -> int:
        if state not in longest:
            longest[state] = 1 + max((chain(target) for target in edges[state]), default=0)
        return longest[state]

    return max((chain(state) for state in cyclic), default=0)
