import os
from datetime import datetime, timedelta, timezone
from http import HTTPStatus

import httpx
import pytest

from studyroom.auth import (
    HttpIdentityProvider,
    IdentityProviderTimeout,
    IdentityServiceUnavailable,
)
from studyroom import store

pytestmark = pytest.mark.contract

_IDENTITY_URL = os.getenv("STUDYROOM_IDENTITY_URL")
_IDENTITY_TOKEN = os.getenv("STUDYROOM_IDENTITY_TOKEN")
_CONTRACT_BEARER = "contract-token"
_FAKE_USERINFO = {
    "sub": "student:1001",
    "student_id": "1001",
    "email": "1001@uni.example.edu",
    "affiliation": "student",
    "exp": (datetime.now(timezone.utc) + timedelta(hours=1)).isoformat(),
}


@pytest.fixture(params=["fake", "live"], ids=["fake-userinfo", "live-userinfo"])
def identity_provider(request):
    if request.param == "fake":
        bearer_credential = _CONTRACT_BEARER

        def respond(http_request):
            assert http_request.url.path == "/userinfo"
            assert (
                http_request.headers["Authorization"]
                == f"Bearer {bearer_credential}"
            )
            return httpx.Response(HTTPStatus.OK, json=_FAKE_USERINFO)

        provider = HttpIdentityProvider(
            "https://identity.example.test",
            transport=httpx.MockTransport(respond),
        )
    else:
        if not _IDENTITY_URL or not _IDENTITY_TOKEN:
            pytest.skip("Set STUDYROOM_IDENTITY_URL and STUDYROOM_IDENTITY_TOKEN for live contract")
        bearer_credential = _IDENTITY_TOKEN
        provider = HttpIdentityProvider(_IDENTITY_URL)
    yield provider, bearer_credential
    provider.close()


def test_TC_IT_20_identity_userinfo_documented_fields(identity_provider):
    provider, token = identity_provider

    userinfo = provider.fetch_userinfo(token)

    assert userinfo is not None
    assert isinstance(userinfo.sub, str) and userinfo.sub
    assert isinstance(userinfo.student_id, str) and userinfo.student_id
    assert isinstance(userinfo.email, str)
    assert userinfo.affiliation in {"student", "staff"}
    assert userinfo.exp.tzinfo is not None
    assert userinfo.exp.utcoffset() == timedelta(0)
    assert userinfo.exp > datetime.now(timezone.utc)


@pytest.mark.parametrize(
    ("status_code", "should_raise"),
    [(HTTPStatus.UNAUTHORIZED, False), (HTTPStatus.SERVICE_UNAVAILABLE, True)],
    ids=["expired-or-invalid-token", "maintenance"],
)
def test_TC_IT_21_identity_status_contract(status_code, should_raise):
    provider = HttpIdentityProvider(
        "https://identity.example.test",
        transport=httpx.MockTransport(lambda _request: httpx.Response(status_code)),
    )
    try:
        if should_raise:
            with pytest.raises(IdentityServiceUnavailable):
                provider.fetch_userinfo(_CONTRACT_BEARER)
        else:
            assert provider.fetch_userinfo(_CONTRACT_BEARER) is None
    finally:
        provider.close()


def test_TC_IT_22_identity_timeout_is_explicit():
    def timeout(request):
        raise httpx.ReadTimeout("timed out", request=request)

    provider = HttpIdentityProvider(
        "https://identity.example.test",
        transport=httpx.MockTransport(timeout),
    )
    try:
        with pytest.raises(IdentityProviderTimeout):
            provider.fetch_userinfo(_CONTRACT_BEARER)
    finally:
        provider.close()


@pytest.mark.parametrize(
    "payload",
    [
        {
            "sub": "s",
            "student_id": "1",
            "email": "e",
            "affiliation": "other",
            "exp": "2030-01-01T00:00:00Z",
        },
        {
            "sub": "s",
            "student_id": "1",
            "email": "e",
            "affiliation": "student",
            "exp": "2030-01-01T00:00:00",
        },
        {"sub": "s", "student_id": "1", "email": "e", "affiliation": "student"},
    ],
    ids=["unknown-affiliation", "naive-exp", "missing-exp"],
)
def test_TC_IT_23_malformed_userinfo_is_rejected(payload):
    provider = HttpIdentityProvider(
        "https://identity.example.test",
        transport=httpx.MockTransport(
            lambda _request: httpx.Response(HTTPStatus.OK, json=payload)
        ),
    )
    try:
        with pytest.raises(IdentityServiceUnavailable):
            provider.fetch_userinfo(_CONTRACT_BEARER)
    finally:
        provider.close()


def test_TC_IT_26_identity_profile_updates_student_email_and_affiliation():
    provider = HttpIdentityProvider(
        "https://identity.example.test",
        transport=httpx.MockTransport(
            lambda _request: httpx.Response(HTTPStatus.OK, json=_FAKE_USERINFO)
        ),
    )
    try:
        student = provider.current_user(_CONTRACT_BEARER)

        assert student is store.get_student("1001")
        assert student.email == _FAKE_USERINFO["email"]
        assert student.role == _FAKE_USERINFO["affiliation"]
    finally:
        provider.close()
