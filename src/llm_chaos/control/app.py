"""The FCP v0 HTTP app: routes, bearer auth and RFC 7807 problems around an :class:`FcpService`.

Injectors build it with :func:`create_fcp_app` and serve it with uvicorn on ``127.0.0.1``
(docs/03, "Ports"). ``/v1/healthz`` and ``/metrics`` need no token, so liveness probes and
Prometheus can reach them; every other route does.
"""

from __future__ import annotations

import asyncio
import contextlib
import hmac
import logging
from collections.abc import AsyncIterator, Sequence
from typing import Annotated

from fastapi import Body, Depends, FastAPI, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse

from llm_chaos.control.dispatch import Dispatcher
from llm_chaos.control.schemas import (
    PROBLEM_CONTENT_TYPE,
    Capabilities,
    FaultRecord,
    Health,
    InjectRequest,
    LeaseRenewal,
    PanicResult,
    Problem,
)
from llm_chaos.control.service import FaultClass, FcpServerConfig, FcpService
from llm_chaos.errors import (
    FaultConflictError,
    FaultNotFoundError,
    FaultRejectedError,
    InjectionFailedError,
    UnknownFaultTypeError,
)
from llm_chaos.observability.metrics import FaultMetrics
from llm_chaos.safety import (
    AuditLog,
    Clock,
    GuardRefusedError,
    LabGuard,
    RecoveryFailedError,
    RecoveryReason,
)

__all__ = ["create_fcp_app"]

logger = logging.getLogger(__name__)

_PROBLEM_BASE = "https://llmchaos.dev/problems/"

# Exception type -> (status, problem slug, title). Order matters: the first match wins.
_PROBLEMS: list[tuple[type[Exception], int, str, str]] = [
    (RequestValidationError, 400, "invalid-request", "The request body is invalid"),
    (FaultRejectedError, 400, "fault-rejected", "The fault was rejected"),
    (GuardRefusedError, 403, "guard-refused", "The lab guard refused the injection"),
    (FaultNotFoundError, 404, "fault-not-found", "Unknown fault id"),
    (FaultConflictError, 409, "fault-conflict", "The request conflicts with the fault's state"),
    (UnknownFaultTypeError, 422, "unsupported-fault-type", "Fault type not supported here"),
    (InjectionFailedError, 500, "injection-failed", "Injection failed; recovery was attempted"),
    (RecoveryFailedError, 500, "recovery-failed", "Recovery failed; it will be retried"),
]


class _AuthError(Exception):
    pass


def problem_response(
    status: int, slug: str, title: str, detail: str | None, instance: str
) -> JSONResponse:
    """Build an ``application/problem+json`` response."""
    body = Problem(
        type=_PROBLEM_BASE + slug, title=title, status=status, detail=detail, instance=instance
    )
    headers = {"WWW-Authenticate": "Bearer"} if status == 401 else None
    return JSONResponse(
        body.model_dump(mode="json", exclude_none=True),
        status_code=status,
        media_type=PROBLEM_CONTENT_TYPE,
        headers=headers,
    )


