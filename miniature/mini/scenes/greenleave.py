"""The ivory railcar rolls away round a green bend, with its red lights glowing."""

from . import greencurve


def build(stage):
    """Fill the stage."""
    greencurve.build(stage, leaving=True)
