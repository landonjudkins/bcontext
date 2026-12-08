"""A store's settings, read from and written to its bcontext.toml."""

import difflib
import os
import re
import tomllib
from dataclasses import dataclass, field, fields

CONFIG_FILE = "bcontext.toml"


@dataclass
class Limits:
    """Limits every write is held to: size, children, depth and balance."""
    max_children: int = 6
    max_chars: int = 6000
    max_depth: int = 8
    branching: float = 2.5
    slack: int = 1
    reason_chars: int = 100


@dataclass
class Qualify:
    """What a session must have read before it may write a node."""
    stale: bool = True
    window: int = 1
    catch_up: int = 2
    mastery_alpha: float = 0.0
    mastery_target: float = 0.0


@dataclass
class Refusal:
    """A text pattern refused in every node outside the named branches."""
    pattern: str
    message: str
    except_under: list = field(default_factory=list)

    def count(self, text):
        return len(re.findall(self.pattern, text, flags=re.MULTILINE))

    def applies_to(self, path):
        return not any(path == p or path.startswith(p + "/") for p in self.except_under)


@dataclass
class Config:
    """All of a store's settings."""
    limits: Limits = field(default_factory=Limits)
    qualify: Qualify = field(default_factory=Qualify)
    refuse: list = field(default_factory=list)


class ConfigError(Exception):
    """A settings file that cannot be used, with the setting at fault."""


RANGES = {
    "max_children": (1, None), "max_chars": (1, None), "max_depth": (1, None), "slack": (0, None),
    "reason_chars": (1, None), "window": (0, None), "catch_up": (0, None),
    "mastery_alpha": (0, 1), "mastery_target": (0, 1),
}


def _section(path, name, raw, cls):
    if not isinstance(raw, dict):
        raise ConfigError(f"{path}: [{name}] must be a table of settings")
    defaults = cls()
    known = [f.name for f in fields(cls)]
    out = {}
    for key, value in raw.items():
        if key not in known:
            near = difflib.get_close_matches(key, known, n=1)
            hint = f"; did you mean {near[0]}?" if near else f"; the settings are {', '.join(known)}"
            raise ConfigError(f"{path}: [{name}] has no setting {key}{hint}")
        want = type(getattr(defaults, key))
        if want is bool:
            ok = isinstance(value, bool)
        elif want is int:
            ok = isinstance(value, int) and not isinstance(value, bool)
        else:
            ok = isinstance(value, (int, float)) and not isinstance(value, bool)
        if not ok:
            kind = {bool: "true or false", int: "a whole number"}.get(want, "a number")
            raise ConfigError(f"{path}: [{name}] {key} must be {kind}, not {value!r}")
        low, high = RANGES.get(key, (None, None))
        if (low is not None and value < low) or (high is not None and value > high):
            bound = f"between {low} and {high}" if high is not None else f"at least {low}"
            raise ConfigError(f"{path}: [{name}] {key} must be {bound}, not {value!r}")
        out[key] = float(value) if want is float else value
    return cls(**out)


def _refusal(path, i, raw):
    where = f"{path}: refusal {i + 1}"
    if not isinstance(raw, dict):
        raise ConfigError(f"{where} must be a table with pattern and message")
    known = {"pattern", "message", "except_under"}
    extra = sorted(set(raw) - known)
    if extra:
        raise ConfigError(f"{where} has no setting {extra[0]}; a refusal takes pattern, message and except_under")
    for key in ("pattern", "message"):
        if not isinstance(raw.get(key), str) or not raw[key]:
            raise ConfigError(f"{where} needs {key}, as text")
    under = raw.get("except_under", [])
    if not isinstance(under, list) or not all(isinstance(p, str) for p in under):
        raise ConfigError(f"{where}: except_under must be a list of node paths")
    try:
        re.compile(raw["pattern"])
    except re.error as e:
        raise ConfigError(f"{where}: pattern is not a regular expression: {e}") from None
    return Refusal(raw["pattern"], raw["message"], list(under))


def load(store_dir):
    """Read a store's settings, or the defaults if it has none."""
    path = os.path.join(store_dir, CONFIG_FILE)
    if not os.path.exists(path):
        return Config()
    try:
        with open(path, "rb") as f:
            raw = tomllib.load(f)
    except tomllib.TOMLDecodeError as e:
        raise ConfigError(f"{path} is not valid TOML: {e}") from None
    extra = sorted(set(raw) - {"limits", "qualify", "refuse"})
    if extra:
        raise ConfigError(f"{path} has no section {extra[0]}; the sections are limits, qualify and refuse")
    limits = _section(path, "limits", raw.get("limits", {}), Limits)
    qualify = _section(path, "qualify", raw.get("qualify", {}), Qualify)
    if limits.branching <= 1 or limits.branching > limits.max_children:
        raise ConfigError(f"{path}: [limits] branching must be above 1 and at most max_children "
                          f"({limits.max_children}), not {limits.branching}")
    refuse = raw.get("refuse", [])
    if not isinstance(refuse, list):
        raise ConfigError(f"{path}: refuse must be a list of [[refuse]] tables")
    return Config(limits, qualify, [_refusal(path, i, r) for i, r in enumerate(refuse)])


def render(config):
    """Write settings as the text of a bcontext.toml."""
    lim, q = config.limits, config.qualify
    lines = [
        "[limits]",
        f"max_children = {lim.max_children}",
        f"max_chars = {lim.max_chars}",
        f"max_depth = {lim.max_depth}",
        f"branching = {lim.branching}",
        f"slack = {lim.slack}",
        f"reason_chars = {lim.reason_chars}",
        "",
        "[qualify]",
        f"stale = {'true' if q.stale else 'false'}",
        f"window = {q.window}",
        f"catch_up = {q.catch_up}",
        f"mastery_alpha = {q.mastery_alpha}",
        f"mastery_target = {q.mastery_target}",
    ]
    for r in config.refuse:
        lines += ["", "[[refuse]]", f"pattern = {_quote(r.pattern)}", f"message = {_quote(r.message)}",
                  "except_under = [" + ", ".join(_quote(p) for p in r.except_under) + "]"]
    return "\n".join(lines) + "\n"


def _quote(text):
    out = []
    for c in text:
        if c in '"\\':
            out.append("\\" + c)
        elif ord(c) < 32 or ord(c) == 127:
            out.append(f"\\u{ord(c):04x}")
        else:
            out.append(c)
    return '"' + "".join(out) + '"'
