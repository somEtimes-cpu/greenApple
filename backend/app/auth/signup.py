"""Operator-managed admission, separate from identity and ledger authorization."""

import os
import re
from dataclasses import dataclass, field
from typing import Literal, Self

from app.auth.identity import ExternalIdentity

_EMAIL = re.compile(
    r"[A-Za-z0-9!#$%&'+/=?^_`{|}~-]+(?:\.[A-Za-z0-9!#$%&'+/=?^_`{|}~-]+)*"
    r"@(?:[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?\.)+"
    r"[A-Za-z]{2,63}"
)


@dataclass(frozen=True)
class SignupSettings:
    policy: Literal["invite_only", "public"] = "invite_only"
    emails: frozenset[str] = field(default=frozenset(), repr=False)
    subjects: frozenset[str] = field(default=frozenset(), repr=False)

    @classmethod
    def from_environment(cls) -> Self:
        policy = os.environ.get("SIGNUP_POLICY", "invite_only")
        if policy not in {"invite_only", "public"}:
            raise ValueError("Invalid signup configuration")
        raw = os.environ.get("SIGNUP_ALLOWLIST", "")
        emails: set[str] = set()
        subjects: set[str] = set()
        for entry in raw.split(",") if raw else []:
            entry = entry.strip()
            if entry[:4].lower() == "sub:":
                subject = entry[4:]
                if not 1 <= len(subject) <= 255 or any(
                    not 33 <= ord(char) <= 126 for char in subject
                ):
                    raise ValueError("Invalid signup configuration")
                subjects.add(subject)
            elif (
                len(entry) <= 254
                and _EMAIL.fullmatch(entry)
                and len(entry.split("@", 1)[0]) <= 64
            ):
                emails.add(entry.lower())
            else:
                raise ValueError("Invalid signup configuration")
        return cls(
            policy="public" if policy == "public" else "invite_only",
            emails=frozenset(emails),
            subjects=frozenset(subjects),
        )

    def allows(self, identity: ExternalIdentity) -> bool:
        return (
            self.policy == "public"
            or identity.subject in self.subjects
            or (
                identity.email_verified
                and identity.email is not None
                and identity.email.isascii()
                and identity.email.lower() in self.emails
            )
        )
