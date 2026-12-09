from __future__ import annotations

from dataclasses import dataclass, field

from intake.catalog import Bundle
from intake.fields import canonical, sha256
from lineage.origin import Credit, Finding, trace_entry
from release.contracts import Contract, Pick


@dataclass
class Member:
    build: str
    chunk: str
    path: str
    size: int
    checksum: str
    credits: tuple[Credit, ...]
    picks: set[Pick] = field(default_factory=set)

    def record(self):
        return {
            "build": self.build,
            "chunk": self.chunk,
            "path": self.path,
            "bytes": self.size,
            "sha256": self.checksum,
            "credits": [credit.record() for credit in self.credits],
            "roots": [pick.record() for pick in sorted(self.picks)],
        }


@dataclass
class Plan:
    contract: Contract
    picks: tuple[Pick, ...]
    stamps: dict[str, str]
    members: dict[str, Member] = field(default_factory=dict)
    findings: set[Finding] = field(default_factory=set)

    @property
    def size(self):
        return sum(member.size for member in self.members.values())

    def require_clear(self):
        if self.findings:
            raise PlanRejected(self)

    def content(self):
        return {
            "format": "origin/package@1",
            "release": self.contract.release,
            "contract": self.contract.stamp,
            "builds": self.stamps,
            "selection": [pick.record() for pick in self.picks],
            "members": [
                self.members[path].record()
                for path in sorted(self.members)
            ],
            "bytes": self.size,
        }

    @property
    def stamp(self):
        value = {
            "content": self.content(),
            "findings": [finding.record() for finding in sorted(self.findings)],
        }
        return sha256(canonical(value))

    def record(self):
        return {
            **self.content(),
            "stamp": self.stamp,
            "ready": not self.findings,
            "capacity": self.contract.capacity,
            "remaining": self.contract.capacity - self.size,
            "findings": [finding.record() for finding in sorted(self.findings)],
        }


class PlanRejected(ValueError):
    def __init__(self, plan: Plan):
        self.plan = plan
        super().__init__("selection does not meet release contract")


class Planner:
    def __init__(self, contract: Contract, bundles: dict[str, Bundle]):
        self.contract = contract
        self.bundles = bundles

    def collect(self, plan: Plan, pick: Pick):
        bundle = self.bundles[pick.build]
        manifest = bundle.manifest
        if manifest.release != self.contract.release:
            plan.findings.add(Finding("build-release", pick.build, manifest.release))
        if pick.entry not in manifest.entries:
            plan.findings.add(Finding("unknown-entry", pick.build, pick.entry))
            return
        trace = trace_entry(bundle, pick.entry)
        plan.findings.update(trace.problems)
        for key, attribution in trace.chunks.items():
            chunk = manifest.chunks[key]
            for credit in attribution.credits:
                plan.findings.update(self.contract.check_credit(credit))
            member = plan.members.get(chunk.file)
            if member is None:
                member = Member(
                    build=pick.build,
                    chunk=key,
                    path=chunk.file,
                    size=chunk.size,
                    checksum=chunk.checksum,
                    credits=tuple(sorted(attribution.credits)),
                )
                plan.members[chunk.file] = member
            elif (member.build, member.chunk) != (pick.build, key):
                previous = f"{member.build}:{member.chunk}"
                current = f"{pick.build}:{key}"
                plan.findings.add(Finding("output-collision", chunk.file, f"{previous} / {current}"))
                continue
            member.picks.add(pick)

    def evaluate(self, picks) -> Plan:
        selected = tuple(sorted(set(picks)))
        stamps = {pick.build: self.bundles[pick.build].stamp for pick in selected}
        plan = Plan(self.contract, selected, stamps)
        if not selected:
            plan.findings.add(Finding("empty-selection", self.contract.release, "select an entry"))
        for pick in selected:
            self.collect(plan, pick)
        if plan.size > self.contract.capacity:
            plan.findings.add(Finding("capacity", self.contract.release, str(plan.size)))
        return plan
