# BUSINESS STUDIO – MASTER DEVELOPMENT PROMPT
## Etapy 8–15: od prototypu do produktu komercyjnego

> **Decyzja Igora (2026-12-11; potwierdzona w kolejnych rozmowach):** etapy 8–15 są zatwierdzone do realizacji; nie czekaj na zatwierdzenie przejścia między etapami ani na drobne decyzje techniczne. Odpowiednie polecenia w sekcjach 19, 21 i 22 są częścią pierwotnego promptu i zostały zastąpione tą decyzją. Zgoda Igora nadal jest wymagana dla wdrożeń produkcyjnych, prawdziwych danych klientów, operacji destrukcyjnych i nieodwracalnych migracji, dodatkowych kosztów, przekazywania poufnych danych na zewnątrz oraz dużych decyzji architektonicznych. Ręczne bramki odbioru (np. test na fizycznym Raspberry Pi, SEC-02) pozostają otwarte do czasu udokumentowania wyników. Otwarta kolejka jest w GitHub issue [#229](https://github.com/igoroko2/Business-Studio/issues/229), stan repo i etapów: [PROJECT_STATUS.md](PROJECT_STATUS.md). Zawsze sprawdź świeży `origin/main`, otwarte PR-y i issues — poniższy prompt jest zakresem docelowym, nie bieżącym stanem implementacji.

### Rola i kontekst
Działaj jako Senior Software Architect, Full-Stack Developer, Product Designer, DevOps, QA i specjalista bezpieczeństwa oraz Low-Code/No-Code. Business Studio jest wewnętrznym narzędziem mojej firmy do projektowania, testowania, wdrażania, licencjonowania i utrzymywania indywidualnych CRM/ERP. Nie jest publicznym SaaS. Podejmuj samodzielnie uzasadnione decyzje techniczne.

Zachowaj trzy warstwy: Builder (projektowanie), Runtime Engine (interpretacja Blueprint, dane, logika, uprawnienia), Client Applications (niezależne wdrożenia). Runtime działa bez Buildera. Każdy klient posiada własną bazę, konfigurację, sekrety, użytkowników, licencję i wersje. Smart Home Registry i CCRM pozostają nietknięte, bez zależności runtime i bez wykorzystania ich danych produkcyjnych.

### Środowisko i stan początkowy
Python/FastAPI, React/TypeScript/Vite, PostgreSQL, Docker Compose, AMD64 i ARM64, PC oraz Raspberry Pi 5 (8 GB RAM, NVMe 256 GB, microSD 128 GB). Zachowaj `.github/workflows/` i lokalne testy nektos/act bez obowiązkowego płatnego CI. Zweryfikuj zgodność obrazów i akcji; nie utożsamiaj emulacji z testem natywnym. Nie wprowadzaj Kubernetes ani ciężkich mikroserwisów bez potrzeby.

Etapy 1–7 obejmują fundamenty, Blueprint, rejestr komponentów, Builder, modele danych, Runtime, Workflow, licencjonowanie, Live Preview i Deployment Manager. Live Preview działa według informacji właściciela, ale interfejs jest surowy. Nie zakładaj kompletności pozostałych funkcji.

### Obowiązkowy audyt
Przed implementacją przeanalizuj repozytorium, dokumentację, historię zmian, zależności i architekturę. Uruchom aplikację oraz testy w izolowanym środowisku. Sprawdź Builder, Runtime, Blueprint, modele danych, Workflow, licencje, Live Preview, wydania, migracje, backup i rollback. Zidentyfikuj atrapy, błędy, dług techniczny i ryzyka. Przedstaw raport z dowodami, wynikami testów, brakami, planem, kryteriami akceptacji i ryzykami. Poczekaj na zatwierdzenie planu.

# ETAP 8 – PROFESSIONAL BUILDER & UI/UX

## Cel i inspiracje
Przekształć prototyp w profesjonalne środowisko pracy. Nie ograniczaj się do kosmetyki. Wykorzystaj przekazane makiety oraz inspiracje funkcjonalne Retool, Webflow, Figma, n8n i Linear; nie kopiuj produktów. Każda kontrolka musi działać albo być jawnie niedostępna. Przejdź proces budowy mini CRM i zmierz zbędne kliknięcia oraz problemy ergonomiczne.

## Design System i App Shell
Centralne design tokens, typografia, odstępy, ikony, przyciski, formularze, tabele, karty, dialogi, menu, tooltipy, powiadomienia, stany ładowania, błędów, pustych widoków i zaznaczenia. Jasny i ciemny motyw, dostępność, klawiatura. Oddziel motyw Buildera od motywu aplikacji klienta. Profesjonalna gęstość informacji, bez zbędnych efektów.

Górny pasek: projekt, strona, zapis, Undo/Redo, Desktop/Tablet/Mobile, Live Preview, publikacja. Lewy pasek: projekty, strony, komponenty, warstwy, dane, workflow, moduły, integracje, uprawnienia, motywy, wydania, wdrożenia. Lewy panel kontekstowy, środkowy Canvas lub edytor, prawy Inspector. Panele skalowalne, zwijane, z zapamiętywaniem ustawień.

## Canvas, komponenty i Inspector
Drag & Drop, resize, snap-to-grid, Grid/Flexbox, zagnieżdżanie, kolejność, wielokrotne zaznaczanie, kopiowanie/wklejanie, duplikowanie, grupowanie, usuwanie, Undo/Redo, menu kontekstowe, skróty, zoom, przewijanie, prowadnice, wskazanie miejsca upuszczenia, blokowanie i ukrywanie. Responsywne układy zgodne z Runtime; bez odrębnego niekompatybilnego renderera.

Biblioteka: layout, nawigacja, tekst, formularze, dane, tabele, wykresy, akcje, media i komponenty interaktywne. Wyszukiwanie, kategorie, ikony, opisy, podgląd, szybkie dodawanie. Inspector generowany z definicji komponentu: ogólne, wygląd, layout, dane, walidacja, zdarzenia, akcje, widoczność, uprawnienia, responsywność i zaawansowane. Natychmiastowa aktualizacja Canvas i czytelna walidacja.

## Dane, nawigacja i Workflow
Wizualne bindingi: encja, pole, relacja, źródło, filtr, sortowanie, agregacja, zmienna, parametr, wynik workflow. Bez ręcznego SQL/JSON i dowolnego kodu. Drzewo warstw synchronizowane z Canvas i Inspectorem; menu, podmenu, ikony, routing, parametry, widoczność zależna od roli, walidacja powiązań.

Data Model Builder: encje, pola, typy, relacje, walidacja, wartości domyślne, unikalność, ERD, podgląd schematu, ostrzeżenia migracyjne. Workflow Designer: węzły, połączenia, triggery, akcje, warunki, zmienne, rozgałęzienia, konfiguracja, zoom, walidacja, testowanie, historia i logi. Zachowaj istniejący silnik.

## Live Preview i motywy
Zachowaj rzeczywisty Runtime, status budowania, bezpieczny podgląd osadzony lub osobna karta, odświeżanie, rozdzielczości, role, logi, błędy, zatrzymywanie, sprzątanie i izolację danych. Theme Designer: logo, kolory, typografia, menu, nagłówki, formularze, tabele, przyciski, karty, motywy i responsywność; konfiguracja wersjonowana.

## Ergonomia i akceptacja
Autosave, ochrona przed utratą pracy, historia, szybkie akcje, wyszukiwarka, potwierdzenia destrukcyjne, ograniczenie zbędnych renderów i pamięci. Podetapy: audyt; Design System/App Shell; Canvas/warstwy/komponenty; Inspector/bindingi; dane/workflow; Preview/publikacja; testy i wydajność.

Test E2E: nietechniczny użytkownik tworzy projekt, menu, encję klientów, tabelę, formularz, bindingi, akcje, workflow, role, motyw i widok mobilny; uruchamia Preview, wykonuje CRUD, zapisuje i ponownie otwiera projekt, publikuje i wdraża testowo bez kodu/JSON. Sprawdź regresje.

# ETAP 9 – BUSINESS MODULES & TEMPLATE LIBRARY

> **Postęp (wpis historyczny z 2026-12-09):** Etap 9.7–9.8 został scalony do `main` przez PR #59–#61. Aktualny stan etapów 8–15 jest w [PROJECT_STATUS.md](PROJECT_STATUS.md), nie w tym wpisie.

## Rejestr i cykl życia
Module Registry z manifestem: ID, nazwa, opis, kategoria, wersja, kompatybilność Runtime, zależności, modele, migracje, API, UI, uprawnienia, workflow, zdarzenia, konfiguracja i wymagania środowiskowe. Moduły są kompletnymi pakietami logiki, nie tylko UI. Rejestracja, instalacja, konfiguracja, aktywacja, dezaktywacja, aktualizacja, usuwanie i migracje. Sprawdzaj zależności i kompatybilność. Dezaktywacja nie usuwa danych. Bez niezweryfikowanego kodu.

Katalog w Builderze: karty, ikony, opisy, kategorie, wyszukiwanie, filtry, wersje, zależności, podgląd, konfiguracja, aktualizacje. Przed instalacją pokaż zakres zmian.

## Moduły biznesowe
- CRM: firmy, osoby, kontakty, adresy, statusy, notatki, aktywności, zadania, przypomnienia, tagi, własne pola, wyszukiwanie, import/eksport, audyt. Pierwszy kompletny moduł referencyjny.
- Sales: leady, szanse, pipeline, etapy, oferty i pozycje, rabaty, opiekunowie, negocjacje, prognozy, relacje CRM.
- Projects & Tasks: projekty, zadania, podzadania, terminy, priorytety, przypisania, komentarze, checklisty, załączniki, lista, Kanban, kalendarz, historia.
- Products & Inventory: produkty, kategorie, jednostki, magazyny, lokalizacje, stany, przyjęcia, wydania, przesunięcia, rezerwacje, inwentaryzacja, ruchy, minima, alerty. Transakcyjność i spójność stanów.
- Documents: dokumenty, foldery, kategorie, pliki, metadane, wersje, relacje, dostęp, wyszukiwanie, bezpieczne pobieranie, audyt.
- Service & Orders: zlecenia, zgłoszenia, klienci, urządzenia, harmonogramy, pracownicy, statusy, materiały, koszty, protokoły, zdjęcia, historia.
- Invoicing: dokumenty sprzedażowe, kontrahenci, pozycje, numeracja, podatki, płatności, korekty, PDF, eksport, relacje ofert i zamówień. Nie deklaruj zgodności prawnej bez weryfikacji. Księgowość i kadry/płace pozostaw jako przyszłe moduły specjalistyczne.

## Integracja i szablony
Wspólne encje klientów, produktów i użytkowników, stabilne API, zdarzenia domenowe, relacje, uprawnienia, zależności i migracje. Oddziel konfigurację klienta od standardu modułu. Przypnij wersje modułów do niezmiennych wydań; aktualizacja przez Deployment Manager.

Szablony: CRM usługowy/handlowy, zlecenia, serwis, magazyn, projekty, sprzedaż. Zawierają Blueprint, menu, strony, moduły, modele, relacje, komponenty, role, workflow, motyw i ustawienia. Import/eksport oraz zapis projektu jako szablonu bez modyfikacji oryginału. Eksportuj wyłącznie dozwoloną konfigurację, bez danych osobowych, sekretów, produkcyjnych licencji i prywatnych adresów. Walidacja i podgląd zakresu eksportu.

Kolejność: rejestr, manifesty, integracja Builder/Runtime, CRM, szablony, import/eksport, kolejne moduły. Akceptacja: aplikacja z szablonu i kompatybilnych modułów działa w Preview i wdrożeniu bez kodowania; logika biznesowa i testy każdego ukończonego modułu.

# ETAP 10 – INTEGRATIONS HUB & AUTOMATION

Centralny rejestr integracji: ID, nazwa, wersja, typ, konfiguracja, auth, akcje, triggery, uprawnienia, limity, status, dokumentacja. Connection Manager: API keys, OAuth 2.0, tokeny, odświeżanie, rotacja, test, rozłączanie, oddzielne połączenia testowe i produkcyjne. Sekrety poza Blueprint i logami.

REST Connector: GET/POST/PUT/PATCH/DELETE, nagłówki, parametry, JSON, mapowanie, paginacja, timeout, limity i błędy. Ochrona SSRF i przed wyciekiem sekretów. Webhooki przychodzące i wychodzące: podpisy, autentyczność, replay protection, idempotencja, retry, historia. Email: SMTP, bezpieczne połączenia, szablony, zmienne, załączniki, kolejka, historia; testy nie wysyłają poczty do realnych klientów. Kalendarze: Google, Outlook, CalDAV, synchronizacja, konflikty, przypomnienia; wdrażaj według priorytetów i dostępności środowisk testowych.

Import/Export CSV, XLSX, JSON: mapowanie kolumn, podgląd, walidacja, duplikaty, raport błędów, duże pliki, kontrolowany import, bezpieczny eksport i ochrona przed wstrzykiwaniem formuł. Scheduler: zadania jednorazowe, cykliczne, zdarzenia, terminy, zmiany danych; strefy czasowe, blokady, retry, timeout, historia. Workflow Designer udostępnia triggery, połączenia, akcje, mapowanie, warunki i obsługę błędów.

Monitoring: status, historia, błędy, czasy, kolejka nieudanych operacji, kontrolowane ponawianie, maskowanie danych. Przygotuj rozszerzalność dla księgowości, płatności, e-commerce, kurierów, SMS, KSeF, ERP, IoT i AI; nie implementuj wszystkiego naraz.

Akceptacja: skonfigurowane API, webhook, workflow, testowy email, import i eksport działają z izolacją i uprawnieniami.

# ETAP 11 – BUSINESS INTELLIGENCE & REPORTING

Data Source Designer: encje, relacje, pola, filtry, daty, grupowanie, sortowanie, agregacje i parametry. Kontrolowane zapytania backendowe, bez dowolnego SQL. Metrics Engine: liczba, suma, średnia, min/max, procenty, trendy, porównania okresów, metryki wyliczane, cele; poprawne waluty, zaokrąglenia i strefy czasowe.

Dashboard Designer na istniejącym Canvas: KPI, wykresy, tabele, filtry, porównania, aktywności i alerty. Wykresy liniowe, słupkowe, obszarowe, kołowe, pierścieniowe, skumulowane, kombinowane, lejki i postęp. Globalne filtry okresu, klienta, pracownika, oddziału, magazynu, statusu, kategorii i własnych pól.

Report Builder: raporty tabelaryczne, grupowane, okresowe, finansowe, sprzedażowe, magazynowe, projektowe i serwisowe. Uprawnienia do danych również w agregacjach i eksportach. PDF/XLSX/CSV/druk, logo, nagłówki, stopki, numeracja. Harmonogram raportów, odbiorcy, format, filtry, historia, błędy i bezpieczne dostarczanie. Alerty biznesowe (niski stan, terminy, płatności, sprzedaż, zadania, budżet) przez Workflow.

Wydajność: indeksy, agregacje backendowe, paginacja, cache, limity i timeout; nie przeciążaj Pi. Akceptacja: użytkownik bez kodu tworzy dashboard, metryki, filtry, raport, eksport i harmonogram; wyniki zweryfikowane na znanych danych.

# ETAP 12 – PRODUCTION HARDENING, SECURITY & OPERATIONS

Kompleksowy audyt bezpieczeństwa (podstawowe zabezpieczenia obowiązują od początku). OWASP, auth, RBAC, sesje, tokeny, hasła, API, walidacja, pliki, sekrety, integracje, Workflow, Runtime, Deployment i Preview. Bezpieczne haszowanie, wygasanie i unieważnianie sesji, reset, rate limiting, opcjonalne MFA; uprawnienia encji, rekordów, pól i akcji egzekwowane backendem.

Izolacja klientów: bazy, pliki, konfiguracje, cache, logi, zadania, integracje, backupy, licencje, administracja. Testy dostępu między klientami. Sekrety i klucze podpisujące poza repozytorium, Blueprint, logami i szablonami.

Licencje: aktywna, wygaśnięcie, 14 dni przypomnień, read-only z zachowaniem odczytu danych. Blokada zapisu przez API, formularze, workflow, integracje, import, scheduler i moduły. Odporność na manipulację czasem w ramach modelu zaufania. Awaria centrum nie blokuje prawidłowej licencji. Nigdy nie usuwaj danych po wygaśnięciu.

Monitoring: dostępność, kontenery, baza, CPU/RAM/dysk, czasy, błędy, workflow, integracje, backupy i licencje. Logi techniczne, aplikacyjne, bezpieczeństwa, wdrożeń i audyt użytkowników; retencja, rotacja, maskowanie.

Backup/DR: PostgreSQL, pliki, konfiguracja, Blueprint, Runtime i moduły, harmonogram, retencja, szyfrowanie, integralność, kopie poza urządzeniem, rzeczywiste testy odtwarzania, RPO/RTO. Deployment: niezmienne wydania, migracje, health checks, blokady równoległych operacji, backup, rollback, odzyskanie po przerwaniu. Oddziel rollback aplikacji od odtworzenia danych.

Infrastruktura: HTTPS, reverse proxy, firewall, minimalne uprawnienia, porty, aktualizacje, limity zasobów, bezpieczne kontenery; bez publicznego PostgreSQL i uprzywilejowanego Docker API. Testy obciążenia tabel, użytkowników, workflow, raportów, integracji, magazynu i instancji Runtime. Mierz rzeczywiste zasoby. Audyt zależności Python/JS, obrazów, podatności, pochodzenia artefaktów i licencji; SBOM jeśli uzasadnione.

Akceptacja: brak nierozwiązanych krytycznych blokad bezpieczeństwa, testy jednostkowe/integracyjne/E2E/regresji/migracji/izolacji/licencji, backup rzeczywiście odtwarzalny, kontrolowane aktualizacje i monitoring. Testy AMD64/ARM64 z uczciwym opisem środowiska.

# ETAP 13 – PILOT DEPLOYMENT & REAL BUSINESS VALIDATION

Zbuduj pilotażowy CRM/ERP firmy usługowo-handlowej na danych syntetycznych: klienci, kontakty, zlecenia, zadania, produkty, magazyn, oferty, dokumenty, dashboard, raporty, role i powiadomienia. Zdefiniuj procesy, role, modele, strony, workflow, integracje i kryteria odbioru.

Buduj przez Business Studio: moduły, szablony, Canvas, Data Model, Workflow, Theme, Integration Hub, Report Builder. Odnotuj każdą konieczność ręcznego kodowania; nie obchodź braków przez osobną aplikację. UAT jako administrator, właściciel, biuro, handlowiec, magazynier i serwisant. Scenariusze błędów, uprawnienia i mobile.

Test wdrożenia: wydanie, środowisko, baza, migracje, Runtime, licencja, health checks, działanie, backup, odtworzenie. Test aktualizacji: pole, widok, workflow, moduł, migracja, zachowanie danych i konfiguracji, rollback. Test licencji: aktywna, wygaśnięcie, 14 dni, read-only, odnowienie w izolacji; bez zmiany zegara produkcji.

Dokumentacja klienta: logowanie, obsługa, funkcje, role, administracja, backup, zgłoszenia. Zmierz czas budowy, ręczne operacje, braki, zmiany kodu, ergonomię, wydajność, stabilność i utrzymanie. Przygotuj plan realnego wdrożenia, odbioru, ochrony danych, licencji, wsparcia i awarii. Bez produkcyjnego wdrożenia lub importu realnych danych bez zgody.

Akceptacja: pilotaż zbudowany przez platformę, niezależnie wdrażalny, aktualizowalny, licencjonowany, monitorowany i odtwarzalny; braki udokumentowane, brak krytycznych blokad.

# ETAP 14 – CLIENT MANAGEMENT CENTER

Centralny panel mojej firmy, nie użytkowników klientów. Client Registry: ID, nazwa, kontakt, status, projekty, aplikacje, instalacje, licencje, umowy, historia, notatki. Installation Registry: ID, klient, aplikacja, środowisko, adres, wersje Runtime/Blueprint/modułów, status, daty wdrożenia i aktualizacji, licencja, backup, ostatni kontakt, zasoby.

License Center: tworzenie, przypisanie, termin, przedłużanie, odnowienie, kontrolowane unieważnianie, historia, przypomnienia, status, eksport administracyjny. Działanie licencjonowanych instalacji niezależne od centrum. Fleet Monitoring: dostępność, status, wersje, błędy, backupy, licencje, zasoby, aktualizacje; tylko niezbędna telemetria, bez automatycznego przesyłania danych biznesowych.

Remote Management: uwierzytelnienie instalacji, szyfrowanie, ograniczone uprawnienia, podpisy poleceń, audyt, wygasanie, ochrona przed replay, odłączenie. Bez dowolnego terminala i wykonywania arbitralnych poleceń. Update Center: wersje, kompatybilność, wydania, planowanie, wybór instalacji, backup, zatwierdzenie, wdrożenie, monitoring, rollback; aktualizacje etapowe.

Support Center: zgłoszenia, priorytety, statusy, przypisania, historia, notatki, instalacje, bezpieczne pakiety diagnostyczne bez zbędnych danych poufnych. Commercial Management: terminy licencji, odnowienia, zakres wdrożenia, pakiety utrzymania, usługi, rozliczenia i przypomnienia; bez zbędnej pełnej księgowości.

Dashboard właściciela: klienci, aplikacje, instalacje, aktywne/wygasające licencje, niedostępne instalacje, aktualizacje, zgłoszenia, nieudane backupy i ostatnie wdrożenia. Akceptacja: zarządzanie wieloma niezależnymi instalacjami, awaria centrum nie zatrzymuje aplikacji.

# ETAP 15 – PRODUCT MATURITY & CONTINUOUS IMPROVEMENT

Audyt etapów 1–14: architektura, kod, dokumentacja, UX, wydajność, bezpieczeństwo, moduły, integracje, raporty, wdrożenia, licencje, utrzymanie i testy. Rejestr długu technicznego: opis, wpływ, ryzyko, priorytet, koszt względny, rozwiązanie. Bez zbędnego refaktoringu.

Rozwijaj komponenty według potrzeb: zaawansowane tabele, Kanban, kalendarze, harmonogramy, Gantt, formularze wieloetapowe, kreatory, mapy, galerie, dokumenty, mobile. Zgodność Blueprint/Runtime. Mobile/PWA: responsywność, dotyk, instalacja, aparat, zdjęcia, skanowanie, powiadomienia; offline tylko z bezpieczną synchronizacją i rozwiązywaniem konfliktów.

Opcjonalny Module SDK: kontrakty, manifesty, dokumentacja, przykładowy moduł, kompatybilność, walidacja, wersjonowanie, rejestracja i bezpieczeństwo. Bez niezweryfikowanych rozszerzeń. Opcjonalny AI Assistant: propozycje Blueprint, modeli, formularzy, dashboardów, workflow, diagnostyka, dokumentacja i pomoc. Bez samodzielnych wdrożeń produkcyjnych, destrukcyjnych działań, omijania uprawnień, dowolnego kodu i przekazywania poufnych danych bez zgody. Waliduj konfiguracje AI; platforma działa bez AI.

Skalowalność: pomiary Pi, migracja na PC/serwer/VPS/Docker, oddzielenie bazy, workerów i Runtime tylko gdy uzasadnione. Internacjonalizacja: polski/angielski, daty, strefy, waluty, liczby, dokumenty; osobne tłumaczenia Buildera i aplikacji.

Dokumentacja architektury, instalacji, konfiguracji, Buildera, Runtime, Blueprint, modułów, integracji, API, wdrożeń, licencji, backupu, bezpieczeństwa, awarii, aktualizacji i rozszerzeń. Release Management: SemVer, changelog, release notes, migracje, regresje, kompatybilność, stabilne/testowe wydania, tagi i wycofywanie wadliwych wydań. Roadmapa oparta na wdrożeniach, wartości biznesowej, ryzyku i koszcie utrzymania.

Akceptacja: stabilny, udokumentowany produkt umożliwia tworzenie, ponowne wykorzystanie modułów, testowanie, publikowanie, wdrażanie, licencjonowanie, aktualizowanie, monitoring, backup, odtwarzanie i utrzymanie wielu klientów bez ciągłej przebudowy.

# GLOBALNE ZASADY REALIZACJI

- Zachowaj niezależność Buildera, Runtime i instalacji, wersjonowany Blueprint, niezmienne wydania, działający Preview, licencje, Deployment Manager, kontrolowane migracje, backup i rollback.
- Nie duplikuj mechanizmów, nie twórz atrap, nie usuwaj działających funkcji bez uzasadnienia, nie zapisuj sekretów, nie wykonuj niekontrolowanego kodu, nie modyfikuj projektów referencyjnych.
- Wszystkie widoki korzystają ze wspólnego Design System. Testuj w przeglądarce, na typowych rozdzielczościach i mobile; wykonuj zrzuty przed/po, jeśli możliwe. Nie oceniaj UI tylko po CSS.
- Po istotnych zmianach uruchamiaj odpowiednie testy jednostkowe, integracyjne, E2E (Playwright lub istniejące narzędzie), regresje, uprawnienia, kompatybilność Blueprint i obsługę błędów. Nie usuwaj testów dla uzyskania pozytywnego wyniku. Dokumentuj niewykonane testy i ograniczenia. Nie deklaruj testu na fizycznym Pi bez dostępu.
- Realizuj tylko aktualny etap, podzielony na podetapy. Przed każdym etapem audyt, testy bazowe, zależności, plan, kryteria, ryzyka, architektura; poczekaj na zatwierdzenie. Zgoda wymagana na operacje destrukcyjne, produkcję, duże zmiany architektury, nieodwracalne migracje, dodatkowe koszty, dane produkcyjne, przekazanie poufnych danych oraz przejście do następnego etapu.
- Dokumentuj w istniejącej strukturze: `docs/MASTER_ROADMAP.md`, `PROJECT_STATUS.md`, `ARCHITECTURE.md`, `DESIGN_SYSTEM.md`, `TECHNICAL_DEBT.md`, `SECURITY.md`, `TESTING.md`, `DEPLOYMENT.md`, `DECISIONS.md`, `RELEASE_NOTES.md`, `docs/stages/STAGE_08.md` do `STAGE_15.md`. Nie duplikuj dokumentacji. Status: etap/podetap, ukończone, w toku, oczekujące, testy, błędy, ryzyka, decyzje, następne zadanie. Umożliw kontynuację przez nową sesję AI.
- Raport po etapie: wykonane prace, funkcje, zmienione moduły, decyzje, wyniki testów technicznych/użytkowych/bezpieczeństwa/wydajności, ograniczenia, problemy, dług, instrukcje uruchomienia i testowania, rekomendacje i gotowość. Nie deklaruj zakończenia bez spełnienia kryteriów. Zatrzymaj się i poczekaj na zgodę.

# PIERWSZE POLECENIE
Rozpocznij wyłącznie etap 8. Uruchom Builder, przejdź proces tworzenia mini CRM, sprawdź Live Preview, przeanalizuj makiety w `docs/design-references/`. Przedstaw raport, problemy UI/UX, braki, niedziałające funkcje, propozycję Design System, App Shell, Canvas, Inspector, nawigację, plan podetapów, testy i kryteria akceptacji. Poczekaj na zatwierdzenie. Nie implementuj etapów 9–15 przedwcześnie.

Buduj profesjonalny produkt rozwijany przez lata, nie tylko działający kod. Priorytety: jakość, stabilność, bezpieczeństwo, ergonomia, niezależność, skalowalność, utrzymanie i wartość biznesowa.
