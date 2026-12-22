# Automatisch prüfen lassen

[English](integration.md) · [Zurück zur Übersicht](../README.de.md)

Zwei Momente zählen: **nach dem Download** und **vor dem Laden**. Wenn nur eins
geht, prüfe vor dem Laden; das erfasst auch Dateien, die schon da waren oder
später verändert wurden.

## Vor dem Laden

`guard()` liefert den Pfad, wenn nichts die Datei sperrt, sonst wirft es
`BlockedModel`. Das passt in die Zeile, die das Modell lädt:

```python
from gguf_sentry import guard
from llama_cpp import Llama

llm = Llama(model_path=guard("model.gguf"))
```

Ist es ein geteiltes GGUF (`-00001-of-00003.gguf`), prüft `guard()` alle Teile.
Für einen Modellordner (transformers, diffusers) nimm `scan_folder()`. Es meldet nur:
liegen dort `.pt`-, `.ckpt`- oder `.bin`-Dateien, halte auch bei `pickle_foreign_code`
und `pickle_not_fully_checked` an, wie `guard()` es tut.
**Andere Dateien brauchen ihre eigene Prüfung:** Bildteile (`mmproj`),
LoRA-Adapter, Entwurfsmodelle. Liegen sie in einem Ordner, prüfe den Ordner.

