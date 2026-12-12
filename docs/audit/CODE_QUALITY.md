# AUDIT E - Jakość, niezawodność, CI (etapy 1-7)

> **Przegląd bazowy:** notatki pochodzą z wcześniejszego audytu etapów 1–7 i nie uwzględniają wszystkich późniejszych PR-ów. Nie traktuj wskazanych błędów jako wciąż obecnych ani ich braku w nowszym kodzie jako naprawy. Sprawdź [`FINDINGS_REGISTER.md`](FINDINGS_REGISTER.md), [`PROJECT_STATUS.md`](../PROJECT_STATUS.md) i aktualne testy przed działaniem.

Szczegóły: `FINDINGS_REGISTER.md`.

## Mocne strony

- Czytelny podział modułów, adnotacje typów, `from __future__ import annotations`, spójne komunikaty błędów po polsku.
- Modele danych odrzucają nieznane klucze (`extra=forbid`), a walidacja jest rozdzielona na kształt (Pydantic) i powiązania (`validation.py`).
- Zarządzanie procesami i plikami jest ostrożne: atomowe zapisy plików (plik tymczasowy + `os.replace`), blokada wdrożeń, sprawdzanie ścieżek przy usuwaniu.
- Ruff w CI, osobny test izolacji narzędzia wystawcy licencji.

## Do poprawy

- **QUAL-01**: `deployments.py` (ok. 1400 linii, cztery odpowiedzialności).
- **QUAL-02**: połykane wyjątki w rollbacku wdrożenia.
- **QUAL-03**: drobne nieścisłości w `records.py`, `api.py`, `workflows.py`.
- **ENG-01**: błąd 500 po zapisaniu danych przy limicie workflow.
- **DATA-01**: walidacja niezgodna z kolumnami PostgreSQL.

## Niezawodność wdrożeń

Część rollbacku jest dobrze przemyślana (przywracanie poprzedniego Runtime, kontrola zdrowia po aktywacji workflow). Słabe punkty: brak logowania w ścieżkach awaryjnych oraz brak testów na prawdziwych kontenerach, ponieważ CI nie uruchamia Dockera poza budową obrazów i nie ma PostgreSQL (OPS-01, OPS-02).

## Pokrycie testami

Nie ocenione: pliki testów nie były czytane w tym przebiegu. Z listy plików wiadomo, że istnieją testy: blueprint, foundation, runtime, licensing, previews, deployments, license_issuer. Brak widocznych testów frontendu w liście `backend/`. Ocena pokrycia wymaga uruchomienia `pytest --cov` w CI (bez lokalnego uruchamiania).
