import os
import re
import tomllib
from dataclasses import dataclass, field

CONFIG_FILE = "bcontext.toml"


@dataclass
class Limits:
    max_children: int = 6
    max_chars: int = 6000
    max_depth: int = 8
    branching: float = 2.5
    slack: int = 1
    reason_chars: int = 100


@dataclass
class Qualify:
    stale: bool = True
    window: int = 1
    catch_up: int = 2
    mastery_alpha: float = 0.0
    mastery_target: float = 0.0


@dataclass
class Refusal:
    pattern: str
    message: str
    except_under: list = field(default_factory=list)

    def count(self, text):
        return len(re.findall(self.pattern, text, flags=re.MULTILINE))

    def applies_to(self, path):
        return not any(path == p or path.startswith(p + "/") for p in self.except_under)


@dataclass
class Config:
    limits: Limits = field(default_factory=Limits)
    qualify: Qualify = field(default_factory=Qualify)
    refuse: list = field(default_factory=list)


def load(store_dir):
    path = os.path.join(store_dir, CONFIG_FILE)
    if not os.path.exists(path):
        return Config()
    with open(path, "rb") as f:
        raw = tomllib.load(f)
    limits = Limits(**raw.get("limits", {}))
    qualify = Qualify(**raw.get("qualify", {}))
    if limits.branching <= 1 or limits.branching > limits.max_children:
        raise ValueError("branching must be above 1 and at most max_children")
    refuse = [Refusal(**r) for r in raw.get("refuse", [])]
    for r in refuse:
        re.compile(r.pattern)
    return Config(limits, qualify, refuse)


def render(config):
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
        lines += ["", "[[refuse]]", f"pattern = '{r.pattern}'", f"message = \"{r.message}\"",
                  "except_under = [" + ", ".join(f'"{p}"' for p in r.except_under) + "]"]
    return "\n".join(lines) + "\n"
