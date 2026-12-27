import warnings
from itertools import islice
from random import randint

PRBS_TAPS = {
    3: {"bit_1": 2, "bit_2": 1},  # size = 7
    4: {"bit_1": 3, "bit_2": 2},  # size = 15
    5: {"bit_1": 4, "bit_2": 2},  # size = 31
    6: {"bit_1": 5, "bit_2": 4},  # size = 63
    7: {"bit_1": 6, "bit_2": 5},  # size = 127
    9: {"bit_1": 8, "bit_2": 4},  # size = 511
    10: {"bit_1": 9, "bit_2": 6},  # size = 1_023
    11: {"bit_1": 10, "bit_2": 8},  # size = 2_047
    15: {"bit_1": 14, "bit_2": 13},  # size = 32_767
    17: {"bit_1": 16, "bit_2": 13},  # size = 131_071
    18: {"bit_1": 17, "bit_2": 10},  # size = 262_143
    20: {"bit_1": 19, "bit_2": 16},  # size = 1_048_575
    21: {"bit_1": 20, "bit_2": 18},  # size = 2_097_151
    22: {"bit_1": 21, "bit_2": 20},  # size = 4_194_303
    23: {"bit_1": 22, "bit_2": 17},  # size = 8_388_607
}


def supported_prbs_bits(requested, taps=PRBS_TAPS):
    return min((bits for bits in taps if bits >= requested), default=max(taps))


def prbs_period_samples(bits, samples_per_bit):
    return (2 ** supported_prbs_bits(bits) - 1) * samples_per_bit


class Signal:
    def __init__(self, prbs_bits: int, prbs_seed: int, prbs_var_tb: int = 1, *, sample_limit=None):
        self.prbs_types = {bits: taps.copy() for bits, taps in PRBS_TAPS.items()}
        self.prbs_bits = prbs_bits
        self.prbs_seed = prbs_seed
        self.prbs_var_tb = prbs_var_tb
        self.sinal_prbs = self.generate_prbs(sample_limit)

    def generate_prbs(self, sample_limit=None) -> list:
        asked_bits = self.prbs_bits
        self.prbs_bits = supported_prbs_bits(asked_bits, self.prbs_types)

        if self.prbs_bits != asked_bits:
            warnings.warn(
                f"[PYDAQ] prbs_bits={asked_bits} is not available, using {self.prbs_bits}.",
                stacklevel=2,
            )

        size = (2**self.prbs_bits) - 1
        bit_1 = self.prbs_types[self.prbs_bits]["bit_1"]
        bit_2 = self.prbs_types[self.prbs_bits]["bit_2"]
        start_value = randint(0, size - 1) if self.prbs_seed is None else self.prbs_seed
        start_value = (
            int(start_value) % size
        )  # Valid states: 0 to size - 1; larger seeds wrap around

        bit_sequence = [start_value & 0x1]
        new_value = start_value
        bit_count = size
        if sample_limit is not None:
            bit_count = min(size, (sample_limit + self.prbs_var_tb - 1) // self.prbs_var_tb)
        for _ in range(bit_count - 1):
            new_bit = ~((new_value >> bit_1) ^ (new_value >> bit_2)) & 0x1
            new_value = ((new_value << 1) + new_bit) & size
            bit_sequence.append(new_bit)

        samples = (elem for elem in bit_sequence for _ in range(self.prbs_var_tb))
        return list(islice(samples, sample_limit))

    def prbs_final(self, cycles, ao_max, ao_min=0):
        """
        Extends or cut the prbs signal according to
        the number of cycles
        """
        len_prbs_signal = len(self.sinal_prbs)

        if cycles <= len_prbs_signal:
            signal = self.sinal_prbs[:cycles]
            return [ao_max if x else ao_min for x in signal]
        else:
            num_reps_int = cycles // len_prbs_signal
            num_left = cycles % len_prbs_signal
            signal = self.sinal_prbs * num_reps_int
            signal.extend(self.sinal_prbs[:num_left])
            return [ao_max if x else ao_min for x in signal]
