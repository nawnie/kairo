"""User-selectable safety and security levels for Kairo's decision authority.

What this file does, in plain terms:

Different people need different trade-offs. Someone experimenting on a laptop
wants Kairo to get out of the way; someone letting Kairo drive real tools wants
every protection on. So the user picks ONE level, and may then switch single
features up or down on top of it:

    open      - experiments and development. Fastest, least protection.
    standard  - the default. Sensible protection with no extra setup.
    strict    - public-key signing in the Windows key store, shorter receipts,
                regular key rotation.
    maximum   - TPM-held key inside a separate Kairo authority process, the
                shortest receipts, the most frequent rotation.

Some protections are NOT switchable at any level, because they are what makes
Kairo Kairo rather than a safety setting (see ``CORE_INVARIANTS``): a language
model can never sign or authorize anything, every approval is recorded before
it is signed, fingerprints are always checked, revoked keys never verify, and a
tampered run log always stops the run.

Every decision records the profile's name and fingerprint, so an audit always
shows which level was in force, including any feature the user weakened below
their chosen level.

The profile is plain data. Turning it into working parts (which key store,
which process) happens in ``kairo_authority.factory``.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, fields, replace
import hashlib
import json
import os
from pathlib import Path
from typing import Any, Literal, Mapping


# ---------------------------------------------------------------------------
# Section: the vocabulary of switchable features
#
# Each feature lists its allowed values from LEAST to MOST protective. That
# ordering is what lets Kairo say "you weakened feature X below your level".
# ---------------------------------------------------------------------------

PROFILE_SCHEMA = "kairo.authority.security-profile.v1"
LevelName = Literal["open", "standard", "strict", "maximum"]
LEVELS: tuple[LevelName, ...] = ("open", "standard", "strict", "maximum")

# Which key store holds Kairo's signing key.
#   plain_file  - key bytes in a file readable by this Windows user (no wrapping)
#   dpapi_user  - key wrapped by Windows DPAPI for this Windows user (HMAC receipts)
#   cng_software- non-exportable ECDSA key in the Windows Software Key Storage
#                 Provider; brokers verify with the PUBLIC key only
#   cng_tpm     - non-exportable ECDSA key inside the machine's TPM chip
KEY_PROTECTION_ORDER = ("plain_file", "dpapi_user", "cng_software", "cng_tpm")

# Where Kairo's decisions are made and its key is used.
#   in_process       - inside the same Python process as the executor
#   separate_service - inside a separate Kairo authority process reached over a
#                      locked-down local named pipe; callers never see the key
AUTHORITY_PROCESS_ORDER = ("in_process", "separate_service")

# When a step's cost counts against the run budget.
#   at_execution     - only once its result comes back (unused approvals refunded)
#   at_authorization - as soon as Kairo approves it (an approved call that runs
#                      but whose result is lost still counts)
BUDGET_CHARGE_ORDER = ("at_execution", "at_authorization")

# Contract effects that no requested outcome asked for.
UNBOUND_EFFECTS_ORDER = ("allow", "deny")

# Goals that still carry an unresolved ambiguity flag.
#   proceed_and_record - decide anyway, but write the open ambiguity into the record
#   abstain            - refuse to decide until the ambiguity is resolved
AMBIGUITY_ORDER = ("proceed_and_record", "abstain")

# Recovery if the key is lost (new PC, wiped profile).
#   passphrase_backup - an encrypted copy of the master key, unlocked by a passphrase
#   none              - no copy exists; recovery means rotating to a new key
# Listed least-to-most protective: a backup is one more place a key can leak.
KEY_BACKUP_ORDER = ("passphrase_backup", "none")

MAX_RECEIPT_TTL_SECONDS = 120.0
MAX_ROTATION_DAYS = 3650

# The things no level or override can turn off. Kept here, in words, so the
# CLI and every audit record can show them next to the chosen level.
CORE_INVARIANTS: tuple[str, ...] = (
    "A language model can only propose; it can never sign, authorize, or spend budget.",
    "Every approval is written to the run's hash-chained ledger before it is signed.",
    "Goal, contract, binding, and observation fingerprints are always checked.",
    "Receipts are always bound to one run, one request, and one exact tool call.",
    "Revoked keys never verify, at any level.",
    "A tampered run log always stops Kairo from deciding in that run.",
)


class SecurityProfileError(ValueError):
    """A profile is malformed, contradictory, or asks for an impossible combination."""


# ---------------------------------------------------------------------------
# Section: the profile itself
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class SecurityProfile:
    """One resolved set of safety and security settings.

    ``level`` is the user's chosen base level. ``overrides`` names every
    feature the user changed from that level's preset, so the record keeps the
    user's intent, not just the resulting values.
    """

    level: LevelName
    key_protection: str
    authority_process: str
    receipt_ttl_seconds: float
    budget_charge: str
    unbound_effects: str
    ambiguity: str
    key_rotation_days: int
    key_backup: str
    overrides: tuple[str, ...] = ()
    schema: str = PROFILE_SCHEMA

    def __post_init__(self) -> None:
        _validate(self)

    # -- identity: the profile fingerprint goes into every decision basis ----

    def to_dict(self) -> dict[str, Any]:
        data = asdict(self)
        data["overrides"] = list(self.overrides)
        return data

    def fingerprint(self) -> str:
        encoded = json.dumps(self.to_dict(), sort_keys=True, separators=(",", ":"))
        return hashlib.sha256(encoded.encode("utf-8")).hexdigest()

    @property
    def name(self) -> str:
        """``standard``, or ``standard+custom`` when any feature was overridden."""
        return self.level if not self.overrides else f"{self.level}+custom"

    def weakened_features(self) -> tuple[str, ...]:
        """Features the user set LESS protective than their chosen level's preset."""
        base = preset(self.level)
        weaker: list[str] = []
        for feature, order in _ORDERED_FEATURES.items():
            mine, theirs = getattr(self, feature), getattr(base, feature)
            if order.index(mine) < order.index(theirs):
                weaker.append(feature)
        if self.receipt_ttl_seconds > base.receipt_ttl_seconds:
            weaker.append("receipt_ttl_seconds")
        if _rotation_rank(self.key_rotation_days) < _rotation_rank(base.key_rotation_days):
            weaker.append("key_rotation_days")
        return tuple(weaker)

    def audit_summary(self) -> dict[str, Any]:
        """The compact form written into every decision basis."""
        return {"profile": self.name, "level": self.level,
                "profile_sha256": self.fingerprint(),
                "weakened_features": list(self.weakened_features())}

    # -- presentation for the configuration CLI ------------------------------

    def describe(self) -> str:
        lines = [f"Kairo security level: {self.name}"]
        for item in fields(self):
            if item.name in {"schema", "overrides", "level"}:
                continue
            value = getattr(self, item.name)
            note = _FEATURE_NOTES[item.name].get(str(value), "")
            mark = " (changed from level default)" if item.name in self.overrides else ""
            lines.append(f"  {item.name:<20} = {value}{mark}" + (f"  - {note}" if note else ""))
        weaker = self.weakened_features()
        if weaker:
            lines.append(f"  WARNING: weaker than '{self.level}' for: {', '.join(weaker)}")
        lines.append("  Always on at every level:")
        lines.extend(f"    - {rule}" for rule in CORE_INVARIANTS)
        return "\n".join(lines)


