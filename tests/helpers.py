import os
import tempfile

from ai_report_writer.csvio import Table, Row
from ai_report_writer.facts import FactSet

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SAMPLES = os.path.join(ROOT, "samples")


def table(rows):
    """rows: {name: (clicks, impressions, position)}"""
    return Table({k: Row(*v) for k, v in rows.items()}, len(rows))


def write_csv(dirpath, name, rows, header="Top queries,Clicks,Impressions,CTR,Position"):
    path = os.path.join(dirpath, name)
    with open(path, "w", encoding="utf-8") as fh:
        fh.write(header + "\n" + "\n".join(rows) + "\n")
    return path


def small_factset(caveats=()):
    fs = FactSet(caveats=list(caveats))
    fs.add("client.name", "client", "Acme", kind="text")
    fs.add("total.clicks.change", "clicks change", "10.0%", -1)
    fs.add("total.impressions.change", "impr change", "5.0%", 1)
    fs.add("total.position.change", "pos change", "0.3 places", 1)
    fs.add("new.count", "new queries", "4")
    return fs


SECTIONS = ("## Summary\n{s}\n\n## What went well\n{w}\n\n## What to watch\n{x}\n\n## Next steps\n{n}\n")
FILLER = ("This is a draft for human review and the data does not show why these movements happened so please "
          "confirm with the account team before anything is shared with the client at all today.")


def good_draft(summary="Clicks fell {{F2}} and impressions rose {{F3}}."):
    return SECTIONS.format(
        s=summary + " " + FILLER,
        w="- Position improved by {{F4}}. Worth confirming with the team what changed for the client.",
        x="- {{F5}} new queries appeared. Based on the data supplied the cause is not known to us yet.",
        n="- Review this draft with the account manager before sending anything to the client.")


class TmpDirMixin:
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp = self._tmp.name

    def tearDown(self):
        self._tmp.cleanup()
