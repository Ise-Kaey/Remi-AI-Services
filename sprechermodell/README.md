# Speaker model

The model Remi AI uses to recognise its streamer's voice, unchanged:
`3dspeaker_speech_campplus_sv_zh_en_16k-common_advanced.onnx` from the
[k2-fsa/sherpa-onnx](https://github.com/k2-fsa/sherpa-onnx/releases/tag/speaker-recongition-models)
release, origin
[iic/speech_campplus_sv_zh_en_16k-common_advanced](https://modelscope.cn/models/iic/speech_campplus_sv_zh_en_16k-common_advanced)
(3D-Speaker, CAM++), Apache License 2.0.

Why a copy: the file behind that name was replaced once (2026-11-19), and new
installations then failed the pinned checksum. This tag never changes; a new
version gets a new number.

---

Das Modell, mit dem Remi AI die Stimme des Streamers erkennt, unverändert aus
dem Release von k2-fsa/sherpa-onnx (Ursprung und Lizenz wie oben). Eine eigene
Kopie, weil die Datei unter gleichem Namen schon einmal ausgetauscht wurde und
Neuinstallationen dann an der festen Prüfsumme scheiterten. Dieser Tag ändert
sich nie; eine neue Fassung bekommt eine neue Nummer.
