"""
gguf_sentry/befund.py -- ein Befund als Daten, nicht als Text.

Der Aufrufer stellt ihn dar: Remi AI ueber seine Sprachdateien, alle anderen
ueber ``api.Finding.text()`` (texts.py).

Zwei Stufen:

    fund        bekannt boese oder eindeutig unzulaessig -- der Aufrufer
                sperrt die Datei
    auffaellig  ungewoehnlich, aber auch bei sauberen Dateien denkbar -- der
                Aufrufer meldet und raet zur Tiefenpruefung
"""
from dataclasses import dataclass, field

FUND = "fund"
AUFFAELLIG = "auffaellig"


@dataclass(frozen=True)
class Befund:
    code: str
    stufe: str
    werte: dict = field(default_factory=dict)

    def als_dict(self) -> dict:
        return {"code": self.code, "stufe": self.stufe, "werte": dict(self.werte)}


def hat_fund(befunde) -> bool:
    return any(b.stufe == FUND for b in befunde)
