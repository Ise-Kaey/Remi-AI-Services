# laender -- country data for Remi AI

*Deutsch unten.*

A mirror of the database **user-country** from
[sapics/ip-location-db](https://github.com/sapics/ip-location-db), published
under the [PDDL 1.0](https://opendatacommons.org/licenses/pddl/1-0/) (public
domain, no attribution required). It maps IP ranges to ISO 3166-1 alpha-2
country codes and is built from RIR whois data, BGP routing archives and
geofeeds. Remi AI uses it for country bans behind a reverse proxy; the lookup
happens locally.

## Release `laender`

The workflow [`laender.yml`](../.github/workflows/laender.yml) runs weekly and
by hand. It downloads `user-country-ipv4.csv` and `user-country-ipv6.csv`,
checks them against the SHA-256 that sapics publishes (tag `checksum`), and
[`pruefen.py`](pruefen.py) checks every line: `start,end,CC`, the right IP
version, sorted and without overlap, at least 100 000 ranges per version.
It also compares with the published state: if more than 1 % of the addresses it
already knew are now in another country or in none, the run fails (IPv4 and IPv6
each on their own; newly assigned addresses do not count). A normal week moves
0.15 % at most (measured 28.09. to 21.12.2026). If such a change is real, start
the workflow by hand with `grosse_aenderung`.
Only then it uploads, always under the same tag:

| File | Content |
|---|---|
| `laender.csv.gz` | IPv4 lines, then IPv6 lines, unchanged (gzip, fixed timestamp) |
| `laender.csv.gz.sha256` | `<hex>  laender.csv.gz` |
| `laender.json` | `{"stand": "YYYY-MM-DD", "zeilen": {"4": n, "6": n}, "quelle": "..."}`, uploaded last |

If nothing changed, nothing is uploaded and `stand` keeps the date of the last
change. If a check fails, the run ends red and the previous release stays.
Measured on 21.12.2026: 308 309 IPv4 and 300 056 IPv6 ranges, 250 codes,
about 4 MB packed.

---

## Deutsch

Ein Spiegel der Datenbank **user-country** von sapics/ip-location-db unter der
PDDL 1.0 (gemeinfrei, keine Namensnennung nötig): IP-Bereiche zu Ländercodes
nach ISO 3166-1 alpha-2, gebaut aus RIR-Whois, BGP-Archiven und Geofeeds.
Remi AI nutzt sie für Ländersperren hinter einem Reverse Proxy; nachgeschlagen
wird lokal.

Der Workflow läuft wöchentlich und von Hand, prüft gegen die Prüfsummen von
sapics und mit `pruefen.py` jede Zeile. Er vergleicht auch mit dem
veröffentlichten Stand: Liegen über 1 % der schon bekannten Adressen in einem
anderen Land oder in keinem mehr, scheitert der Lauf (IPv4 und IPv6 je für sich;
neu vergebene Adressen zählen nicht). In normalen Wochen sind es höchstens 0,15 %
(gemessen 28.09. bis 21.12.2026). Stimmt eine so große Änderung, den Workflow von
Hand mit `grosse_aenderung` starten. Danach lädt er unter dem festen Tag
`laender` hoch: `laender.csv.gz`, `laender.csv.gz.sha256` und zuletzt
`laender.json`. Ohne Änderung wird nichts hochgeladen; scheitert eine Prüfung,
bleibt der alte Stand.
