"""The ivory railcar comes out of the leaf tunnel with its lights on."""

from . import leaftunnel


def build(stage):
    """Fill the stage."""
    leaftunnel.build(stage, coming=True)
    stage.sharp = (0.12, 0.2, 0.88, 0.68)
