from __future__ import annotations

from dataclasses import dataclass
from io import BytesIO
from zipfile import ZIP_STORED, BadZipFile, ZipFile, ZipInfo

from intake.fields import DocumentError, canonical, decode_document, sha256
from release.planning import Plan


RECEIPT = "origin.json"


class ArchiveError(ValueError):
    pass


def write_member(archive: ZipFile, path: str, data: bytes):
    info = ZipInfo(path, date_time=(1980, 1, 1, 0, 0, 0))
    info.compress_type = ZIP_STORED
    info.create_system = 3
    info.external_attr = 0o100644 << 16
    archive.writestr(info, data)


@dataclass(frozen=True)
class Package:
    data: bytes
    checksum: str
    receipt: dict

    @classmethod
    def assemble(cls, plan: Plan, bundles):
        plan.require_clear()
        receipt = plan.content()
        stream = BytesIO()
        with ZipFile(stream, mode="w") as archive:
            write_member(archive, RECEIPT, canonical(receipt))
            for path, member in sorted(plan.members.items()):
                bundle = bundles[member.build]
                chunk = bundle.manifest.chunks[member.chunk]
                body = bundle.payloads[chunk.file]
                if len(body) != member.size or sha256(body) != member.checksum:
                    raise ArchiveError(f"{path}: output changed during assembly")
                write_member(archive, "output/" + path, body)
        data = stream.getvalue()
        package = cls(data, sha256(data), receipt)
        package.verify()
        return package

    def verify(self):
        if sha256(self.data) != self.checksum:
            raise ArchiveError("stored package digest mismatch")
        try:
            with ZipFile(BytesIO(self.data)) as archive:
                receipt = decode_document(archive.read(RECEIPT), RECEIPT)
                if receipt != self.receipt:
                    raise ArchiveError("stored receipt mismatch")
                seen = {RECEIPT}
                size = 0
                for member in receipt["members"]:
                    key = "output/" + member["path"]
                    if key in seen:
                        raise ArchiveError("duplicate output path")
                    seen.add(key)
                    body = archive.read(key)
                    if len(body) != member["bytes"] or sha256(body) != member["sha256"]:
                        raise ArchiveError(f"{key}: stored output does not match receipt")
                    size += len(body)
                if size != receipt["bytes"]:
                    raise ArchiveError("stored size does not match members")
                if sorted(seen) != sorted(archive.namelist()):
                    raise ArchiveError("unexpected package members")
        except (KeyError, BadZipFile, DocumentError) as error:
            raise ArchiveError("unreadable stored package") from error
