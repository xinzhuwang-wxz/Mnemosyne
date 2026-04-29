"""Source ecosystem — unified pipeline for non-manual signal sources.

Public surface:
    Observation, Sink, Source     (protocol)
    MnemosyneSink                 (write-side unification)
    Daemon                        (lifecycle + supervision)
    LogTailSource                 (reference Source implementation)

See ``docs/sources.md`` for the protocol contract and a tutorial.
"""

from .protocol import Observation, Sink, Source

__all__ = ["Observation", "Sink", "Source"]
