# SEC-02 — przegląd historii operacji Runtime

## Zakres

Runtime zapisuje historię utworzenia, zmiany i usunięcia rekordów w tabeli
`business_studio_record_audit`. Każdy wpis zawiera identyfikator aktora, rolę, czas,
encję, rekord i listę zmienionych pól. Zapis audytu jest częścią tej samej transakcji
co operacja na rekordzie. Tabela nie jest dostępna przez zwykłe API CRUD.

Ten przyrost dodaje administratorom Runtime paginowany, tylko do odczytu widok
ostatnich operacji oraz filtrowanie po aktorze, encji i rodzaju operacji. Widok zbiorczy
nie zwraca wartości sprzed ani po zmianie; szczegółową historię pojedynczego rekordu
zwraca istniejący endpoint `GET /api/runtime/{entity}/{record_id}/history`, który
sprawdza uprawnienie odczytu i zakres `own`.

Endpoint zbiorczy wymaga aktywnej sesji administratora. Maksymalny rozmiar strony to
100 wpisów, a offset jest ograniczony do 5000. Odpowiedź nie zawiera pola właściciela
rekordu ani migawek danych. Indeksy czasu i aktora wspierają listowanie najnowszych
zdarzeń. Zwykłe API nie udostępnia aktualizacji ani usuwania wpisów audytu.

## Ograniczenia i warunki odbioru

- Administrator widzi aktora jako nazwę i e-mail aktualnego konta; wpisy legacy
  pozostają oznaczone identyfikatorem historycznym.
- Historia operacji jest oddzielona od zdarzeń bezpieczeństwa, takich jak logowanie,
  zmiana hasła, sesje i unieważnianie tokenów.
- Test integracyjny `test_postgres_accounts_scope_audit_and_token_expiry` sprawdza
  utworzenie wpisu przez konto użytkownika oraz odczyt zbiorczego widoku przez admina
  na PostgreSQL 16, w tym aktora i brak wartości migawki w odpowiedzi.
- Dziennik nie jest kryptograficznie odporny na administratora bazy danych ani osobę
  z dostępem do hosta. Ochrona dotyczy zwykłych użytkowników Runtime; kopie bazy i
  uprawnienia operatora pozostają częścią modelu zaufania instalacji.
- Nie ustawiono automatycznej retencji ani eksportu audytu. Należy ustalić je dla
  konkretnego wdrożenia przed produkcją.
- Scalone PR i testy API nie zastępują odbioru przepływu na docelowym PostgreSQL oraz
  testu odzyskiwania konta w izolowanym środowisku.
