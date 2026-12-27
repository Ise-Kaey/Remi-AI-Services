# llamacpp: llama-cpp-python mit PrismMLs llama.cpp

*English: [README.md](README.md)*

Ein Rad von [llama-cpp-python](https://github.com/abetlen/llama-cpp-python),
dessen Bibliotheken aus [PrismMLs llama.cpp](https://github.com/PrismML-Eng/llama.cpp)
stammen (Release `prism-b12397-30256a2`). Nur PrismMLs Fork rechnet die
Quantisierungstypen der Bonsai-Modelle (PQ2_0, PTQ1_0, PQ1_0) richtig.
Upstream-llama.cpp kennt sie nicht oder lädt sie und liefert ohne Warnung
Wortsalat.

Der eigene Bau (Schritt 2) liefert je Variante den `llama-server` und das Rad
aus EINEM CMake-Lauf: beide tragen byte-gleich dieselben Bibliotheken.

## Stand

| Schritt | Was | Releases |
|---|---|---|
| 1 | Räder aus PrismMLs fertigen Release-Paketen plus gepatchter Bindung: Messräder (Bau 0) | keine, nur Artefakte des Workflow-Laufs |
| 2 | Eigener CMake-Bau aus [`quelle/`](quelle), Server-Archiv und Rad aus einem Bau | `llamacpp-ba8becb-b1-windows`, `-linux`, `-macos` |
| 3 | Bau 2: drei Patches aus Upstream-llama.cpp auf `quelle/`, weitere Parameter im Rad | `llamacpp-ba8becb-b2-windows`, `-linux`, `-macos` |
| 4 | Neuer PrismML-Stand vom 24.12.2026, dieselben Patches; mehrere Instanzen teilen ein Modell (`modell_von`) | `llamacpp-30256a2-b1-windows`, `-linux`, `-macos` |
| 5 | Bau 2 desselben Stands: sicherere Bibliothekssuche der Bindung, schärfere Strukturprüfung, Herkunftsnachweis | `llamacpp-30256a2-b2-windows`, `-linux`, `-macos` |

## Patches auf quelle/

`quelle/` ist unverändert PrismMLs Stand. Vor dem CMake-Lauf kopiert
`bau.py --packen` sie und wendet die Patches aus [`patches/`](patches) mit
`git apply` an. Jeder Patch nennt im Kopf seinen Upstream-Commit und was an
PrismMLs Code angepasst werden musste.

| Patch | Upstream llama.cpp | Was |
|---|---|---|
| `01-qwen4-vokabel.patch` | `74e7f44` | kennt den Pre-Tokenizer `qwen4` (`ignore_merges`): Qwen4 lädt ohne `--override-kv tokenizer.ggml.pre=str:qwen35`; `reasoning_effort: "off"` schaltet das Denken ab wie `"none"` |
| `02-ple-shards.patch` | `5f490d7` | `--ple <datei>` (Alias `--shard`): weitere GGUF-Dateien von beliebigem Ort, nach dem Modell geladen, etwa eine Per-Layer-Embedding-Tabelle statt des nummerierten zweiten Teils |
| `03-mtp-hnorm.patch` | `0a06981` | normiert die versteckte Eingabe von Qwen4s MTP-Kopf über die volle Breite `hc*n_embd` (bessere Annahme ab dem zweiten Entwurfstoken) |

Beispiel: DASLabs Qwen4 mit der n-gram-Tabelle als eigener Datei. Der
nummerierte zweite Teil darf fehlen:

```
llama-server -m Qwen4-35B-A3B-GSQ-RCO-IQ3_XXS-00001-of-00002.gguf --ple ngram/Qwen4-35B-A3B-ngram-Q8_0.gguf
```

Das Rad bekommt die passenden Parameter (siehe Änderungen an der Bindung).
[`pruefen/tokenizer.py`](pruefen/tokenizer.py) prüft den Tokenizer gegen die
`tokenizer.json` des Modells: jede Vokabel, die für sich ein Wortstück der
Trennregel ist, muss ihre eigene ID werden. Bau 1 mit dem Override wich bei
201 Vokabeln ab.

## Varianten

| Variante | Rechnet auf | Plattform des Rads |
|---|---|---|
| `win-cuda` | NVIDIA (CUDA 12.8; Schritt 1: 12.4), CPU | `win_amd64` |
| `win-cpu` | CPU (alle x86-Varianten, beim Start wird die passende gewählt), Vulkan | `win_amd64` |
| `linux-cuda` | NVIDIA (CUDA 12.8), CPU | `manylinux_2_28_x86_64` (Schritt 1: `manylinux_2_34`) |
| `linux-cpu` | CPU, Vulkan | `manylinux_2_28_x86_64` (Schritt 1: `manylinux_2_34`) |
| `macos-arm64` | Metal, CPU | `macosx_14_0_arm64` |
| `win-vulkan`, `linux-vulkan` | Vulkan, nur Schritt 1: Messräder, nach denen Vulkan in die CPU-Varianten kam | wie oben |

Die CUDA-Varianten sind für Pascal (GTX 10xx) bis Blackwell (RTX 50xx)
übersetzt: nativ für `sm_61`, `sm_75`, `sm_86`, `sm_89` und `sm_120a`, dazu PTX
für `compute_75` und `compute_80`.

Vulkan in den CPU-Varianten: ggml lädt das Backend nur, wenn ein
Vulkan-Treiber da ist; sonst rechnet die CPU. Messwerte unten.

Server-Archiv: `llamacpp-<commit7>-b<bau>-<variante>.zip` (Windows) bzw.
`.tar.gz`, flach: `llama-server`, die Bibliotheken (dieselben wie im Rad, dazu
`llama-common` und `llama-server-impl`), unter Windows die
MSVC-Laufzeit, unter Linux `libgomp`, `LICENSE-*`, `HINWEIS.txt` und
`.manifest.json` mit der Prüfsumme jeder Datei. Keine symbolischen Links.

Radname: `llama_cpp_python-0.3.38+prism.b12397.30256a2.<art>.b<bau>-py3-none-<plattform>.whl`,
`<art>` ist `cu128` (Schritt 1 unter Windows: `cu124`), `cpu`, `vulkan` oder `metal`. Der Python-Tag ist
`py3-none`, weil die Bindung die Bibliotheken über ctypes lädt.

## Das Rad allein installieren

```
pip install llama_cpp_python-0.3.38+prism.b12397.30256a2.cpu.b2-py3-none-win_amd64.whl
```

pip installiert die Abhängigkeiten wie gewohnt mit: `typing-extensions`,
`numpy`, `diskcache`, `jinja2`. Die CUDA-Räder brauchen die CUDA-12-Laufzeit
(cudart, cuBLAS), die **nicht** im Rad liegt. Am einfachsten: das
CUDA-Toolkit installieren; sein `bin`-Ordner steht im `PATH`, und ggml findet
die Laufzeit dort.

Das Extra `cuda` installiert die Laufzeit aus pip
(`nvidia-cuda-runtime-cu12`, `nvidia-cublas-cu12`):

```
pip install "llama_cpp_python-0.3.38+prism.b12397.30256a2.cu128.b2-py3-none-win_amd64.whl[cuda]"
```

Diese Pakete legen die Bibliotheken unter `site-packages/nvidia/*/bin`
(Windows) bzw. `.../lib` (Linux) ab, wo niemand sucht. Diese Ordner gehören
vor dem Start von Python in den `PATH` (Windows) bzw. `LD_LIBRARY_PATH`
(Linux). Sonst lädt das CUDA-Backend nicht, und **ggml schweigt dazu**: das
Modell rechnet dann auf der CPU. `llama_cpp.llama_supports_gpu_offload()`
sagt, ob eine GPU rechnet.

Mindestsysteme: Windows 10 x64 mit der Microsoft-Visual-C++-Laufzeit
2015–2022; Linux x64 mit glibc 2.28 (Debian 11, RHEL 8; der Bau läuft im
Container `manylinux_2_28`, Schritt 1 brauchte 2.34); macOS 14 auf Apple
Silicon. CUDA braucht einen
NVIDIA-Treiber für CUDA 12.

## Was der Bau prüft

Kein Rad verlässt den Bau ungeprüft:

1. **Strukturprüfung**: ein kleines C++-Programm, gegen PrismMLs `llama.h`
   übersetzt, gibt `sizeof`, `offsetof` und Feldtypen jeder gebundenen
   Struktur, den Wert jeder Konstante und den Prototyp jeder gebundenen
   Funktion aus; der Bau vergleicht mit dem, was die ctypes-Bindung annimmt.
   Ein einziges verschobenes Feld lädt problemlos und liest danach jeden
   Parameter dahinter falsch.
2. **Unversehrtheit**: jeder Eintrag wird ganz gelesen (CRC-32), mit `RECORD`
   abgeglichen, keine Symlinks, Name und Metadaten stimmen überein.
   Hintergrund: die Upstream-Metal-Räder 0.3.29 und 0.3.31 bis 0.3.35 sind mit
   falschen Prüfsummen veröffentlicht, pip bricht mit
   `BadZipFile: Bad CRC-32` ab.
3. **venv-Probe**: frische venv, `pip install` mit den Abhängigkeiten aus
   PyPI, ein Selbsttest, der die Vorgabewerte der Bibliothek über die Bindung
   zurückliest, und (wo der Runner rechnen kann) eine feste Frage an
   Ternary-Bonsai-2-4B (PQ2_0), die richtig beantwortet werden muss. „Laden
   ist nicht rechnen.“ Seit `ba8becb-b2` lädt er das Modell mit `n_cpu_moe` und
   `tensor_overrides`, und `special_ausgeben` muss das Ende-Token in den Text
   bringen. Seit `30256a2-b1` muss eine zweite Instanz mit `modell_von`
   dieselben Gewichte nutzen und dasselbe antworten.
4. **Startprobe** (eigener Bau): das Server-Archiv wird ausgepackt,
   `llama-server --version` muss starten und PrismMLs Stand melden
   (`build 12397, commit 30256a2`). Unter Linux darf keine Bibliothek mehr
   als glibc 2.28 verlangen und nichts außer glibc, der C++-Laufzeit, CUDA
   (cuda) und libvulkan (cpu) vom System nehmen.

## Gemessen

Vor dem Veröffentlichen von `b1` auf echter Hardware, je Variante das Rad
([`pruefen/messung.py`](pruefen/messung.py): vier feste Fragen, je fünfmal) und
der `llama-server` aus dem Archiv (eine feste Frage und eine Zählfrage über 111
Tokens, nach einer Aufwärmanfrage). Modelle: Ternary-Bonsai-8B (Bonsai 1),
Ternary-Bonsai-2-4B, Ternary-Bonsai-2.5-27B (alle PQ2_0) und
Qwen2.5-7B-Instruct Q3_K_M.

| Variante | Maschine | Geräte | Rad | Server | Server-Tempo in t/s (8B / 2-4B / 27B / Qwen2.5) |
|---|---|---|---|---|---|
| `win-cuda` | RTX 5070 Ti | CUDA0, alle Schichten | 4 × 20/20 | 4/4 | 202 / 283 / 73 / 150 |
| `win-cpu` | RTX 5070 Ti | Vulkan0, alle Schichten | 4 × 20/20 | 4/4 | 175 / 202 / –¹ / 128 |
| `linux-cuda` | RTX 5070 Ti, WSL2 | CUDA0, alle Schichten | 4 × 20/20 | 4/4 | 223 / 238 / –¹ / 152 |
| `macos-arm64` | Mac mini M4 Pro | MTL0, alle Schichten | 4 × 20/20 | 4/4 | 66 / 86 / 20 / 32 |
| `linux-cpu` | VirtualBox-VM | CPU | richtig | richtig (2-4B) | in der VM nicht gewertet |

¹ Mit dem vollen Trainingskontext dicht am Grafikspeicher gemessen, nicht
aussagekräftig (siehe Bekannte Grenzen); `win-cuda` mit `-c 8192`: 73 t/s.

**Gegen PrismMLs eigenen Server** (dasselbe `ba8becb`, PrismMLs
win-cuda-Paket mit CUDA 12.4), gleiche Karte, 15 feste Extraktionsaufgaben aus
Remi AI: gleiche Ergebnisse bei allen sechs Kandidaten (eine von 90
Rohantworten weicht im Wortlaut ab, nicht in der Bewertung). Tempo gleich
oder 2–5 % schneller, mit einer Ausnahme (unten).

**`30256a2-b1` gegen `ba8becb-b2`**, bisher nur `win-cuda` auf der RTX 5070 Ti,
Antworten in t/s:

| Weg | Modell | `ba8becb-b2` | `30256a2-b1` |
|---|---|---|---|
| Rad | Ternary-Bonsai-2-4B | 230 | 262 |
| Rad | Ternary-Bonsai-2-9B | 162 | 182 |
| Rad | Qwen3.5-9B Q3_K_M | 115 | 126 |
| Rad | Ternary-Bonsai-2.5-27B | 72 | 75 |
| Server mit MTP | Ternary-Bonsai-2.5-27B | 100 | 101 |
| Server mit MTP | Qwen4-35B-A3B IQ2_S | 134 | 131 |

## Bekannte Grenzen

- **Qwen3.5-9B (Q3_K_M) mit MTP-Entwurf und 4 Slots** ist auf einer RTX 5070 Ti
  rund 11 % langsamer als PrismMLs CUDA-12.4-Paket (136 gegen 153 t/s, in
  zwei Messreihen gleich); ohne Entwurf gleich schnell. Die Ursache ist offen,
  zum Beispiel ein anderer Kernelpfad bei nativem `sm_120a` gegenüber PrismMLs
  PTX für `compute_90`.
- **`llama-server` ohne `-c`** legt den vollen Trainingskontext an (Bonsai 2:
  262144 Tokens) und verkleinert ihn nur, um in den Grafikspeicher zu passen.
  Ohne GPU landet alles im RAM. Für den Betrieb `-c` setzen.
- Die Zeile `offloaded N/N layers to GPU` zeigt `llama-server` erst ab `-lv 4`;
  `--list-devices` nennt die Geräte.
- Das Rad lädt keinen MTP-Kopf: spekulatives Dekodieren mit Qwen4s MTP ist
  Sache des `llama-server`.

## Unterschiede zu llama-cpp-python

Für alle, die das Rad statt des gewöhnlichen llama-cpp-python 0.3.38 einsetzen.
Es heißt genauso und ersetzt ein installiertes; zusammen in einer Umgebung
gehen sie nicht.

**Es fehlt**, weil PrismMLs `llama.h` es nicht hat:

- In `llama_cpp.mtmd_cpp` 20 Funktionen, vor allem zu Sprachausgabe, Stimmen
  und Medien-Metadaten (`mtmd_gen_audio_g2p`, `mtmd_helper_get_media_meta`,
  `mtmd_helper_resampler_*` ...), und die Felder und Konstanten dazu. Bilder
  gehen seit `30256a2-b2`, auch über die Vision-Chat-Handler
  (`MTMDChatHandler` ...); davor fehlte das ganze Modul.
- `llama_cpp.llama_cpp_ext`.
- Die Funktionen zu NextN (`llama_*_nextn*`, `llama_set_ctx_state_src`,
  `llama_get_ctx_other`), DFlash (`llama_model_dflash_*`,
  `llama_model_target_layer_ids*`, `LLAMA_DFLASH_VARIANT_*`), den Eingaben je
  Schicht (`llama_*_embeddings_layer_inp*`), `llama_*embd*_row` und
  `llama_model_meta_arr_*`.
- Das Feld `moe_cache_cpu_share` der Kontextparameter.

**Es ist anders:**

- Der C++-Teil ist PrismMLs Fork mit [drei Patches](#patches-auf-quelle). Einer
  davon ändert `llama_model_load_from_splits`: zusätzliche Dateien hinter den
  nummerierten Teilen sind erlaubt. `ple_path` baut darauf auf.
- Zahlenwerte einiger `GGML_TYPE_*` und `LLAMA_FTYPE_*` und der Aufbau zweier
  Strukturen folgen PrismML. Eigener ctypes-Code gegen Upstreams `llama.h` passt
  nicht dazu.
- Unter Windows sucht die Bindung ihre DLLs seit `30256a2-b2` nur im Rad, in
  den mit `os.add_dll_directory` genannten Ordnern und im System, und sie ändert
  den `PATH` nicht mehr. Vorher gewann eine `ggml.dll` im Arbeitsordner. ggml
  selbst sucht die CUDA-Laufzeit weiter im `PATH`; im Rad-Ordner `llama_cpp/lib`
  wird sie ebenfalls gefunden.
- Eine zweite, fremde ggml-Kopie im selben Prozess (ein anderes Paket mit
  eigener `ggml.dll` oder `libggml.so.0`) bleibt ein Risiko: das System
  vergibt gleichnamige Bibliotheken nur einmal. Wer das nicht ausschließen kann,
  startet den `llama-server` als eigenen Prozess.

## Änderungen an der Bindung

Der Python-Teil von llama-cpp-python 0.3.38 (Commit `12b4de4`) liegt
unverändert in [`bindung/`](bindung); [`bindung.patch`](bindung.patch) passt
ihn an PrismMLs `llama.h` an:

- PrismMLs Quantisierungstypen (`LLAMA_FTYPE_MOSTLY_PQ2_0` u. a.,
  `GGML_TYPE_COUNT = 146`); `F8_E4M3` und die DFlash-Aufzählung gibt es dort
  nicht.
- Die geänderten Strukturen `llama_model_params` (`dspark_head_source` vorn)
  und `llama_context_params` (`defrag_thold`, `path_kv_mean_center`,
  `n_kv_vram_cells`).
- Funktionen, die PrismMLs `llama.h` nicht hat, werden nicht gebunden (sonst
  scheitert schon `import llama_cpp`).
- Korrekturen, die älter sind als PrismML: `LLAMA_SESSION_VERSION` 11,
  `LLAMA_STATE_SEQ_VERSION` 4, `llama_opt_params.optimizer_type`.
- Backends werden beim Import geladen: die Bibliotheken sind mit
  `GGML_BACKEND_DL` gebaut, CPU-Varianten, CUDA, Metal und Vulkan sind also
  eigene Bibliotheken, die ggml erst auf Anruf lädt. Ohne das scheitert jedes
  Modell an „no backends are loaded“. Seit `30256a2-b2` fragt die Bindung dafür
  die ggml-Kopie, die `libllama` schon geladen hat; vorher konnte ein gesetztes
  `LD_LIBRARY_PATH` zu zwei Kopien führen.
- Seit `30256a2-b2` liegt die Multimodal-Bindung (`mtmd_cpp.py`) bei, nach
  PrismMLs `mtmd.h`: ohne die 20 Funktionen, die dort fehlen, und mit seinen
  Strukturen. Geprüft mit Bildern an Ternary-Bonsai-2.5-27B samt mmproj
  (Windows, CUDA); Ton und Video sind nicht erprobt.
- Seit `30256a2-b2` heißen unter Linux und macOS alle Bibliotheken im Rad wie
  im Bau (`libllama.so.0`, `libllama.0.dylib`), und die Bindung sucht sie auch
  so: `libmtmd` verlangt `libllama` unter genau diesem Namen.
- Seit `ba8becb-b2` nimmt `Llama(...)`:
  - `n_cpu_moe=N`: die MoE-Experten der ersten N Schichten bleiben im
    Hauptspeicher (wie `--n-cpu-moe`); unter 0 ist ein Fehler, wie am Server;
  - `tensor_overrides=[(regex, "CPU")]`: wie `-ot regex=CPU`, Ziel ist nur
    der Hauptspeicher;
  - `lazy_mode` 0/1/2 (`llama_lazy_mode`), `None` lässt die Vorgabe der
    Bibliothek;
  - `moe_cache_mib`: Gerätecache für die Experten im Hauptspeicher
    (`--moe-cache-mib`), nicht unter 0;
  - `ple_path`: wie `--ple`, geladen über `llama_model_load_from_splits`;
  - `special_ausgeben=True`: Antworten detokenisieren Sondertokens. Bei Qwen4
    sind `<think>` und `</think>` Steuer-Tokens; ohne das fällt `</think>`
    still aus dem Text, und das Denken lässt sich nicht mehr von der Antwort
    trennen. Ein ausdrückliches `detokenize(..., special=...)` geht vor.
- Seit `30256a2-b1` nimmt `Llama(...)` außerdem `modell_von=<Instanz>`: die neue
  Instanz nutzt die Gewichte der genannten (dieselbe Datei, sonst
  `ValueError`) und legt nur ihren eigenen Kontext an. Die Modellparameter
  (`n_gpu_layers` usw.) kommen von dort, mitgegebene werden ignoriert (seit
  `30256a2-b2` mit Warnung, wenn sie weder Vorgabe noch Wert des geteilten
  Modells sind);
  Kontext-, Chat- und Ausgabeparameter gibt der Aufrufer selbst an. Mehrere Instanzen dürfen gleichzeitig
  rechnen; freigegeben wird das Modell mit der letzten. Eine mit `pickle`
  kopierte Instanz lädt ihre eigenen Gewichte. Bei 8192 Tokens Kontext
  kostet eine weitere Instanz von Ternary-Bonsai-2-9B so 888 statt 2992 MiB,
  von Ternary-Bonsai-2-4B 918 statt 1954 MiB.
- Stücke über 32 Bytes: `llama_token_to_piece` meldet die nötige Größe; die
  Bindung ruft es dann mit einem so großen Puffer noch einmal auf. Vorher fiel
  ein solches Token (ein langes Sondertoken mancher Modelle) wortlos aus dem
  Text, und `token_to_piece` gab den ganzen 32-Byte-Puffer zurück.

## Selbst bauen

```
python llamacpp/bau.py --strukturen --bau build/pruef
python llamacpp/bau.py --rad --herkunft prism --variante win-cpu --lib <Ordner mit llama.dll> --aus dist
python llamacpp/bau.py --venv-probe dist/llama_cpp_python-...whl --modell Ternary-Bonsai-2-4B-PQ2_0.gguf
python llamacpp/bau.py --packen --variante win-cpu --bau build/win-cpu --aus dist
python llamacpp/bau.py --startprobe build/probe --variante win-cpu --aus dist
```

`--packen` ist der eigene Bau: Strukturprüfung, gepatchte Kopie von `quelle/` (mit den alten Zeitstempeln; weichen die Patches vom letzten Bau im selben `--bau` ab, wird dieser Ordner vorher geleert, damit nichts Veraltetes überlebt), CMake-Lauf mit Ninja,
Server-Archiv und Rad. Braucht CMake, Ninja und den Compiler, für `cuda` das
CUDA-Toolkit 12.8, für Vulkan in `win-cpu`/`linux-cpu` `glslc` und die
SPIRV-Header (Vulkan-SDK). Im Container `manylinux_2_28` gibt es kein
`glslc`-Paket; der Workflow baut es dort aus shaderc, per Commit
festgenagelt, zusammen mit den Vulkan- und SPIRV-Headern aus SDK 1.4.313.

Der Workflow `llamacpp` nimmt `system`, `herkunft` (`prism` für die Messräder
aus Schritt 1, `eigen` für den eigenen Bau), `veroeffentlichen` und `variante`.
Mit `variante` baut er nur eine Variante, etwa um einen roten Job mit neuem
Commit zu wiederholen; veröffentlicht wird nur die volle Auswahl, weil ein
Release je System nie ersetzt wird.

Die Strukturprüfung braucht einen C++-Compiler (unter Windows in `vcvars64`).
`--erneuern` holt die Quellkopien neu (braucht git).
[`pruefen/messung.py`](pruefen/messung.py) misst Richtigkeit und Tempo auf
echter Hardware (`--gpu-schichten 99`).

## Lizenzen

- **llama-cpp-python**: Andrei Betlen und Mitwirkende, MIT
  (`llama_cpp/lib/LICENSE-llama-cpp-python` im Rad)
- **llama.cpp** und **ggml**: die ggml-Autoren, MIT; Fork von PrismML
  (`llama_cpp/lib/LICENSE-llama.cpp`)
- **Ternary-Bonsai-2**-Modelle: PrismML. Sie sind **nicht** Teil des Rads.

`llama_cpp/lib/HINWEIS.txt` in jedem Rad nennt Quelle, Commits und Variante.
