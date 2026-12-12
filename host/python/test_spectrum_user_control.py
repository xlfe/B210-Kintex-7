from dataclasses import replace

import pytest

from spectrum_user_control import WORKSTATION_PROFILE, SpectrumProfile, read_status, reset_peak, submit


class RegisterFixture:
    def __init__(self, status=0x43324400ffffffff):
        self.status = status
        self.writes = []

    def peek64(self, address):
        assert address == 224
        return self.status

    def poke32(self, address, value):
        self.writes.append((address, value))


PROFILE = SpectrumProfile(4096, 8, 16, 2240000, True, 16, False, -129409, 6313057)


def test_profile_register_words_and_epoch_wrap():
    registers = RegisterFixture()
    with pytest.warns(UserWarning, match="outside the qualified workstation envelope"):
        assert submit(registers, PROFILE) == 0
    assert registers.writes == [
        (240, 4), (224, 0x30010f), (228, 2240000),
        (232, 0xfffe067f), (236, 6313057), (240, 1),
    ]
    reset_peak(registers)
    assert registers.writes[-1] == (240, 2)


@pytest.mark.parametrize("status", (0, 0x4332440100000001))
def test_reject_before_register_writes(status):
    registers = RegisterFixture(status)
    with pytest.raises(RuntimeError):
        submit(registers, WORKSTATION_PROFILE)
    assert registers.writes == []


def test_invalid_cadence_and_sticky_status():
    registers = RegisterFixture(0x4332440200000042)
    status = read_status(registers)
    assert status.epoch == 0x42 and status.rejected and not status.pending
    with pytest.raises(ValueError, match="Acquisition"):
        submit(registers, replace(PROFILE, period_ticks=1))
    assert registers.writes == []


def test_workstation_profile_passes_without_warning(recwarn):
    registers = RegisterFixture()
    assert submit(registers, WORKSTATION_PROFILE) == 0
    assert not recwarn


@pytest.mark.parametrize("change", ({"period_ticks": 1_120_000}, {"peak": True}, {"mean_offset": 0}))
def test_warns_for_other_valid_settings(change):
    registers = RegisterFixture()
    with pytest.warns(UserWarning, match="outside the qualified workstation envelope"):
        submit(registers, replace(WORKSTATION_PROFILE, **change))
    assert registers.writes
