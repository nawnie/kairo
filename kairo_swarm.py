"""Deterministic, bounded swarm design for Kairo.

This module plans a swarm topology; it does not launch agents or grant them
host authority.  The returned plan is therefore safe to inspect, validate,
and hand to a separately authorized runner.
"""

from __future__ import annotations

import argparse
import shlex
from dataclasses import asdict, dataclass
from typing import Sequence


@dataclass(frozen=True)
class SwarmMember:
    """One planned member and its coordinator."""

    name: str
    role: str
    coordinator: str


@dataclass(frozen=True)
class SwarmDesign:
    """The inspectable result of :func:`design_swarm`."""

    agents: int
    coordinators: int
    bounded: bool
    independent: bool
    members: tuple[SwarmMember, ...]

    def to_dict(self) -> dict:
        """Return a JSON-serializable representation for a UI/API boundary."""

        result = asdict(self)
        result["members"] = [asdict(member) for member in self.members]
        return result


def design_swarm(
    agents: int,
    coordinator: int,
    *,
    bounded: bool = True,
    independent: bool = True,
) -> SwarmDesign:
    """Create a deterministic Kairo swarm plan.

    ``agents`` is the total number of members, including coordinators.
    ``coordinator`` is the number of coordinator members.  Remaining members
    are assigned round-robin, which makes the design reproducible and easy to
    test.  ``bounded`` and ``independent`` are policy toggles only; they do
    not themselves execute work.
    """

    if isinstance(agents, bool) or not isinstance(agents, int) or agents < 1:
        raise ValueError("agents must be a positive integer")
    if isinstance(coordinator, bool) or not isinstance(coordinator, int):
        raise ValueError("coordinator must be an integer")
    if coordinator < 1 or coordinator > agents:
        raise ValueError("coordinator must be between 1 and agents")
    if not isinstance(bounded, bool) or not isinstance(independent, bool):
        raise TypeError("bounded and independent must be booleans")

    coordinator_names = tuple(f"coordinator-{index}" for index in range(1, coordinator + 1))
    members = [
        SwarmMember(name=name, role="coordinator", coordinator=name)
        for name in coordinator_names
    ]
    for index in range(1, agents - coordinator + 1):
        owner = coordinator_names[(index - 1) % coordinator]
        members.append(SwarmMember(name=f"agent-{index}", role="agent", coordinator=owner))

    return SwarmDesign(agents, coordinator, bounded, independent, tuple(members))


def parse_swarm_command(command: str | Sequence[str]) -> SwarmDesign:
    """Parse ``swarm --agents N --coordinator N`` and its two toggles."""

    tokens = shlex.split(command) if isinstance(command, str) else list(command)
    parser = argparse.ArgumentParser(prog="swarm", add_help=False)
    parser.add_argument("command", choices=("swarm",))
    parser.add_argument("--agents", type=int, required=True)
    parser.add_argument("--coordinator", type=int, required=True)
    parser.add_argument("--bounded", dest="bounded", action="store_true", default=True)
    parser.add_argument("--unbounded", dest="bounded", action="store_false")
    parser.add_argument("--independent", dest="independent", action="store_true", default=True)
    parser.add_argument("--shared-review", dest="independent", action="store_false")
    args = parser.parse_args(tokens)
    return design_swarm(args.agents, args.coordinator, bounded=args.bounded, independent=args.independent)


__all__ = ["SwarmDesign", "SwarmMember", "design_swarm", "parse_swarm_command"]
