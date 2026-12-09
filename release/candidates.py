"""Two independent candidates for one publication slot.

The merge basket may carry a *candidate submission*: exactly two self-owned
builds of the same map entry for one release (ordered as primary then
backup).  The two candidates are alternatives, never inputs to one merged
plan:

* every candidate is planned and judged on its own closure of entry
  dependencies and evidence;
* when exactly one candidate is clear, the sealed package is assembled
  entirely from that candidate;
* when both are clear but ship different content or cite different
  sources, the release person must name one explicitly;
* when neither is clear (for example because each is missing a different
  entry dependency), no package is assembled and the two candidates are
  never stitched together.

The flat ``selection`` path in :mod:`release.planning` (multiple entries
collected into one union plan) is unchanged; this module only handles the
alternative-pair workflow.
"""
from __future__ import annotations

from dataclasses import dataclass

from intake.fields import DocumentError, canonical
from release.contracts import Contract, Pick
from release.planning import Plan, Planner, PlanRejected

PRIMARY = "primary"
BACKUP = "backup"
ROLES = (PRIMARY, BACKUP)

#: Exactly one candidate passed; the review names the sealable candidate.
STATUS_ONE_READY = "one-ready"
#: Both candidates passed, but content or sources diverge; a human choice is required.
STATUS_CHOICE_REQUIRED = "choice-required"
#: Both candidates passed and their package content/provenance is identical.
STATUS_EQUIVALENT = "equivalent"
#: Neither candidate can be sealed on its own.
STATUS_NONE_READY = "none-ready"

ROLE_LABELS = {
    PRIMARY: "主候选",
    BACKUP: "备选候选",
    "主": PRIMARY,
    "备": BACKUP,
    "主候选": PRIMARY,
    "备选": BACKUP,
    "备选候选": BACKUP,
}


def read_candidate_picks(value, location: str = "candidates") -> tuple[Pick, ...]:
    """Parse a two-candidate submission payload.

    Each row is either a plain ``{build, entry}`` pick or a candidate
    record carrying an optional nested ``pick`` object.  Submission order
    is preserved: index 0 is the primary candidate and index 1 the backup.
    """
    if not isinstance(value, list):
        raise DocumentError(location, "candidates must be a list of two picks")
    if len(value) != 2:
        raise DocumentError(location, "submit exactly two candidates")
    picks: list[Pick] = []
    for index, row in enumerate(value):
        row_location = f"{location}[{index}]"
        if not isinstance(row, dict):
            raise DocumentError(row_location, "candidate object required")
        nested = row.get("pick")
        if isinstance(nested, dict):
            pick = Pick.read(nested, f"{row_location}.pick")
        else:
            pick = Pick.read(row, row_location)
        picks.append(pick)
    if picks[0].key == picks[1].key:
        raise DocumentError(location, "the two candidates must be distinct entries")
    return tuple(picks)


@dataclass(frozen=True, order=True)
class Candidate:
    """One submitted alternative, in submission order."""

    index: int
    pick: Pick
    role: str = PRIMARY

    @property
    def id(self) -> str:
        return self.role

    @property
    def candidate_id(self) -> str:
        return f"candidate-{self.index}"

    @property
    def key(self) -> str:
        return self.pick.key

    @classmethod
    def from_pick(cls, index: int, pick: Pick, role: str | None = None) -> "Candidate":
        return cls(index=index, pick=pick, role=role or (PRIMARY if index == 0 else BACKUP))

    @classmethod
    def read(cls, value, location: str, index: int) -> "Candidate":
        row = value if isinstance(value, dict) else {}
        role = row.get("role") or row.get("id") or (PRIMARY if index == 0 else BACKUP)
        role = ROLE_LABELS.get(str(role), str(role))
        if role not in ROLES:
            role = PRIMARY if index == 0 else BACKUP
        nested = row.get("pick")
        pick = Pick.read(nested if isinstance(nested, dict) else row, location)
        return cls.from_pick(index, pick, role)

    def record(self) -> dict:
        return {
            "id": self.role,
            "candidateId": self.candidate_id,
            "role": self.role,
            "roleLabel": ROLE_LABELS.get(self.role, self.role),
            "index": self.index,
            "build": self.pick.build,
            "entry": self.pick.entry,
            "key": self.pick.key,
            "pick": self.pick.record(),
        }


