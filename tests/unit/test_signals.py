import pytest

from pydaq.utils import signals
from pydaq.utils.signals import Signal


@pytest.mark.parametrize("bits", [3, 4, 5, 6, 7, 9, 10, 11])
def test_prbs_is_maximum_length(bits):
    seq = Signal(bits, prbs_seed=1).sinal_prbs
    size = 2**bits - 1
    assert isinstance(seq, list) and len(seq) == size
    assert abs(2 * sum(seq) - size) == 1
    windows = {tuple((seq * 2)[i : i + bits]) for i in range(size)}
    assert len(windows) == size


@pytest.mark.parametrize("asked, used", [(1, 3), (8, 9), (12, 15), (19, 20)])
def test_bits_round_up_to_table(asked, used):
    with pytest.warns(UserWarning, match=f"prbs_bits={asked} is not available, using {used}"):
        signal = Signal(asked, 1)
    assert signal.prbs_bits == used and len(signal.sinal_prbs) == 2**used - 1


def test_bits_above_table_use_the_maximum():
    signal = Signal(3, 1)
    # A short table: the largest real entry takes seconds to generate.
    signal.prbs_types = {bits: signal.prbs_types[bits] for bits in (3, 4, 5)}
    signal.prbs_bits = 30
    assert len(signal.generate_prbs()) == 31 and signal.prbs_bits == 5


def test_var_tb_repeats_each_bit():
    base = Signal(4, 5).sinal_prbs
    assert Signal(4, 5, 3).sinal_prbs == [bit for bit in base for _ in range(3)]


def test_seed_is_reproducible_wrapped_and_random(monkeypatch):
    assert Signal(6, 101).sinal_prbs == Signal(6, 101).sinal_prbs
    assert Signal(4, 999).sinal_prbs == Signal(4, 999 % 15).sinal_prbs
    assert Signal(6, 100).sinal_prbs != Signal(6, 101).sinal_prbs
    monkeypatch.setattr(signals, "randint", lambda low, high: 9)
    assert Signal(4, None).sinal_prbs == Signal(4, 9).sinal_prbs


@pytest.mark.parametrize("cycles", [5, 15, 40])
def test_prbs_final_fits_the_experiment(cycles):
    signal = Signal(4, 7)
    out = signal.prbs_final(cycles=cycles, ao_max=3.3)
    assert len(out) == cycles and set(out) <= {0, 3.3}
    assert out == [3.3 * signal.sinal_prbs[i % 15] for i in range(cycles)]


def test_prbs_elements_are_ints_with_exact_sequence():
    seq_3 = Signal(3, prbs_seed=1).sinal_prbs
    assert all(type(bit) is int for bit in seq_3)
    assert seq_3 == [1, 1, 0, 1, 0, 0, 0]

    seq_4_even = Signal(4, prbs_seed=0).sinal_prbs
    assert all(type(bit) is int for bit in seq_4_even)
    assert seq_4_even == [0, 1, 1, 1, 0, 1, 1, 0, 0, 1, 0, 1, 0, 0, 0]


def test_prbs_final_respects_ao_min():
    signal = Signal(4, 7)
    out = signal.prbs_final(cycles=20, ao_max=4.0, ao_min=1.0)
    assert len(out) == 20 and set(out) == {1.0, 4.0}
    assert out == [4.0 if signal.sinal_prbs[i % 15] else 1.0 for i in range(20)]
