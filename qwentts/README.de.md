# qwentts: tts-server und qwen-tts

Qwen3-TTS lokal, aus
[ServeurpersoCom/qwentts.cpp](https://github.com/ServeurpersoCom/qwentts.cpp):
eine Portierung von Qwen3-TTS 12 Hz nach C++17/GGML, ohne PyTorch und ohne
Python. Upstream veröffentlicht keine fertigen Programme (qwentts.cpp,
Issue #46), deshalb baut dieses Repo sie.

*English: [README.md](README.md)*

## Festgenagelter Quellstand

| | |
|---|---|
| qwentts.cpp | `2edb35f87b709a070b2d5379f77e5c52a1daa585` |
| ggml (Submodul, Fork [ServeurpersoCom/ggml](https://github.com/ServeurpersoCom/ggml)) | `ef4555b7aede4467a5de803b103615e0a5f30dd8` |
| Kopie in diesem Repo | [`quelle/`](quelle), byte-gleich zu beiden Commits, ohne `.git` |

Änderungen an der Kopie würden hier aufgeführt. Bisher gibt es keine.

## Pakete

| Release-Tag | Anhang | Backend |
|---|---|---|
| `qwentts-2edb35f-b3-windows` | `qwentts-2edb35f-b3-win-cuda12-x64.zip` | CUDA 12.8 |
| | `qwentts-2edb35f-b3-win-cpu-x64.zip` | CPU + Vulkan |
| `qwentts-2edb35f-b3-linux` | `qwentts-2edb35f-b3-linux-cuda12-x64.tar.gz` | CUDA 12.8 |
| | `qwentts-2edb35f-b3-linux-cpu-x64.tar.gz` | CPU + Vulkan |
| `qwentts-2edb35f-b3-macos` | `qwentts-2edb35f-b3-macos-arm64.tar.gz` | Metal (Apple Silicon) |

**b3 nehmen (b2 ohne Vulkan), nicht den ersten Bau**
(`qwentts-2edb35f-windows|linux|macos`, ohne Baunummer). Der war auf die CPU der Baumaschine zugeschnitten: Unter
Linux bricht er auf jeder CPU ohne AVX-512 mit „Illegal instruction“ ab, also
auch auf Intel-Desktop-Chips ab der 12. Generation. Außerdem fehlte unter
Linux `libgomp`. Er bleibt veröffentlicht, weil ein Tag nie ersetzt wird.

Die Tags erscheinen unter Releases, sobald der Workflow `qwentts` sie
veröffentlicht hat.

- **CPU (x86)**: gebaut mit `GGML_BACKEND_DL` und `GGML_CPU_ALL_VARIANTS`.
  Jedes Windows- und Linux-Paket bringt den CPU-Teil von ggml in mehreren
  Varianten mit (`ggml-cpu-x64` bis AVX-512, unter Linux auch AMX), und ggml
  lädt beim Start die passende. Nichts ist auf die Baumaschine zugeschnitten
  (`GGML_NATIVE=OFF`).
- **CUDA**: Architekturen `61-real;75-virtual;80-virtual;86-real;89-real;120a-real`,
  also Pascal bis Blackwell. cudart und cuBLAS sind **nicht** im Paket. Es
  braucht eine CUDA-12-Laufzeit im Bibliothekspfad, unter Windows `cudart64_12`,
  `cublas64_12` und `cublasLt64_12`. Ein Weg dahin sind die pip-Pakete
  `nvidia-cuda-runtime-cu12` und `nvidia-cublas-cu12`. CUDA ist ein ladbares
  Backend: Fehlt die Laufzeit, startet `tts-server` trotzdem, rechnet dann aber
  auf der CPU. Was gilt, steht im Log (`found 1 CUDA devices`).
- **Windows**-Pakete bringen die MSVC-Laufzeit mit (`msvcp140`, `vcomp140`,
  `vcruntime140`, `vcruntime140_1`).
- **Linux** wird auf Ubuntu 22.04 gebaut (glibc 2.35). Die Bibliotheken werden
  neben den Programmen gefunden (`RPATH $ORIGIN`). Im Paket liegt
  `libgomp.so.1` (die OpenMP-Laufzeit von GCC, GPLv3 mit GCC Runtime Library
  Exception, Lizenz als `LICENSE-libgomp`), die einem schlanken Ubuntu Server
  fehlt. Vom System brauchen die Pakete nur glibc und die C++-Laufzeit; das
  prüft der Bau mit `readelf`.
- **macOS** wird auf macOS 26 für arm64 gebaut und läuft ab macOS 14
  (`CMAKE_OSX_DEPLOYMENT_TARGET=14.0`, `RPATH @loader_path`), ab dem M1
  (`GGML_NATIVE=OFF`).
  Intel-Macs werden nicht gebaut.
- **Vulkan** (seit b3) steckt in den CPU-Paketen für Windows und Linux: mit
  Vulkan-Treiber rechnet eine AMD- oder Intel-Grafik, sonst die CPU. Den
  Loader (`libvulkan.so.1`) bringt das System. Keine Builds für ROCm.

## Was die Programme können

Nachgelesen im Quellcode dieses Stands (`tools/tts-server.cpp`,
`src/tts-server.h`, `tools/qwen-tts.cpp`):

**tts-server** (OpenAI-kompatibles HTTP):

- `POST /v1/audio/speech`: `input`, `voice`, `response_format` `pcm` (s16le,
  24 kHz, mono, schon während der Erzeugung als Strom) oder `wav` (eine
  Datei), `language` je Anfrage. Wahlweise auch `seed`, `max_new_tokens`,
  `temperature`, `top_k`, `top_p` und `repetition_penalty`.
- `GET` und `POST /v1/audio/voices` sowie `DELETE /v1/audio/voices/{name}`:
  das Stimmenregister. Ein Klon entsteht aus einer WAV (base64), entweder nur
  über den Stimmabdruck (x-vector) oder im Kontext mit dem Wortlaut der
  Aufnahme (`ref_text`). Alternativ geht er aus `.spk`- und `.rvq`-Latenten.
  Wird ein Name erneut angemeldet, ersetzt das die alte Stimme. Stimmen leben
  nur im Speicher.
- `GET /v1/models` und `GET /health`.
- Schalter: `--model --codec --host --port --alias --lang --device --max-batch
  --codec-chunk-dur --no-fa`.

**qwen-tts** (Kommandozeile, Text zu WAV): Stimmklon (`--ref-wav`,
`--ref-text`, `--ref-spk`, `--ref-rvq`), benannte Sprecher (`--speaker`),
Stimmentwurf (`--instruct`), Sampling-Schalter und `--seed`.

**Modelle** (GGUF, nicht enthalten, etwa aus
[Serveurperso/Qwen3-TTS-GGUF](https://huggingface.co/Serveurperso/Qwen3-TTS-GGUF)):
Base 0.6B und 1.7B (Klonen), CustomVoice (benannte Sprecher), VoiceDesign (nur
1.7B), dazu der 12-Hz-Tokenizer als `--codec`. 11 Sprachen, dazu Mandarin-Dialekte.

## Allein betreiben

```
tts-server --model qwen-talker-1.7b-base-Q8_0.gguf \
    --codec qwen-tokenizer-12hz-Q8_0.gguf \
    --host 127.0.0.1 --port 8082 --no-fa
```

Danach eine Stimme anmelden und sprechen lassen:

```
curl -X POST localhost:8082/v1/audio/voices -H "Content-Type: application/json" \
    -d "{\"name\":\"meine\",\"wav_b64\":\"$(base64 -w0 ref.wav)\",\"ref_text\":\"...\"}"
curl -X POST localhost:8082/v1/audio/speech -H "Content-Type: application/json" \
    -d '{"input":"Hallo.","voice":"meine","response_format":"wav"}' -o out.wav
```

## Bekannte Grenzen

- **Mit CUDA immer `--no-fa` angeben.** Laufen Flash Attention und
  CUDA-Graphen zusammen, findet das Modell in diesem Stand kein Satzende. Es
  läuft dann bis zur Höchstlänge oder hört viel zu früh auf.
  `GGML_CUDA_DISABLE_GRAPHS=1` behebt das ebenfalls, aber `--no-fa` ist schneller.
- `speed` wird angenommen und ignoriert. Das steht so im Quellcode und ist
  auch gemessen.
- Angemeldete Stimmen gehen beim Neustart des Servers verloren.

## Gemessen

RTX 5070 Ti, Windows, lokaler CUDA-Build dieses Stands, Q8_0, geklonte Stimme, `--no-fa`:

| Modell | erster Ton über HTTP | Echtzeitfaktor | VRAM |
|---|---|---|---|
| 1.7B Base | 20–26 ms | 7–9× | rund 3,7 GB |
| 0.6B Base | 18–30 ms | nicht gemessen | rund 2,8 GB |

Nach einer abgebrochenen Anfrage beginnt der nächste Satz nach 70–80 ms. Eine
Referenz von 9 s reicht. Mit 51 s stieg der erste Ton von 24 auf 55 ms, der
VRAM-Bedarf um 1,1 GB.

## Bauen

```
python qwentts/bau.py --variante win-cuda12-x64 --bau build --packen     # in vcvars64
python qwentts/bau.py --variante linux-cpu-x64 --bau build --packen
python qwentts/bau.py --variante linux-cpu-x64 --installieren probe      # Archiv auspacken
```

Dafür braucht es CMake, Ninja, einen C++17-Compiler und für CUDA das
CUDA-12.8-Toolkit. Für einen neuen Upstream-Stand `QUELLE_COMMIT` und
`GGML_COMMIT` in `bau.py` ändern und `python qwentts/bau.py --erneuern` laufen
lassen (braucht git). Ein neuer Stand bekommt einen neuen Tag. Ein neuer Bau
desselben Stands erhöht `BAU` in `bau.py`.

## Lizenzen

qwentts.cpp (MIT), ggml (MIT), cpp-httplib (MIT) und yyjson (MIT). Jedes Paket
trägt sie als `LICENSE-*`. Die Qwen3-TTS-Modelle stehen unter Apache 2.0.

## Siehe auch

[andimarafioti/faster-qwen3-tts](https://github.com/andimarafioti/faster-qwen3-tts)
(MIT) ist ein Python-Paket für Qwen3-TTS. Es nutzt qwentts.cpp über
`qwentts-cpp-python` als experimentelles GGML-Backend, und so sind wir auf
qwentts.cpp gestoßen. Es ist ein eigenes Projekt, und aus ihm steckt nichts in
diesen Paketen.
