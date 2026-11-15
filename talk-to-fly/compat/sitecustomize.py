"""Compatibility aliases needed by DroneKit 2.9.2 on Python 3.11."""
import collections
import collections.abc

for name in ("MutableMapping", "Mapping", "MutableSequence", "Sequence"):
    if not hasattr(collections, name):
        setattr(collections, name, getattr(collections.abc, name))
