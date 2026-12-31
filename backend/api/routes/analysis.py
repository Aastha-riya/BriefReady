"""AI pipeline and pure analysis operations. Thin wrappers around core/."""
import logging
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException
from groq import Groq, RateLimitError
from pydantic import BaseModel, Field

from api import config
from api.auth import current_user
from core import evidence, pipeline
from core.changes import diff_requirements, stability_percent
from core.schemas import Analysis, Requirement

router = APIRouter(prefix="/api", tags=["analysis"], dependencies=[Depends(current_user)])
log = logging.getLogger(__name__)

Answers = dict[str, tuple[Literal["yes", "no", "unsure"], str]]


class TextIn(BaseModel):
    text: str = Field(max_length=pipeline.MAX_CHARS)


class AnswersIn(BaseModel):
    analysis: Analysis
    answers: Answers = {}


class CorrectionIn(BaseModel):
    analysis: Analysis
    requirement_id: str
    span: str | None = None
    strength: Literal["Exact", "Partial", "Inferred"]


class DismissIn(BaseModel):
    analysis: Analysis
    requirement_id: str


class CompareIn(BaseModel):
    previous: list[Requirement]
    latest: list[Requirement]


def _ai(call):
    """Run a Groq-backed call. Provider error details stay in the server log."""
    key = config.get("GROQ_API_KEY")
    if not key:
        raise HTTPException(503, "The AI service is not configured on the server.")
    try:
        return call(Groq(api_key=key, timeout=60, max_retries=5), config.get("GROQ_MODEL") or pipeline.MODEL)
    except ValueError as e:
        if str(e).startswith("Enter a project request"):
            raise HTTPException(422, str(e))
        log.exception("Unusable AI response")
    except RateLimitError:
        log.exception("AI rate limit reached")
        raise HTTPException(429, "The AI token limit was reached. Wait a minute, then try again.")
    except Exception:
        log.exception("AI request failed")
    raise HTTPException(502, "The AI request failed. Try again.")


@router.post("/analyse", response_model=Analysis)
def analyse(body: TextIn):
    return _ai(lambda client, model: pipeline.analyse(body.text, client, model))


@router.post("/impact")
def impact(body: AnswersIn):
    return _ai(lambda client, model: pipeline.impact(body.analysis, body.answers, client, model))


@router.post("/apply-answers", response_model=Analysis)
def apply_answers(body: AnswersIn):
    return pipeline.apply_answers(body.analysis, body.answers)


@router.post("/scope-questions")
def scope_questions(body: Analysis):
    return pipeline.scope_questions(body)


@router.post("/brief")
def brief(body: AnswersIn):
    return {"markdown": pipeline.brief(body.analysis, body.answers)}


@router.post("/evidence/correct", response_model=Analysis)
def correct_evidence(body: CorrectionIn):
    return evidence.apply_manual_correction(body.analysis, body.requirement_id, body.span, body.strength)


@router.post("/evidence/dismiss", response_model=Analysis)
def dismiss_claim(body: DismissIn):
    return evidence.dismiss_unsupported_claim(body.analysis, body.requirement_id)


@router.post("/scope-stability")
def scope_stability(body: CompareIn):
    return {"percent": stability_percent(body.previous, body.latest),
            **diff_requirements(body.previous, body.latest)}
