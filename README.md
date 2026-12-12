# Monitor systemowy
Jest to aplikacja imitująca serwer zbierający metryki (np. użycie zasobów serwerowni, zużycie paliwa floty ciężarówek) i wysyłający powiadomienia przy zdefiniowanych przez użytkowniaka warunkach. 

Grupą docelową jest biznes posiadający dane pomiarowe z czujników, lecz bez infrastruktury do ich przetwarzania czy składowania. Przykładowy właściciel floty samochodów kurierskich może przy użyciu aplikacji notować zużycie paliwa, średnią szybkość, pokonany dystans kurierów. Może ustawić powiadomienia, gdy średnie zużycie paliwa któregoś samochodu przekracza poziom krytyczny (np. 15l/100km) lub gdy kierowca przekracza prędkość (np. 80km/h w mieście).

## Funkcjonalności
- Aplikacja udostępnia API do rejestrowania czujników. Muszą udostępniać możliwość odpytywania przez HTTP w celu zbierania metryk.
- API pozwala również na zdefiniowanie alertów.
- Udostępniane są również dane historyczne dla posiadaczy tokenu autoryzacyjnego. Ma to symulować płatne API.

## Architektura
Do przetwarzania danych z czujników oraz monitorowania alertów wykorzystałem Prometheusa, zaś API napisałem w FastAPI w Pythonie. System działa w dwóch kontenerach Dockera orkiestrowanych przy użyciu Compose w celu symulacji działania w trybie serwera. Stworzyłem testy integracyjne do weryfikacji poprawności działania API oraz skrypty automatyzujące uruchamianie całego serwisu.

## Uruchomienie
Aby zobrazować działanie systemu pobrany zostanie program `node-exporter` zbierający metryki zasobów komputera (działa tylko na Linuksie).

Po pobraniu repozytorium należy wykonać polecenie (wymaga uprawnień do zarządzania kontenerami Dockera)
```bash
./run_example.sh
```

Skrypt pobierze program `node-exporter` do folderu `~/.local/bin` oraz go uruchomi, wystartuje kontenery Prometheusa oraz FastAPI, zarejestruje metryki komputera oraz alert, gdy średnie zużycie procesora przekraczać będzie 30% w ciągu jednej minuty oraz wykona zapytanie do historycznego (wymagającego autoryzacji) endpointu prosząc o dane z ostatniej minuty (zapytanie to zwróci pusty wynik, bo w chwili uruchomienia aplikacji nie ma jeszcze danych historycznych). Wyświetlone zostaną również adresy stron ze zbieranymi metrykami (targets), alertami (alerts), podglądem metryk (graph) oraz strumieniem danych produkowanym przez node-exporter (host metrics).

## Wyłączenie aplikacji
```bash
docker compose down -v
./cleanup_host_metrics.sh
```
