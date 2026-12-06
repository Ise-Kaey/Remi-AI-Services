# llamacpp: llama-cpp-python mit PrismMLs llama.cpp

*English: [README.md](README.md)*

Ein Rad von [llama-cpp-python](https://github.com/abetlen/llama-cpp-python),
dessen Bibliotheken aus [PrismMLs llama.cpp](https://github.com/PrismML-Eng/llama.cpp)
stammen (Release `prism-b12303-ba8becb`). Nur PrismMLs Fork rechnet die
Quantisierungstypen der Bonsai-Modelle (PQ2_0, PTQ1_0, PQ1_0) richtig.
Upstream-llama.cpp kennt sie nicht oder lädt sie und liefert ohne Warnung
Wortsalat.

Der eigene Bau (Schritt 2) liefert je Variante den `llama-server` und das Rad
aus EINEM CMake-Lauf: beide tragen byte-gleich dieselben Bibliotheken.

## Stand

| Schritt | Was | Releases |
|---|---|---|
| 1 | Räder aus PrismMLs fertigen Release-Paketen plus gepatchter Bindung: Messräder (Bau 0) | keine, nur Artefakte des Workflow-Laufs |
| 2 | Eigener CMake-Bau aus [`quelle/`](quelle), Server-Archiv und Rad aus einem Bau | `llamacpp-<commit7>-b<bau>-<windows\|linux\|macos>` |

## Varianten

| Variante | Rechnet auf | Plattform des Rads |
|---|---|---|
| `win-cuda` | NVIDIA (CUDA 12.x), CPU | `win_amd64` |
| `win-cpu` | CPU (alle x86-Varianten, beim Start wird die passende gewählt), Vulkan | `win_amd64` |
| `linux-cuda` | NVIDIA (CUDA 12.8), CPU | `manylinux_2_28_x86_64` (Schritt 1: `manylinux_2_34`) |
| `linux-cpu` | CPU, Vulkan | `manylinux_2_28_x86_64` (Schritt 1: `manylinux_2_34`) |
| `macos-arm64` | Metal, CPU | `macosx_14_0_arm64` |
| `win-vulkan`, `linux-vulkan` | Vulkan, nur Schritt 1: Messräder, nach denen Vulkan in die CPU-Varianten kam | wie oben |

Vulkan in den CPU-Varianten: ggml lädt das Backend nur, wenn ein
Vulkan-Treiber da ist; sonst rechnet die CPU. Gemessen auf einer NVIDIA-Karte
(win-vulkan, 20 von 20 richtig).

Server-Archiv: `llamacpp-<commit7>-b<bau>-<variante>.zip` (Windows) bzw.
`.tar.gz`, flach: `llama-server`, die Bibliotheken (dieselben wie im Rad, dazu
`llama-common` und `llama-server-impl`), unter Windows die
MSVC-Laufzeit, unter Linux `libgomp`, `LICENSE-*`, `HINWEIS.txt` und
`.manifest.json` mit der Prüfsumme jeder Datei. Keine symbolischen Links.

Radname: `llama_cpp_python-0.3.38+prism.b12303.ba8becb.<art>.b<bau>-py3-none-<plattform>.whl`,
`<art>` ist `cu124`/`cu128`, `cpu`, `vulkan` oder `metal`. Der Python-Tag ist
`py3-none`, weil die Bindung die Bibliotheken über ctypes lädt.

## Das Rad allein installieren

```
pip install llama_cpp_python-0.3.38+prism.b12303.ba8becb.cpu.b1-py3-none-win_amd64.whl
```

pip installiert die Abhängigkeiten wie gewohnt mit: `typing-extensions`,
`numpy`, `diskcache`, `jinja2`. Die CUDA-Räder brauchen die CUDA-12-Laufzeit
(cudart, cuBLAS), die **nicht** im Rad liegt. Am einfachsten: das
CUDA-Toolkit installieren; sein `bin`-Ordner steht im `PATH`, und ggml findet
die Laufzeit dort.

Das Extra `cuda` installiert die Laufzeit aus pip
(`nvidia-cuda-runtime-cu12`, `nvidia-cublas-cu12`):

```
pip install "llama_cpp_python-0.3.38+prism.b12303.ba8becb.cu128.b1-py3-none-win_amd64.whl[cuda]"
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
   übersetzt, gibt `sizeof`/`offsetof` jeder gebundenen Struktur und den Wert
   jeder Konstante aus; der Bau vergleicht mit dem, was die ctypes-Bindung
   annimmt. Ein einziges verschobenes Feld lädt problemlos und liest danach
   jeden Parameter dahinter falsch.
2. **Unversehrtheit**: jeder Eintrag wird ganz gelesen (CRC-32), mit `RECORD`
   abgeglichen, keine Symlinks, Name und Metadaten stimmen überein.
   Hintergrund: die Upstream-Metal-Räder 0.3.29 und 0.3.31 bis 0.3.35 sind mit
   falschen Prüfsummen veröffentlicht, pip bricht mit
   `BadZipFile: Bad CRC-32` ab.
3. **venv-Probe**: frische venv, `pip install` mit den Abhängigkeiten aus
   PyPI, ein Selbsttest, der die Vorgabewerte der Bibliothek über die Bindung
   zurückliest, und (wo der Runner rechnen kann) eine feste Frage an
   Ternary-Bonsai-2-4B (PQ2_0), die richtig beantwortet werden muss. „Laden
   ist nicht rechnen.“
4. **Startprobe** (eigener Bau): das Server-Archiv wird ausgepackt,
   `llama-server --version` muss starten und PrismMLs Stand melden
   (`build 12303, commit ba8becb`). Unter Linux darf keine Bibliothek mehr
   als glibc 2.28 verlangen und nichts außer glibc, der C++-Laufzeit, CUDA
   (cuda) und libvulkan (cpu) vom System nehmen.

## Änderungen an der Bindung

Der Python-Teil von llama-cpp-python 0.3.38 (Commit `12b4de4`) liegt
unverändert in [`bindung/`](bindung); [`bindung.patch`](bindung.patch) passt
ihn an PrismMLs `llama.h` an:

- PrismMLs Quantisierungstypen (`LLAMA_FTYPE_MOSTLY_PQ2_0` u. a.,
  `GGML_TYPE_COUNT = 146`); `F8_E4M3` und die DFlash-Aufzählung gibt es dort
  nicht.
- Die geänderten Strukturen `llama_model_params` (`dspark_head_source` vorn)
  und `llama_context_params` (`defrag_thold`, `path_kv_mean_center`).
- Funktionen, die PrismMLs `llama.h` nicht hat, werden nicht gebunden (sonst
  scheitert schon `import llama_cpp`).
- Korrekturen, die älter sind als PrismML: `LLAMA_SESSION_VERSION` 11,
  `LLAMA_STATE_SEQ_VERSION` 4, `llama_opt_params.optimizer_type`.
- Backends werden beim Import geladen: die Bibliotheken sind mit
  `GGML_BACKEND_DL` gebaut, CPU-Varianten, CUDA, Metal und Vulkan sind also
  eigene Bibliotheken, die ggml erst auf Anruf lädt. Ohne das scheitert jedes
  Modell an „no backends are loaded“.
- Die Multimodal-Bindung (`mtmd_cpp.py`) fällt weg; PrismMLs `mtmd.h` fehlen
  20 ihrer Funktionen. `libmtmd` selbst liegt weiter im Rad.

## Selbst bauen

```
python llamacpp/bau.py --strukturen --bau build/pruef
python llamacpp/bau.py --rad --herkunft prism --variante win-cpu --lib <Ordner mit llama.dll> --aus dist
python llamacpp/bau.py --venv-probe dist/llama_cpp_python-...whl --modell Ternary-Bonsai-2-4B-PQ2_0.gguf
python llamacpp/bau.py --packen --variante win-cpu --bau build/win-cpu --aus dist
python llamacpp/bau.py --startprobe build/probe --variante win-cpu --aus dist
```

`--packen` ist der eigene Bau: Strukturprüfung, CMake-Lauf mit Ninja,
Server-Archiv und Rad. Braucht CMake, Ninja und den Compiler, für `cuda` das
CUDA-Toolkit 12.8, für Vulkan in `win-cpu`/`linux-cpu` `glslc` und die
SPIRV-Header (Vulkan-SDK). Im Container `manylinux_2_28` gibt es kein
`glslc`-Paket; der Workflow baut es dort aus shaderc, per Commit
festgenagelt, zusammen mit den Vulkan- und SPIRV-Headern aus SDK 1.4.313.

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
