# AmperePOS

Aplikacja kasowa POS dla pasjonatów sprzętu i sklepów RTV.

> **Uwaga:** Projekt ma charakter hobbystyczny i edukacyjny. Nie jest to certyfikowany system fiskalny ani księgowy i nie zastępuje urządzeń z homologacją ani oprogramowania spełniającego wymogi prawne.

## Główne funkcje
- Sprzedaż kasowa z koszykiem, rabatami (pozycji i całości), kuponami, punktami lojalnościowymi oraz płatnościami mieszanymi.
- Obsługa wielu pracowników (role: Menadżer / Sprzedawca), osobny ekran logowania i blokady stanowiska, indywidualny motyw jasny/ciemny.
- Kartoteka produktów (EAN/SKU, stany magazynowe, numery seryjne `S/N`, etykiety DataMatrix).
- Klienci prywatni (`KL-...`) i firmy (`FR-...`), zamówienia wielopozycyjne z rozliczeniem na stan i kasę, zwroty częściowe i pełne, reklamacje z protokołami.
- Historia transakcji, podgląd paragonu (emulator drukarki termicznej z kodem QR), faktury VAT (w tym automatyczna zamiana `PAR` na `FV`), faktury korygujące, raporty i dziennik audytu.
- Mobilny skaner kodów i emulator terminala płatniczego (HTTPS / PWA) z parowaniem kodem QR.
- Automatyczne kopie zapasowe bazy danych i możliwość przywracania z pliku.

## Wymagania
- Python 3.11+ (zalecany 3.12+)
- Windows 10/11 lub Linux
- Opcjonalnie do budowania instalatora na Windowsie: Inno Setup 6

## Uruchomienie i budowanie ze źródeł

1. Sklonuj repozytorium lub rozpakuj pliki projektu i przejdź do folderu:
   ```bash
   git clone <URL_REPOZYTORIUM>
   cd amperepos-qt
   ```

2. Utwórz wirtualne środowisko (opcjonalnie) i zainstaluj zależności:
   ```bash
   python -m venv .venv
   # Windows (PowerShell):
   .venv\Scripts\Activate.ps1
   # Linux:
   source .venv/bin/activate

   pip install -r requirements.txt
   ```

3. Uruchom aplikację:
   ```bash
   python main.py
   ```
   (Na Linuksie możesz użyć również `./start_amperepos.sh`.)

4. Samodzielne zbudowanie pliku `.exe` (Windows):
   ```bash
   python -m PyInstaller --distpath . --workpath build --noconfirm AmperePOS-Qt.spec
   ```

5. Samodzielne zbudowanie instalatora Inno Setup (Windows):
   ```bash
   iscc installer\AmperePOS.iss
   ```
   Gotowy instalator pojawi się w `installer\Output\AmperePOS-Setup-v0.1.0-beta.1.exe`.

## Domyślne konta (przy świeżej bazie)
- **Menadżer:** login `ADMIN`, hasło (PIN) `1234`
- **Sprzedawca:** login `KASA1`, hasło (PIN) `0000`

Po pierwszym uruchomieniu zmień domyślne PIN-y w **Ustawienia → Pracownicy i role**.

## Dane użytkownika
Baza SQLite (`amperepos.db`), kopie zapasowe (`backups/`), cache wydruków (`print_cache/`) oraz certyfikaty skanera (`certs/`) są przechowywane w trwałym katalogu użytkownika (`%APPDATA%\AmperePOS\` na Windowsie, `~/.local/share/AmperePOS/` na Linuksie), dzięki czemu aktualizacje programu ich nie nadpisują. Jeśli w folderze programu znajduje się starszy plik bazy danych lub certyfikatu, aplikacja automatycznie przenosi kopię przy starcie.

## Certyfikat HTTPS dla mobilnego skanera
Przy pierwszym uruchomieniu aplikacja sama generuje lokalne CA oraz certyfikat serwera HTTPS z SAN dla bieżącego adresu IP, `localhost` i nazwy hosta. Klucze prywatne pozostają wyłącznie lokalnie w katalogu `certs/`.

Aby uruchomić skaner na telefonie bez ostrzeżeń przeglądarki (i jako aplikację PWA):
1. Otwórz **Ustawienia → Mobilny skaner i terminal (HTTPS / PWA)** w AmperePOS.
2. Pobierz publiczny plik `amperepos-ca.crt` (bez klucza prywatnego):
   - przyciskiem **Zapisz certyfikat CA…** na komputerze i prześlij go na telefon, albo
   - otwierając w przeglądarce telefonu `https://<IP>:8765/ca.crt` (jednorazowo akceptując ostrzeżenie o połączeniu).
3. Zainstaluj go jako **Certyfikat CA** w ustawieniach telefonu (system Android od wersji 11 nie pozwala instalować certyfikatów CA bezpośrednio z powiadomienia o pobraniu):
   - **Android:** *Ustawienia → Bezpieczeństwo (i prywatność) → Więcej ustawień bezpieczeństwa → Szyfrowanie i dane uwierzytelniające → Zainstaluj certyfikat → Certyfikat urzędu certyfikacji (CA)* → wybierz pobrany plik `amperepos-ca.crt`.
   - **iOS:** zainstaluj pobrany profil w *Ustawienia → Ogólne → VPN i zarządzanie urządzeniami*, a następnie włącz zaufanie w *Ustawienia → Ogólne → To urządzenie… → Ustawienia zaufania certyfikatów*.
4. Zeskanuj kod QR z ustawień, aby otworzyć i sparować skaner.
5. Jeśli zmieni się adres IP w sieci lokalnej, kliknij **Odśwież certyfikat / IP**.
