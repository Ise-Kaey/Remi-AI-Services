# postgresql: PostgreSQL, nur der Kern

[PostgreSQL](https://www.postgresql.org) 18.7 als kleines Paket, das man
auspackt und startet: ohne Installer, ohne Systemdienst, ohne Rechte als
Administrator. Remi AI legt damit auf Wunsch seine Daten ab, gebraucht wird
Remi dafür aber nicht.

Fertige Pakete gibt es auch anderswo. Die, die wir geprüft haben, verlangen
neuere Systeme (glibc 2.36, macOS 15) oder richten einen Systemdienst ein.

*English: [README.md](README.md)*

## Quelle

| | |
|---|---|
| Version | PostgreSQL 18.7 |
| Archiv | [`postgresql-18.7.tar.bz2`](https://ftp.postgresql.org/pub/source/v18.7/postgresql-18.7.tar.bz2) von postgresql.org |
| SHA-256 | `441dfae4280cae3e0425e5f876f80559fb0731c140f1aae22b3e5a54d0411bfd` |
| Kopie in diesem Repo | [`quelle/`](quelle), dasselbe Archiv, Byte für Byte |

Am Quellcode ist nichts geändert. `bau.py` prüft die Summe vor jedem Bau. Die
Windows-Programme bekommen nach dem Bau ein Manifest
([`utf8.manifest`](utf8.manifest)), das sie auf UTF-8 umstellt. Ohne es
scheitert `initdb`, sobald der Ordner des Pakets einen Umlaut enthält. Windows
beachtet es ab Windows 10, Version 1903.

## Pakete

| Release-Tag | Anhang | Läuft auf |
|---|---|---|
| `postgresql-18.7-b1-windows` | `postgresql-18.7-b1-win-x64.zip` | Windows x64 |
| `postgresql-18.7-b1-linux` | `postgresql-18.7-b1-linux-x64.tar.gz` | Linux x64 ab glibc 2.28 |
| `postgresql-18.7-b1-macos` | `postgresql-18.7-b1-macos-arm64.tar.gz` | macOS ab 14, Apple Silicon |

Im Tag steht die Version statt eines Commits. Die Tags erscheinen unter
Releases, sobald der Workflow `postgresql` sie veröffentlicht hat.

**Was drin ist:** `postgres`, `initdb`, `pg_ctl`, `psql`, `pg_dump`,
`pg_restore`, `pg_isready`, `pg_controldata`, die Bibliothek `libpq`, die
Sprache PL/pgSQL, die Textsuche und die Umwandlungen der Zeichensätze. Die
Programme liegen in `bin/`, ihre Module in `lib/`, die Vorlagen in `share/`.
**Diese drei Ordner müssen zusammenbleiben**, denn PostgreSQL sucht `lib/` und
`share/` von `bin/` aus. Wohin man sie verschiebt, ist egal.

**Was bewusst fehlt:** ICU, OpenSSL, zlib und andere Kompression, readline,
LLVM, XML, die Sprachen Python, Perl und Tcl, die Erweiterungen aus `contrib` und die Entwicklerdateien. Dadurch hängt
das Paket an keiner fremden Bibliothek. Vom System braucht es nur glibc oder
die macOS-Systembibliothek, unter Windows liegt `vcruntime140.dll` bei. Der
Bau prüft das an jeder Datei.

## Allein betreiben

```
initdb -D daten -U postgres -W --auth=scram-sha-256 --encoding=UTF8 \
    --locale-provider=builtin --builtin-locale=C.UTF-8 --locale=C
pg_ctl start -w -D daten -l server.log -o "-c listen_addresses=127.0.0.1 -c port=54329"
psql -h 127.0.0.1 -p 54329 -U postgres
pg_ctl stop -w -D daten -m fast
```

`initdb` fragt nach einem Passwort. Beendet wird immer mit `pg_ctl stop`. Wird
der Server hart beendet, gehen bestätigte Daten nicht verloren, der nächste
Start dauert dann aber etwas länger.

## Bekannte Grenzen

- **Keine verschlüsselten Verbindungen**, weil OpenSSL fehlt. Das Paket ist für
  den eigenen Rechner gedacht. Für einen Server im Netz gibt es die Pakete der
  Distributionen.
- **Nicht als root.** PostgreSQL verweigert den Start als root, unter Linux
  braucht es einen gewöhnlichen Nutzer.
- **Keine Kompression**, weil zlib fehlt. `pg_dump` schreibt unkomprimierte
  Sicherungen, und `pg_restore` kann komprimierte aus einer anderen
  Installation nicht lesen.
- `psql` hat unter Linux und macOS weder Zeilenbearbeitung noch Verlauf, weil
  readline fehlt.
- Sortiert wird mit `C.UTF-8`, also nach der Nummer des Zeichens: `Z` kommt
  vor `a` und `ä` nach `z`. Groß- und Kleinschreibung stimmt auch bei Umlauten.
- Ein Datenordner gehört zur Hauptversion. Für PostgreSQL 19 müssen die Daten
  mit `pg_dump` umziehen.
- Intel-Macs und ARM unter Windows oder Linux werden nicht gebaut.

## Bauen

```
python postgresql/bau.py --variante win-x64 --bau C:\pgbau --packen       # in vcvars64
python postgresql/bau.py --variante linux-x64 --bau build --packen
python postgresql/bau.py --variante linux-x64 --installieren probe        # Archiv auspacken
python postgresql/probe.py probe                                          # Startprobe
```

Dafür braucht es Meson, Ninja, Perl, Bison, Flex und einen C-Compiler, unter
Windows [winflexbison](https://github.com/lexxmark/winflexbison). Das
Linux-Paket entsteht im Container `manylinux_2_28`, auf einem neueren System
bricht der Bau beim Packen ab.

Die Startprobe richtet in einem Ordner mit Leerzeichen, Umlauten und
japanischen Zeichen eine Datenbank ein, schreibt, lässt den Server einmal abstürzen und liest nach. In
der CI läuft sie für jedes Paket.

Für eine neue Version `VERSION` und `QUELLE_SHA256` in `bau.py` ändern und das
Archiv in `quelle/` tauschen. Ein neuer Bau derselben Version erhöht `BAU`.

## Lizenz

PostgreSQL steht unter der
[PostgreSQL-Lizenz](https://www.postgresql.org/about/licence/), sie liegt als
`LICENSE-PostgreSQL` in jedem Paket. Teile des Kerns tragen Vermerke anderer
Urheber (BSD und ähnliche). `bau.py` sammelt sie aus der Quelle und legt sie als
`LICENSE-third-party` dazu.
