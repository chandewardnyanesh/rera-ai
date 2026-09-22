import os
import uuid

import pytest
from sqlalchemy.orm import Session

from packages.core.accounts.users import get_or_create_user
from packages.core.intake.cases import (
    InvalidCase,
    create_case,
    get_owned_case,
    list_cases,
    normalize_rera_no,
)
from packages.core.storage.crypto import unwrap_data_key

KEK = os.urandom(32)


def _user(session: Session):  # type: ignore[no-untyped-def]
    return get_or_create_user(
        session, channel="email", destination=f"{uuid.uuid4().hex}@example.com"
    )


def test_case_gets_a_data_key_wrapped_under_the_master_key(db_session: Session) -> None:
    case = create_case(
        db_session, user=_user(db_session), title="Flat 1204", rera_no=None, kek=KEK, kek_id="v1"
    )
    assert len(unwrap_data_key(case.wrapped_dek, kek=KEK, case_id=case.id)) == 32
    assert case.kek_id == "v1"


def test_each_case_has_its_own_data_key(db_session: Session) -> None:
    user = _user(db_session)
    a = create_case(db_session, user=user, title="A", rera_no=None, kek=KEK, kek_id="v1")
    b = create_case(db_session, user=user, title="B", rera_no=None, kek=KEK, kek_id="v1")
    assert unwrap_data_key(a.wrapped_dek, kek=KEK, case_id=a.id) != unwrap_data_key(
        b.wrapped_dek, kek=KEK, case_id=b.id
    )


def test_title_whitespace_is_collapsed(db_session: Session) -> None:
    case = create_case(
        db_session,
        user=_user(db_session),
        title="  Flat   1204 \n Wing B ",
        rera_no=None,
        kek=KEK,
        kek_id="v1",
    )
    assert case.title == "Flat 1204 Wing B"


def test_blank_title_is_rejected(db_session: Session) -> None:
    with pytest.raises(InvalidCase, match="title"):
        create_case(
            db_session, user=_user(db_session), title="   ", rera_no=None, kek=KEK, kek_id="v1"
        )


@pytest.mark.parametrize(
    ("raw", "expected"),
    [(None, None), ("", None), ("  ", None), (" p5170 0000001 ", "P51700000001")],
)
def test_rera_numbers_are_normalised(raw: str | None, expected: str | None) -> None:
    assert normalize_rera_no(raw) == expected


def test_malformed_rera_number_is_rejected() -> None:
    with pytest.raises(InvalidCase, match="letters and digits"):
        normalize_rera_no("P-517/0001")


def test_cases_are_visible_only_to_their_owner(db_session: Session) -> None:
    owner, stranger = _user(db_session), _user(db_session)
    case = create_case(db_session, user=owner, title="Mine", rera_no=None, kek=KEK, kek_id="v1")
    assert get_owned_case(db_session, case_id=case.id, user=owner) is not None
    assert get_owned_case(db_session, case_id=case.id, user=stranger) is None
    assert [c.id for c in list_cases(db_session, user=owner)] == [case.id]
    assert list_cases(db_session, user=stranger) == []
