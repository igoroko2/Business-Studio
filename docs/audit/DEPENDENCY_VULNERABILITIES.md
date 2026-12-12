# Rejestr podatności zależności JavaScript

> **Raport bazowy z CI PR #22 (2026-12-08), nie aktualny skan.** Wersje i wyniki poniżej nie powinny być traktowane jako bieżące. Sprawdź najnowszy security-scan na `main` oraz aktualny lockfile przed podejmowaniem decyzji. Polityka repozytorium: [`CI_SECURITY_POLICY.md`](CI_SECURITY_POLICY.md).

## Raport bazowy

- Źródło: artefakt `security-scan-reports` z CI PR #22, run `48053539981` (2026-12-08).
- NPM zgłosił 5 podatności pakietów: 2 critical, 1 high, 2 moderate, 0 low.
- Raport obejmował 154 zależności; `pip-audit` sprawdził 40 pakietów Python i nie zgłosił podatności.
- Stan bazowy root `package.json`: `vite` 5.4.11 i `vitest` 2.1.8. Zależności te są narzędziami deweloperskimi/build/test.

## Ocena ekspozycji i decyzja

- `vite` (bezpośrednia zależność dev): dotyczy serwera developerskiego i łańcucha build. CI uruchamia `vite build`, a obrazy końcowe kopiują wyłącznie statyczne pliki do obrazu Python; nie stwierdzono ekspozycji Vite dev server w Runtime. Część advisories dotyczy Windows, którego używa lokalne środowisko programistyczne.
- `vitest` (bezpośrednia zależność dev/test) oraz `@vitest/mocker`, `tinypool` i `esbuild` (transitive): dotyczą uruchamiania testów, mocków, workerów i serwera development. CI używa `vitest run`, bez włączania Vitest API/UI server.
- Ocena: brak dowodu wykorzystania; ryzyko nie jest fałszywym alarmem. Ponieważ wady istnieją w aktywnym łańcuchu development/CI, decyzja dla wszystkich pozycji to **naprawa przez aktualizację**, bez wyjątku czasowego.

## Advisories z raportu npm

