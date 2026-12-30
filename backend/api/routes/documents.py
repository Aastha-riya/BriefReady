"""SRS generation and PDF export."""
import tempfile
from pathlib import Path

from fastapi import APIRouter, Depends, Response
from pydantic import BaseModel, Field

from api.auth import current_user
from core import srs
from core.schemas import SRS, Analysis

router = APIRouter(prefix="/api", tags=["documents"], dependencies=[Depends(current_user)])


class BriefIn(BaseModel):
    markdown: str = Field(min_length=1, max_length=200_000)


def _pdf(write, source, filename: str) -> Response:
    with tempfile.TemporaryDirectory() as folder:
        path = Path(folder) / filename
        write(source, str(path))
        data = path.read_bytes()
    return Response(data, media_type="application/pdf",
                    headers={"Content-Disposition": f'attachment; filename="{filename}"'})


@router.post("/srs", response_model=SRS)
def generate(body: Analysis):
    return srs.generate_srs(body)


@router.post("/export/srs-pdf")
def srs_pdf(body: SRS):
    return _pdf(srs.export_pdf, body, "srs.pdf")


@router.post("/export/brief-pdf")
def brief_pdf(body: BriefIn):
    return _pdf(srs.export_brief_pdf, body.markdown, "brief.pdf")
