"""Random numbers for programs: numbered streams that give the numbers of Java's java.util.Random, as MARS does.

A stream is a 48-bit number. It starts from the seed that the program gives it; a stream that the program
draws from without one starts from the seed of the run, which the user may choose. docs/spec/trace-v1.md
describes both.
"""
import random

_MULTIPLIER, _INCREMENT, _MASK48 = 0x5DEECE66D, 0xB, (1 << 48) - 1
_SPREAD = 0x9E3779B97F4A7C15    # keeps the streams of one run apart: 2^64 divided by the golden ratio
NEW_SEEDS = 1_000_000           # a run without a seed of its user's gets one below this, short enough to read out
SEED_MIN, SEED_MAX = -(1 << 31), (1 << 31) - 1      # what fits in the register that holds a program's own seed


def _started(seed):
    return (seed ^ _MULTIPLIER) & _MASK48


class RandomStreams:
    """The streams of one run. seed is that of the run, or None to have one chosen when it is first needed."""

    def __init__(self, seed=None):
        self._given = seed
        self._chosen = None
        self._states = {}           # number of the stream -> its 48 bits
        self.seed_used = False      # whether a stream started from the seed of the run

    @property
    def seed(self):
        """The seed of the run. It stays the same when the draws are undone, so that repeating them gives the same numbers."""
        if self._given is not None:
            return self._given
        if self._chosen is None:
            self._chosen = random.randrange(NEW_SEEDS)
        return self._chosen

    # Every call changes one stream; undo() takes the token of one back, the latest first

    def token(self, stream):
        """What undo() needs to take back the next call for this stream."""
        return stream, self._states.get(stream), self.seed_used

    def undo(self, token):
        stream, state, self.seed_used = token
        if state is None:
            self._states.pop(stream, None)
        else:
            self._states[stream] = state

    def start(self, stream, seed):
        """Starts a stream, or starts it again, from a seed of the program's."""
        self._states[stream] = _started(seed)

    def _next(self, stream, bits):
        state = self._states.get(stream)
        if state is None:
            state = _started(self.seed + stream * _SPREAD)
            self.seed_used = True
        state = self._states[stream] = (state * _MULTIPLIER + _INCREMENT) & _MASK48
        return state >> (48 - bits)

    def word(self, stream):
        """Any 32-bit number, unsigned."""
        return self._next(stream, 32)

    def below(self, stream, bound):
        """A whole number from 0 up to, not including, a bound from 1 to 2^31 - 1."""
        drawn = self._next(stream, 31)
        if bound & (bound - 1) == 0:
            return bound * drawn >> 31
        # The last numbers that do not fill a whole range of bound are drawn again, or the first ones would come too often
        while drawn - drawn % bound + bound - 1 >= 1 << 31:
            drawn = self._next(stream, 31)
        return drawn % bound

    def single(self, stream):
        """A number from 0 up to 1 with the 24 bits of a single."""
        return self._next(stream, 24) / (1 << 24)

    def double(self, stream):
        """A number from 0 up to 1 with the 53 bits of a double."""
        return ((self._next(stream, 26) << 27) + self._next(stream, 27)) / (1 << 53)
