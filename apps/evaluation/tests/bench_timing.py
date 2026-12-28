"""首轮请求分段计时，只在本机压测进程安装。"""
from contextvars import ContextVar
from functools import wraps
import json
from time import perf_counter_ns

from sqlalchemy import event

START_HEADER = "x-evaluation-benchmark-start"
RESULT_HEADER = "x-evaluation-benchmark-timing"
FIRST_TASK_PATH = "/api/evaluation/reviews/mine"
timing = ContextVar("review_benchmark_timing", default=None)


def measured(field):
    def decorate(method):
        @wraps(method)
        def measure(*args, **kwargs):
            current = timing.get()
            if current is None:
                return method(*args, **kwargs)
            start = perf_counter_ns()
            try:
                return method(*args, **kwargs)
            finally:
                current[field] += perf_counter_ns() - start
        return measure
    return decorate


def observe_database(engine):
    @event.listens_for(engine, "do_connect")
    def connection(dialect, record, args, kwargs):
        if timing.get() is not None:
            return measured("dbapi_connect")(dialect.connect)(*args, **kwargs)

    @event.listens_for(engine, "before_execute")
    def execute(conn, clause, multiparams, params, options):
        if current := timing.get():
            current["execute_started"] = perf_counter_ns()

    @event.listens_for(engine, "before_cursor_execute")
    def cursor(conn, cursor, statement, params, context, executemany):
        if current := timing.get():
            start = perf_counter_ns()
            current["prepare"] += start - current.pop("execute_started", start)
            current["cache_misses"] += int(getattr(context.cache_hit, "name", "") == "CACHE_MISS")
            current["cursor_started"] = start

    @event.listens_for(engine, "after_cursor_execute")
    def fetched(conn, cursor, statement, params, context, executemany):
        if current := timing.get():
            stop = perf_counter_ns()
            current["cursor"] += stop - current.pop("cursor_started", stop)


def profile_first_wave(app):
    async def instrument(scope, receive, send):
        if scope["type"] != "http" or scope["path"] != FIRST_TASK_PATH:
            return await app(scope, receive, send)
        raw = dict(scope["headers"]).get(START_HEADER.encode("ascii"))
        if raw is None:
            return await app(scope, receive, send)
        arrived = perf_counter_ns()
        current = dict(before_asgi=max(0, arrived - int(raw)), auth=0, acquire=0,
                       dbapi_connect=0, repository=0, prepare=0, cursor=0, cache_misses=0)

        async def send_timing(message):
            if message["type"] == "http.response.start":
                asgi = perf_counter_ns() - arrived
                phases = {key+"_ms": round(current[key]/1_000_000, 4) for key in (
                    "before_asgi", "auth", "acquire", "dbapi_connect", "repository", "prepare", "cursor")}
                phases.update(asgi_ms=round(asgi/1_000_000, 4), cache_misses=current["cache_misses"],
                              asgi_other_ms=round(max(0, asgi-current["auth"]-current["acquire"]
                                                      -current["repository"])/1_000_000, 4))
                message = {**message, "headers": [*message["headers"], (RESULT_HEADER.encode("ascii"),
                    json.dumps(phases, separators=(",", ":")).encode("ascii"))]}
            await send(message)

        token = timing.set(current)
        try:
            await app(scope, receive, send_timing)
        finally:
            timing.reset(token)
    return instrument
