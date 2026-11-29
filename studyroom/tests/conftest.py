from datetime import datetime

import pytest

from studyroom import auth, clock, notify, rules, seed, store, waitlist
from tests.fakes import FakeClock, FakeEmailSender, FakeIdentityProvider


@pytest.fixture
def fake_clock():
    return FakeClock(datetime(2026, 11, 3, 10, 0))


@pytest.fixture
def fake_email_sender():
    return FakeEmailSender()


@pytest.fixture
def fake_identity_provider():
    return FakeIdentityProvider()


@pytest.fixture(autouse=True)
def fresh_store(fake_clock, fake_email_sender, fake_identity_provider):
    store.reset()
    waitlist.reset()
    rules.EXAM_PERIODS.clear()
    notify.SENT.clear()
    clock.set_clock(fake_clock.now)
    notify.set_email_sender(fake_email_sender)
    auth.set_identity_provider(fake_identity_provider)
    seed.load()
    yield
    notify.SENT.clear()
    waitlist.reset()
    store.reset()
    rules.EXAM_PERIODS.clear()
    clock.reset_clock()
    notify.reset_email_sender()
    auth.reset_identity_provider()


@pytest.fixture
def now():
    # Τρίτη 3 Νοεμβρίου 2026, 10:00
    return datetime(2026, 11, 3, 10, 0)
