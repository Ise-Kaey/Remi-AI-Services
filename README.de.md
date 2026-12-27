# Remi AI Services

Vorkompilierte Programme der Open-Source-Dienste, die Remi AI lokal betreibt.
Gebaut wird jeweils aus einer festgenagelten Kopie des Quellcodes. Wo dieses
Repo etwas daran ändert, liegt die Änderung als Patch offen daneben.

*English: [README.md](README.md)*

Die Programme sind nicht an Remi AI gebunden: man kann ein Release
herunterladen und für sich allein betreiben. **qwentts** und **postgresql**
sind die Upstream-Programme, so wie ihre Urheber sie geschrieben haben.
**llamacpp** ist an zwei Stellen geändert:

- Drei Patches aus neuerem Upstream-llama.cpp im C++-Teil
  ([`llamacpp/patches/`](llamacpp/patches)): Qwen4s Tokenizer, `--ple` und
  Qwen4s MTP-Kopf.
- Ein Patch der Python-Bindung ([`llamacpp/bindung.patch`](llamacpp/bindung.patch)),
  damit sie zu PrismMLs `llama.h` passt, mit einigen eigenen Parametern.

Wer das Rad in ein anderes Projekt einbaut, findet die Abweichungen unter
[„Unterschiede zu llama-cpp-python“](llamacpp/README.de.md#unterschiede-zu-llama-cpp-python).

## Dienste

| Dienst | Was er ist | Upstream | Quelle hier | Releases |
|---|---|---|---|---|
| [qwentts](qwentts/README.de.md) | `tts-server` und `qwen-tts`: Qwen3-TTS lokal, mit OpenAI-kompatibler HTTP-Schnittstelle, Stimmklon und Stimmentwurf | [ServeurpersoCom/qwentts.cpp](https://github.com/ServeurpersoCom/qwentts.cpp) | [`qwentts/quelle/`](qwentts/quelle) | `qwentts-2edb35f-windows`, `-linux`, `-macos` |
| [llamacpp](llamacpp/README.de.md) | llama-cpp-python-Rad mit PrismMLs llama.cpp (Bonsai-Typen PQ2_0 u. a.) und `llama-server` aus demselben Bau | [PrismML-Eng/llama.cpp](https://github.com/PrismML-Eng/llama.cpp), [abetlen/llama-cpp-python](https://github.com/abetlen/llama-cpp-python) | [`llamacpp/quelle/`](llamacpp/quelle), [`llamacpp/bindung/`](llamacpp/bindung) | `llamacpp-30256a2-b2-windows`, `-linux`, `-macos` |
| [postgresql](postgresql/README.de.md) | PostgreSQL, nur der Kern: auspacken und starten, ohne Installer und ohne Systemdienst | [postgresql.org](https://www.postgresql.org) | [`postgresql/quelle/`](postgresql/quelle) | `postgresql-18.7-b1-windows`, `-linux`, `-macos` |

### Was die Programme können

**qwentts** (qwentts.cpp `2edb35f`, ggml `ef4555b`):

- Führt die Qwen3-TTS-12-Hz-Modelle als GGUF aus: Base 0.6B und 1.7B für
  Stimmklone, CustomVoice für benannte Sprecher, VoiceDesign (1.7B) für
  Stimmen nach einer Textbeschreibung. Den Talker gibt es in Q8_0 und Q4_K_M.
- `tts-server`: `POST /v1/audio/speech` nach OpenAI-Art. Roh-PCM (s16le,
  24 kHz, mono) kommt schon während der Erzeugung als Strom, WAV als eine
  Datei. Dazu ein Stimmenregister (`/v1/audio/voices`), `/v1/models` und `/health`.
- `qwen-tts`: Text zu WAV auf der Kommandozeile, auch mit `--instruct`
  (Stimmentwurf) und `--speaker` (benannte Sprecher).
- 11 Sprachen, dazu Mandarin-Dialekte.
- Pakete: Windows x64 mit CUDA 12.8 oder CPU, Linux x64 mit CUDA 12.8 oder CPU,
  macOS Apple Silicon mit Metal. Die CUDA-Builds reichen von Pascal (GTX 10xx)
  bis Blackwell (RTX 50xx). Unter x86 bringt jedes Paket alle CPU-Varianten
  von ggml mit, beim Start wird die passende gewählt.

Einzelheiten, Messwerte und bekannte Grenzen stehen in [qwentts/README.de.md](qwentts/README.de.md).

**llamacpp** (PrismMLs llama.cpp `30256a2`, Build 12397; llama-cpp-python 0.3.38):

- Rechnet die Quantisierungstypen der Bonsai-Modelle (PQ2_0, PTQ1_0, PQ1_0)
  richtig, dazu die gewöhnlichen GGUF-Typen. Upstream-llama.cpp kennt sie
  nicht oder liefert ohne Warnung Wortsalat.
- `llama-server`: HTTP-Schnittstelle nach OpenAI-Art (`/v1/chat/completions`,
  `/health`), spekulatives Dekodieren mit MTP-Kopf, DFlash oder DSpark.
- Das Rad: llama-cpp-python mit einem dokumentierten Patch für PrismMLs
  `llama.h`. Server und Rad stammen aus EINEM CMake-Lauf und tragen dieselben
  Bibliotheken; im Release liegen sie als getrennte Anhänge.
- Pakete: Windows x64 mit CUDA 12.8 oder CPU und Vulkan, Linux x64 (glibc 2.28)
  mit CUDA 12.8 oder CPU und Vulkan, macOS Apple Silicon mit Metal. Die
  CUDA-Builds reichen von Pascal (GTX 10xx) bis Blackwell (RTX 50xx), unter x86
  liegen alle CPU-Varianten von ggml bei.
- Vor dem Veröffentlichen auf echter Hardware gemessen (RTX 5070 Ti unter
  Windows und WSL2, Mac mini M4 Pro, Linux-VM): jede Variante rechnet richtig,
  Rad wie Server.

Einzelheiten, Messwerte und bekannte Grenzen stehen in [llamacpp/README.de.md](llamacpp/README.de.md).

**postgresql** (PostgreSQL 18.7):

- Der Datenbankserver mit `initdb`, `pg_ctl`, `psql`, `pg_dump` und
  `pg_restore`. Läuft als gewöhnlicher Nutzer aus jedem Ordner.
- Ohne ICU, OpenSSL, LLVM und die Erweiterungen aus `contrib`, dadurch klein
  und ohne fremde Bibliotheken. Gedacht für den eigenen Rechner, Verbindungen
  sind unverschlüsselt.
- Pakete: Windows x64, Linux x64 (glibc 2.28), macOS ab 14 auf Apple Silicon.

Einzelheiten und bekannte Grenzen stehen in [postgresql/README.de.md](postgresql/README.de.md).

## Werkzeuge

**[gguf-sentry](gguf-sentry/README.de.md)** prüft Modelle in den Formaten GGUF,
ONNX, safetensors und PyTorch auf Schadcode, ohne sie zu laden: versteckte
Programme am Dateiende, Code, der beim Laden läuft, Chat-Vorlagen, die aus ihrer
Sandbox ausbrechen, bekannte Schadmodelle. Reines Python, keine
weiteren Pakete, MIT. Wie es in deinem Projekt von selbst prüft, steht in
[gguf-sentry/docs/integration.de.md](gguf-sentry/docs/integration.de.md).

## Daten

| Daten | Was sie sind | Quelle | Lizenz | Release |
|---|---|---|---|---|
| [laender](laender/README.md) | IP-Bereiche zu Ländercode (IPv4 und IPv6), für die Ländersperren von Remi AI | [sapics/ip-location-db](https://github.com/sapics/ip-location-db), `user-country` | PDDL 1.0 (gemeinfrei) | `laender`, wöchentlich erneuert |
| [gguf-sentry: Sperrliste](gguf-sentry/blocklist/README.md) | Bekannte Schadmodelle, für gguf-sentry und Remi AI | [gguf-check](https://github.com/nicremo/gguf-check), [gguf-radar](https://github.com/Root0ne/gguf-radar) | MIT, CC BY 4.0 (Regeln) | `gguf-sentry-blocklist` |
| [sprechermodell](sprechermodell/README.md) | Modell der Sprechererkennung, eine feste Kopie | [k2-fsa/sherpa-onnx](https://github.com/k2-fsa/sherpa-onnx), 3D-Speaker CAM++ | Apache 2.0 | `sprechermodell-1` |

Anders als die Dienste sind `laender` und `sprechermodell` Spiegel: die Dateien
werden geprüft und weitergereicht, nie verändert. Die Sperrliste wird hier gepflegt.

## Wie die Releases aufgebaut sind

- **Ein Tag je Dienst, Quellstand und Betriebssystem**:
  `<dienst>-<commit7>-b<bau>-<windows|linux|macos>`. Bei postgresql steht statt
  des Commits die Version. Jeder Tag enthält alle Varianten
  seines Systems als Anhänge. Dazu kommen eine Datei `<tag>.sha256` (in der
  ersten Zeile die Gesamtsumme, darunter eine Zeile je Archiv und Rad) und neben
  jeder Datei eine `.json`-Beschreibung. Räder liegen neben den Archiven, nicht
  darin. llamacpp legt zusätzlich neben jedes Archiv und jedes Rad eine eigene
  `.sha256`.
- **Ein veröffentlichter Tag wird nie ersetzt.** Die Builds sind nicht
  bitgleich, und wer eine Prüfsumme festhält, käme sonst nicht mehr durch. Ein
  neuer Quellstand bekommt einen neuen Tag, die alten Tags bleiben. Ein
  besserer Bau desselben Quellstands bekommt die nächste Baunummer (`-b2`,
  `-b3`); die ersten Builds von qwentts tragen keine, llamacpp beginnt bei `-b1`.
- Jedes Archiv ist flach, nur postgresql behält seine Ordner `bin/`, `lib/` und
  `share/`. Es enthält die Programme, ihre Bibliotheken, die
  Upstream-Lizenzen (`LICENSE-*`), eine `HINWEIS.txt` mit Quelle und Commit und
  `.manifest.json` (Größe und SHA-256 jeder Datei).
- Releases sind als Vorabversion markiert, nie als „latest“.
- **Herkunftsnachweis**: Programme und Räder bekommen beim Bau eine von GitHub
  signierte Bescheinigung, aus welchem Workflow und Commit sie stammen. Sie
  liegt getrennt vom Release; ein ausgetauschter Anhang fällt damit auf, auch
  wenn seine `.sha256` mit ausgetauscht wurde. Prüfen mit der
  [GitHub-CLI](https://cli.github.com):

  ```
  gh attestation verify <Datei> --repo Ise-Kaey/Remi-AI-Services
  ```

  Den Nachweis gibt es ab `llamacpp-30256a2-b2` und `gguf-sentry-v0.2.1`, bei
  qwentts und postgresql ab dem nächsten Bau.

## Selbst bauen

Jeder Dienstordner hat ein `bau.py`, das auch die CI benutzt. Zum Beispiel:

```
python qwentts/bau.py --variante linux-cpu-x64 --bau build --packen
```

Die Workflows unter [.github/workflows](.github/workflows) rufen nur diese
Skripte auf. `python -m unittest discover -s tests -t .` startet die Tests. Dafür
braucht es weder Compiler noch Netz, nur PyYAML und typing-extensions.

## Urheber und Lizenzen

Die Dienste gehören ihren Urhebern. Dieses Repo fügt nur Bauskripte, Workflows
und Doku hinzu (MIT, siehe [LICENSE](LICENSE)). Die kopierten Quellbäume
behalten ihre eigenen Lizenzen:

- **qwentts.cpp**: ServeurpersoCom und die Autoren von omnivoice.cpp, MIT
- **ggml** (Fork [ServeurpersoCom/ggml](https://github.com/ServeurpersoCom/ggml)): die ggml-Autoren, MIT
- **cpp-httplib**: yhirose, MIT · **yyjson**: YaoYuan, MIT
- **llama.cpp** (Fork [PrismML-Eng/llama.cpp](https://github.com/PrismML-Eng/llama.cpp)): die ggml-Autoren, MIT
- **llama-cpp-python**: Andrei Betlen und Mitwirkende, MIT
- **PostgreSQL**: PostgreSQL Global Development Group, PostgreSQL-Lizenz
- **user-country** (Länderdaten): sapics/ip-location-db, PDDL 1.0
- **Qwen3-TTS**-Modelle und der 12-Hz-Tokenizer: Alibaba Qwen-Team, Apache 2.0.
  GGUF-Umwandlungen: [Serveurperso/Qwen3-TTS-GGUF](https://huggingface.co/Serveurperso/Qwen3-TTS-GGUF).
  Die Modelle sind **nicht** in den Paketen enthalten.
- Auf qwentts.cpp sind wir über
  [andimarafioti/faster-qwen3-tts](https://github.com/andimarafioti/faster-qwen3-tts)
  (MIT) gestoßen. Es bietet qwentts.cpp über `qwentts-cpp-python` als
  experimentelles GGML-Backend an. Die beiden Projekte sind eigenständig,
  qwentts.cpp ist nicht von faster-qwen3-tts abgeleitet.

Fehler im Dienst selbst gehören nach Upstream. Fehler in einem Paket aus
diesem Repo gehören hierher.
