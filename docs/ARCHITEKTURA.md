# Architektura Business Studio

## 1. Zasada główna

**App Blueprint jest jedynym źródłem prawdy.** Builder go edytuje, Runtime go wykonuje. Nie ma kodu generowanego „na boku”, który trzeba potem ręcznie poprawiać.

Z tego wynikają trzy reguły:

1. Nic nie opisuje aplikacji poza Blueprintem. Jeśli czegoś nie da się zapisać w Blueprincie, to nie da się tego zbudować w Builderze.
2. Każda zmiana Blueprintu jest wersjonowana. Publikacja to przejście konkretnej wersji do środowiska klienta.
3. Runtime nie jest generatorem kodu. To interpreter — jedna usługa obsługująca dowolny Blueprint.

## 2. Trzy główne elementy

### Builder
Wizualny konfigurator aplikacji. Składa się z menu, Canvas i panelu właściwości. Edytuje Blueprint, nie pisze kodu.

### Runtime Engine
Wczytuje Blueprint i zapewnia:
- schemat bazy danych wraz z migracjami (różnica między wersjami modelu danych),
- API do tworzenia, odczytu, edycji i usuwania rekordów,
- walidację pól,
- uprawnienia (rola, ścieżka, metoda, zakres danych),
- workflow (zdarzenie → warunek → akcja),
- licencjonowanie.

### Client Applications
Niezależne wdrożenia. Każdy klient ma własną bazę i własny kontener. Aktualizacja jednego klienta nie rusza pozostałych.

## 3. Wspólny Renderer

Builder i aplikacja klienta korzystają z tej samej biblioteki komponentów i tego samego Renderera:

```
                  ┌─ Canvas w Builderze (tryb edycji)
Renderer ─────────┤
                  └─ Aplikacja klienta (tryb działania)
```

Dzięki temu podgląd w edytorze nie rozjeżdża się z gotową aplikacją. Komponent dodaje się w jednym miejscu.

## 4. Rejestr komponentów

Każdy komponent zgłasza w rejestrze **schemat swoich właściwości**. Z tego schematu powstaje:
- panel właściwości w Builderze (automatycznie, bez pisania formularzy),
- walidacja Blueprintu po stronie backendu,
- dokumentacja komponentu.

Dodanie nowego komponentu nie wymaga zmian w Builderze.

## 5. Model danych

Dane klientów trafiają do **prawdziwych tabel PostgreSQL** generowanych z modelu danych w Blueprincie. Nie do uniwersalnych tabel z JSONB.

Powód: szybkie zapytania, klucze obce, spójność na poziomie bazy, zwykłe raporty SQL. Koszt to konieczność migracji przy zmianie modelu — i właśnie dlatego migracje są częścią Runtime, a nie czymś ręcznym.

## 6. Środowisko docelowe

Studio działa na Raspberry Pi (ARM64), dostęp z komputera przez LAN i Tailscale.

Z tego wynika ważne ograniczenie: **na Pi nie działa serwer deweloperski Node.** Builder jest budowany do plików statycznych i wystawiany przez backend Studia. Budowanie frontendu odbywa się na komputerze albo w CI.

Live Preview nie udostępnia Builderowi dostępu do Dockera. Backend uruchamia stały moduł Runtime w osobnym procesie, na osobnym porcie i z osobną bazą SQLite. Proces dostaje tylko konfigurację testową, nie dostaje sekretów produkcyjnych ani integracji. Szczegóły konfiguracji i ograniczeń opisuje [Live Preview](LIVE_PREVIEW.md).

## 7. Wzorce przejęte z istniejących systemów

Projektujemy Business Studio jako niezależny produkt, ale korzystamy ze sprawdzonych rozwiązań.

### Ze Smart Home Registry
- **Moduły jako metadane** włączane w konfiguracji, a nie rozsiane po kodzie.
- **Jeden punkt autoryzacji**: ścieżka + metoda + rola + zakres danych (własność rekordu).
- **Widoczność menu oddzielona od uprawnień.** Ukrycie zakładki nie jest zabezpieczeniem.
- **Maszyny stanów z blokerami** — wymagania, blokery i alerty jako dane. Wzorzec dla Workflow Engine.
- **Migracje jako numerowane pliki z rejestrem i sumami kontrolnymi.**
- **Audyt i obserwowalność** — identyfikator żądania, wykrywanie wolnych zapytań, retencja historii.
- **Szablony dokumentów jako dane**, nie jako kod.

### Z CCRM
- **Licencja podpisana Ed25519.** W aplikacji tylko klucz publiczny, licencja przypięta do domeny, pole `wazna_do`.
- **Stany licencji**: ostrzeżenia → wygaśnięcie → okres łaski → tryb tylko do odczytu.
- **Blokada zapisu w middleware**: przechodzą tylko GET, HEAD i OPTIONS, logowanie działa zawsze, dane nigdy nie są kasowane.
- **Live Preview na osobnym porcie** z osobnym projektem Compose, sprawdzaniem stanu, kontem demo i sprzątaniem po bezczynności.
- **Dwa tryby przebudowy podglądu**: szybki restart przy zmianie ustawień, pełna budowa przy zmianie struktury.

### Z baka_pi (skrypty kopii zapasowych)
- **Szyfrowanie `age`** z weryfikacją uprawnień klucza i zgodności odbiorcy.
- **Kopia publikowana tylko po sprawdzeniu, że da się ją odtworzyć.** Wcześniej jest plikiem tymczasowym.
- **Nigdy nie nadpisuj** istniejącej kopii, licz sumy kontrolne, pilnuj retencji.

## 8. Czego świadomie nie przenosimy

- **~150 tabel i ~120 szablonów pod jedną branżę** ze Smart Home Registry. Business Studio ma je generować z Blueprintu.
- **Przełączanie modułów i nazw w gotowej aplikacji** jak w CCRM. To nie jest Low-Code — to konfiguracja jednego produktu. Budujemy aplikację z opisu encji, widoków i reguł.
- **Czysty SQL bez warstwy modelu.** Przy generowanym schemacie potrzebny jest model w kodzie.
- **Vanilla JS.** Wizualny edytor bez frameworka szybko staje się nie do utrzymania.
