"""Differential tests for the float32 vector fast path in schema._dense_vector."""

import math
import random
import struct

import pytest

from reef import schema
from reef.schema import _dense_vector, _f32_fast, _precision

F32_MAX = struct.unpack("<f", struct.pack("<f", 3.4028234663852886e38))[0]
# Halfway between FLT_MAX and the next (unrepresentable) float32 step: struct overflows from here.
F32_HALF_ULP_ABOVE_MAX = F32_MAX + 2.0**103

EDGE_VALUES = [
    0.0,
    -0.0,
    1.0,
    -1.5,
    1e-45,
    1.4e-45,
    7e-46,
    2.0**-149,
    2.0**-150,
    1.1754943508222875e-38,
    F32_MAX,
    -F32_MAX,
    math.nextafter(F32_HALF_ULP_ABOVE_MAX, 0.0),
    0.1,
    1 / 3,
    16777217.0,
    1e30,
]


def reference(values, dtype="f32"):
    """The per-coordinate path, the reference the fast path must match."""
    return [_precision(point, dtype) for point in values]


def outcome(function, *args):
    """Return ('ok', value) or ('error', type, message) for a call."""
    try:
        return "ok", function(*args)
    except ValueError as exc:
        return "error", type(exc), str(exc)


def same_floats(left, right):
    """Equal lists including the sign of zero."""
    return len(left) == len(right) and all(
        a == b and math.copysign(1, a) == math.copysign(1, b) for a, b in zip(left, right)
    )


def test_fast_path_matches_per_coordinate_rounding_on_random_and_edge_values():
    rng = random.Random(82)
    vectors = [EDGE_VALUES]
    for _ in range(300):
        scale = 10.0 ** rng.randint(-45, 38)
        vectors.append([rng.uniform(-1, 1) * scale for _ in range(rng.randint(1, 64))])
    for values in vectors:
        fast = _f32_fast(values)
        assert fast is not None
        assert same_floats(fast, reference(values))
        assert all(type(point) is float for point in fast)


@pytest.mark.parametrize(
    "values",
    [
        [1.0, 2],
        [1.0, True],
        [1.0, F32_HALF_ULP_ABOVE_MAX],
        [1.0, -1e39, "x"],
        [1.0, float("nan")],
        [float("inf"), 1e39],
        [1.0, 10**400],
        [1.0, None, 1e39],
    ],
)
def test_vectors_the_fast_path_declines_keep_the_reference_result(values):
    assert outcome(_dense_vector, values, len(values), "f32") == outcome(reference, values)


def test_overflow_and_int_coordinates_fall_back(monkeypatch):
    calls = []
    original = schema._precision

    def counting(value, dtype):
        calls.append(value)
        return original(value, dtype)

    monkeypatch.setattr(schema, "_precision", counting)
    assert _dense_vector([0.5, 0.25], 2, "f32") == [0.5, 0.25]
    assert calls == []
    assert _dense_vector([0.5, 1], 2, "f32") == [0.5, 1.0]
    assert calls == [0.5, 1]
    with pytest.raises(ValueError, match="exceeds f32 range"):
        _dense_vector([0.5, F32_HALF_ULP_ABOVE_MAX], 2, "f32")


def test_other_dtypes_do_not_use_the_float32_fast_path():
    values = [0.1, 70000.0]
    with pytest.raises(ValueError, match="exceeds f16 range"):
        _dense_vector(values, 2, "f16")
    with pytest.raises(ValueError, match="i8 vector coordinates"):
        _dense_vector([0.5], 1, "i8")
