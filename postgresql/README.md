# postgresql: PostgreSQL, core only

[PostgreSQL](https://www.postgresql.org) 18.7 as a small package that you
unpack and start: no installer, no system service, no administrator rights.
Remi AI can keep its data in it, but you do not need Remi to use it.

Prebuilt packages exist elsewhere. The ones we checked need newer systems
(glibc 2.36, macOS 15) or set up a system service.

*Deutsch: [README.de.md](README.de.md)*

## Source

| | |
|---|---|
| Version | PostgreSQL 18.7 |
| Archive | [`postgresql-18.7.tar.bz2`](https://ftp.postgresql.org/pub/source/v18.7/postgresql-18.7.tar.bz2) from postgresql.org |
| SHA-256 | `441dfae4280cae3e0425e5f876f80559fb0731c140f1aae22b3e5a54d0411bfd` |
| Copy in this repository | [`quelle/`](quelle), the same archive, byte for byte |

The source code is unchanged. `bau.py` verifies the checksum before each build.
After the build, the Windows programs get a manifest
([`utf8.manifest`](utf8.manifest)) that switches them to UTF-8. Without it,
`initdb` fails as soon as the package folder contains an accented letter.
Windows honors it from Windows 10, version 1903.

## Packages

| Release tag | Asset | Runs on |
|---|---|---|
| `postgresql-18.7-b1-windows` | `postgresql-18.7-b1-win-x64.zip` | Windows x64 |
| `postgresql-18.7-b1-linux` | `postgresql-18.7-b1-linux-x64.tar.gz` | Linux x64, glibc 2.28 or newer |
| `postgresql-18.7-b1-macos` | `postgresql-18.7-b1-macos-arm64.tar.gz` | macOS 14 or newer, Apple Silicon |

The tag names the version instead of a commit. Tags appear under Releases once
the `postgresql` workflow has published them.

**Included:** `postgres`, `initdb`, `pg_ctl`, `psql`, `pg_dump`, `pg_restore`,
`pg_isready`, `pg_controldata`, the `libpq` library, the PL/pgSQL language,
text search and the character set conversions. The programs are in `bin/`, their
modules in `lib/`, the templates in `share/`. **Keep these three folders
together**, because PostgreSQL looks for `lib/` and `share/` starting from
`bin/`. You can move them anywhere.

**Left out on purpose:** ICU, OpenSSL, zlib and other compression, readline,
LLVM, XML, the Python, Perl and Tcl languages, the `contrib` extensions and the developer files. This way the
package depends on no third-party library. From the system it only needs glibc
or the macOS system library; on Windows, `vcruntime140.dll` is included. The
build checks this for every file.

## Running it on its own

```
initdb -D data -U postgres -W --auth=scram-sha-256 --encoding=UTF8 \
    --locale-provider=builtin --builtin-locale=C.UTF-8 --locale=C
pg_ctl start -w -D data -l server.log -o "-c listen_addresses=127.0.0.1 -c port=54329"
psql -h 127.0.0.1 -p 54329 -U postgres
pg_ctl stop -w -D data -m fast
```

`initdb` asks for a password. Always stop the server with `pg_ctl stop`. If it
is killed, committed data is not lost, but the next start takes a little longer.

## Known limits

- **No encrypted connections**, because OpenSSL is left out. The package is
  meant for your own computer. For a server on a network, use your
  distribution's packages.
- **Not as root.** PostgreSQL refuses to start as root; on Linux it needs a
  regular user.
- **No compression**, because zlib is left out. `pg_dump` writes uncompressed
  backups, and `pg_restore` cannot read compressed ones from another
  installation.
- On Linux and macOS, `psql` has no line editing and no history, because
  readline is left out.
- Sorting uses `C.UTF-8`, which means by character number: `Z` comes before `a`,
  and `ä` after `z`. Upper and lower case work for accented letters too.
- A data folder belongs to one major version. Moving to PostgreSQL 19 means
  moving the data with `pg_dump`.
- There are no builds for Intel Macs or for ARM on Windows or Linux.

## Building

```
python postgresql/bau.py --variante win-x64 --bau C:\pgbuild --packen     # inside vcvars64
python postgresql/bau.py --variante linux-x64 --bau build --packen
python postgresql/bau.py --variante linux-x64 --installieren probe        # unpack the archive
python postgresql/probe.py probe                                          # start test
```

This needs Meson, Ninja, Perl, Bison, Flex and a C compiler, and on Windows
[winflexbison](https://github.com/lexxmark/winflexbison). The Linux package is
built in the `manylinux_2_28` container; on a newer system the build stops when
packing.

The start test sets up a database in a folder with spaces, umlauts and Japanese
characters, writes data, lets the server crash once and reads the data back. The CI runs it for
every package.

For a new version, change `VERSION` and `QUELLE_SHA256` in `bau.py` and replace
the archive in `quelle/`. A new build of the same version raises `BAU`.

## License

PostgreSQL is under the
[PostgreSQL License](https://www.postgresql.org/about/licence/), included in
every package as `LICENSE-PostgreSQL`. Parts of the core carry notices of other
authors (BSD and similar). `bau.py` collects them from the source and adds them
as `LICENSE-third-party`.
