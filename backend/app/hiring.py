"""Job openings and applicants: facts for summaries and job-post drafts.

BizPilot never ranks, scores or recommends applicants and never changes their
stage. Applicant records hold work facts only; access needs ``people.read``
(owner and admin).
"""

from collections.abc import Callable
from datetime import date
from uuid import UUID

from pydantic import BaseModel
from sqlalchemy import Engine, text
from sqlalchemy.exc import SQLAlchemyError

from backend.app.authorization import Permission, TenantAuthority, require_permission
from backend.app.database import tenant_transaction

HIRING_PERMISSION = Permission.PEOPLE_READ
STAGES = ("new", "screening", "interview", "offer", "hired", "not_selected", "withdrawn")
ACTIVE_STAGES = ("new", "screening", "interview", "offer")


class HiringUnavailable(RuntimeError):
    """Hiring data could not be read."""


class JobOpening(BaseModel):
    opening_key: str
    title: str
    employment_type: str
    location: str
    duties: str
    requirements: str
    status: str
    opened_on: date


class Applicant(BaseModel):
    applicant_key: str
    opening_key: str
    name: str
    phone: str
    source: str
    applied_on: date
    stage: str
    experience_years: int
    skills: str
    notes: str


class HiringData(BaseModel):
    openings: list[JobOpening]
    applicants: list[Applicant]


HiringReader = Callable[[TenantAuthority], HiringData]


def requirement_list(opening: JobOpening) -> list[str]:
    return [r.strip() for r in opening.requirements.split(",") if r.strip()]


def opening_summary(opening: JobOpening, applicants: list[Applicant], today: date) -> dict:
    mine = [a for a in applicants if a.opening_key == opening.opening_key]
    return {**opening.model_dump(mode="json"), "days_open": (today - opening.opened_on).days,
            "applicant_count": len(mine),
            "active_count": sum(1 for a in mine if a.stage in ACTIVE_STAGES),
            "by_stage": {stage: n for stage in STAGES
                         if (n := sum(1 for a in mine if a.stage == stage))}}


def applicant_facts(applicant: Applicant, opening: JobOpening | None, today: date) -> dict:
    """Facts only. `requirements_mentioned` lists which of the opening's written
    requirements appear in the applicant's own skills text; it is not a score."""
    skills = applicant.skills.casefold()
    mentioned = [r for r in requirement_list(opening) if r.casefold() in skills] if opening else []
    return {**applicant.model_dump(mode="json"),
            "days_since_applied": (today - applicant.applied_on).days,
            "requirements_mentioned": mentioned}


def database_hiring_reader(engine: Engine) -> HiringReader:
    def read(authority: TenantAuthority) -> HiringData:
        require_permission(authority, HIRING_PERMISSION)
        params = {"t": UUID(authority.tenant_id)}
        try:
            with tenant_transaction(engine, authority) as connection:
                openings = connection.execute(text("""
                    SELECT opening_key, title, employment_type, location, duties, requirements,
                        status, opened_on
                    FROM job_openings WHERE tenant_id = :t
                    ORDER BY status DESC, opened_on DESC, opening_key LIMIT 50
                """), params).mappings().all()
                applicants = connection.execute(text("""
                    SELECT a.applicant_key, j.opening_key, a.name, a.phone, a.source,
                        a.applied_on, a.stage, a.experience_years, a.skills, a.notes
                    FROM applicants a
                    JOIN job_openings j ON j.tenant_id = a.tenant_id AND j.id = a.opening_id
                    WHERE a.tenant_id = :t
                    ORDER BY a.applied_on, a.applicant_key LIMIT 200
                """), params).mappings().all()
        except (SQLAlchemyError, ValueError) as error:
            raise HiringUnavailable("Hiring data unavailable.") from error
        return HiringData(openings=[JobOpening.model_validate(dict(r)) for r in openings],
                          applicants=[Applicant.model_validate(dict(r)) for r in applicants])

    return read