# ---------------------------------------------------------------------------
# Section: the four presets
#
# ``standard`` reproduces exactly how the decision provider behaved before
# levels existed, so existing callers and tests see no change.
# ---------------------------------------------------------------------------

_PRESETS: dict[str, dict[str, Any]] = {
    "open": dict(key_protection="plain_file", authority_process="in_process",
                 receipt_ttl_seconds=120.0, budget_charge="at_execution",
                 unbound_effects="allow", ambiguity="proceed_and_record",
                 key_rotation_days=0, key_backup="passphrase_backup"),
    "standard": dict(key_protection="dpapi_user", authority_process="in_process",
                     receipt_ttl_seconds=30.0, budget_charge="at_authorization",
                     unbound_effects="deny", ambiguity="abstain",
                     key_rotation_days=0, key_backup="passphrase_backup"),
    "strict": dict(key_protection="cng_software", authority_process="in_process",
                   receipt_ttl_seconds=15.0, budget_charge="at_authorization",
                   unbound_effects="deny", ambiguity="abstain",
                   key_rotation_days=90, key_backup="none"),
    "maximum": dict(key_protection="cng_tpm", authority_process="separate_service",
                    receipt_ttl_seconds=10.0, budget_charge="at_authorization",
                    unbound_effects="deny", ambiguity="abstain",
                    key_rotation_days=30, key_backup="none"),
}

