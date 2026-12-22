# gguf-sentry

[English](README.md)

Prüft Modelle in den Formaten GGUF, ONNX, safetensors und PyTorch auf Schadcode,
**ohne sie zu laden**. Python 3.10 oder neuer, keine weiteren Pakete, nichts
verlässt deinen Rechner.

```sh
pip install "git+https://github.com/Ise-Kaey/Remi-AI-Services#subdirectory=gguf-sentry"
gguf-sentry scan --lang de ~/models
```

Weigert sich dein System (`externally-managed-environment`), nimm eine virtuelle
Umgebung oder für den Befehl allein `pipx install`.

```python
from gguf_sentry import scan

result = scan("model.gguf")
if result.blocked:
    raise SystemExit(result.text("de"))
```

**Soll es von selbst laufen?** In [docs/integration.de.md](docs/integration.de.md)
stehen fertige Beispiele: vor dem Laden, nach einem Download, in GitHub Actions,
nach Zeitplan, für Ollama.

## Was es findet

| Code | Stufe | Bedeutung |
|---|---|---|
| `blocklisted_repo`, `blocklisted_file`, `blocklisted_template` | block | bekanntes Schadmodell |
| `data_after_tensors` | block bei Programmen, Skripten, Archiven und bekanntem Schadcode, sonst warn | am Ende der Datei hängt etwas |
| `data_in_gap` | genauso | Daten zwischen den Tensoren versteckt |
| `broken_header`, `overlapping_tensors` | block | die Datei widerspricht sich selbst; auch unvollständige Downloads und sehr alte oder unbekannte GGUF-Versionen |
| `not_fully_checked` | warn | ein Teil der Datei ließ sich nicht prüfen: eine große Lücke (die Tiefenprüfung liest sie), ein unbekannter Tensortyp oder ein sehr langer Kopf oder Text |
| `template_python_internals` | block | die Chat-Vorlage will aus ihrer Sandbox ausbrechen |
| `template_obfuscated` | block | die Chat-Vorlage versteckt Befehle: zerlegt, als Base64, als Zeichencodes, in unsichtbaren Zeichen |
| `template_rule` | block | die Chat-Vorlage passt zum Muster eines bekannten Angriffs |
| `template_commands` | warn | die Chat-Vorlage nennt Befehle oder Downloads; das tun auch Vorlagen für Werkzeuge |
| `template_invisible_characters` | warn | unsichtbare Zeichen in der Chat-Vorlage |
| `metadata_commands` | warn | ein anderes Textfeld der Datei nennt Befehle |
| `pickle_dangerous_code` | block | beim Laden ruft eine PyTorch-/Pickle-Datei Systemfunktionen oder bekannte Wege zum Ausführen von Code auf |
| `pickle_foreign_code` | warn | beim Laden läuft Code aus einem anderen Paket; es wird genannt |
| `pickle_not_fully_checked` | warn | ein Teil der Pickle-Daten ließ sich nicht lesen |
| `onnx_path_escape` | block | ein ONNX-Modell lädt Dateien außerhalb seines Ordners |
| `onnx_unreadable` | warn | der Rest der ONNX-Datei ließ sich nicht lesen; ohne weiteren Befund ist die Datei ein Fehler |
| `changed` | block | die Datei hat nicht die erwartete Prüfsumme |
| `hidden_in_weights` | block | ein Programm, ein Archiv oder Text in Gewichten, die das Modell nie benutzt; nur in der Tiefenprüfung |
| `data_in_zero_scale_blocks`, `reachable_unused_tokens` | warn | viele unbekannte Daten in solchen Gewichten, oder „unbenutzte“ Tokens, die doch vorkommen können; nur in der Tiefenprüfung |
| `trojan_…` | block oder warn | Spuren auf diesem Rechner, nur aus `check_computer()` |

**block** heißt: bekannt schädlich oder nie zulässig, also nicht laden. **warn**
heißt: ungewöhnlich, kommt aber auch bei sauberen Dateien vor, also ansehen.

