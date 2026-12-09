# ADR-0007: Deklaratywny rejestr integracji

**Status:** przyjęte · **Data:** 2026-12-09

## Kontekst

Workflow może wywołać callback hosta Runtime, ale nie ma obecnie wspólnego katalogu kontraktów. Builder nie zna stabilnej wersji akcji, a Blueprint nie powinien przechowywać URL-i, sekretów ani kodu wykonawczego.

## Decyzja

- Rejestr zawiera ścisłe manifesty JSON: namespaced ID, SemVer, zgodność Runtime, status, typ, deklarowane limity, auth metadata, akcje, triggery oraz typowane pola wejścia/wyjścia.
- Manifest może zawierać tylko metadane nazw poświadczeń; nie przechowuje ich wartości i nie wskazuje entrypointów. Katalog jest zaufanym, wersjonowanym zasobem Business Studio, nie uploadem użytkownika.
- Nowe kroki Blueprint przypinają provider ID, dokładną wersję i action ID. Walidator sprawdza pin, action, pola i typy.
- Runtime wywołuje nową akcję tylko przez mapę hosta pod kluczem `provider@version:action`. Stare kroki i callbacki `RuntimeConfig.integrations` pozostają kompatybilne.
- Rejestr nie oznacza, że provider jest skonfigurowany. Bez hostowego callbacku wywołanie kończy się kontrolowanym błędem. Limity w manifeście są deklaratywne do czasu egzekwowania ich przez konektor.
- Connection Manager, SSRF-safe REST, webhooki i konkretne providery są odrębnymi podetapami. Żadna integracja nie może niejawnie wysłać danych do zewnętrznej usługi.

## Konsekwencje

- Katalog jest testowalny i konsumowany przez Builder, a aplikacje zachowują niezależność od kodu Buildera.
- Blueprint publikuje stabilny pin, a host może jawnie dostarczyć kompatybilny wykonawca.
- Obecny pusty katalog jest prawidłowym stanem; nie dodajemy przykładowego providera udającego działającą integrację.
- Wykonanie integracji w Live Preview pozostaje niedostępne bez hostowego konektora. To ograniczenie musi być widoczne w Builderze.
