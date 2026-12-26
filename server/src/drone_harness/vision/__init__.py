"""What the drone's front camera shows: the things `find` can look for, the model that sees them, the watch it keeps on
the video, and the LLM that says if what was found is what the operator wants."""
from .eyes import Eyes, Look, Sight
from .judge import Judge, Verdict, Viewer
from .things import THINGS, a_thing, thing_named

__all__ = ["Eyes", "Judge", "Look", "Sight", "THINGS", "Verdict", "Viewer", "a_thing", "thing_named"]