def create_fcp_app(
    config: FcpServerConfig,
    executors: Sequence[FaultClass],
    *,
    guard: LabGuard | None = None,
    clock: Clock | None = None,
    dispatcher: Dispatcher | None = None,
    audit: AuditLog | None = None,
    metrics: FaultMetrics | None = None,
    runtime: object = None,
) -> FastAPI:
    """Build the FCP app of one injector.

    The arguments are those of :class:`FcpService`; the service is ``app.state.fcp``. While the
    app runs (its lifespan), the dead-man loop reaps expired leases. On shutdown every fault
    still leased is recovered (reason ``panic``), so stopping an injector never leaves a fault.
    """
    service = FcpService(
        config,
        executors,
        guard=guard,
        clock=clock,
        dispatcher=dispatcher,
        audit=audit,
        metrics=metrics,
        runtime=runtime,
    )

    @contextlib.asynccontextmanager
    async def lifespan(_: FastAPI) -> AsyncIterator[None]:
        stop = asyncio.Event()
        reaper = asyncio.create_task(service.run(stop), name="fcp-lease-reaper")
        try:
            yield
        finally:
            stop.set()
            reaper.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await reaper
            outcomes = await service.leases.recover_all(RecoveryReason.PANIC)
            if outcomes:
                logger.warning(
                    "recovered faults on shutdown",
                    extra={"faults": [o.fault_id for o in outcomes if o.ok]},
                )

    app = FastAPI(
        title=f"LLM-Chaos FCP ({config.injector})",
        version=config.version,
        lifespan=lifespan,
        docs_url=None,
        redoc_url=None,
    )
    app.state.fcp = service
    _install_error_handlers(app)

    async def require_token(request: Request) -> None:  # async: no threadpool hop
        header = request.headers.get("authorization", "")
        scheme, _, token = header.partition(" ")
        expected = config.token.encode()
        if scheme.lower() != "bearer" or not hmac.compare_digest(token.strip().encode(), expected):
            raise _AuthError

    auth = [Depends(require_token)]

    @app.get("/v1/healthz")
    async def healthz() -> Health:
        return service.health()

    @app.get("/v1/capabilities", dependencies=auth)
    async def capabilities() -> Capabilities:
        return service.capabilities()

    @app.post("/v1/faults", dependencies=auth, status_code=201)
    async def inject(body: InjectRequest, response: Response) -> FaultRecord:
        record, created = await service.inject(body)
        if not created:
            response.status_code = 200
        return record

    @app.get("/v1/faults", dependencies=auth)
    async def list_faults() -> list[FaultRecord]:
        return service.list_faults()

    # Fault ids contain '/', hence the path converter. The lease route comes first so that
    # ".../lease" is never read as part of an id (ids may not end with "/lease").
    @app.post("/v1/faults/{fault_id:path}/lease", dependencies=auth)
    async def renew(
        fault_id: str, body: Annotated[LeaseRenewal | None, Body()] = None
    ) -> FaultRecord:
        return await service.renew(fault_id, None if body is None else body.ttl)

    @app.get("/v1/faults/{fault_id:path}", dependencies=auth)
    async def get_fault(fault_id: str) -> FaultRecord:
        return service.get_fault(fault_id)

    @app.delete("/v1/faults/{fault_id:path}", dependencies=auth)
    async def recover(fault_id: str) -> FaultRecord:
        return await service.recover(fault_id)

    @app.post("/v1/panic", dependencies=auth)
    async def panic() -> PanicResult:
        return await service.panic()

    @app.get("/metrics")
    async def metrics_endpoint() -> Response:
        body, content_type = service.metrics.render()
        return Response(body, media_type=content_type)

    return app


def _install_error_handlers(app: FastAPI) -> None:
    async def auth_error(request: Request, exc: Exception) -> JSONResponse:
        detail = "send Authorization: Bearer $LLMCHAOS_FCP_TOKEN"
        return problem_response(
            401, "unauthorized", "Missing or bad token", detail, request.url.path
        )

    async def mapped(request: Request, exc: Exception) -> JSONResponse:
        for kind, status, slug, title in _PROBLEMS:
            if isinstance(exc, kind):
                return problem_response(status, slug, title, _detail(exc), request.url.path)
        raise exc  # pragma: no cover - only registered for the types above

    app.add_exception_handler(_AuthError, auth_error)
    for kind, *_ in _PROBLEMS:
        app.add_exception_handler(kind, mapped)


def _detail(exc: Exception) -> str:
    if isinstance(exc, RequestValidationError):
        parts = [f"{'.'.join(str(p) for p in err['loc'])}: {err['msg']}" for err in exc.errors()]
        return "; ".join(parts)
    return str(exc)
