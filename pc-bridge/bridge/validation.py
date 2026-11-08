"""Explicit validation at the JSON controller boundary."""

import math
import re


def integer(value, name, low=0, high=4294967295):
    if type(value) is not int or not low <= value <= high:
        raise ValueError(f"{name} must be an integer in [{low}, {high}]")
    return value


def number(value, name):
    if isinstance(value, bool) or not isinstance(value, (float, int)) or not math.isfinite(value):
        raise ValueError(f"{name} must be finite")
    return value


def enum_value(cls, value):
    if isinstance(value, str):
        try:
            return cls[value.upper()]
        except KeyError as exc:
            raise ValueError(f"unknown {cls.__name__}: {value}") from exc
    return cls(integer(value, cls.__name__, 0, 255))


def device_id(value):
    if not isinstance(value, str) or re.fullmatch(r"[0-9a-fA-F]{16}", value) is None:
        raise ValueError("device_id must be 16 hexadecimal characters")
    return value.upper()


def boolean(value, name):
    if type(value) is not bool:
        raise ValueError(f"{name} must be bool")
    return value
