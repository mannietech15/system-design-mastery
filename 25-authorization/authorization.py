"""Authorization: checking "may THIS user do THIS action to THIS object?" on every request.

*Authentication* answers "who are you?" (a login). *Authorization* answers "are you allowed?".
An API that checks only the first lets any logged-in user read anyone's data by changing an ID
in the URL. That bug is called **IDOR** (insecure direct object reference); OWASP calls it
**BOLA** (broken object level authorization) and ranks it the top API security risk of 2023.

Reading order:
    1. User, Document - who is asking, and what they're asking about.
    2. is_allowed     - the whole policy, in one function. Deny by default.
    3. DocumentAPI    - every endpoint loads documents through one checked function, _load.

Terms used below:
    deny by default - nothing is allowed unless a rule says so; a missing rule means "no".
    tenant          - one customer organisation sharing the system with others. Here, an org.
    403 / 404       - HTTP "forbidden" / "not found". Answering 404 for both hides which IDs exist.
"""

from __future__ import annotations

import sys
from dataclasses import dataclass, field
from pathlib import Path

# Document IDs come from chapter 05's code generators, imported rather than copied.
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "05-url-shortener"))
from url_shortener import CodeStrategy  # noqa: E402  (must come after the path change)

ACTIONS = ("read", "edit", "delete", "share")


@dataclass(frozen=True)
class User:
    id: str
    org: str
    is_admin: bool = False  # an admin of their own org, never of anyone else's


@dataclass
class Document:
    id: str
    org: str
    owner: str
    title: str
    readers: set[str] = field(default_factory=set)  # users the owner shared it with


def is_allowed(user: User, action: str, doc: Document) -> bool:
    """The policy. Every True below is one rule; falling off the end means "no"."""
    if action not in ACTIONS:
        # An unknown action is a bug in the caller. Raise, so it can't quietly become a yes.
        raise ValueError(f"unknown action {action!r}; expected one of {ACTIONS}")
    if user.org != doc.org:
        return False  # tenant isolation comes first: no rule below may cross orgs
    if user.id == doc.owner:
        return True  # owners may do everything to their own documents
    if action == "read" and user.id in doc.readers:
        return True
    if action in ("read", "delete") and user.is_admin:
        return True  # admins can read and remove anything in their org, but not edit it
    return False  # deny by default


class NotFound(LookupError):
    """HTTP 404. Used for a missing document AND, by default, for one you may not touch."""


class Forbidden(PermissionError):
    """HTTP 403. Only raised when the API is told it may reveal that a document exists."""


class DocumentAPI:
    """An in-memory document service. `check=False` is the bug: it trusts any logged-in user."""

    def __init__(self, ids: CodeStrategy, check: bool = True, hide_existence: bool = True) -> None:
        self._ids = ids
        self.check = check
        self.hide_existence = hide_existence
        self._docs: dict[str, Document] = {}  # stands in for the database: id -> document

    def _load(self, user: User, action: str, doc_id: str) -> Document:
        # The ONE way endpoints reach a document. Putting the check here, instead of in each
        # endpoint, means a new endpoint can't forget it: it would have to bypass _load.
        doc = self._docs.get(doc_id)
        if doc is None:
            raise NotFound(f"no document {doc_id!r}")
        if self.check and not is_allowed(user, action, doc):
            if self.hide_existence and not is_allowed(user, "read", doc):
                # Same exception and same message as a missing ID, so a scan learns nothing.
                raise NotFound(f"no document {doc_id!r}")
            raise Forbidden(f"{user.id} may not {action} {doc_id!r}")
        return doc

    def create(self, user: User, title: str) -> str:
        doc_id = self._ids.next_code(self._docs)  # it only needs the taken IDs
        self._docs[doc_id] = Document(doc_id, user.org, user.id, title)
        return doc_id

    def read(self, user: User, doc_id: str) -> str:
        return self._load(user, "read", doc_id).title

    def edit(self, user: User, doc_id: str, title: str) -> None:
        self._load(user, "edit", doc_id).title = title

    def delete(self, user: User, doc_id: str) -> None:
        self._load(user, "delete", doc_id)
        del self._docs[doc_id]

    def share(self, user: User, doc_id: str, reader: User) -> None:
        doc = self._load(user, "share", doc_id)
        if self.check and reader.org != doc.org:
            # Checking the actor isn't enough: the TARGET of a share must be checked too, or
            # an owner could hand their company's document to someone outside it.
            raise ValueError(f"can't share {doc_id!r} outside org {doc.org!r}")
        doc.readers.add(reader.id)

    def list_readable(self, user: User) -> list[str]:
        """IDs the user may read. Filter by the SAME policy: a list endpoint is an endpoint."""
        # SIMPLIFICATION: scans every document. A real database filters in the query
        # (WHERE org = ? AND (owner = ? OR ...)), which must encode the same rules.
        return [doc_id for doc_id, doc in self._docs.items()
                if not self.check or is_allowed(user, "read", doc)]

    def __len__(self) -> int:
        return len(self._docs)