_ORDERED_FEATURES: dict[str, tuple[str, ...]] = {
    "key_protection": KEY_PROTECTION_ORDER,
    "authority_process": AUTHORITY_PROCESS_ORDER,
    "budget_charge": BUDGET_CHARGE_ORDER,
    "unbound_effects": UNBOUND_EFFECTS_ORDER,
    "ambiguity": AMBIGUITY_ORDER,
    "key_backup": KEY_BACKUP_ORDER,
}

_FEATURE_NOTES: dict[str, dict[str, str]] = {
    "key_protection": {
        "plain_file": "key stored unwrapped; any program running as you can read it",
        "dpapi_user": "key locked to your Windows account; verifiers hold key material",
        "cng_software": "non-exportable key in Windows' key store; verifiers need only the public key",
        "cng_tpm": "non-exportable key inside the TPM chip; verifiers need only the public key",
    },
    "authority_process": {
        "in_process": "decisions and signing happen inside the calling program",
        "separate_service": "decisions and signing happen in a separate Kairo process over a locked-down pipe",
    },
    "budget_charge": {
        "at_execution": "unused approvals are refunded",
        "at_authorization": "an approval counts even if its result is lost",
    },
    "unbound_effects": {"allow": "effects nobody asked for are permitted",
                        "deny": "effects nobody asked for are refused"},
    "ambiguity": {"proceed_and_record": "unclear goals are decided anyway and flagged in the record",
                  "abstain": "unclear goals must be clarified first"},
    "key_backup": {"passphrase_backup": "an encrypted copy of the key can be exported",
                   "none": "no key copy; a lost key means rotating to a new one"},
    "receipt_ttl_seconds": {},
    "key_rotation_days": {"0": "rotate manually"},
}


def preset(level: str) -> SecurityProfile:
    """Return the untouched preset for one level."""
    if level not in _PRESETS:
        raise SecurityProfileError(f"unknown security level {level!r}; choose one of {list(LEVELS)}")
    return SecurityProfile(level=level, **_PRESETS[level])  # type: ignore[arg-type]


def build_profile(level: str = "standard",
                  overrides: Mapping[str, Any] | None = None) -> SecurityProfile:
    """Start from a level's preset and apply the user's per-feature choices."""
    base = preset(level)
    changes = dict(overrides or {})
    unknown = set(changes) - _SWITCHABLE
    if unknown:
        raise SecurityProfileError(
            f"not switchable features: {sorted(unknown)}. Switchable: {sorted(_SWITCHABLE)}. "
            "Core invariants cannot be turned off.")
    coerced = {name: _coerce(name, value) for name, value in changes.items()}
    really_changed = tuple(sorted(name for name, value in coerced.items()
                                  if value != getattr(base, name)))
    return replace(base, **coerced, overrides=really_changed)


_SWITCHABLE = frozenset({"key_protection", "authority_process", "receipt_ttl_seconds",
                         "budget_charge", "unbound_effects", "ambiguity",
                         "key_rotation_days", "key_backup"})


def _coerce(name: str, value: Any) -> Any:
    # Values may arrive as strings from the command line or a JSON file.
    if name == "receipt_ttl_seconds":
        try:
            return float(value)
        except (TypeError, ValueError) as exc:
            raise SecurityProfileError("receipt_ttl_seconds must be a number of seconds") from exc
    if name == "key_rotation_days":
        try:
            number = int(str(value))
        except ValueError as exc:
            raise SecurityProfileError("key_rotation_days must be a whole number of days") from exc
        return number
    return str(value)