Die Schnellprüfung liest Kopf, Lücken und Ende der Datei, meist in deutlich
unter einer Sekunde; sehr große Pickle-Dateien brauchen ein paar Sekunden. Die
Tiefenprüfung (`--deep`, `deep=True`) liest alles, rechnet die SHA-256 und geht die quantisierten Gewichte durch, auf einer schnellen
SSD etwa 1 GB pro Sekunde.

## PyTorch- und Pickle-Dateien

Dateien mit `.pt`, `.pth`, `.ckpt`, `.bin`, `.pkl` und `.joblib` sind kleine
Programme: beim Laden läuft Code. gguf-sentry liest, welche Funktionen eine Datei aufrufen würde,
und führt keine davon aus. Es gibt drei Ergebnisse:

| Die Datei ruft auf | Ergebnis |
|---|---|
| nur, was PyTorch in seinem sicheren Modus (`weights_only=True`) selbst zulässt, und wenige harmlose Python-Typen | sauber |
| anderes, was mit Python kommt, oder bekannte Wege, über pip, torch, numpy und andere Code auszuführen | block |
| Code aus einem anderen Paket, etwa `ultralytics` | warn, mit dem Namen des Pakets |

Eine Warnung ist bei älteren Checkpoints und bei Modellen, die als ganzes Objekt
gespeichert wurden, normal. Einzelne davon werden gesperrt, obwohl niemand Böses
wollte, etwa Modelle aus `torch.fx`: sie führen wirklich Quelltext aus der Datei aus.
Kennst du das Paket, und kommt das Modell von dessen
Machern? Wenn nicht, lade die Datei nicht. `__torch__` steht für TorchScript: das
Programm darin wird nicht geprüft. `__main__` steht für das eigene Skript des
Autors.

`guard()` ist hier strenger und hält auch bei diesen Warnungen an. Pakete, denen du
vertraust, gibst du frei:

```python
from gguf_sentry import guard

path = guard("model.pt", trusted=["ultralytics", "numpy"])
```

Damit vertraust du allem in diesen Paketen. Was gesperrt ist, bleibt gesperrt.
**Hast du die Wahl, nimm safetensors**: dieses Format kann keinen Code enthalten.

## Was es nicht kann

- Es findet Bekanntes und bekannte Machart. **Ein sauberes Ergebnis ist keine
  Garantie.**
- Hintertüren in den Gewichten selbst findet keine statische Prüfung. Auch Daten,
  die auf die untersten Bits gewöhnlicher Gewichte verteilt sind, fallen nicht auf.
- Die Suche in den Gewichten umfasst die üblichen quantisierten Typen.
  Unquantisierte Tensoren (F32, F16, BF16) und ein paar seltene Typen gehen nur in
  die Prüfsumme ein.
- Verschleierung in Chat-Vorlagen löst es nur bei verbreiteten Methoden auf.
- Bei Tensortypen, die es noch nicht kennt (ganz neue Quantisierungen), weiß es
  nicht, wo die Daten enden. Angehängtes fällt bei so einer Datei nicht auf; im
  Ergebnis steht dann `not_fully_checked`.
- Keras (`.h5`, `.keras`), NumPy (`.npy`, `.npz`) und Archive wie `.nemo` oder
  `.tar.gz` sind nicht abgedeckt. Einzeln genannt sind sie ein Fehler, nie „sauber“.
  **In einem Ordner werden sie ohne Meldung übergangen**, ebenso `.bin`-Dateien, die in
  keinem der unterstützten Formate sind. Gepackte joblib-Dateien (`.joblib`, `.pkl`)
  lassen sich auch nicht lesen; sie sind auch in einem Ordner ein Fehler.
- Geprüft wird die Datei, wie sie in diesem Moment ist. Prüfe dort, wo nur du
  schreiben darfst.

## Befehl

