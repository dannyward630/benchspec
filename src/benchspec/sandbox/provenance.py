"""Typed runtime-provenance records for arm-aware sandbox/harness metadata.

`RuntimeProvenance` is captured once per arm as execution resolves and uses a
snapshot: the sandbox's static identity (`SandboxProvenance`, including the
backend-native `ImageIdentity`), the task-harness binary version observed
inside the guest, and the resolved `effort`, `provider`, and `routing` the arm
ran with. Records persist beside a sample (`provenance.json`) and
aggregate at session-finish via `aggregate_observed` into the `observed_arms`
shape of `meta.json`/`benchmark.json`. Aggregation never synthesizes an entry
for an arm that has no persisted record, and it raises loudly rather than
silently merging two disagreeing environments.

Every `available`/`unavailable` pair below makes the illegal state — a
successful lookup with no value, or a failed one with no explanation —
unrepresentable: constructing one raises `ValueError` immediately.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass, field
from typing import Literal

Status = Literal["available", "unavailable"]


def _check_available_unavailable(
    *, status: str, value: str | None, error: str | None, label: str
) -> None:
    """Enforce the available/unavailable invariant for one value/status/error triple.

    Args:
        status: Either "available" or "unavailable".
        value: The observed value, required when available, forbidden otherwise.
        error: The explanation, forbidden when available, required otherwise.
        label: Name of the field group, used to make the error message specific.

    Raises:
        ValueError: If status/value/error violate the available/unavailable contract.
    """
    if status == "available":
        if value is None:
            raise ValueError(f"{label}: available status requires a non-null value")
        if error is not None:
            raise ValueError(f"{label}: available status requires a null error")
    elif status == "unavailable":
        if value is not None:
            raise ValueError(f"{label}: unavailable status requires a null value")
        if not error:
            raise ValueError(f"{label}: unavailable status requires a non-empty error")
    else:
        raise ValueError(f"{label}: unknown status `{status}`")


@dataclass(frozen=True)
class ImageIdentity:
    """Backend-native image manifest digest, or why it could not be read."""

    image_digest: str | None
    image_digest_status: Status
    image_digest_error: str | None

    def __post_init__(self) -> None:
        """Enforce the available/unavailable digest contract."""
        _check_available_unavailable(
            status=self.image_digest_status,
            value=self.image_digest,
            error=self.image_digest_error,
            label="ImageIdentity",
        )

    @classmethod
    def available(cls, digest: str) -> ImageIdentity:
        """Build an image identity for a successfully read digest."""
        return cls(image_digest=digest, image_digest_status="available", image_digest_error=None)

    @classmethod
    def unavailable(cls, error: str) -> ImageIdentity:
        """Build an image identity for a failed digest lookup."""
        return cls(image_digest=None, image_digest_status="unavailable", image_digest_error=error)


@dataclass(frozen=True)
class SandboxProvenance:
    """Static identity of the sandbox an arm resolved and used.

    `image_digest`/`image_digest_status`/`image_digest_error` are the fields of an
    `ImageIdentity` flattened onto this record rather than nested, matching the
    `observed_arms[arm].sandbox` artifact shape.
    """

    backend: str
    snapshot: str
    fingerprint: str
    base_image_ref: str
    install_fingerprint: str
    env_script_sha256: str
    image_digest: str | None
    image_digest_status: Status
    image_digest_error: str | None

    def __post_init__(self) -> None:
        """Enforce the available/unavailable digest contract."""
        _check_available_unavailable(
            status=self.image_digest_status,
            value=self.image_digest,
            error=self.image_digest_error,
            label="SandboxProvenance",
        )

    @classmethod
    def from_image_identity(
        cls,
        *,
        backend: str,
        snapshot: str,
        fingerprint: str,
        base_image_ref: str,
        install_fingerprint: str,
        env_script_sha256: str,
        image_identity: ImageIdentity,
    ) -> SandboxProvenance:
        """Build sandbox provenance, flattening a resolved `ImageIdentity` onto it."""
        return cls(
            backend=backend,
            snapshot=snapshot,
            fingerprint=fingerprint,
            base_image_ref=base_image_ref,
            install_fingerprint=install_fingerprint,
            env_script_sha256=env_script_sha256,
            image_digest=image_identity.image_digest,
            image_digest_status=image_identity.image_digest_status,
            image_digest_error=image_identity.image_digest_error,
        )


@dataclass(frozen=True)
class RuntimeProvenance:
    """Observed runtime identity for one arm: its settings, guest harness version, sandbox."""

    arm: str
    effort: str
    provider: str
    routing: dict[str, object] = field(hash=False)
    actual_version: str | None
    actual_version_status: Status
    actual_version_error: str | None
    sandbox: SandboxProvenance

    def __post_init__(self) -> None:
        """Enforce the available/unavailable actual-version contract."""
        _check_available_unavailable(
            status=self.actual_version_status,
            value=self.actual_version,
            error=self.actual_version_error,
            label="RuntimeProvenance",
        )

    def to_observed_dict(self) -> dict:
        """Render this record as one `observed_arms[arm]` value.

        The `*_error` keys are included only when the matching status is
        `unavailable` — the available path never emits an unexplained null
        error key, matching the spec's "explained unavailable" contract
        (a `*_error` string exists precisely when there is something to explain).

        Returns:
            The `observed_arms[arm]` dict as defined by spec lines 57–71.
        """
        observed: dict = {
            "effort": self.effort,
            "provider": self.provider,
            "routing": self.routing,
            "actual_version": self.actual_version,
            "actual_version_status": self.actual_version_status,
        }
        if self.actual_version_status == "unavailable":
            observed["actual_version_error"] = self.actual_version_error

        sandbox: dict = {
            "backend": self.sandbox.backend,
            "snapshot": self.sandbox.snapshot,
            "fingerprint": self.sandbox.fingerprint,
            "base_image_ref": self.sandbox.base_image_ref,
            "install_fingerprint": self.sandbox.install_fingerprint,
            "env_script_sha256": self.sandbox.env_script_sha256,
            "image_digest": self.sandbox.image_digest,
            "image_digest_status": self.sandbox.image_digest_status,
        }
        if self.sandbox.image_digest_status == "unavailable":
            sandbox["image_digest_error"] = self.sandbox.image_digest_error

        observed["sandbox"] = sandbox
        return observed

    def to_disk_dict(self) -> dict:
        """Serialize this record for persistence as `provenance.json`.

        Unlike `to_observed_dict`, every field is always present — including a
        null `*_error` on the available path — so `from_disk_dict` can
        reconstruct the record exactly. This is a storage format, not the
        published artifact shape.

        Returns:
            A JSON-serializable dict carrying every field of this record.
        """
        return {
            "arm": self.arm,
            "effort": self.effort,
            "provider": self.provider,
            "routing": self.routing,
            "actual_version": self.actual_version,
            "actual_version_status": self.actual_version_status,
            "actual_version_error": self.actual_version_error,
            "sandbox": {
                "backend": self.sandbox.backend,
                "snapshot": self.sandbox.snapshot,
                "fingerprint": self.sandbox.fingerprint,
                "base_image_ref": self.sandbox.base_image_ref,
                "install_fingerprint": self.sandbox.install_fingerprint,
                "env_script_sha256": self.sandbox.env_script_sha256,
                "image_digest": self.sandbox.image_digest,
                "image_digest_status": self.sandbox.image_digest_status,
                "image_digest_error": self.sandbox.image_digest_error,
            },
        }

    @classmethod
    def from_disk_dict(cls, data: dict) -> RuntimeProvenance:
        """Reconstruct a runtime-provenance record from its disk representation.

        Args:
            data: A dict previously produced by `to_disk_dict`.

        Returns:
            The equivalent `RuntimeProvenance` record.
        """
        sandbox_data = data["sandbox"]
        sandbox = SandboxProvenance(
            backend=sandbox_data["backend"],
            snapshot=sandbox_data["snapshot"],
            fingerprint=sandbox_data["fingerprint"],
            base_image_ref=sandbox_data["base_image_ref"],
            install_fingerprint=sandbox_data["install_fingerprint"],
            env_script_sha256=sandbox_data["env_script_sha256"],
            image_digest=sandbox_data["image_digest"],
            image_digest_status=sandbox_data["image_digest_status"],
            image_digest_error=sandbox_data["image_digest_error"],
        )
        return cls(
            arm=data["arm"],
            effort=data["effort"],
            provider=data["provider"],
            routing=data["routing"],
            actual_version=data["actual_version"],
            actual_version_status=data["actual_version_status"],
            actual_version_error=data["actual_version_error"],
            sandbox=sandbox,
        )


# The constructor requires unavailable probes to have null values and available
# probes to have non-null values. Status and diagnostic text add no identity.
_PROBE_FIELDS = ("actual_version", "image_digest")
_ARM_CONFLICT_FIELDS = ("effort", "provider", "routing", "actual_version")
_CONFLICT_FIELDS = (
    *_ARM_CONFLICT_FIELDS,
    "snapshot",
    "fingerprint",
    "base_image_ref",
    "install_fingerprint",
    "env_script_sha256",
    "image_digest",
)


def _conflict_field_value(record: RuntimeProvenance, field_name: str) -> object:
    """Read one of the identity fields `aggregate_observed` checks for cross-record conflicts."""
    if field_name in _ARM_CONFLICT_FIELDS:
        return getattr(record, field_name)
    return getattr(record.sandbox, field_name)


def aggregate_observed(records: Iterable[RuntimeProvenance]) -> dict[str, dict]:
    """Group persisted runtime records by arm into the `observed_arms` mapping.

    Keep the sample with the most successful probes, preferring the first
    on ties. Check every known reading, including those from samples that
    did not win. A missing probe says nothing about environment identity.

    Args:
        records: Runtime-provenance records loaded from `provenance.json` files.

    Returns:
        `{arm_name: observed_dict}`, one entry per arm with at least one record.

    Raises:
        ValueError: If two records for the same arm disagree on any identity field.
    """
    by_arm: dict[str, RuntimeProvenance] = {}
    identities: dict[str, dict[str, object]] = {}
    for record in records:
        identity = identities.setdefault(record.arm, {})
        for field_name in _CONFLICT_FIELDS:
            new_value = _conflict_field_value(record, field_name)
            if field_name in _PROBE_FIELDS and new_value is None:
                continue
            existing_value = identity.setdefault(field_name, new_value)
            if existing_value != new_value:
                raise ValueError(
                    f"conflicting runtime provenance for arm `{record.arm}`: "
                    f"`{field_name}` differs ({existing_value!r} vs {new_value!r})"
                )

        existing = by_arm.get(record.arm)
        if existing is None or _probe_count(record) > _probe_count(existing):
            by_arm[record.arm] = record

    return {arm: record.to_observed_dict() for arm, record in by_arm.items()}


def _probe_count(record: RuntimeProvenance) -> int:
    """Count the known probe readings in one sample."""
    return sum(_conflict_field_value(record, field) is not None for field in _PROBE_FIELDS)
