# Block list

[Deutsch weiter unten](#sperrliste)

The list itself is [sperrliste.json](../src/gguf_sentry/sperrliste.json) in the
package: Hugging Face repos, file hashes, chat templates, signatures and template
rules. Its sources are [gguf-check](https://github.com/nicremo/gguf-check) and
[gguf-radar](https://github.com/Root0ne/gguf-radar), see [NOTICE.md](../NOTICE.md).

**Nothing gets in automatically**, because an entry blocks a model for everyone.
Every day a workflow compares the list with its sources. If one of them has
something new, it opens an issue with the label
[`block-list`](https://github.com/Ise-Kaey/Remi-AI-Services/issues?q=label%3Ablock-list).
Templates a source lists as harmless are reported only if we block them: such an
entry turns our own check off, so we add one only after a false alarm.
What we leave out on purpose is in [ausnahmen.json](ausnahmen.json), each with a
reason. To hide the automatic issues, filter with `-label:block-list`.

Before publishing, [pruefen.py](pruefen.py) rejects entries that would hit
ordinary models, for example words that appear in every chat template.

---

# Sperrliste

Die Liste selbst liegt als [sperrliste.json](../src/gguf_sentry/sperrliste.json)
im Paket: Repos auf Hugging Face, Datei-Hashes, Chat-Vorlagen, Signaturen und
Vorlagenregeln.

**Nichts wird automatisch übernommen**, denn ein Eintrag sperrt ein Modell bei
allen. Ein Workflow vergleicht die Liste täglich mit ihren Quellen und legt bei
Neuem ein Issue mit dem Label `block-list` an. Mit `-label:block-list` blendest du
diese Issues aus.

**Aktualisieren:**

1. **Übernehmen:** in `sperrliste.json` eintragen und `stand` auf das heutige
   Datum setzen. **Weglassen:** mit Grund in [ausnahmen.json](ausnahmen.json).
2. Hat sich die Regeldatei von gguf-radar geändert: Bedingungen durchsehen, dann
   `regeldatei_sha256` in `ausnahmen.json` nachziehen (`sha256sum` der Datei).
3. Auf `main` pushen. Das ist die Freigabe: Der Workflow `gguf-sentry-blocklist`
   prüft und veröffentlicht. Das Issue schließt sich beim nächsten Abgleich.
4. Dieselbe Datei gehört ins nächste Remi-Release (`shared/modellpruefung/`).

`gutartige_vorlagen` schalten unsere Prüfung für diese Vorlage ab. Ein Eintrag
kommt darum nur nach einem Fehlalarm dazu, und der Abgleich meldet als harmlos
geführte Vorlagen nur, wenn wir sie sperren. Sie wirken nur über eine neue
Fassung des Pakets, nicht über die geladene Liste.

GitHub schaltet geplante Läufe ab, wenn das Repo 60 Tage lang keinen Commit
bekommt, und schickt dann eine Mail. In dem Fall den Abgleich unter *Actions*
wieder einschalten.
