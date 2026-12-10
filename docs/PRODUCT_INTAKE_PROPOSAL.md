# Propozycja: Brief klienta i dobór punktu startowego

## Wniosek

Warto odzyskać pomysł ankiety, ale jako część procesu projektowego Business Studio: klient lub integrator opisuje sposób pracy firmy, a Builder tworzy wyjaśnioną rekomendację szablonu/modułów i wstępny projekt. To ma być bezpieczny punkt startowy dla integratora, nie automatyczny import danych do działającej aplikacji.

## Co zawiera stary formularz

Przesłane formularz_netlify.zip zawiera jeden statyczny index.html. Formularz ma warunkowe pytania o branżę i procesy, np. sprzedaż, realizację usług, wizyty w terenie, magazyn, serwis, urządzenia, finanse, dostęp klientów i bazę wiedzy. Pyta też o wielkość zespołu, obecne narzędzia, integracje, priorytety, budżet, kontakt i dodatkowe uwagi.

Ograniczenia z kodu ZIP:

- Odpowiedzi są przechowywane w localStorage przeglądarki; nie ma backendowego API ani bezpośredniego importu do aplikacji klienta.
- Eksportowany format CCRM-FORM-* jest formatem własnym formularza, nie App Blueprintem Business Studio.
- Link wygenerowany w formularzu wskazuje stary konfigurator CCRM na porcie 8444.
- Live site dobierz-system.netlify.app nie udostępnił treści podczas sprawdzenia; ocena działania opiera się na przekazanym ZIP, nie na działającej stronie.

Dlatego nie należy podłączać starego formatu ani CCRM do Business Studio.

## Proponowany przebieg

1. Integrator zakłada projekt klienta lub wybiera istniejący szkic i uruchamia „Brief klienta”.
2. Ankieta prowadzi przez krótkie, warunkowe sekcje: profil firmy, klienci i sprzedaż, realizacja pracy, magazyn/serwis, dokumenty, role, raporty, obecne narzędzia, potrzebne integracje, migracja i wymagania środowiskowe.
3. Użytkownik może pominąć pytania, zaznaczyć „nie wiem” i dopisać kontekst. Proste pytania warunkowe ograniczają formularz do istotnych sekcji.
4. Podsumowanie pokazuje odpowiedzi, założenia, niejasności i rekomendacje z powodami. Rekomendacje powstają wyłącznie z istniejącego katalogu szablonów/modułów i ich jawnych zależności.
5. Integrator zatwierdza rekomendację. System tworzy nowy projekt lub szkic z przypiętymi, konkretnymi wersjami szablonu/modułów, a nie modyfikuje aktywnego wydania.
6. Zatwierdzony brief staje się checklistą: strony i role do zaprojektowania, encje/relacje do potwierdzenia, workflow i integracje do skonfigurowania, pytania otwarte do klienta.
7. Dopiero po przeglądzie integrator buduje i testuje aplikację w Live Preview.

## Zakres danych i prywatność

Na początku ankieta powinna zbierać wymagania, a nie rekordy osobowe. Nie prosić o prawdziwe dane klientów, hasła, tokeny, dokumenty ani produkcyjne eksporty. Dane kontaktowe do osoby po stronie klienta zbierać wyłącznie jeśli są potrzebne i z jasno określonym dostępem oraz retencją.

Bezpieczny pierwszy wariant to wewnętrzny, prowadzony przez integratora brief w Builderze, zapisany jako wersjonowany artefakt projektu. Link, który klient wypełnia zdalnie, może być osobną późniejszą funkcją: jednorazowy token, krótki termin ważności, brak dostępu do Builder API, limity nadużyć, jawna retencja/usuwanie i minimalne dane. Nie używać obecnego statycznego tokenu Preview jako tokenu ankiety.

## Granice automatyzacji

- System rekomenduje; integrator zatwierdza.
- Nie aktywować modułów, nie nadpisywać projektu, nie tworzyć migracji, nie publikować i nie wdrażać automatycznie.
- Każda rekomendacja wskazuje wersję źródła, powody, zależności, brakujące możliwości i wymagające decyzji założenia.
- Gdy katalog nie ma odpowiedniego modułu, pokazać lukę i checklistę, nie udawać, że funkcjonalność istnieje.
- Brief nie może wypełniać Blueprintu dowolnym tekstem ani wykonywalnym kodem.

## Miejsce w roadmapie

- Etap 9: naturalne miejsce dla mapowania briefu na Template Library i Module Registry oraz tworzenia szkicu. Obecny wniosek jest propozycją produktu; nie przesuwa zakresu zaakceptowanego etapu 8 i nie uznaje obecnych modułów za kompletne.
- Etap 13: pilot na syntetycznej firmie usługowo-handlowej może ocenić, czy ankieta poprawia analizę potrzeb, czas konfiguracji i jakość rekomendacji.
- Etap 14: zewnętrzny portal intake można rozważyć dopiero z modelem dostępu i izolacją danych klienta.

## Kryteria akceptacji dla przyszłego przyrostu

1. Integrator rozpoczyna brief w kontekście konkretnego projektu.
2. Odpowiedzi są walidowane i zachowane po ponownym otwarciu szkicu.
3. Rekomendacje są deterministyczne, wyjaśnione i ograniczone do kompatybilnych, przypiętych wersji katalogu.
4. Użytkownik widzi luki, zależności oraz niewiadome przed zastosowaniem rekomendacji.
5. Zatwierdzenie tworzy osobny szkic; istniejący Blueprint i opublikowane wydania nie zmieniają się w tle.
6. Testy potwierdzają brak importu danych produkcyjnych, sekretów i nieautoryzowanego dostępu.
7. Można wyeksportować podsumowanie briefu bez sekretów i danych rzeczywistych klientów.
8. Testy nie sugerują, że HR/kadry i płace, księgowość albo integracje istnieją, jeśli nie ma ich w rejestrze.

## Rekomendacja

Zacząć od wizualnego wewnętrznego briefu integratora i reguł rekomendacji bazujących na katalogu. Zmierzyć na pilocie syntetycznym, które pytania naprawdę pomagają dobrać szablon i zakres. Dopiero po tym rozważyć publiczny formularz dla klienta.