def _rotation_rank(days: int) -> float:
    # More frequent rotation is more protective; 0 (manual) is least protective.
    return 0.0 if days == 0 else 1.0 / days


# ---------------------------------------------------------------------------
# Section: validation - impossible or contradictory combinations are refused
# loudly instead of being silently "fixed"
# ---------------------------------------------------------------------------

def _validate(profile: SecurityProfile) -> None:
    if profile.schema != PROFILE_SCHEMA:
        raise SecurityProfileError("unsupported security profile schema")
    if profile.level not in LEVELS:
        raise SecurityProfileError(f"unknown security level {profile.level!r}")
    for feature, order in _ORDERED_FEATURES.items():
        if getattr(profile, feature) not in order:
            raise SecurityProfileError(f"{feature} must be one of {list(order)}")
    ttl = profile.receipt_ttl_seconds
    if type(ttl) is not float or not 0.0 < ttl <= MAX_RECEIPT_TTL_SECONDS:
        raise SecurityProfileError(
            f"receipt_ttl_seconds must be within (0, {MAX_RECEIPT_TTL_SECONDS:g}]")
    if type(profile.key_rotation_days) is not int or not 0 <= profile.key_rotation_days <= MAX_ROTATION_DAYS:
        raise SecurityProfileError(f"key_rotation_days must be 0 (manual) to {MAX_ROTATION_DAYS}")
    # Non-exportable keys cannot be backed up by design; say so instead of
    # pretending a backup exists.
    if profile.key_protection in {"cng_software", "cng_tpm"} and profile.key_backup != "none":
        raise SecurityProfileError(
            f"{profile.key_protection} keys are non-exportable, so key_backup must be 'none'; "
            "recovery for these keys is rotating to a new key")
    # A separate authority process exists to keep the key away from the caller;
    # an unwrapped key file on disk defeats that purpose.
    if profile.authority_process == "separate_service" and profile.key_protection == "plain_file":
        raise SecurityProfileError(
            "separate_service with plain_file gives no isolation (any program can read the key file); "
            "choose dpapi_user, cng_software, or cng_tpm")
    if not isinstance(profile.overrides, tuple) or any(
            item not in _SWITCHABLE for item in profile.overrides):
        raise SecurityProfileError("overrides must name switchable features only")


# ---------------------------------------------------------------------------
# Section: saving and loading the user's choice
#
# Default location: %LOCALAPPDATA%\Kairo\security_profile.json. When no file
# exists Kairo uses the ``standard`` level; it never writes a file on its own.
# ---------------------------------------------------------------------------

PROFILE_FILE_NAME = "security_profile.json"


def default_profile_path() -> Path:
    local_app_data = os.environ.get("LOCALAPPDATA")
    if not local_app_data:
        raise SecurityProfileError("LOCALAPPDATA is not set; pass an explicit profile path")
    return Path(local_app_data) / "Kairo" / PROFILE_FILE_NAME


def save_profile(profile: SecurityProfile, path: Path | None = None) -> Path:
    """Store the user's level and overrides (not the resolved values) as JSON."""
    target = Path(path) if path is not None else default_profile_path()
    target.parent.mkdir(parents=True, exist_ok=True)
    choice = {"schema": PROFILE_SCHEMA, "level": profile.level,
              "overrides": {name: getattr(profile, name) for name in profile.overrides}}
    temporary = target.with_suffix(".json.tmp")
    temporary.write_text(json.dumps(choice, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    os.replace(temporary, target)
    return target


def load_profile(path: Path | None = None) -> SecurityProfile:
    """Load the user's choice, or return ``standard`` when none was saved."""
    target = Path(path) if path is not None else default_profile_path()
    if not target.exists():
        return preset("standard")
    try:
        choice = json.loads(target.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise SecurityProfileError(f"security profile file is unreadable: {target}") from exc
    if (not isinstance(choice, dict) or choice.get("schema") != PROFILE_SCHEMA
            or set(choice) != {"schema", "level", "overrides"}
            or not isinstance(choice["overrides"], dict)):
        raise SecurityProfileError(f"security profile file has an unsupported format: {target}")
    return build_profile(choice["level"], choice["overrides"])
