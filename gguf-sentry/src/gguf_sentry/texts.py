"""
gguf_sentry/texts.py -- the findings in words: code, English, German.

The scanner itself only knows its internal (German) codes. This table is the
one place that turns them into the public code and a readable sentence.
"""

#: internal code -> (public code, English, German)
FINDINGS = {
    "sperrliste_repo": ("blocklisted_repo", "repo {repo} is on the block list ({source})",
                        "Repo {repo} steht auf der Sperrliste ({source})"),
    "sperrliste_hash": ("blocklisted_file", "the file is a known malicious model ({source})",
                        "die Datei ist als Schadmodell bekannt ({source})"),
    "sperrliste_vorlage": ("blocklisted_template", "the chat template is known to be malicious ({source})",
                           "die Chat-Vorlage ist als sch\u00e4dlich bekannt ({source})"),
    "anhang_hinter_tensoren": ("data_after_tensors", "{bytes} bytes after the last tensor (kind: {kind})",
                               "{bytes} Bytes hinter dem letzten Tensor (Art: {kind})"),
    "luecke_nicht_leer": ("data_in_gap", "gap at byte {offset} ({bytes} bytes) contains data (kind: {kind})",
                          "L\u00fccke bei Byte {offset} ({bytes} Bytes) enth\u00e4lt Daten (Art: {kind})"),
    "nicht_ganz_geprueft": ("not_fully_checked", "the file could not be checked completely: {reason}",
                            "die Datei lie\u00df sich nicht vollst\u00e4ndig pr\u00fcfen: {reason}"),
    "tensoren_ueberlappen": ("overlapping_tensors", "the tensors {a} and {b} overlap",
                             "die Tensoren {a} und {b} \u00fcberlappen"),
    "kopf_kaputt": ("broken_header", "file header not readable: {reason}", "Dateikopf nicht lesbar: {reason}"),
    "vorlage_befehle": ("template_python_internals",
                        "chat template {template} reaches for Python internals ({patterns})",
                        "Chat-Vorlage {template} greift auf Python-Interna zu ({patterns})"),
    "vorlage_kommandos": ("template_commands",
                          "chat template {template} mentions system commands or downloads ({patterns})",
                          "Chat-Vorlage {template} nennt Systembefehle oder Downloads ({patterns})"),
    "vorlage_verschleiert": ("template_obfuscated",
                             "chat template {template} hides commands by encoding or splitting them ({patterns})",
                             "Chat-Vorlage {template} verschleiert Befehle ({patterns})"),
    "metadaten_kommandos": ("metadata_commands", "metadata field {field} mentions commands or Python internals ({patterns})",
                            "Metadatenfeld {field} nennt Befehle oder Python-Interna ({patterns})"),
    "vorlage_versteckt": ("template_invisible_characters",
                          "chat template {template} contains {count} invisible characters (e.g. {character})",
                          "Chat-Vorlage {template} enth\u00e4lt {count} unsichtbare Zeichen (z. B. {character})"),
    "vorlage_regel": ("template_rule", "chat template {template} matches the rule {rule}",
                      "Chat-Vorlage {template} trifft die Regel {rule}"),
    "veraendert": ("changed", "the file does not have the expected checksum",
                   "die Datei hat nicht die erwartete Pr\u00fcfsumme"),
    "gewichte_skala_null": ("data_in_zero_scale_blocks", "tensor {tensor}: {blocks} blocks with scale zero but with data",
                            "Tensor {tensor}: {blocks} Bl\u00f6cke mit Skala null, aber mit Daten"),
    "gewichte_inhalt": ("hidden_in_weights", "tensor {tensor}: {kind} hidden in weights the model never uses",
                        "Tensor {tensor}: {kind} in Gewichten versteckt, die das Modell nie benutzt"),
    "tokens_unused": ("reachable_unused_tokens", "{count} tokens marked unused are produced by merges (e.g. {example})",
                      "{count} als unbenutzt markierte Tokens entstehen durch Verschmelzung (z. B. {example})"),
    "onnx_pfadausbruch": ("onnx_path_escape", "the ONNX model loads external data outside its folder: {location}",
                          "das ONNX-Modell l\u00e4dt externe Daten au\u00dferhalb seines Ordners: {location}"),
    "onnx_kaputt": ("onnx_unreadable", "ONNX not readable: {reason}", "ONNX nicht lesbar: {reason}"),
    "rechner_ollie_ordner": ("trojan_folder", "folder of the ollie trojan: {path}", "Ordner des Trojaners ollie: {path}"),
    "rechner_d_exe": ("trojan_file", "file {path} ({size} bytes, {date})", "Datei {path} ({size} Bytes, {date})"),
    "rechner_registry": ("trojan_registry_key", "registry key {key} (UAC bypass)",
                         "Registry-Schl\u00fcssel {key} (UAC-Umgehung)"),
    "rechner_ollie_posix": ("trojan_folder_hint", "folder {path}: the Windows trojan names this path; no proof by itself",
                            "Ordner {path}: diesen Pfad nennt der Windows-Trojaner; allein kein Beweis"),
}

#: internal value name -> public name
VALUES = {"quelle": "source", "art": "kind", "von": "offset", "grund": "reason", "schluessel": "template",
          "muster": "patterns", "anzahl": "count", "zeichen": "character", "regel": "rule", "soll": "expected",
          "ist": "actual", "bloecke": "blocks", "beispiel": "example", "ort": "location", "pfad": "path",
          "groesse": "size", "datum": "date", "feld": "field"}
