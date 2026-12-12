# Etap 9 — Business Modules & Template Library

**Aktualny status (2026-12-12, `main` po PR #311):** Etap 9 pozostaje w toku. W `main` są CRM 1.4.0, szablon CRM sprawdzany w rzeczywistym Runtime (#294), katalog importowanych szablonów (#308), E2E relacji (#293) oraz testy konfiguracji i aktualizacji modułów. Igor ręcznie potwierdził na Pi start z szablonu, rolę Administratora, zapis kontaktu i działanie przycisków. Nie potwierdzono pełnego odbioru cyklu konfiguracji/aktualizacji ani wdrożenia produkcyjnego/testowego przez Deployment Manager. Otwarte zadanie: #263, łączona oś aktywności CRM i historii CRUD; nie wolno przedstawiać niezweryfikowanego `actor_user_id` jako osoby przed SEC-02. Szczegóły w [`PROJECT_STATUS.md`](../PROJECT_STATUS.md) i trackerze #229. Poniższe tabele i dzienniki są częściowo historyczne; sprawdź PR-y/issues na GitHub przed użyciem ich jako bieżącego statusu.

## Stan kryteriów końcowych (po PR #209; konfiguracja #231 i rola Administrator #236 dopisane później)

Sprawdzono przez GitHub API, że wszystkie wymienione PR-y są scalone do `main`.

| Kryterium | Kod w `main` | Testy automatyczne | Odbiór ręczny |
| --- | --- | --- | --- |
| Wyszukanie modułów, wersje, zakres zmian, bezpieczna instalacja | katalog, plan instalacji, transakcyjna instalacja do szkicu (9.1–9.3) | backend i Vitest; E2E: dodanie CRM v1.3.0 do projektu, plan instalacji i aktywacji (#207); konfiguracja modułu przy instalacji i po niej (#231, sekcja 9.9) | Niewykonany |
| Moduły przypięte do wersji, kompatybilne z Runtime, aktualizacja bez niejawnych zmian | piny wersji w manifestach, cykl życia modułów (9.7) | backend i Vitest; E2E aktualizacji w Builderze na syntetycznych manifestach testowych (#243): addytywna aktualizacja zachowuje zmiany projektu, niezgodna konfiguracja niczego nie zmienia; E2E aktualizacji `business.crm` 1.3.0 → 1.4.0 z własnym polem klienta (#255, sekcja 9.11) | Niewykonany |
| CRM jako rzeczywisty, przetestowany moduł referencyjny | `business.crm` 1.0.0–1.4.0 (9.4, 9.8; ustawienia 1.4.0 z #255) | backend z prawdziwym workerem Preview; E2E szablonu CRM w Preview (#159), stron CRM po ponownej aktywacji (#207) oraz konfiguracji CRM z wpływem na pulpit w Live Preview (#255) | Niewykonany |
| Szablony i import/eksport bez danych klientów, sekretów i licencji | ścisłe manifesty szablonów i pakietów oraz trwały katalog Buildera (9.5–9.6) | backend i Vitest; E2E eksportu i importu do nowego szkicu (#245), trwałość katalogu, wyszukiwanie, kategorie, tworzenie projektu i usuwanie wpisu (#262) | Częściowo — import/eksport #245 oraz trwały katalog #262; dalszy odbiór 9.6 otwarty |
| Projekt z szablonu działa w Live Preview i da się go wdrożyć | szablony w oknie „Nowy projekt” (#159), rola Administrator w projekcie z szablonu (#236) | E2E Preview (#159); E2E publikacji, wdrożenia testowego, kontroli zdrowia i rollbacku projektu z szablonu w symulacji Deployment Managera (#244). Brak testu z prawdziwym kontenerem Runtime | Niewykonany |
| Dezaktywacja modułu i izolacja stanu między projektami (zadanie z kolejki) | dezaktywacja w Runtime (#60), odświeżanie panelu Moduły przy zmianie projektu (#59) | E2E: wyłączenie modułu ukrywa jego strony w Preview, nowy projekt bez przeładowania nie dziedziczy stanu modułów ani modelu, powrót do projektu A zachowuje stan, ponowna aktywacja (#207) | Niewykonany |

Otwarte ograniczenia:
- Konfiguracja modułu: mechanizm jest sprawdzony w E2E na syntetycznym manifeście testowym (sekcja 9.9) i na CRM 1.4.0 (sekcja 9.11). Wersje CRM 1.0.0–1.3.0 nie mają ustawień; szablon „CRM dla firmy usługowej” nadal przypina 1.0.0.
- Brak testu na fizycznym Raspberry Pi i ręcznego odbioru Buildera i Runtime Preview.

## Kolejność prac

1. **9.1 Rejestr manifestów** — ścisły kontrakt, katalog zaufanych manifestów, kompatybilność Runtime, dokładne zależności, walidacja wkładu Blueprintu i API podglądu. Bez wykonywania kodu modułu.
2. **9.2 Katalog w Builderze** — wyszukiwanie, kategorie, wersje, kompatybilność, zależności, zakres zmian i wyraźne stany pusty/błąd.
3. **9.3 Instalacja do projektu** — transakcyjne dodanie wkładu do szkicu, zapis dokładnych pinów i konfiguracji bez sekretów; aktualizacje i usuwanie wymagają osobnych, chronionych operacji.
4. **9.4 CRM referencyjny** — kompletny moduł biznesowy oparty wyłącznie na funkcjach wspieranych przez Blueprint i Runtime, z testami od modelu do Live Preview.
5. **9.5 Biblioteka szablonów** — szablony z pinned modules i walidacją przed utworzeniem projektu.
6. **9.6 Import i eksport** — zapis projektu jako szablonu oraz walidowany import/eksport z usuwaniem danych i sekretów.
7. **9.7 Cykl życia modułów** — konfiguracja, aktywacja/dezaktywacja i aktualizacja/odinstalowanie z zachowaniem zmian klienta oraz kontrolą destrukcyjnych skutków.
8. **9.8 Domknięcie CRM** — typowane tagi, pola własne, audyt operacji danych oraz ergonomiczna oś aktywności po uzgodnieniu zgodnych kontraktów Blueprint/Runtime.
9. Kolejne moduły realizować według wartości biznesowej i zależności.

## 9.7 — cykl życia modułów (kod scalony; odbiór otwarty)

- Dodano podgląd aktualizacji przypiętego modułu oraz endpoint zastosowania planu. Podgląd nie zapisuje zmian; zastosowanie wymaga jawnego potwierdzenia, oczekiwanej rewizji projektu i zapisuje jedną rewizję szkicu.
- Aktualizacja wymaga dostępnych i zgodnych manifestów, poprawnego SHA przypiętej wersji, zaufanego spisu ownership, kompatybilnego Runtime, niezmienionego grafu dokładnych zależności oraz zgodnej konfiguracji. Nieznane ownership blokuje aktualizację.
- Aktualizacja zachowuje zmienione strony w całości oraz własne pola, etykiety, właściwości encji i kolejność pól. Podgląd wymienia zachowane elementy i wyjaśnia, że zmiany manifestu na zachowanej stronie nie zostaną zastosowane. Nowe, opcjonalne pola modułu są dodawane po istniejących polach.
- Zmiana kształtu lub usunięcie istniejącego pola, kolizja nowego pola, usunięcie wkładu oraz zmiana wkładu ról/workflow w szkicu blokują aktualizację. Zachowane pola i strony nadal przechodzą walidację kompletnego Blueprintu przed zapisem.
- W tej iteracji dozwolone są wyłącznie addytywne wkłady. Usunięcie encji/strony/roli/workflow, zmiana istniejących ograniczeń pól, nowe wymagane pole w istniejącej encji, zmiana istniejących uprawnień ról i logiki workflow są blokowane. Nowe opcjonalne pola nie uruchamiają migracji ani nie zmieniają aktywnych wydań i baz.
- Dodano `business.crm@1.1.0`: opcjonalne pole `website` firmy oraz jego kolumnę i pole formularza. Zmiana została sprawdzona przez ten sam plan i API aktualizacji co moduły projektów.
- Builder pokazuje dokładny zakres dodanych, zmienionych i usuwanych wkładów, wymaga zaznaczenia potwierdzenia i ostrzega, że publikacja może wymagać osobnej migracji.
- Dodano edycję niesekretnej konfiguracji przypiętego modułu: `PUT /api/projects/{project_id}/modules/{module_id}/configuration` wymaga rewizji, dokładnego przypiętego manifestu i pełnej walidacji typów oraz ograniczeń. Zmiana zapisuje nową rewizję szkicu; identyczne ustawienia są idempotentne. Builder udostępnia pola formularza zgodne ze schematem.
- Manifest może deklaratywnie mapować pole konfiguracji na właściwość komponentu z własnego eksportu. Walidacja sprawdza stronę, komponent, właściwość, typ i opcje; dowolne ścieżki JSON i kod wykonywalny są niedozwolone. Instalacja, konfiguracja i aktualizacja materializują wartości w zwykłych właściwościach Blueprintu, które renderuje Runtime bez wczytywania manifestu.
- Pola konfiguracji bez mapowania pozostają zapisane, ale nie wpływają na Runtime; Builder pokazuje ten brak efektu. Zmiana konfiguracji blokuje się, jeśli docelowa właściwość została ręcznie zmieniona w projekcie. Aktualizacja modułu zachowuje istniejące wartości konfiguracji.
- Fingerprint manifestu bez nowych mapowań zachowuje dotychczasowe bajty kanonicznego modelu, aby aktualizacja schematu nie unieważniała wcześniejszych pinów.
- Nowe instalacje i projekty z szablonu zapisują własność wkładów z manifestu; aktualizacja addytywna odświeża spis. Starsze piny bez inwentarza nie mogą być aktywowane/dezaktywowane, bo ownership nie jest odgadywany po nazwach.
- Aktywacja/dezaktywacja to jawna, wersjonowana zmiana szkicu. Podgląd sprawdza dokładny manifest, zależności i odwołania w Blueprint; blokuje zmianę, gdy aktywny moduł zależy od wyłączanego albo pozostałe strony, role lub workflow utraciłyby referencje. Wyłączenie ostatniej roli administratora jest blokowane.
- Runtime filtruje wkłady wyłączonych modułów ze skutecznego Blueprintu i sprawdza referencje przed obsługą. Schemat zapisany w Blueprint i tabele SQLite/PostgreSQL pozostają zachowane; dezaktywacja nie usuwa tabel ani danych. Ponowne włączenie jest możliwe po spełnieniu zależności.
- Zwykły zapis szkicu i przywracanie historii nie mogą zmienić przypięcia ani stanu modułu z pominięciem API katalogu. Zmiana nadal wymaga oczekiwanej rewizji i jawnego potwierdzenia planu.
- Bezpieczne odłączenie usuwa wyłącznie pin katalogu. Zapisany plan sprawdza dokładny manifest, zależności, zgodność i walidację Blueprintu; zmiana wymaga jawnego potwierdzenia i rewizji projektu. Żadne strony, role, workflow, encje ani rekordy nie są usuwane. Moduły zależne blokują odłączenie; moduł wyłączony trzeba najpierw aktywować, by odłączenie nie przywróciło ukrytych funkcji.
- Starszy pin bez spisu ownership pozostawia cały projekt i dane bez zmian poza usunięciem pinu. Plan nie zgaduje, które elementy były pierwotnie dostarczone przez moduł; Builder pokazuje to ograniczenie.
- Test wydań potwierdza, że zmiana wersji modułu w kolejnym wydaniu nie zmienia Blueprintu ani pinu wcześniejszego, niezmiennego wydania.
- **PR #59–#61 są scalone do `main`.** #59: stan panelu Moduły odseparowany kluczem projektu i testem A/B; #60: Runtime activation/deactivation; #61: domknięcie CRM/audytu. Nie wykonywano destrukcyjnego usuwania schematu ani danych.
- Aktualizacja działa wyłącznie w szkicu Buildera. Nie uruchamia kodu ani SQL manifestu i nie zmienia wdrożonych aplikacji, danych Runtime lub opublikowanych wydań.

### Weryfikacja 9.7 (lokalna, Windows)

- Backend po integracji Dot/aktywacji: **317 passed, 5 skipped**; pominięte testy wymagają `TEST_DATABASE_URL` dla PostgreSQL.
- Vitest: **248 passed** w 36 plikach. TypeScript wszystkich czterech projektów i buildy Buildera/Runtime UI — zaliczone.
- `git diff --check` — zaliczone. Pozostają ostrzeżenia deprecacyjne OpenTelemetry, `starlette.testclient`/httpx i Vite CJS API.
- Nie wykonano GitHub Actions/CI, ręcznego odbioru w przeglądarce ani testu na fizycznym Raspberry Pi.
- Kolejność merge została zachowana: PR #59 Dot, PR #60 aktywacja, następnie PR #61 CRM. GitHub nie pokazuje otwartych PR dla tego stosu.

## 9.6 — przenośne pakiety szablonów

- Dodano ścisły format `business-studio.template` w wersji 1 oparty o pełny Blueprint. Import sprawdza aktualny schemat, możliwość publikacji, dokładne wersje i SHA-256 manifestów modułów oraz kompletny graf zależności.
- Eksport odbywa się z zapisanego projektu. Zastępuje nazwę/opis projektu nazwą/opisem szablonu, czyści `theme.logo_text` i usuwa domyślne wartości pól encji. Zwraca wyłącznie ścieżki usuniętych wartości.
- Przed eksportem Builder wymaga jawnego potwierdzenia ręcznego przeglądu. Skan blokuje typowe adresy e-mail i telefony, prywatne IP/hosty, sekrety, tokeny, klucze licencyjne, sekrety w URL, prywatne klucze oraz popularne struktury rekordów. Zawartość JSON nie jest wykonywana.
- Builder pobiera szablon jako JSON. Import przyjmuje plik do 2 MiB, odrzuca zduplikowane klucze JSON, wymaga potwierdzenia pochodzenia i przeglądu, waliduje pakiet ponownie po stronie serwera i tworzy nowy szkic. Nie nadpisuje istniejącego projektu, nie wykonuje migracji i nie dodaje pliku do zaufanego katalogu manifestów.
- Ograniczenia: skanowanie jest heurystyczne i nie wykryje każdej nazwy klienta, danych wpisanych jako zwykły tekst ani każdego nieznanego formatu rekordu. Ręczny przegląd Blueprintu przed udostępnieniem pliku pozostaje wymagany.

### Trwały katalog importowanych szablonów

- Zatwierdzone pakiety trafiają do lokalnej bazy rejestru projektów Studio i pozostają dostępne po restarcie Buildera. Katalog jest wspólny dla projektów tej instalacji; obecny model Buildera nie zapewnia indywidualnych kont ani katalogów użytkowników.
- Lista pokazuje metadane i ponownie sprawdza integralność SHA-256, bezpieczeństwo pakietu oraz zgodność modułów z bieżącym Runtime. Nie zwraca treści pakietu przez endpoint listy.
- Katalog ma limity 50 wpisów i 16 MiB łącznie; pojedynczy pakiet nie może przekraczać 2 MiB. Usunięcie wpisu nie kasuje projektów wcześniej utworzonych jako niezależne kopie.
- Plik jest weryfikowany po stronie serwera. Import z Buildera przekazuje oryginalny JSON, aby backend mógł wykryć powtórzone klucze, które `JSON.parse` w przeglądarce normalizuje.
- Brak indywidualnych kont użytkowników i pełnego `user_id` pozostaje ograniczeniem SEC-02; szablony nie powinny zawierać sekretów ani rzeczywistych danych klientów. Nie zmieniono CCRM, Smart Home Registry, wdrożeń ani baz klientów.

### Weryfikacja 9.6 (lokalna, Windows)

- Backend: **282 passed, 5 skipped**; pominięte testy wymagają `TEST_DATABASE_URL` dla PostgreSQL.
- Frontend Vitest: **214 passed** w 30 plikach. TypeScript wszystkich czterech projektów i produkcyjne buildy Buildera oraz Runtime UI: zaliczone.
- Ruff backendu i `git diff --check`: zaliczone.
- Pozostają ostrzeżenia deprecacyjne z OpenTelemetry i `starlette.testclient`/httpx; Vite wypisuje ostrzeżenie o CJS API.
- Import/eksport z gałęzi tej pracy znalazł się w scalonym PR #56; integracja zakresu 9.6 i części 9.7 trafiła do `main` przez PR #58.
- Nie wykonano GitHub Actions/CI ani ręcznego odbioru w przeglądarce; nie uruchamiano `act` ani testów na fizycznym Raspberry Pi.

## 9.1 — zrealizowane na bieżącej gałęzi

- Dodano ścisły manifest JSON `manifest_version: 1`: ID, SemVer, opis, kategoria, ikona, zakres Runtime, dokładne zależności, niesekretna konfiguracja, deklaratywne zasoby CRUD, możliwości Runtime oraz wkłady encji, stron, ról i workflow.
- Wkład modułu i wszystkich jego zależności jest walidowany istniejącym walidatorem Blueprintu. Rejestr wykrywa brakujące manifesty, cykle, konflikt dwóch wersji tej samej zależności, niezgodność Runtime i brak możliwości.
- Katalog czyta wyłącznie dołączone manifesty JSON. Nie uruchamia kodu, poleceń SQL ani zewnętrznych paczek. Dla pustego katalogu zwraca pustą listę, bez modułów demonstracyjnych.
- Dodano API tylko do odczytu: lista katalogu, dokładny manifest i kolejność planu instalacyjnego. `changes_data: false` informuje, że plan nie wykonuje operacji.
- Dodano widok katalogu do narzędzi Buildera: karty, wyszukiwanie bez polskich znaków, kategorie, wersja, zakres Blueprintu, zgodność Runtime, zależności i podgląd kolejności instalacji.
- Pusty katalog wyjaśnia, że nie ma jeszcze ukończonych modułów; ekran nie pokazuje danych demonstracyjnych.
- Dodano ADR-0006 i testy kontraktu, konfiguracji, SemVer, zależności, walidacji wkładu, API, filtrowania i stanów widoku.

### Ograniczenia 9.1

- W repozytorium nie ma jeszcze ukończonego modułu biznesowego; katalog produkcyjny jest pusty.
- Ręcznego odbioru widoku w przeglądarce nie wykonano zgodnie z prośbą użytkownika, który zastrzegł samodzielne klikanie.
- Endpoint planu pozostaje tylko do odczytu. Oddzielny endpoint instalacji zapisuje wyłącznie rewizję szkicu Buildera.
- Brak migracji wykonywanych przez moduły. Zmiany schematu pozostają pod kontrolą istniejącego modelu Blueprint/Runtime.
- Aktualizacja, konfiguracja po instalacji, aktywacja/dezaktywacja, usunięcie oraz przypięcie modułów do opublikowanego wydania nie są jeszcze zaimplementowane.

## 9.3 — transakcyjna instalacja do szkicu

- Blueprint przechowuje listę unikalnych przypięć modułu: ID, dokładną wersję SemVer, SHA-256 kanonicznego manifestu i ograniczoną konfigurację bez kluczy sekretów.
- `POST /api/projects/{project_id}/modules/{module_id}/install` wymaga rewizji projektu. Rozwiązuje i sprawdza cały graf zależności, zgodność Runtime, konfigurację i kolizje identyfikatorów; nie nadpisuje istniejących encji, stron, ról ani workflow.
- Eksporty modułu i piny trafiają razem do nowej, niezmiennej rewizji przez transakcyjny `ProjectStore.save`. Niepoprawny Blueprint, nieaktualna rewizja, projekt zarchiwizowany lub konflikt wersji nie zmieniają szkicu. Ponowienie instalacji już obecnego pinu jest idempotentne.
- Katalog Buildera pokazuje zakres zmian, formularze konfiguracji, stan przypiętej wersji oraz dodaje moduł dopiero po zapisie bieżących edycji. Instalacja nie uruchamia SQL ani kodu modułu i nie zmienia wdrożonych aplikacji ani danych klientów.
- Pozostają poza zakresem tego podetapu: zmiana konfiguracji już zainstalowanego modułu, aktualizacja, aktywacja/dezaktywacja, odinstalowanie oraz instalacja do wydania. Nie deklarujemy ukończenia całego cyklu życia modułu.

### Weryfikacja 9.3 (lokalna)

- Backend: **263 passed, 5 skipped**; pominięte testy wymagają `TEST_DATABASE_URL` dla PostgreSQL.
- Vitest: **207 passed** w 28 plikach.
- TypeScript wszystkich czterech projektów, produkcyjny build Buildera, pełny Ruff backendu i `git diff --check`: zaliczone.
- Dwa ostrzeżenia deprecacyjne z OpenTelemetry i `starlette.testclient`/httpx pozostają.
- Commit `3f8665f` jest wypchnięty. GitHub PR connector zwrócił 403 `Resource not accessible by integration`, dlatego PR i CI jeszcze nie istnieją. Weryfikacja UI w przeglądarce pozostaje niewykonana zgodnie z prośbą użytkownika, a test fizycznego Raspberry Pi nie był możliwy.

## 9.4 — moduł referencyjny CRM

- Dodano zaufany manifest `business.crm@1.0.0` z firmami, kontaktami, aktywnościami/zadaniami i szansami sprzedaży. Pola i opcje wyświetlane użytkownikowi są opisane po polsku.
- Moduł dostarcza pięć stron z pulpitowymi wskaźnikami, tabelami, wyszukiwaniem, formularzami i powiązaniami rekordów. Wszystkie widoki korzystają z komponentów już obsługiwanych przez wspólny Builder/Runtime renderer.
- Dodano role `crm_manager`, `crm_sales` i `crm_viewer`; Runtime egzekwuje CRUD i ukrywa strony poza listą roli. Wszystkie zakresy rekordów są `all`; indywidualne konta, przypisanie opiekuna oraz zakres `own` czekają na SEC-02.
- Test akceptacyjny instaluje pakiet do projektu, publikuje walidowalny Blueprint, uruchamia izolowany proces Live Preview i wykonuje tworzenie/odczyt/aktualizację/usunięcie danych syntetycznych przez API Runtime. Sprawdza też wyszukiwanie, relacje `restrict`/`set_null`, NIP unikalny, granice pola, RBAC i sprzątanie Preview.
- Szczegóły: [moduł referencyjny CRM](../modules/CRM_REFERENCE_MODULE.md).

### Ograniczenia i stan 9.4

- To działający, deklaratywny rdzeń referencyjny, a nie pełny CRM gotowy dla klienta. Blueprint/Runtime nie obsługują jeszcze tagów, pól własnych, eksportu/importu, historii poprzednich wartości, indywidualnych opiekunów ani przypomnień wykonywanych przez trwałą kolejkę.
- Brak powiązania właściciela rekordu i pełnego modelu tożsamości oznacza, że nie wolno traktować ról demonstracyjnych Preview jako produkcyjnego systemu użytkowników.
- Ręcznego odbioru Buildera/Runtime w przeglądarce nie wykonano zgodnie z prośbą, by nie używać przeglądarki.
- Rdzeń 9.4 spełnia kryterium rzeczywistego modułu referencyjnego: manifest jest instalowany, Blueprint walidowalny, operacje danych działają w Preview, a role są egzekwowane. Braki dotyczące tożsamości, audytu, tagów, pól własnych i importu/eksportu pozostają otwartymi wymaganiami produktu; są jawnie opisane i nie blokują rozpoczęcia szablonów.

### Weryfikacja 9.4 (lokalna, Windows)

- Backend: **264 passed, 5 skipped**; pominięte testy wymagają osobnego PostgreSQL z `TEST_DATABASE_URL`.
- Test CRM uruchomił prawdziwy worker Live Preview i wykonał na izolowanej bazie syntetyczne operacje firmy, kontaktu, aktywności i szansy, w tym aktualizację, wyszukiwanie, ograniczenia DB i RBAC.
- Vitest: **207 passed** w 28 plikach. TypeScript wszystkich czterech projektów, buildy Buildera i Runtime UI, Ruff i `git diff --check` — zaliczone.
- Pozostają ostrzeżenia deprecacyjne OpenTelemetry, Starlette/httpx oraz komunikat Vite o CJS API.
- Nie wykonano CI, testu na Raspberry Pi ani ręcznego odbioru w przeglądarce. Docker/Act nie są dostępne lokalnie; PR/CI wymagają wypchniętej gałęzi i działania GitHub Actions.

## 9.5 — biblioteka szablonów i nowy projekt

- Dodano ścisłe manifesty szablonów JSON. Każdy szablon wskazuje dokładne wersje modułów, motyw i metadane; nie przyjmuje rekordów, sekretów ani własnego wykonywalnego kodu.
- Dodano katalog, widok szczegółów i plan instalacji. Przed utworzeniem Builder pokazuje dokładne piny modułów, liczbę i listę encji, stron i ról oraz liczbę workflow. Brak lub niezgodność przypiętej zależności oznacza stan niedostępny i blokuje utworzenie.
- Manifest `crm-services@1.0.0` przypina `business.crm@1.0.0`. Utworzenie z niego przez Builder zapisuje nowy projekt z rewizją 1, prawidłowym motywem i walidowalnym Blueprintem. Aktywacja projektu następuje dopiero po otrzymaniu zapisanego projektu.
- Katalog jest dostępny z ekranu startowego Buildera przez „Utwórz z szablonu”; użytkownik może też wybrać pusty projekt. Widok katalogu ma stany ładowania, błędu z ponowieniem, pustego katalogu i niedostępnych zależności.
- Utworzenie projektu nie kopiuje rekordów ani sekretów i nie modyfikuje innych szkiców, wdrożeń ani baz klientów. Źródłem szablonów są wyłącznie dołączone, zaufane manifesty repozytorium; dodanie szablonu w interfejsie i import/eksport są zakresem 9.6.
- Etap 9.5 nie zmienia udokumentowanych ograniczeń CRM 9.4: model użytkowników/`own`, pola własne, audyt zmian, import danych oraz przypomnienia trwałej kolejki pozostają niezaimplementowane.

### Weryfikacja 9.5 (lokalna, Windows)

- Vitest: **210 passed** w 29 plikach.
- TypeScript wszystkich czterech projektów, produkcyjne buildy Buildera i Runtime UI, Ruff i `git diff --check` — zaliczone.
- Pełny backend: **268 passed, 5 skipped**; pominięte testy wymagają `TEST_DATABASE_URL` dla PostgreSQL. API test szablonów: **4 passed**.
- Biblioteka szablonów została scalona do `main` przez PR #55.
- PR/CI, ręczny odbiór przeglądarkowy i test fizycznego Raspberry Pi nie wykonane. Użytkownik klika UI samodzielnie; Docker/Act nie są dostępne w tym środowisku.

### Weryfikacja 9.1

- `pytest backend/tests/test_modules.py backend/tests/test_foundation.py -q`: **32 passed**.
- Pełny backend `pytest -q`: **255 passed, 5 skipped**; 5 pominiętych testów wymagają `TEST_DATABASE_URL` dla PostgreSQL.
- Frontend Vitest: **204 passed** w 28 plikach.
- TypeScript wszystkich czterech projektów (Builder, Runtime UI, renderer, komponenty) i produkcyjny build Buildera: zaliczone.
- Ruff dla całego backendu i `git diff --check`: zaliczone.
- CI, ARM64, wizualny odbiór i fizyczne wdrożenie: **jeszcze niewykonane**.
- Pytest zgłasza dwa istniejące ostrzeżenia deprecacyjne z OpenTelemetry i `starlette.testclient`/httpx.
- Testy zgłaszają istniejące ostrzeżenia deprecacyjne OpenTelemetry i `starlette.testclient`/httpx.

## Kryteria końcowe Etapu 9

- Builder pozwala znaleźć moduły, sprawdzić wersje i zakres zmian oraz bezpiecznie instalować je do projektu.
- Moduły są przypięte do wersji wydania, kompatybilne z Runtime i aktualizowane bez niejawnej zmiany aplikacji klienta.
- CRM jest rzeczywistym, przetestowanym modułem referencyjnym.
- Szablony i import/eksport nie zawierają danych klientów, sekretów, licencji produkcyjnych ani prywatnych adresów.
- Działający projekt można uruchomić w Live Preview i wdrożyć przez istniejący proces bez kodowania aplikacji od zera.

## Otwarte ryzyka

- Integracja modułów z Runtime wymaga jawnego modelu ownership zmian, aby aktualizacja standardowego modułu nie nadpisywała konfiguracji klienta.
- Własne rozszerzenia modułów i migracje danych nie mogą być sprowadzone do bezpiecznego manifestu bez osobnego kontraktu. Nie dodawać w tej iteracji wykonywalnych hooków.

## 9.8 — status bieżący: tagi, historia i aktywności kontaktu

- CRM `1.2.0` dostarcza typowane tagi; CRM `1.3.0` dodaje tabelę aktywności kontaktu na stronie kontaktów. Wybór kontaktu jest obowiązkowy, filtr działa po stronie Runtime, a kolejność wynika z `due_at` malejąco. Poprawiono też filtrowanie równości w Runtime, aby identyfikatory relacji przekazywane w URL były konwertowane do bezpiecznego typu całkowitego.
- Tabele obsługują filtr dokładnej przynależności do listy tagów, bez rozróżniania wielkości liter. Builder oferuje tylko operator „Zawiera dokładny tag”; Blueprint i Runtime odrzucają inne operatory dla tagów. SQLite używa `json_each`, a PostgreSQL — `jsonb_array_elements_text`; sortowanie po tagach nadal jest wyłączone.
- Wspólny komponent tabeli otrzymuje opcję `filter_required`. Blueprint odrzuca tę opcję bez interaktywnego filtra relacji; Runtime nie wysyła zapytania bez wyboru relacji. Chroni to przed przypadkowym pokazaniem listy wszystkich aktywności.
- Oś pokazuje rekordy `crm_activity`, nie historię CRUD kontaktu. Połączenie obu strumieni, ręczny odbiór UI, CI/PostgreSQL oraz pełne SEC-02 pozostają otwarte. Historia zmian nie zastępuje indywidualnych kont ani audytu produkcyjnego.
- Pola własne CRM dodaje się do encji przez Data Model Builder i wybiera dla tabel/formularzy. Test syntetycznego Live Preview sprawdza pole `industry_segment` od zapisu i ponownego odczytu szkicu po utworzenie i odczyt rekordu Runtime. Aktualizacja modułu zachowująca pola klienta jest objęta osobnym testem cyklu życia.
- Po dodaniu filtra tagów pełny backend: **330 passed, 6 skipped**; pominięte testy wymagają PostgreSQL przez `TEST_DATABASE_URL`.
- Vitest: **255 passed** w 36 plikach. TypeScript wszystkich czterech projektów, buildy produkcyjne Buildera i Runtime UI — zaliczone. Pozostają ostrzeżenia deprecacyjne OpenTelemetry, Starlette/httpx i Vite CJS API.
- Zmiana jest zweryfikowana lokalnie na gałęzi CRM stosowanej na aktywacji z poprawką Dot; CI i ręczny odbiór przeglądarkowy nie zostały wykonane. Merge pozostaje ręczny.
- Brak wdrożenia testowego i odbioru użytkownika oznacza, że etap nie jest ukończony po 9.1.

## 9.8 — historia zmian Runtime (częściowo ukończone)

- Runtime zapisuje zdarzenia `created`, `updated` i `deleted` do wewnętrznej tabeli `business_studio_record_audit`. Zdarzenie i CRUD są zatwierdzane w tej samej transakcji; awaria zapisu historii cofa również zmianę biznesową.
- Historia przechowuje nazwę encji i rekord, czas, aktualny `RuntimePrincipal.user_id` i rolę, właściciela rekordu, zmienione pola oraz migawki przed/po. Aktualizacja zapisuje tylko różniące się pola. Zdarzenia CRUD z workflow przechodzą przez ten sam `RecordStore` i są audytowane.
- `GET /api/runtime/{entity}/{record_id}/history` wymaga uprawnienia `READ` tej encji. Zakres `own` filtruje także historię po zapisanym właścicielu, również po usunięciu rekordu. Wyniki są stronicowane (maks. 100 na stronę; offset do 5000).
- Migawki większe łącznie niż 64 KiB nie są obcinane: pola zmian zostają, obie migawki mają wartość `null`, a `snapshot_complete=false` sygnalizuje brak pełnych wartości.
- `actor_user_id` jest identyfikatorem przekazanym przez bieżącą warstwę hosta, nie dowodem tożsamości konkretnej osoby. Wspólny token na rolę i brak pełnego SEC-02 pozostają ograniczeniem; wpisy nie rozwiązują ani nie zamykają SEC-02.
- Tabele Runtime mają teraz ogólny panel historii rekordu; Builder nie ma historii rewizji Blueprintu powiązanej z historią danych. Dziennik nie ma polityki retencji. Nie należy deklarować zgodności regulacyjnej ani gotowości produkcyjnej; trzeba określić retencję, backup i ochronę danych w Etapie 12.
- Pola własne CRM korzystają z istniejącego edytora modelu danych jako zwykłe pola encji; aktualizacja modułu zachowuje dodane pola i kolejność. Nie ma osobnego typu pola własnego CRM.
- Pierwotny audyt 9.8 pozostawił tagi otwarte z powodu braku relacji wiele-do-wielu. Późniejsze wydanie CRM `1.2.0` dostarcza walidowane pola list tagów bez niejawnej relacji wiele-do-wielu.
- **Weryfikacja lokalna audytu 9.8:** pełny backend **310 passed, 5 skipped** (testy pominięte wymagają PostgreSQL przez `TEST_DATABASE_URL`); po końcowej zmianie filtrowania historii testy Runtime **54 passed**. Ruff i `git diff --check` zaliczone. Pozostają ostrzeżenia deprecacyjne OpenTelemetry i Starlette/httpx.
- CRM 9.8 został scalony do `main` przez PR #61 po PR #59 (poprawka Dot) i #60 (aktywacja Runtime). Pełny lokalny test zestawu CRM i aktywacji przechodził przed scaleniem; PostgreSQL zależy od `TEST_DATABASE_URL`, a ręczny odbiór Buildera/Runtime Preview pozostaje otwarty.
- Renderer Runtime pokazuje przy tabeli akcję „Historia”; panel pobiera historię dla aktywnej roli, jest stronicowany i bezpiecznie renderuje wartości jako tekst. Ekran pokazuje jawne ograniczenie: na razie nie przewija dalej niż do offsetu 5000. Nie wykonano kontroli w przeglądarce zgodnie z wcześniejszą prośbą.
- Weryfikacja UI 9.8: Vitest **224 passed** w 30 plikach; TypeScript komponentów, renderera, Buildera i Runtime UI; produkcyjne buildy obu aplikacji — zaliczone. Pozostaje ręczne sprawdzenie wyglądu i zachowania w przeglądarce.

## Integralność wkładów paczki szablonu i aktywacji modułu (częściowe utwardzenie)

Źródło: zdalna gałąź `codex/stage-9-template-pin-integrity` (commity `3b85ee4`, `7e1fdd1`, `7f593db`), przeniesiona na świeżą gałąź od `main` bez zmian w oryginalnej gałęzi. Pliki tej zmiany nie były modyfikowane w `main` od bazy gałęzi (`8a67494`, PR #116), więc poprawka nie została zastąpiona przez PR #117–#122. Pominięto zmiany samego formatowania istniejącego kodu i testów.

Luka na `main` (potwierdzona testami gałęzi uruchomionymi na kodzie `main`: 18 niepowodzeń): import pakietu przyjmował pin modułu z dowolnym spisem wkładów (`contributions`). Wyłączony moduł z podrobionym spisem mógł ukryć w Runtime cudze encje, strony, role lub workflow, a pin bez spisu albo ze zmienionym spisem był zgłaszany przez aktywację jako bezpieczny no-op. Eksport wydawał pakiety, których import i tak by nie przyjął.

Zmiana:

- Import wymaga dla każdego pinu kompletnego spisu wkładów dokładnie zgodnego z zaufanym manifestem. Brakujący, pusty lub zmieniony spis jest odrzucany; własność zasobów nie jest wyprowadzana z nazw.
- Dla modułów wyłączonych w pakiecie importer sprawdza zależności aktywnych modułów oraz efektywny Blueprint Runtime po ukryciu wkładów; odrzuca pakiet z nieprawidłowymi odwołaniami albo bez aktywnej roli administratora.
- Aktywacja weryfikuje manifest i spis wkładów przed rozpoznaniem no-op.
- Eksport stosuje tę samą walidację co import (`422` dla starszego pinu bez spisu lub pinu z niedostępnym manifestem).

Weryfikacja lokalna (Linux, Python 3.13): `test_template_packages.py`, `test_module_lifecycle.py`, `test_modules.py`, `test_templates.py` — **90 passed**; pełny backend bez PostgreSQL — **526 passed, 12 skipped, 4 failed**, z lokalnym PostgreSQL 16 (`TEST_DATABASE_URL`) — **538 passed, 4 failed**; te same 4 testy (`test_deployments.py` ×3, `test_webhooks.py` ×1) padają na `main` z powodu uruchamiania jako root. `ruff check backend` i `git diff --check` zaliczone. Zmiana nie dotyczy frontendu.

Ryzyka i ograniczenia:

- Projekty ze starszymi pinami bez spisu wkładów nie mogą eksportować pakietu ani zmieniać stanu aktywacji modułu (także jako no-op). Builder nie ma jeszcze operacji odtworzenia zaufanego spisu dla takich pinów.
- `prepare_module_detach` nadal raportuje `retained_contributions` ze spisu w pinie bez porównania z manifestem; nie zmienia to danych, ale raport może być niedokładny dla starszych pinów.
- To częściowa poprawka bezpieczeństwa, nie odbiór Etapu 9. Ręczny odbiór Buildera/Runtime Preview pozostaje otwarty.

## 9.9 — konfiguracja modułu w Builderze: E2E (#231)

Test `e2e/module-configuration.spec.ts` (headless, dane syntetyczne) przechodzi przez prawdziwy Builder i zapis projektu. Sprawdza zapisany Blueprint przez API projektu, tylko do odczytu.
- Moduł testowy `e2e.configurable` (`e2e/fixtures/modules/e2e-configurable.json`) ma trzy ustawienia: wymagany tekst, Tak/Nie i liczbę całkowitą 1–30. Serwuje go wyłącznie aplikacja E2E (`e2e/fixtures/studio_app.py`, czyli `create_app()` z dodatkowym manifestem). Katalog produkcyjny i manifest CRM są bez zmian.
- Instalacja bez wymaganego ustawienia jest odrzucona, a rewizja się nie zmienia. Po poprawnej instalacji rewizja zawiera wartości z właściwymi typami (tekst, `true`, `7`).
- Po przeładowaniu Buildera „Konfiguruj moduł” pokazuje zapisane wartości.
- Te wartości nie zmieniają rewizji i pokazują błąd:
  - liczba niecałkowita (Builder);
  - wartość ponad maksimum (odrzuca serwer);
  - puste wymagane ustawienie.
- Poprawna zmiana zapisuje nową rewizję.
- Drugi projekt, utworzony bez przeładowania, nie widzi ustawień pierwszego i ma pustą listę modułów. Powrót do pierwszego projektu zachowuje jego konfigurację.
- Poprawka w Builderze: przy instalacji brak wymaganego ustawienia albo niepoprawna liczba jest zgłaszana z etykietą pola („Uzupełnij wymagane ustawienie: Nazwa działu.”), tak jak przy „Zapisz konfigurację”, zanim cokolwiek trafi do serwera. Wcześniej serwer zwracał komunikat z nazwą techniczną (`company_label`).

## 9.10 — aktualizacja modułu w Builderze: E2E (#243)

Test `e2e/module-upgrade.spec.ts` (headless, dane syntetyczne) przechodzi przez panel Moduły i zapis projektu. Zapisany Blueprint sprawdza przez API projektu, tylko do odczytu.
- Manifesty testowe w `e2e/fixtures/modules/` serwuje wyłącznie aplikacja E2E: `e2e.upgradable` 1.0.0 → 1.1.0 (nowe pole `priority` i nowa strona `e2e_ticket_board`) oraz `e2e.upgrade-conflict` 1.0.0 → 1.1.0 (węższy zakres ustawienia „Limit notatek”). Katalog produkcyjny i manifest CRM są bez zmian.
- Przed aktualizacją projekt dostaje własne zmiany: etykietę pola `title` w Danych i nazwę strony `e2e_tickets` w menu.
- Aktualizacja `e2e.upgrade-conflict` przy zapisanym limicie 80 (poza nowym zakresem 1–50) jest odrzucona komunikatem serwera. Plan się nie pokazuje, a zapisany projekt jest identyczny jak przed próbą.
- Plan aktualizacji `e2e.upgradable` wymienia nową stronę i pole oraz zachowane dostosowania (strona `e2e_tickets`, etykieta pola `title`). Do jawnego potwierdzenia zakresu przycisk „Zastosuj aktualizację” jest nieaktywny i nic się nie zapisuje.
- Po zastosowaniu zapisana rewizja ma pin 1.1.0, pola `title`, `status`, `priority`, nową stronę, zachowaną etykietę i nazwę strony. Konfiguracja drugiego modułu jest bez zmian. Stan zostaje taki sam po przeładowaniu Buildera.
- Mutacje backendu wykryte przez test (sprawdzone lokalnie i cofnięte): pominięcie kontroli zgodności konfiguracji oraz niezachowanie zmienionej etykiety pola.
- Poza zakresem: aktualizacja samego `business.crm` przez UI, aktualizacja przypięta do wydania lub wdrożenia, ręczny odbiór.

## 9.11 — konfiguracja modułu CRM (#255)

`business.crm` 1.4.0 (`backend/studio/module_manifests/business-crm-v1.4.0.json`) to 1.3.0 z trzema ustawieniami bez sekretów. Każde ustawienie zmienia zwykłą właściwość Blueprintu na pulpicie CRM przez `configuration_bindings`:

| Ustawienie | Typ i walidacja | Domyślnie | Wpływ |
| --- | --- | --- | --- |
| Nagłówek pulpitu CRM (`dashboard_title`) | tekst, wymagany, do 120 znaków | „Pulpit CRM” | nagłówek strony `crm_dashboard` (nazwa w menu bez zmian) |
| Waluta wartości szans (`pipeline_currency`) | PLN, EUR, USD, GBP | PLN | `currency_code` wskaźnika „Łączna wartość szans”; 1.4.0 ustawia mu format walutowy |
| Format liczb na pulpicie (`number_locale`) | pl-PL, en-GB, en-US | pl-PL | `number_locale` tego wskaźnika |

- Ustawienia wybrano tak, żeby każde dało się zmierzyć. Pozostałe właściwości CRM, które można by powiązać (np. rozmiar strony tabel), należą do grupy Dane, a ta nie może być celem powiązania konfiguracji.
- Aktualizacja z 1.3.0 jest addytywna: pin dostaje wartości domyślne, a własne pola klienta zostają. Jeśli klient zmienił stronę pulpitu, strona zostaje zachowana w całości, więc ustawienia na nią nie wpływają.
- Poprawka Buildera: wyczyszczenie wymaganego ustawienia, które ma wartość domyślną, było po cichu zapisywane jako powrót do wartości domyślnej. Teraz jest odrzucane z komunikatem, a ustawienie, którego nie ruszono, nadal przyjmuje wartość domyślną.
- Testy:
  - backend `test_crm_module.py`: instalacja 1.4.0 z ustawieniami materializuje właściwości, a złe wartości (waluta lub format spoza listy, za długi albo nietekstowy nagłówek, nieznane pole) nie zmieniają rewizji;
  - Vitest dla `installConfiguration`;
  - E2E `e2e/crm-module-configuration.spec.ts`: instalacja 1.3.0, własne pole „Segment klienta”, aktualizacja do 1.4.0, pusty nagłówek odrzucony bez nowej rewizji, zapis „Pulpit serwisu (syntetyczny)”/EUR/en-GB, wartości po przeładowaniu, drugi projekt z wartościami domyślnymi bez pola klienta z projektu A, a w Live Preview nagłówek i wartość szansy jako „1,234.50 EUR”.
  - Kontrola mutacyjna wykryła brak powiązania waluty w manifeście i cofnięcie poprawki Buildera.
- Ograniczenia:
  - zachowanie ustawień przy kolejnej aktualizacji CRM sprawdza mechanizm z #243 na manifestach syntetycznych, bo nowszej wersji CRM jeszcze nie ma;
  - szablon CRM przypina 1.0.0, więc projekt z szablonu dostaje ustawienia dopiero po aktualizacji;
  - brak ręcznego odbioru.

## 9.12 — eksport i import szablonu przez Builder: E2E (#245)

Test `e2e/template-roundtrip.spec.ts` (headless) używa projektu syntetycznego, rekordu w Live Preview i fikcyjnych markerów sekretów. Zapisane projekty sprawdza przez API projektu, tylko do odczytu.
- Fikcyjny token (`sk-…`, nie prawdziwy klucz) w nazwie strony blokuje „Zapisz jako szablon” komunikatem o sekrecie, a pakietu nie da się pobrać.
- „Sprawdź i przygotuj” wymaga potwierdzenia przeglądu. Lista usuniętych wartości pokazuje nazwę marki (`theme.logo_text`) i wartość domyślną pola.
- Pobrany plik nie zawiera wartości domyślnej, nazwy marki, rekordu z Live Preview, jego e-maila, tokenu ani nazwy projektu źródłowego.
- Okno importu odrzuca uszkodzony JSON i plik obcego formatu, zanim cokolwiek trafi do serwera.
- Pakiet zmieniony po eksporcie (dodana marka albo wartość domyślna pola) przechodzi w serwerze ponowną walidację i jest odrzucany. Nie powstaje żaden projekt.
- Poprawny plik po potwierdzeniu pochodzenia tworzy nowy szkic o innym identyfikatorze, bez wartości domyślnych i marki, z tymi samymi stronami. Projekt otwiera się ponownie po przeładowaniu.
- Projekt źródłowy (rewizja i Blueprint) jest identyczny przed i po wszystkich próbach importu.
- Kontrola mutacyjna wykryła import akceptujący markę i eksport niewycinający wartości domyślnych.
- Ograniczenia:
  - import tylko przez okno „Nowy projekt”; trwały katalog zaimportowanych szablonów to #262;
  - wykrywanie danych osobowych jest heurystyczne;
  - brak ręcznego odbioru.

## Rola Administrator w projekcie z szablonu (#236)

Od PR #236 nowy projekt utworzony z szablonu dostaje rolę `admin` („Administrator”, `admin: true`) jako pierwszą, tak jak pusty projekt. Live Preview startuje w tej roli, a Administrator widzi wszystkie strony, także dodane po utworzeniu projektu. Rola należy do projektu, nie do modułu, więc wyłączenie modułu jej nie usuwa. Jeśli moduł eksportuje już rolę administracyjną, nic nie jest dodawane. Istniejących projektów zmiana nie migruje: role projektu utworzonego wcześniej zostają bez zmian. Źródło: `_with_administrator` w `backend/core/template_registry.py`, testy w `backend/tests/test_templates.py`.