@dataclass
class CandidateVerdict:
    candidate: Candidate
    plan: Plan

    @property
    def ready(self) -> bool:
        return not self.plan.findings

    @property
    def id(self) -> str:
        return self.candidate.id

    def record(self) -> dict:
        record = self.candidate.record()
        record.update({
            "ready": self.ready,
            "findings": [finding.record() for finding in sorted(self.plan.findings)],
            "plan": self.plan.record(),
        })
        return record


def package_signature(plan: Plan) -> dict:
    """Content + provenance fingerprint of a single-candidate plan.

    Two candidates are considered consistent when they ship the same
    output paths with identical bytes/digests and cite the same source
    revisions, owners and modules.  Build identity and plan stamps are
    intentionally excluded: two independent builds may be rebuilt from the
    same evidence and produce an interchangeable package.
    """
    return {
        path: {
            "sha256": member.checksum,
            "bytes": member.size,
            "credits": sorted(
                (
                    credit.module,
                    credit.path,
                    credit.revision,
                    credit.owner,
                    credit.release,
                )
                for credit in member.credits
            ),
        }
        for path, member in sorted(plan.members.items())
    }


def same_package_content(left: Plan, right: Plan) -> bool:
    return canonical(package_signature(left)) == canonical(package_signature(right))


class CandidateError(ValueError):
    """Base class for candidate-pair decision failures."""

    problem_code = "candidate-blocked"

    def __init__(self, message: str, review: "CandidateReview | None" = None):
        self.review = review
        super().__init__(message)


class CandidateChoiceRequired(PlanRejected, CandidateError):
    """Both candidates are clear but diverge; the publisher must choose."""

    problem_code = STATUS_CHOICE_REQUIRED

    def __init__(self, review: "CandidateReview"):
        self.review = review
        self.reason = review.reason
        # PlanRejected contract: Router and callers expect ``.plan``.  The
        # primary verdict's plan is a valid (clear) representative.
        self.plan = review.verdicts[0].plan
        ValueError.__init__(self, review.reason)


class CandidateSetRejected(PlanRejected):
    """No candidate in the pair can be sealed; merging is forbidden."""

    problem_code = STATUS_NONE_READY

    def __init__(self, review: "CandidateReview"):
        self.review = review
        self.reason = review.reason
        representative = next(
            (verdict.plan for verdict in review.verdicts if verdict.plan.findings),
            review.verdicts[0].plan,
        )
        super().__init__(representative)


# Aliases for callers/tests that name the gate differently.
ChoiceRequired = CandidateChoiceRequired
AmbiguousCandidates = CandidateChoiceRequired
CandidateDecisionRequired = CandidateChoiceRequired
CandidatesRejected = CandidateSetRejected
CandidatePairRejected = CandidateSetRejected