| GHSA | Waga | Pakiet(y) zgłaszające | Tytuł | Podatny zakres | Poprawka zgłoszona przez npm |
|---|---|---|---|---|---|
| [GHSA-5gmw-xhrv-c9v3](https://github.com/advisories/GHSA-5gmw-xhrv-c9v3) | critical | tinypool | Tinypool: Prototype Pollution gadget in worker options leads to Remote Code Execution | `<=2.1.0` | `vitest@2.1.9` |
| [GHSA-5xrq-8626-4rwp](https://github.com/advisories/GHSA-5xrq-8626-4rwp) | critical | vitest | When Vitest UI server is listening, arbitrary file can be read and executed | `<3.2.6` | `vitest@2.1.9` |
| [GHSA-85c8-ppgw-ccpr](https://github.com/advisories/GHSA-85c8-ppgw-ccpr) | critical | tinypool | Tinypool: Prototype Pollution Gadget to RCE in run() options | `<2.1.2` | `vitest@2.1.9` |
| [GHSA-9crc-q9x8-hgqq](https://github.com/advisories/GHSA-9crc-q9x8-hgqq) | critical | vitest | Vitest allows Remote Code Execution when accessing a malicious website while Vitest API server is listening | `>=2.0.0 <2.1.9` | `vitest@2.1.9` |
| [GHSA-587h-7wmj-h5pm](https://github.com/advisories/GHSA-587h-7wmj-h5pm) | high | vite | launch-editor: `fs.existsSync()` existence check can be bypassed on Windows | `<=6.4.3` | `vite@5.4.21` |
| [GHSA-356w-63v5-8wf4](https://github.com/advisories/GHSA-356w-63v5-8wf4) | moderate | vite | Vite has an `server.fs.deny` bypass with an invalid `request-target` | `>=5.0.0 <5.4.18` | `vite@5.4.21` |
| [GHSA-4r4m-qw57-chr8](https://github.com/advisories/GHSA-4r4m-qw57-chr8) | moderate | vite | Vite has a `server.fs.deny` bypassed for `inline` and `raw` with `?import` query | `>=5.0.0 <5.4.16` | `vite@5.4.21` |
| [GHSA-4w7w-66w2-5vf9](https://github.com/advisories/GHSA-4w7w-66w2-5vf9) | moderate | vite | Vite Vulnerable to Path Traversal in Optimized Deps `.map` Handling | `<=6.4.1` | `vite@5.4.21` |
| [GHSA-67mh-4wv8-2f99](https://github.com/advisories/GHSA-67mh-4wv8-2f99) | moderate | esbuild | esbuild enables any website to send any requests to the development server and read the response | `<=0.24.2` | `vite@5.4.21` |
| [GHSA-698v-4r3x-3vcv](https://github.com/advisories/GHSA-698v-4r3x-3vcv) | moderate | vite | launch-editor: escapeCmdArgs() omits % escaping on Windows | `<=6.4.3` | `vite@5.4.21` |
| [GHSA-82fw-gwwq-j7x9](https://github.com/advisories/GHSA-82fw-gwwq-j7x9) | moderate | @vitest/mocker, vitest | Vitest: Path Traversal / Arbitrary File Read via @vitest/mocker Redirect Mock | `>=2.1.0 <4.1.11` | `vitest@2.1.9` |
| [GHSA-859w-5945-r5v3](https://github.com/advisories/GHSA-859w-5945-r5v3) | moderate | vite | Vite's server.fs.deny bypassed with /. for files under project root | `>=5.0.0 <=5.4.18` | `vite@5.4.21` |
| [GHSA-93m4-6634-74q7](https://github.com/advisories/GHSA-93m4-6634-74q7) | moderate | vite | vite allows server.fs.deny bypass via backslash on Windows | `>=5.2.6 <=5.4.20` | `vite@5.4.21` |
| [GHSA-fx2h-pf6j-xcff](https://github.com/advisories/GHSA-fx2h-pf6j-xcff) | moderate | vite | vite: `server.fs.deny` bypass on Windows alternate paths | `<=6.4.2` | `vite@5.4.21` |
| [GHSA-qxg6-89mg-rqv8](https://github.com/advisories/GHSA-qxg6-89mg-rqv8) | moderate | @vitest/mocker | Vitest: Code injection via unauthenticated manual mock registration | `>=2.1.0-beta.7 <4.1.12` | `vitest@2.1.9` |
| [GHSA-r825-w8mm-5pxw](https://github.com/advisories/GHSA-r825-w8mm-5pxw) | moderate | vite | launch-editor: Editor CLI flag misinterpretation causing arbitrary command execution for some editors | `<=6.4.3` | `vite@5.4.21` |
| [GHSA-rq7h-c2jc-7f22](https://github.com/advisories/GHSA-rq7h-c2jc-7f22) | moderate | vite | Vite: Files outside `server.fs.allow` could be served when project paths match system paths on non-Windows machine | `<=6.4.3` | `vite@5.4.21` |
| [GHSA-v6wh-96g9-6wx3](https://github.com/advisories/GHSA-v6wh-96g9-6wx3) | moderate | vite | launch-editor: NTLMv2 hash disclosure via UNC path handling on Windows | `<=6.4.2` | `vite@5.4.21` |
| [GHSA-vg6x-rcgg-rjx6](https://github.com/advisories/GHSA-vg6x-rcgg-rjx6) | moderate | vite | Websites were able to send any requests to the development server and read the response in vite | `>=5.0.0 <=5.4.11` | `vite@5.4.21` |
| [GHSA-x574-m823-4x7w](https://github.com/advisories/GHSA-x574-m823-4x7w) | moderate | vite | Vite bypasses server.fs.deny when using ?raw?? | `>=5.0.0 <5.4.15` | `vite@5.4.21` |
| [GHSA-xcj6-pq6g-qj4x](https://github.com/advisories/GHSA-xcj6-pq6g-qj4x) | moderate | vite | Vite allows server.fs.deny to be bypassed with .svg or relative paths | `>=5.0.0 <5.4.17` | `vite@5.4.21` |
| [GHSA-9jrq-w75r-8gcw](https://github.com/advisories/GHSA-9jrq-w75r-8gcw) | low | vite | Vite: Cross origin script execution through Vite custom middleware | `<=6.4.3` | `vite@5.4.21` |
| [GHSA-g4jq-h2w9-997c](https://github.com/advisories/GHSA-g4jq-h2w9-997c) | low | vite | Vite middleware may serve files starting with the same name with the public directory | `<=5.4.19` | `vite@5.4.21` |
| [GHSA-jqfw-vq24-v9c3](https://github.com/advisories/GHSA-jqfw-vq24-v9c3) | low | vite | Vite's `server.fs` settings were not applied to HTML files | `<=5.4.19` | `vite@5.4.21` |

## Remediacja

- Pierwszy raport wskazał `vite@5.4.21` i `vitest@2.1.9`, lecz ponowny skan pokazał dalsze podatności; pełna remediacja wymaga teraz aktualizacji major. Nie stosujemy `npm audit fix` bez przeglądu.
- Lockfile i skan po aktualizacji są weryfikowane w tym samym PR. Ten rejestr pozostaje bazowym dowodem; po CI dopisz wynik ponownego skanu i zmień status remediacji.
- Właściciel: utrzymujący Business Studio. Termin: przed scaleniem PR remediacyjnego.

Ta lista zapisuje wszystkie unikalne GHSA z raportu. Podsumowanie npm liczy pięć podatnych pakietów, a nie liczbę advisory IDs.

## Rewalidacja po pierwszej aktualizacji

- CI run `48062486202` ponownie przeskanował wersje `vite` 5.4.21 i `vitest` 2.1.9. Ta aktualizacja nie rozwiązała wszystkich znalezisk: npm zgłosił nadal podatne pakiety.
- Wynik: 6 podatnych pakietów (2 critical, 1 high, 3 moderate, 0 low). Nie oznaczam ich jako naprawione.
- Aktualny npm wskazał poprawki wymagające aktualizacji major: `vite@8.4.2` i `vitest@5.1.2`. Sprawdziłem zgodność: `@vitejs/plugin-react@6.3.1` wymaga `vite ^8.0.0`; `vitest@5.1.2` obsługuje Vite 8 i Node `^22.12.0`.
- Decyzja: zaktualizować plugin React razem z Vite i Vitest; brak wyjątku czasowego. CI musi potwierdzić typecheck, testy, buildy Docker i ponowny `npm audit`.

| Pakiet | Waga | Zakres | Poprawka dostępna według npm |
|---|---|---|---|
| `@vitest/mocker` | moderate | `<=4.1.11` | `vitest@5.1.2 (major)` |
| `esbuild` | moderate | `<=0.24.2` | `vite@8.4.2 (major)` |
| `tinypool` | critical | `<=2.1.1` | `vitest@5.1.2 (major)` |
| `vite` | high | `<=6.4.3` | `vite@8.4.2 (major)` |
| `vite-node` | moderate | `<=2.2.0-beta.2` | `vitest@5.1.2 (major)` |
| `vitest` | critical | `<=4.1.10` | `vitest@5.1.2 (major)` |

Advisories z tego ponownego raportu:

| GHSA | Waga | Pakiet(y) | Tytuł | Podatny zakres |
|---|---|---|---|---|
| [GHSA-5gmw-xhrv-c9v3](https://github.com/advisories/GHSA-5gmw-xhrv-c9v3) | critical | `tinypool` | Tinypool: Prototype Pollution gadget in worker options leads to Remote Code Execution | `<=2.1.0` |
| [GHSA-5xrq-8626-4rwp](https://github.com/advisories/GHSA-5xrq-8626-4rwp) | critical | `vitest` | When Vitest UI server is listening, arbitrary file can be read and executed | `<3.2.6` |
| [GHSA-85c8-ppgw-ccpr](https://github.com/advisories/GHSA-85c8-ppgw-ccpr) | critical | `tinypool` | Tinypool: Prototype Pollution Gadget to RCE in run() options | `<2.1.2` |
| [GHSA-587h-7wmj-h5pm](https://github.com/advisories/GHSA-587h-7wmj-h5pm) | high | `vite` | launch-editor: `fs.existsSync()` existence check can be bypassed on Windows | `<=6.4.3` |
| [GHSA-4w7w-66w2-5vf9](https://github.com/advisories/GHSA-4w7w-66w2-5vf9) | moderate | `vite` | Vite Vulnerable to Path Traversal in Optimized Deps `.map` Handling | `<=6.4.1` |
| [GHSA-67mh-4wv8-2f99](https://github.com/advisories/GHSA-67mh-4wv8-2f99) | moderate | `esbuild` | esbuild enables any website to send any requests to the development server and read the response | `<=0.24.2` |
| [GHSA-698v-4r3x-3vcv](https://github.com/advisories/GHSA-698v-4r3x-3vcv) | moderate | `vite` | launch-editor: escapeCmdArgs() omits % escaping on Windows | `<=6.4.3` |
| [GHSA-82fw-gwwq-j7x9](https://github.com/advisories/GHSA-82fw-gwwq-j7x9) | moderate | `@vitest/mocker`, `vitest` | Vitest: Path Traversal / Arbitrary File Read via @vitest/mocker Redirect Mock | `>=2.1.0 <4.1.11` |
| [GHSA-fx2h-pf6j-xcff](https://github.com/advisories/GHSA-fx2h-pf6j-xcff) | moderate | `vite` | vite: `server.fs.deny` bypass on Windows alternate paths | `<=6.4.2` |
| [GHSA-qxg6-89mg-rqv8](https://github.com/advisories/GHSA-qxg6-89mg-rqv8) | moderate | `@vitest/mocker` | Vitest: Code injection via unauthenticated manual mock registration | `>=2.1.0-beta.7 <4.1.12` |
| [GHSA-r825-w8mm-5pxw](https://github.com/advisories/GHSA-r825-w8mm-5pxw) | moderate | `vite` | launch-editor: Editor CLI flag misinterpretation causing arbitrary command execution for some editors | `<=6.4.3` |
| [GHSA-rq7h-c2jc-7f22](https://github.com/advisories/GHSA-rq7h-c2jc-7f22) | moderate | `vite` | Vite: Files outside `server.fs.allow` could be served when project paths match system paths on non-Windows machine | `<=6.4.3` |
| [GHSA-v6wh-96g9-6wx3](https://github.com/advisories/GHSA-v6wh-96g9-6wx3) | moderate | `vite` | launch-editor: NTLMv2 hash disclosure via UNC path handling on Windows | `<=6.4.2` |
| [GHSA-9jrq-w75r-8gcw](https://github.com/advisories/GHSA-9jrq-w75r-8gcw) | low | `vite` | Vite: Cross origin script execution through Vite custom middleware | `<=6.4.3` |

## Skan po aktualizacji major

- Właściwa weryfikacja z repozytoryjnym lockfile: CI PR #27, run `48065549630`, zakończyła się sukcesem. npm zgłosił **0 podatności** na wszystkich poziomach; pip-audit zgłosił **0 podatności** w 40 pakietach.
- Artefakt `security-scan-reports` z PR #27 zawiera commitowany `package-lock.json` o SHA-256 `6DB89AB992B7C766B89A3F0BD450B9B554941141F258E090045127205F3C882E`. W tym samym przebiegu przeszły `npm ci`, frontend, oba obrazy Docker oraz job skanera.
- Decyzja dla wszystkich advisory powyżej: **naprawione aktualizacją zależności**, bez wyjątków. Status opiera się na skanie wszystkich poziomów; nie oznacza braku przyszłych podatności ani nie zastępuje ponownego audytu w CI PR.
