"""A prose field of an answer, read so that a bad one costs itself alone.

For the validator of an answer's own type, wherever the model was asked for a
sentence: refusing the field would refuse the whole answer it is part of.
"""

from __future__ import annotations


def prose_however_it_arrived(value: object) -> str | None:
    """The words a prose field came as, or `None` where it was not answered.

    A number is written out: a figure where a sentence was asked for is still an
    answer, and one dropped here would be words the model supplied and the
    document denies. Anything structural is read as unanswered - a dict written
    out reaches a human as `{'a': 1}`, which reads as an answer and is not one.
    """
    if value is None or isinstance(value, str):
        return value

    return str(value) if isinstance(value, int | float) else None