Bei einem PyTorch-Checkpoint hält `guard()` auch bei Code aus Paketen an, die du
nicht freigegeben hast; siehe
[PyTorch- und Pickle-Dateien](../README.de.md#pytorch--und-pickle-dateien):

```python
from gguf_sentry import guard

checkpoint = guard("model.pt", trusted=["ultralytics"])
# danach: torch.load(checkpoint, ...)
```

Sonst übergeht `guard()` Warnungen. So siehst du sie, oder zeigst eine Meldung statt
eines Abbruchs:

```python
from gguf_sentry import scan

result = scan("model.gguf")
for finding in result.findings:
    print(finding.level, finding.code, finding.text("de"))
if result.blocked:
    print("wird nicht geladen:", result.target)
```

Startet dein Programm einen Server (llama.cpp, vLLM, …), prüfe, bevor du den
Prozess startest.

## Nach einem Download

Erst nach dem Repo fragen, dann die Datei prüfen. Mit `huggingface_hub`:

```python
from gguf_sentry import BlockedModel, check_source, guard
from huggingface_hub import hf_hub_download, hf_hub_url


def download(repo: str, filename: str) -> str:
    known = check_source(hf_hub_url(repo, filename))
    if known.blocked:
        raise BlockedModel(known)
    return guard(hf_hub_download(repo, filename), deep=True)
```

`deep=True` liest die ganze Datei einmal und vergleicht ihre Prüfsumme mit der
Sperrliste. Kennst du die Prüfsumme, die sie haben soll, gib sie als `sha256=`
mit; eine andere Datei wird dann als `changed` gesperrt.

Eine gesperrte Datei liegt noch auf der Platte. Lösche oder verschiebe sie,
damit kein anderes Programm sie lädt.

## In deiner eigenen App

Setz das Nachladen der Sperrliste in die Funktion, die prüft. Mit `max_age` geht
es höchstens einmal am Tag ins Netz, du brauchst also weder einen Zeitplan noch
`pip`-Updates. Ohne Netz gilt die bisherige Liste weiter, der nächste Versuch folgt
nach einer Stunde:

```python
from gguf_sentry import guard, update_blocklist


def check(path: str) -> str:
    try:
        update_blocklist(max_age=24 * 3600)
    except (OSError, ValueError) as error:
        print("Sperrliste nicht aktualisiert:", error)
    return guard(path)


check("model.gguf")
```

- Der erste Aufruf des Tages kann einen Moment dauern. Stört das, ruf
  `update_blocklist()` beim Programmstart im Hintergrund auf.
- Verschweig deinen Anwendern nicht, dass das Programm die Liste bei GitHub holt.
- Die Liste liegt im Cache-Ordner des Benutzers. Einen anderen Ordner wählst du
  mit der Umgebungsvariable `GGUF_SENTRY_HOME`.
- Die Schnellprüfung ist schnell genug für den Moment vor dem Laden. Die
  Tiefenprüfung gehört in den Hintergrund; den Fortschritt liefert `progress=`.
- Damit die Tiefenprüfung nicht jedes Mal läuft, merk dir Pfad, Größe,
  Änderungszeit, `blocklist_date()` und `gguf_sentry.__version__`. Ändert sich
  eins davon, prüfe neu.

## GitHub Actions

Der Lauf wird rot, wenn ein Modell im Repo gesperrt ist, wenn sich eins nicht
lesen lässt oder wenn es gar keine Modelldatei gibt. Warnungen machen ihn nicht
rot, auch nicht bei Pickle-Dateien mit Code aus anderen Paketen:

```yaml
name: model-scan
on: [push, pull_request]
permissions:
  contents: read
jobs:
  scan:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v7
        with:
          lfs: true
      - run: pip install "git+https://github.com/Ise-Kaey/Remi-AI-Services#subdirectory=gguf-sentry"
      - run: gguf-sentry scan --update --deep .
```

Ohne `lfs: true` liegen statt der Modelle nur kleine Textdateien im Repo; sie
erscheinen als Fehler.

Für eine feste Fassung gehört ein Commit in die Adresse:
`…/Remi-AI-Services@<commit>#subdirectory=gguf-sentry`.

## Einen Ordner nach Zeitplan

Linux und macOS, täglich um 4 Uhr (`crontab -e`):

```cron
0 4 * * * gguf-sentry scan --update --quiet "$HOME/models"
```

cron schickt die Ausgabe per Mail, wenn Mail eingerichtet ist. So gibt es nur eine
Ausgabe, wenn etwas gefunden wurde oder nicht geklappt hat. Findet cron den Befehl
nicht, nimm den vollen Pfad aus `command -v gguf-sentry`.

Windows, in der PowerShell, täglich um 4 Uhr für den Ordner `models` in deinem
Benutzerordner:

```powershell
schtasks /Create /SC DAILY /ST 04:00 /TN "gguf-sentry" /TR "cmd /c cd /d %USERPROFILE% & gguf-sentry scan --update --quiet models > gguf-sentry.txt 2>&1"
```

Windows meldet sich nicht von selbst: Funde stehen in `gguf-sentry.txt` in deinem
Benutzerordner, eine leere Datei heißt, es wurde nichts gefunden. Starte die
Aufgabe einmal von Hand und sieh nach, ob die Datei entsteht. Wird der Befehl nicht
gefunden, nimm den vollen Pfad aus `(Get-Command gguf-sentry).Source`.

## Ollama

Ollama speichert Modelle als Dateien ohne Endung. gguf-sentry erkennt sie am
Inhalt, prüfe also den Modellordner:

```sh
gguf-sentry scan "$HOME/.ollama/models"                 # macOS, Windows (PowerShell)
sudo gguf-sentry scan /usr/share/ollama/.ollama/models   # Linux-Dienst
```

Mit `sudo` gilt die Sperrliste des Benutzers root, setz `--update` also auch dort.

Hast du `OLLAMA_MODELS` gesetzt, nimm diesen Ordner. Ollama legt Chat-Vorlagen
zusätzlich einzeln ab; das sind keine GGUF-Dateien, und diese Prüfung erfasst sie
nicht.

## Andere Sprachen

Ruf den Befehl auf und lies das JSON:

```sh
gguf-sentry scan --json model.gguf
```

```json
[
  {
    "target": "model.gguf",
    "blocked": true,
    "findings": [
      {
        "code": "data_after_tensors",
        "level": "block",
        "text": "2048 bytes after the last tensor (kind: PE)",
        "values": {"bytes": 2048, "kind": "PE"}
      }
    ]
  }
]
```

Entscheide nach dem Rückgabewert: 0 laden, 1 nicht laden, 2 die Prüfung hat nicht
funktioniert oder es gab nichts zu prüfen. **Behandle 2 nicht als „sauber“.**
