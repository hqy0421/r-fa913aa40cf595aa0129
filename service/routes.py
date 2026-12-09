from __future__ import annotations

from dataclasses import dataclass, field
from urllib.parse import parse_qs, urlsplit

from intake.fields import DocumentError, canonical, identifier
from ledger.database import NotSealed, StoreConflict
from release.archive import ArchiveError
from release.planning import PlanRejected


@dataclass
class Response:
    status: int
    media: str
    body: bytes
    headers: dict = field(default_factory=dict)

    @classmethod
    def json(cls, value, status=200):
        return cls(status, "application/json; charset=utf-8", canonical(value))

    @classmethod
    def problem(cls, status, code, detail, **extras):
        return cls.json({"error": code, "detail": detail, **extras}, status)


class Query:
    def __init__(self, url):
        parts = urlsplit(url)
        self.path = parts.path
        self.params = parse_qs(parts.query, keep_blank_values=True)

    def get(self, key, required=True):
        values = self.params.get(key, [])
        if not values and not required:
            return None
        if len(values) != 1 or not values[0]:
            raise DocumentError(key, "expected one query value")
        return values[0]

    def name(self, key):
        return identifier(self.get(key), key)

    def edition(self, key):
        value = self.get(key)
        if not value.isascii() or not value.isdecimal() or len(value) > 16:
            raise DocumentError(key, "edition number required")
        number = int(value)
        if number < 1:
            raise DocumentError(key, "edition numbers start at one")
        return number


class Router:
    def __init__(self, desk):
        self.desk = desk

    def dispatch(self, method, url, payload=None):
        try:
            query = Query(url)
            if method == "GET":
                return self.read(query)
            if method == "POST":
                return self.write(query, payload)
            return Response.problem(405, "method", "unsupported method")
        except DocumentError as error:
            return Response.problem(400, "document", error.detail, location=error.location)
        except NotSealed as error:
            return Response.problem(404, "edition", str(error))
        except StoreConflict as error:
            return Response.problem(409, "conflict", str(error), revision=error.actual)
        except PlanRejected as error:
            extras = {"plan": error.plan.record()}
            review = getattr(error, "review", None)
            if review is not None:
                extras["review"] = review.record()
                extras["decision"] = review.decision_record()
                extras["candidates"] = [verdict.record() for verdict in review.verdicts]
            code = getattr(error, "problem_code", "release-blocked")
            return Response.problem(422, code, str(error), **extras)
        except ArchiveError as error:
            return Response.problem(409, "archive", str(error))

    def read(self, query):
        path = query.path
        desk = self.desk
        if path == "/api/library":
            return Response.json(desk.library())
        if path == "/api/build":
            return Response.json(desk.inspect(query.name("build")))
        if path == "/api/trace":
            return Response.json(desk.trace(query.name("build"), query.name("entry")))
        if path == "/api/chunk":
            return Response.json(desk.chunk(query.name("build"), query.name("chunk")))
        if path == "/api/source":
            return Response.json(desk.source(query.name("build"), query.get("source")))
        if path in ("/api/basket", "/api/candidates"):
            return Response.json(desk.current(query.name("release")))
        if path == "/api/history":
            return Response.json(desk.history(query.name("release")))
        if path == "/api/audit":
            return Response.json(desk.audit_edition(query.name("release"), query.edition("edition")))
        if path == "/api/footprint":
            return Response.json(desk.footprint(query.name("release"), query.edition("edition")))
        if path == "/api/reconcile":
            return Response.json(desk.reconcile(query.name("release"), query.edition("edition")))
        if path == "/api/usage":
            data = desk.source_usage(
                query.name("release"),
                query.get("source"),
                query.get("revision", required=False),
            )
            return Response.json(data)
        if path == "/api/compare":
            data = desk.compare(
                query.name("release"),
                query.edition("before"),
                query.edition("after"),
            )
            return Response.json(data)
        if path in ("/api/receipt", "/api/package"):
            release = query.name("release")
            edition = query.edition("edition")
            desk.contracts.get(release)
            if path == "/api/receipt":
                return Response.json(desk.editions.receipt(release, edition))
            package = desk.editions.deliver(release, edition)
            return Response(
                200,
                "application/zip",
                package.data,
                {
                    "Content-Disposition": f'attachment; filename="{release}-{edition}.zip"',
                    "ETag": f'"{package.checksum}"',
                },
            )
        return Response.problem(404, "route", "unknown operation")

    def write(self, query, payload):
        if not isinstance(payload, dict):
            raise DocumentError("body", "JSON object required")
        if query.path in ("/api/basket", "/api/candidates"):
            data = self.desk.selection(query.name("release"), payload)
            return Response.json(data)
        if query.path in ("/api/seal", "/api/candidate-seal"):
            data = self.desk.seal(query.name("release"), payload)
            return Response.json(data)
        return Response.problem(404, "route", "unknown operation")
