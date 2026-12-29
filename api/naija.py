"""
Naija service (/api/naija): the research files in research/naija, checked and served for the /naija page
(engine/naija.py has the rules). The files are re-read when any of them changes, so a new card or price shows up on
the next request after a pull, with no restart.
"""
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Request

from engine import naija as N

FOLDER = Path(__file__).resolve().parents[1] / "research" / "naija"
LAGOS = ZoneInfo("Africa/Lagos")

router = APIRouter()


class NaijaFiles:
    def __init__(self, folder: Path = FOLDER):
        self.folder = folder
        self._stamp = None
        self._raw = None

    def _now_stamp(self):
        files = sorted(self.folder.rglob("*.json")) if self.folder.exists() else []
        return tuple((str(p), p.stat().st_mtime_ns) for p in files)

    def raw(self) -> dict:
        stamp = self._now_stamp()
        if stamp != self._stamp:
            self._raw, self._stamp = N.load(self.folder), stamp
        return self._raw

    def read(self, public: bool, today=None) -> dict:
        out = N.build(self.raw(), today or datetime.now(LAGOS).date())
        out["public"] = public
        if public:                                  # the research's own housekeeping stays on the private side
            out["problems"] = []
        return out


files = NaijaFiles()


@router.get("/api/naija")
async def naija(request: Request):
    """Sector cards with numbered, dated sources; prices by state with map tones; the biggest gaps between states."""
    return files.read(bool(request.scope.get("analytix_public")))
