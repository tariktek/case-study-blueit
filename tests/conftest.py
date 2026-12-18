import pytest

from aquatwin.detect import Signals, compute_signals
from aquatwin.facility import Facility, load_facility
from aquatwin.simulate import simulate


@pytest.fixture(scope="session")
def facility() -> Facility:
    return load_facility()


@pytest.fixture(scope="session")
def signals(facility: Facility) -> Signals:
    return compute_signals(simulate(facility), facility)