@dataclass
class CandidateReview:
    contract: Contract
    candidates: tuple[Candidate, ...]
    verdicts: tuple[CandidateVerdict, ...]
    status: str
    choice: str | None
    requires_choice: bool
    consistent: bool | None
    reason: str

    def verdict(self, selector) -> CandidateVerdict:
        return self.match_selector(selector)

    def chosen_verdict(self) -> CandidateVerdict | None:
        if self.choice is None:
            return None
        return self.match_selector(self.choice)

    def match_selector(self, selector) -> CandidateVerdict:
        """Resolve a client choice to one verdict.

        Accepts a zero/one index (int or decimal string), the role ids
        ``primary``/``backup`` (and Chinese labels), ``candidate-0`` style
        ids, a ``build:entry`` key, or a ``{build, entry}`` object.
        """
        if selector is None:
            raise DocumentError("choice", "candidate choice required")
        if isinstance(selector, Candidate):
            selector = selector.index
        if isinstance(selector, CandidateVerdict):
            selector = selector.candidate.index
        if isinstance(selector, int) and not isinstance(selector, bool):
            index = selector
            if 0 <= index < len(self.verdicts):
                return self.verdicts[index]
            raise DocumentError("choice", f"unknown candidate index {index}")
        if isinstance(selector, dict):
            pick = Pick.read(selector, "choice")
            for verdict in self.verdicts:
                if verdict.candidate.pick.key == pick.key:
                    return verdict
            raise DocumentError("choice", f"unknown candidate {pick.key}")
        text = str(selector).strip()
        if not text:
            raise DocumentError("choice", "candidate choice required")
        if text.isdecimal():
            index = int(text)
            if 0 <= index < len(self.verdicts):
                return self.verdicts[index]
        mapped = ROLE_LABELS.get(text)
        if mapped in ROLES:
            for verdict in self.verdicts:
                if verdict.candidate.role == mapped:
                    return verdict
        for verdict in self.verdicts:
            if text in (verdict.id, verdict.candidate.candidate_id, verdict.candidate.key):
                return verdict
        if ":" in text:
            build, entry = text.split(":", 1)
            for verdict in self.verdicts:
                if verdict.candidate.pick.build == build and verdict.candidate.pick.entry == entry:
                    return verdict
        raise DocumentError("choice", f"unknown candidate choice {text!r}")

    def resolve(self, selector=None, approved_stamp: str | None = None) -> CandidateVerdict:
        """Return the candidate that must back the seal.

        An explicit ``selector`` always wins.  Without one the resolution
        rules decide automatically only when the pair has a unique
        sealable answer (exactly one clear candidate, or an equivalent
        pair).  When both candidates are clear and divergent the publisher
        must name one; when none is clear the pair is rejected.

        ``approved_stamp`` is accepted for symmetry with the seal payload
        but does not select a candidate: the stamp is verified against the
        resolved plan afterwards so a preview fingerprint can never act as
        an implicit human choice.
        """
        if selector is not None and selector != "":
            return self.match_selector(selector)
        if self.status == STATUS_ONE_READY:
            return next(verdict for verdict in self.verdicts if verdict.ready)
        if self.status == STATUS_EQUIVALENT:
            return self.verdicts[0]
        if self.status == STATUS_CHOICE_REQUIRED:
            raise CandidateChoiceRequired(self)
        raise CandidateSetRejected(self)

    def decision_record(self) -> dict:
        chosen = self.chosen_verdict()
        return {
            "status": self.status,
            "ready": self.status in (STATUS_ONE_READY, STATUS_EQUIVALENT),
            "requiresChoice": self.requires_choice,
            "consistent": self.consistent,
            "choice": self.choice,
            "reason": self.reason,
            "selected": chosen.candidate.record() if chosen else None,
            "candidateIds": [candidate.id for candidate in self.candidates],
        }

    def record(self) -> dict:
        return {
            "status": self.status,
            "decision": self.decision_record(),
            "candidates": [verdict.record() for verdict in self.verdicts],
            "reason": self.reason,
        }


def evaluate_candidates(
    contract: Contract,
    bundles: dict,
    picks: tuple[Pick, ...] | list[Pick],
) -> CandidateReview:
    """Plan each candidate independently and apply the resolution rules."""
    candidates = tuple(
        Candidate.from_pick(index, pick) for index, pick in enumerate(picks)
    )
    planner = Planner(contract, bundles)
    verdicts = tuple(
        CandidateVerdict(candidate, planner.evaluate([candidate.pick]))
        for candidate in candidates
    )
    ready = [verdict for verdict in verdicts if verdict.ready]
    if len(ready) == 0:
        review = CandidateReview(
            contract=contract,
            candidates=candidates,
            verdicts=verdicts,
            status=STATUS_NONE_READY,
            choice=None,
            requires_choice=False,
            consistent=None,
            reason="两份候选各自存在阻断证据或缺失依赖，不能拼成可发布的一份",
        )
    elif len(ready) == 1:
        chosen = ready[0]
        review = CandidateReview(
            contract=contract,
            candidates=candidates,
            verdicts=verdicts,
            status=STATUS_ONE_READY,
            choice=chosen.candidate.role,
            requires_choice=False,
            consistent=None,
            reason=(
                f"仅{ROLE_LABELS[chosen.candidate.role]}（{chosen.candidate.key}）"
                "证据齐全且能独立封包；封包完全来自这一份候选"
            ),
        )
    elif same_package_content(verdicts[0].plan, verdicts[1].plan):
        review = CandidateReview(
            contract=contract,
            candidates=candidates,
            verdicts=verdicts,
            status=STATUS_EQUIVALENT,
            choice=PRIMARY,
            requires_choice=False,
            consistent=True,
            reason="两份候选均独立通过，且包体内容与来源一致，默认采用主候选",
        )
    else:
        review = CandidateReview(
            contract=contract,
            candidates=candidates,
            verdicts=verdicts,
            status=STATUS_CHOICE_REQUIRED,
            choice=None,
            requires_choice=True,
            consistent=False,
            reason="两份候选均独立通过，但内容或来源不一致，必须由发布人明确择定一份",
        )
    return review