```sh
gguf-sentry scan PFAD...            # Dateien und Ordner
gguf-sentry scan --deep PFAD...     # ganze Dateien
gguf-sentry scan --update PFAD...   # vorher die aktuelle Sperrliste holen, höchstens einmal am Tag
gguf-sentry check-url URL           # vor einem Download von Hugging Face
gguf-sentry computer                # Spuren des Trojaners ollie auf diesem Rechner
gguf-sentry update                  # aktuelle Sperrliste laden
```

`--json` gibt JSON aus, `--quiet` nur Dateien mit Befunden oder Fehlern,
`--lang de` deutsche Meldungen. Rückgabewert: **0** nichts gesperrt, **1** etwas
gesperrt, **2** eine Datei ließ sich nicht lesen oder ist kein Modell, oder es gab
nichts zu prüfen. Warnungen allein ändern den Rückgabewert nicht.

## Python

| Funktion | Zweck |
|---|---|
| `scan(path, deep=False, sha256="", progress=None)` | eine Datei, liefert ein `Result` |
| `guard(path, deep=False, sha256="", trusted=())` | liefert den Pfad oder wirft `BlockedModel`; prüft alle Teile eines geteilten GGUF-Modells, übergeht Warnungen außer bei PyTorch-/Pickle-Dateien |
| `scan_folder(folder, deep=False)` | ein `Result` je Modelldatei, auch ohne Dateiendung |
| `check_source(url, sha256="")` | steht das Hugging-Face-Repo oder die Prüfsumme auf der Sperrliste? `ValueError`, wenn die Adresse kein Hugging-Face-Modell nennt |
| `check_template(text)` | eine Chat-Vorlage, etwa aus `tokenizer_config.json` |
| `check_computer()` | Spuren des Trojaners ollie, nur lesend |
| `update_blocklist(max_age=0)` | aktuelle Sperrliste laden; mit `max_age` in Sekunden nur, wenn der letzte Blick länger her ist |
| `blocklist_date()` | Stand der benutzten Liste |

`Result` hat `blocked`, `clean`, `findings`, `error`, `sha256` (nach einer
Tiefenprüfung), `text("de")` und `as_dict()`. Jeder Befund hat `code`, `level`
(`"block"` oder `"warn"`), `values` und `text()`. Die Codes bleiben gleich, neue
können dazukommen. `scan()` wirft `OSError`, wenn sich die Datei nicht lesen
lässt, und `UnsupportedFormat`, wenn sie in keinem der unterstützten Formate ist.
Alles andere im Paket ist intern.

## Sperrliste

**Für eine neue Liste musst du das Paket nicht aktualisieren.** Das Paket bringt
eine mit, und die aktuelle liegt hier als eigene kleine Datei in den Releases. Hol
sie mit einer Zeile vor dem Prüfen, sie geht höchstens einmal am Tag ins Netz:

```python
from gguf_sentry import update_blocklist

try:
    update_blocklist(max_age=24 * 3600)
except (OSError, ValueError):
    pass  # kein Netz: die bisherige Liste gilt weiter
```

Auf der Kommandozeile: `gguf-sentry scan --update`. Eine geladene Liste wird vor
der Übernahme geprüft und **fügt nur Einträge hinzu**: was mit dem Paket kam,
entfernt sie nie. Wie Einträge hineinkommen, steht in
[blocklist/README.md](blocklist/README.md). Das Paket selbst aktualisierst du ab und
zu, so kommen neue Prüfungen.

Dieser Download ist die einzige Verbindung, die das Paket aufbaut, und nur auf
deinen Aufruf hin. Er geht an GitHub und enthält nichts über deine Modelle.

Ein Schadmodell oder einen Fehlalarm gefunden?
[Issue anlegen](https://github.com/Ise-Kaey/Remi-AI-Services/issues). Bitte das
Modell verlinken, nicht hochladen.

## Lizenz

MIT, siehe [LICENSE](LICENSE). Die Sperrliste enthält Regeln unter CC BY 4.0; die
Quellen der Liste und der Prüfungen stehen in [NOTICE.md](NOTICE.md). gguf-sentry stammt aus
[Remi AI](https://github.com/Ise-Kaey/Remi-AI-Stream-Companion), das denselben
Code benutzt.
