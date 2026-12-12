# Archiwalny handoff Claude — Business Studio

> **Archiwum, nie aktywna kolejka.** Nie wybieraj z dalszej części tego dokumentu zadania do implementacji; część zadań została wykonana, a pozostałe opisy są przestarzałe. Bieżące polecenia i status znajdują się w [`PROJECT_STATUS.md`](PROJECT_STATUS.md) oraz GitHub issue [#229](https://github.com/igoroko2/Business-Studio/issues/229). Przed pracą zawsze sprawdź świeży `origin/main`, otwarte PR-y i issues. Ten dokument zachowano wyłącznie jako historyczne wskazówki i decyzje z wcześniejszej serii.

Stan bazowy pierwotnego dokumentu: `main` `60ed755f5a952b534b1ad4cc99389d66b7560d11` po PR #148, 2026-12-10. Nie jest to bieżący SHA.

**Historyczna notatka (2026-12-11, stan po PR #224):** pierwotne zadania A/B i zadania rezerwowe zostały wykonane w kolejnych PR-ach (m.in. #155, #156, #158, #159, #203, #222, #224). Pozostałe wskazówki i zasady poniżej były skierowane do wcześniejszej sesji Claude i nie są aktywną instrukcją. Bieżące zasady, status i kolejność prac są w `docs/PROJECT_STATUS.md` i GitHub #229. Doświadczenie z #205 pozostaje przydatną historyczną uwagą o bazie PR-a.

## Cel produktu i granice

Business Studio jest wewnętrzną platformą firmy do budowania i wdrażania niezależnych aplikacji CRM/ERP. Realizuj tylko bieżący, ograniczony zakres z etapów 8–15; pełna roadmapa jest w `docs/MASTER_ROADMAP.md`.

- Nie zmieniaj CCRM, Smart Home Registry, ich danych ani działających instalacji. Nie dodawaj zależności runtime od tych projektów.
- Używaj danych syntetycznych i izolowanych baz. Nie wdrażaj produkcyjnie i nie importuj danych klienta.
- Nie scalaj PR-ów, nie force-pushuj i nie zmieniaj historii udostępnionej gałęzi. Igor scala ręcznie.
- Nie używaj interaktywnej przeglądarki. Testy automatyczne headless są dozwolone; ręczny odbiór zostaw Igorowi.
- Historyczny podział pracy rezerwował SEC-02 dla Codex. To nie jest bieżące przypisanie; SEC-02 pozostaje otwartym blokerem produkcji i jego aktualny właściciel/kolejność wynikają z `PROJECT_STATUS.md` oraz GitHub #229.
- Nie deklaruj ukończenia etapu na podstawie istnienia pliku, endpointu, zielonego CI ani pojedynczego testu.
- Nie dodawaj usług płatnych ani ciężkiej infrastruktury bez zgody.

## Punkt bazowy i ocena poprzedniej serii

- PR #117–#147 (31 PR-ów) są scalone. Dla tej serii zakończyły się sukcesem standardowe CI i integracja PostgreSQL. PR #148 jest także scalony; jego CI i PostgreSQL CI przeszły.
- Jest to dobry sygnał: prace były dzielone na przyrosty, a w większości kodowych PR-ów towarzyszyły im testy. To nie jest niezależny, linia-po-linii audyt całego diffu ani odbiór UX, Raspberry Pi, bezpieczeństwa czy etapów. Podsumowanie zakresu i ograniczeń audytu: `docs/audit/CLAUDE_PR_SERIES_REVIEW.md`.
- Przykład poprawnie obsłużonego problemu CI: instalacja `age` w PR #139 była krucha na obrazie Ubuntu; została zastąpiona przypiętym wydaniem w #144. Nie ukrywaj podobnych problemów przez `continue-on-error`.
- SEC-02 jest częściowo w `main` przez PR #148 i pozostaje blokadą produkcyjną. Czytaj `docs/audit/SEC-02_RUNTIME_AUTH.md`.
- Historyczne dzienniki w `docs/PROJECT_STATUS.md` i `docs/stages/` mogą zawierać stare stany. Aktualny stan główny to nagłówek `PROJECT_STATUS.md` plus świeży GitHub/`origin/main`.

## Procedura każdego zadania

1. `git fetch origin`; sprawdź czysty stan, `origin/main`, listę otwartych/scalonych PR-ów i `git log`. Przeczytaj `AGENTS.md`/lokalne instrukcje, `MASTER_ROADMAP.md`, `PROJECT_STATUS.md`, właściwy `STAGE_NN.md` oraz powiązany audyt.
2. Napisz krótko: problem, kryterium akceptacji, ryzyko, pliki i dokładne testy. Wyszukaj istniejące implementacje oraz PR-y, żeby nie dublować pracy.
3. Utwórz nową gałąź `codex/...` od bieżącego `origin/main`. Jedna gałąź ma jeden samodzielny temat. Nie używaj starego worktree ani gałęzi bez sprawdzenia `git merge-base`, `git cherry` i różnicy drzewa względem `origin/main`.
4. Wprowadzaj najmniejszą zmianę, która rozwiązuje potwierdzony problem. Dodaj regresyjny test zachowania; sprawdź autoryzację, granice klienta, błędne wejścia i ścieżkę błędu, jeżeli dotyczą zmiany. Nie poszerzaj zakresu bez potrzeby.
5. Uruchom testy właściwe dla zmiany i wymagane kontrole lokalne. Raportuj dokładną komendę oraz liczbę wyników. Odróżniaj testy SQLite od PostgreSQL, emulację QEMU od fizycznego ARM64 i test automatyczny od ręcznego odbioru.
6. Przed PR przejrzyj cały diff, `git diff --check`, sekrety, migracje i kompatybilność. Sprawdź, czy commit nie zawiera plików roboczych ani cudzych zmian.
7. Otwórz mały **draft PR do `main`**, bez merge. Opis zawiera: problem, rozwiązanie, testy, stan CI, ograniczenia i niewykonane weryfikacje. Nie obiecuj, że CI przejdzie — podaj jego rzeczywisty wynik.
8. Po otwarciu sprawdź CI i popraw własne błędy. Zgłoś numer/link PR, gałąź, SHA, testy, CI, ograniczenia i czy oczekuje na ręczne scalanie.

**Wspólne dokumenty:** równoległe gałęzie często konfliktują w `docs/PROJECT_STATUS.md` i `docs/stages/STAGE_NN.md`. Nie edytuj ich w zwykłym kodowym PR, jeżeli inne zadanie już ich dotyka. Najpierw sprawdź otwarte gałęzie/PR-y; aktualizację bieżącego statusu wykonuje koordynator po scaleniu. Dokumentacja dotycząca konkretnej funkcji może pozostać w jej własnym PR.

**Brak bezpiecznej luki = brak PR.** Zwróć krótki raport z dowodami zamiast sztucznie tworzyć zmianę. Przy konflikcie z inną gałęzią, ryzyku utraty danych, nieodwracalnej migracji, nowym koszcie lub niejasnym zakresie zatrzymaj tylko zależne działanie i opisz blokadę.

## Historyczna lista zadań — nie używać jako bieżącej kolejki

### A — audyt niezawodności skutków workflow (ENG-04 / Etap 10)

Przejdź istniejącą kolejkę workflow, providery integracji i testy awarii. Sprawdź, czy `pending/running/completed/failed`, retry/backoff, idempotency, heartbeat/timeout i odzyskiwanie po restarcie rzeczywiście chronią skutki zewnętrzne przed podwójną operacją; nie zakładaj exactly-once. Wskaż jedną potwierdzoną lukę o największym wpływie. Jeśli da się ją naprawić bez SEC-02 i bez dużej zmiany architektury, dodaj test awarii i jeden mały patch w osobnym draft PR. W przeciwnym razie dostarcz raport z plikami, dowodami i rekomendacją, bez zmian kodu. Nie edytuj wspólnych dokumentów statusowych.

### B — pokrycie end-to-end analityki (Etap 11)

Porównaj kryteria Etapu 11 z testami E2E/Runtime i aktualnym kodem po PR #147. Wybierz jeden scenariusz użytkownika, którego brak potwierdzisz w istniejących testach (np. dashboard z filtrem i eksportem — tylko jeśli faktycznie luka pozostaje). Dodaj jeden syntetyczny test przez rzeczywisty API/Runtime/UI; nie dubluj testu jednostkowego ani nie twórz fixture sugerującej nieistniejącą funkcję. Jeśli wykryjesz błąd, dołącz minimalną poprawkę; jeśli brakuje działającej funkcji lub bezpiecznego scenariusza, zwróć raport bez PR. Uruchom E2E, testy powiązanych pakietów, typecheck i build.

### Zadania rezerwowe

- Etap 8: przygotuj macierz kryteriów akceptacji do istniejącego E2E mini-CRM. Dodaj test tylko dla potwierdzonej, automatyzowalnej luki; ręczny odbiór UI, wdrożenia i fizycznego Raspberry Pi zostaw Igorowi.
- Etap 9: ponownie audytuj aktualny moduł CRM, lifecycle i import/eksport szablonów względem roadmapy; nie wznawiaj starej gałęzi `stage-9-template-pin-integrity` bez dokładnego porównania z main i PR #125 oraz późniejszym kodem.
- Etap 10: audyt rzeczywistej integracji i test sinków. E-mail Preview nie jest dowodem produkcyjnego SMTP; sprawdź SSRF, sekrety, retry i izolację zanim dodasz konektor.
- Historyczna uwaga o Etapie 12: SEC-02 nie jest zarezerwowane dla konkretnego agenta; sprawdź aktywną kolejkę. Nie deklaruj pełnego odzyskiwania, dopóki procedura odtworzenia całego stanu wdrożenia i kluczy nie zostanie przetestowana.
- Etapy 13–15: pilot na danych syntetycznych, centrum instalacji/klientów i dojrzałość produktu są przyszłym zakresem. Najpierw domknij zależności etapów 8–12; nie rozpoczynaj kilku dużych etapów naraz.

## Raport końcowy zadania

Podaj: zakres i kryterium, branch/PR/head SHA, zmienione pliki, testy z wynikami, CI (w tym PostgreSQL, jeśli dotyczy), znane ograniczenia, ryzyko/pozostałe zagrożenia i następny krok. Oddziel „zaimplementowane”, „testy przeszły”, „scalone”, „ręcznie odebrane” i „wdrożone”.
