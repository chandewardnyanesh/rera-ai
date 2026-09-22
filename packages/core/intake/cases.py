import re
import uuid

from sqlalchemy import select
from sqlalchemy.orm import Session

from packages.core.accounts.models import User
from packages.core.intake.models import Case
from packages.core.storage.crypto import generate_data_key, wrap_data_key

MAX_TITLE = 200
_RERA_NO = re.compile(r"[A-Z0-9]{6,32}")


class InvalidCase(ValueError):
    """Case details that cannot be accepted. The message is safe to show."""


def normalize_rera_no(raw: str | None) -> str | None:
    if raw is None:
        return None
    value = re.sub(r"\s+", "", raw).upper()
    if not value:
        return None
    if not _RERA_NO.fullmatch(value):
        raise InvalidCase("a RERA registration number contains only letters and digits")
    return value


def create_case(
    session: Session,
    *,
    user: User,
    title: str,
    rera_no: str | None,
    kek: bytes,
    kek_id: str,
) -> Case:
    clean_title = " ".join(title.split())
    if not clean_title:
        raise InvalidCase("please give the case a title")
    if len(clean_title) > MAX_TITLE:
        raise InvalidCase(f"the title must be at most {MAX_TITLE} characters")
    case_id = uuid.uuid4()
    case = Case(
        id=case_id,
        user_id=user.id,
        title=clean_title,
        rera_no=normalize_rera_no(rera_no),
        wrapped_dek=wrap_data_key(generate_data_key(), kek=kek, case_id=case_id),
        kek_id=kek_id,
    )
    session.add(case)
    session.flush()
    return case


def get_owned_case(session: Session, *, case_id: uuid.UUID, user: User) -> Case | None:
    return session.scalar(select(Case).where(Case.id == case_id, Case.user_id == user.id))


def list_cases(session: Session, *, user: User) -> list[Case]:
    return list(
        session.scalars(
            select(Case).where(Case.user_id == user.id).order_by(Case.created_at.desc(), Case.id)
        )
    )
