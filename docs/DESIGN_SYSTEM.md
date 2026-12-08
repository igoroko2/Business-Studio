# Business Studio Design System

## Zakres

Tożsamość i ustawienia wizualne Buildera są odseparowane od wyglądu aplikacji klienta. Builder korzysta z tokenów CSS w `frontend/apps/builder/src/styles.css`; Runtime UI ma własny arkusz stylów. Zmiana motywu edytora nie zmienia Blueprints ani motywu aplikacji projektowanej dla klienta.

## Tokeny

Builder udostępnia tokeny powierzchni (`--bg`, `--panel`, `--panel-muted`, `--canvas`), obramowań (`--border`, `--border-strong`), tekstu (`--text`, `--muted`), akcentu i stanów (`--accent`, `--accent-soft`, `--danger`, `--warning`, `--ok`), focus (`--focus-ring`), odstępów, promieni oraz cienia paneli. Jasny i ciemny zestaw jest wybierany jawnie przez użytkownika i zapamiętywany w preferencjach przeglądarki.

Nowe widoki Buildera powinny używać tych tokenów zamiast wprowadzać lokalne, twardo wpisane kolory. Motyw klienta jest osobną, wersjonowaną częścią Blueprintu; przełącznik Buildera dotyczy wyłącznie interfejsu edytora.

Theme Designer zapisuje w opcjonalnym polu Blueprintu tylko ograniczone wartości: kolor HEX, tryb jasny/ciemny/systemowy, układ nawigacji bocznej/górnej, whitelistę lokalnych fontów, promień oraz tekst marki. Backend odrzuca błędne kolory i nieznane wartości; UI nie generuje arbitralnego CSS ani nie ładuje fontów z sieci. Starsze Blueprints dostają wartości domyślne. Runtime i Canvas używają tych samych zmiennych CSS. Kontrastowy tekst akcji jest dobierany z czerni lub bieli, a Theme Designer ostrzega, jeżeli żadna opcja nie osiąga 4.5:1.

## Wzorce interfejsu

- Pasek nagłówka zawiera nazwę produktu, nazwę projektu, status zapisu i dostępne działania.
- Pasek narzędzi pokazuje działające obszary: Builder, Dane, Workflow, Uprawnienia i Motyw.
- Panel kontekstowy po lewej zmienia się zależnie od wybranego obszaru.
- Środkowy obszar zawiera Canvas albo aktywny edytor danych/workflow.
- Inspektor pokazuje właściwości i walidację.
- Właściwości Inspektora są grupowane według metadanych rejestru; ustawienia układu, danych i akcji nie mieszają się na jednej liście.
- Drzewo warstw ma lokalne ustawienia widoczności i blokady per projekt/strona; nie są częścią Blueprintu. Blokada jest respektowana w Canvas, Inspectorze, skrótach i operacjach drzewa.
- Model danych udostępnia diagram relacji i tekstową listę relacji. Zmiany schematu są opisywane w odniesieniu do załadowanego Blueprintu, z jasnym komunikatem, że stan bazy weryfikuje osobno Runtime.
- Narzędzie Uprawnienia edytuje strony, role i ograniczenia CRUD/scope zapisane w Blueprintcie; nie zastępuje walidacji/autoryzacji backendowej.
- Canvas pokazuje przełączaną siatkę, prowadnice podczas resize i menu kontekstowe; kliknięcie, Shift oraz klawiatura pozostają dostępne.
- Kontrolka Canvas przełącza szerokość desktop/tablet/telefon. Inspector zapisuje ograniczone nadpisania tabletu i telefonu w `ViewNode.responsive`; wspólny arkusz Renderer stosuje te same reguły w edytorze i Runtime.
- Panele można zwijać, zmieniać ich szerokość separatorem myszą lub klawiszami strzałek i zachować układ między sesjami.
- Puste widoki prowadzą do kolejnej dostępnej czynności. Nie pokazujemy nawigacji do funkcji, których jeszcze nie ma.

## Dostępność i ograniczenia

- Kontrolki mają widoczny focus; pasek narzędzi, panele i separator są opisane dla technologii asystujących.
- Separator panelu obsługuje strzałki klawiatury, a interfejs ma link pomijający nagłówek do głównego obszaru.
- Uchwyt resize Canvas obsługuje wskaźnik i strzałki; przy włączonej siatce wymiary są przyciągane, a zmiana szerokości/wysokości trafia do wersjonowanego Blueprintu. Zoom dotyczy tylko widoku edytora.
- Nadpisania responsywne obejmują szerokość, minimalną wysokość oraz parametry Flex/Grid kontenerów. Nie obsługują swobodnego pozycjonowania; desktop pozostaje bazową konfiguracją, a wartości są walidowane w zakresie Blueprintu.
- Ręczny odbiór wizualny w przeglądarce jest odroczony zgodnie z instrukcją użytkownika, aby nie przejmować jego sesji. Zrzuty makiet pozostają referencją, a nie dowodem działania niezaimplementowanych ekranów.
- Zestaw tokenów jest pierwszą wersją. Wspólne komponenty formularzy/tabel/menu i formalny audyt kontrastu WCAG pozostają do rozbudowy.
