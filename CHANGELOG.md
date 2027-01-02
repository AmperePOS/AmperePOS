# Changelog

## v0.3.0-beta.1
- **Etap 3 - Magazyn:**
  - Dokumenty przyjęcia zewnętrznego **PZ** (`PZ/YYYY/MM/NNNN`) z wydrukiem A4/PDF i automatycznym zwiększaniem stanu.
  - Historia ruchów magazynowych (`stock_movements`) z filtrem po produkcie (`Ruchy mag.`).
  - Import i aktualizacja produktów z plików CSV (`;`/`,`, UTF-8-SIG).
  - Minimalistyczne czarno-białe **etykiety cenowe na półkę (A4)**.
- **Bezpieczeństwo:**
  - Haszowanie PIN-ów pracowników (`PBKDF2-HMAC-SHA256` z losową solą per konto) oraz automatyczna migracja istniejących jawnych PIN-ów przy starcie.
- **Poprawki:**
  - Naprawione przywracanie odłożonych koszyków (`parked_carts`) - zachowanie kluczy liczbowych `pending_order_settlements` po deserializacji JSON oraz automatyczne zaznaczanie pierwszego wiersza w oknie odłożonych koszyków.

## v0.2.0-beta.1
- Zmiany kasowe i raporty **X/Z** (`shifts`), operacje **`KP`/`KW`** (`cash_ops`) z obsługą zaliczek do zamówień dla sprzedawców.
- Wiele trwałych odłożonych koszyków (`parked_carts`).
- Kreator pierwszego uruchomienia (`FirstRunWizard`: dane firmy, zmiana domyślnych PIN-ów, motyw, opcjonalne dane demo).
- Kontekstowy mobilny skaner (Dostawa, Zamówienie, Reklamacja z wyszukiwaniem po `S/N`, Produkt EAN, Wybór klienta/dokumentu, pola wyszukiwania w modułach).
- Dwustopniowy spust `SKANUJ`, kadrowanie detekcji do wnętrza celownika, auto-wyłączanie kamery po bezczynności (domyślnie `30 s`), potwierdzenie czyszczenia koszyka oraz rozbudowa modułu Reklamacje (notatka/decyzja, podgląd dokumentu, menu PPM).

## v0.1.0-beta.3
- Skanowanie masowe w trybie dostawy, cofanie skanów, poprawa kontrastu wierszy Zamówień pod motyw per użytkownik.
- Szósty kafelek **Ekran klienta** w menu głównym, czysty ekran klienta bez przycisku fullscreen.
- Numeryczne sortowanie ID, ilości i cen we wszystkich tabelach.
- Usunięty napis `"Prosimy zachować paragon do reklamacji."`, profesjonalny nagłówek w raporcie.

## v0.1.0-beta.2
- Cofanie tymczasowego przyjęcia na stan i statusu zamówienia przy niezakończonym rozliczeniu.

## v0.1.0-beta.1
- Pierwsze wydanie beta na GitHubie: trwałe ścieżki danych `%APPDATA%\AmperePOS\`, automatyczne generowanie certyfikatów CA/HTTPS z SAN, instalator Inno Setup.
