"""FastAPI-приложение MVP корпоративного тренажёра."""

from __future__ import annotations

import asyncio
import json
import logging
import re
from contextlib import asynccontextmanager

from fastapi import FastAPI, Form, Request
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, RedirectResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates

from . import db, llm
from .auth import COOKIE_NAME, current_user, hash_password, make_cookie, verify_password
from .broker import broker
from .charts import render_chart
from .config import ROOT, settings
from .markdown import render_markdown
from .pipeline import (
    active_ban,
    ai_label_thresholds,
    append_message,
    load_attempt,
    process_message,
    start_attempt,
    suspicious_symbols,
)

templates = Jinja2Templates(directory=str(ROOT / "app" / "templates"))
templates.env.filters["md"] = render_markdown
templates.env.filters["chart"] = render_chart
# Шаблоны обновляются только рестартом — иначе между правкой шаблона и
# перезапуском кода возможен 500 (шаблон уже новый, фильтров/данных ещё нет).
templates.env.auto_reload = False
active_tasks: dict[int, asyncio.Task] = {}


@asynccontextmanager
async def lifespan(_: FastAPI):
    await db.init_pool(settings.db_dsn)
    yield
    await llm.close_http()
    await db.close_pool()


app = FastAPI(title="MTS Chat Bot MVP", lifespan=lifespan)
app.mount("/static", StaticFiles(directory=str(ROOT / "app" / "static")), name="static")


# ---------------------------------------------------------------- helpers

def render(request: Request, name: str, **context) -> HTMLResponse:
    context.setdefault("user", None)
    return templates.TemplateResponse(request, name, context)


def login_redirect() -> RedirectResponse:
    return RedirectResponse("/login", status_code=303)


async def require_user(request: Request) -> dict | None:
    return await current_user(request)


def is_admin(user: dict) -> bool:
    return "training_admin" in (user.get("roles") or [])


async def require_admin(request: Request) -> dict | RedirectResponse:
    user = await current_user(request)
    if not user:
        return RedirectResponse("/login", status_code=303)
    if not is_admin(user):
        return RedirectResponse("/", status_code=303)
    return user


async def get_owned_attempt(request: Request, attempt_id: int) -> tuple[dict | None, dict | None]:
    user = await current_user(request)
    if not user:
        return None, None
    attempt = await load_attempt(attempt_id)
    if not attempt or attempt["employee_id"] != user["id"]:
        return user, None
    return user, attempt


async def attempt_messages(attempt_id: int) -> list[dict]:
    return await db.fetch_all(
        """select m.id, m.role, m.kind, m.content, m.created_at, m.meta,
                  d.intent, d.moderation, d.reason_code, d.prompt_injection,
                  ev.passed as evaluation_passed, ev.criteria_detail as evaluation_detail,
                  ac.label as ai_label, ac.status as ai_status, ac.score as ai_score
           from mts_training.attempt_messages m
           left join mts_training.message_decisions d on d.message_id = m.id
           left join mts_training.attempt_evaluations ev on ev.message_id = m.id
           left join mts_training.attempt_ai_checks ac on ac.message_id = m.id
           where m.attempt_id = %s
           order by m.seq""",
        (attempt_id,),
    )


async def run_pipeline(attempt_id: int, message_id: int) -> None:
    try:
        await process_message(attempt_id, message_id)
    except llm.LLMError as exc:
        await broker.publish(
            attempt_id, "app_error",
            {"text": f"Модель не ответила ({exc.code}). Можно повторить.", "can_retry": True},
        )
    except Exception as exc:  # pragma: no cover - защита от неожиданного
        logging.getLogger("mts").exception("pipeline failed: %s", exc)
        await broker.publish(
            attempt_id, "app_error",
            {"text": f"Ошибка обработки: {type(exc).__name__}. Можно повторить.", "can_retry": True},
        )
    finally:
        task = active_tasks.get(attempt_id)
        if task is not None and task.done():
            active_tasks.pop(attempt_id, None)


def launch(attempt_id: int, message_id: int) -> bool:
    running = active_tasks.get(attempt_id)
    if running and not running.done():
        return False
    active_tasks[attempt_id] = asyncio.create_task(run_pipeline(attempt_id, message_id))
    return True


# ---------------------------------------------------------------- auth

@app.get("/login", response_class=HTMLResponse)
async def login_page(request: Request, error: str | None = None, login: str | None = None):
    user = await current_user(request)
    if user:
        return RedirectResponse("/", status_code=303)
    return render(request, "login.html", error=error, login=login, need_password=False)


async def ensure_learner(login: str) -> dict | None:
    """Найти или создать сотрудника по логину (без пароля) и выдать доступ к навыкам."""
    employee = await db.fetch_one(
        "select id, active from mts_training.employees where login = %s", (login,)
    )
    if employee:
        if not employee["active"]:
            return None
        employee_id = int(employee["id"])
    else:
        row = await db.fetch_one(
            """insert into mts_training.employees (login, full_name, password_hash)
               values (%s, %s, null) returning id""",
            (login, login),
        )
        employee_id = int(row["id"])

    await db.execute(
        """insert into mts_training.user_roles (employee_id, role) values (%s, 'learner')
           on conflict do nothing""",
        (employee_id,),
    )

    # MVP: все опубликованные навыки доступны каждому; навык назначается со своим
    # продуктом (products по skills.default_product_id), не более одного на навык.
    skills = await db.fetch_all(
        "select id, default_product_id from mts_training.skills where archived_at is null order by id"
    )
    fallback_product = await db.fetch_one("select id from mts_training.products order by id limit 1")
    for skill in skills:
        exists = await db.fetch_one(
            """select id from mts_training.skill_assignments
               where employee_id = %s and skill_id = %s and revoked_at is null""",
            (employee_id, skill["id"]),
        )
        if exists:
            continue
        product_id = skill["default_product_id"] or (fallback_product["id"] if fallback_product else None)
        if product_id is None:
            continue
        await db.execute(
            """insert into mts_training.skill_assignments (employee_id, skill_id, product_id)
               values (%s, %s, %s)""",
            (employee_id, skill["id"], product_id),
        )
    return {"id": employee_id}


@app.post("/login")
async def login(request: Request, login: str = Form(...), password: str = Form("")):
    login = login.strip().lower()
    if not login:
        return render(request, "login.html", error="Введите логин", login=login, need_password=False)

    if login == "admin":
        if not password:
            return render(
                request, "login.html", login=login, need_password=True,
                error="Введите пароль администратора",
            )
        employee = await db.fetch_one(
            "select id, password_hash, active from mts_training.employees where login = 'admin'"
        )
        if (
            not employee
            or not employee["active"]
            or not employee["password_hash"]
            or not verify_password(employee["password_hash"], password)
        ):
            return render(
                request, "login.html", login=login, need_password=True,
                error="Неверный пароль администратора",
            )
        response = RedirectResponse("/admin", status_code=303)
    else:
        employee = await ensure_learner(login)
        if not employee:
            return render(request, "login.html", error="Аккаунт недоступен", login=login, need_password=False)
        response = RedirectResponse("/", status_code=303)

    response.set_cookie(
        COOKIE_NAME, make_cookie(int(employee["id"])),
        max_age=7 * 24 * 3600, httponly=True, samesite="lax",
    )
    return response


@app.post("/logout")
async def logout():
    response = RedirectResponse("/login", status_code=303)
    response.delete_cookie(COOKIE_NAME)
    return response


# ---------------------------------------------------------------- каталог

@app.get("/", response_class=HTMLResponse)
async def catalog(request: Request):
    user = await current_user(request)
    if not user:
        return login_redirect()
    assignments = await db.fetch_all(
        """select s.id as skill_id, s.slug, s.title, p.name as product_name,
                  sv.version as latest_version,
                  a.id as assignment_id,
                  last.id as last_attempt_id, last.status as last_status, last.mode as last_mode
           from mts_training.skills s
           join lateral (
                select sa.id, sa.product_id from mts_training.skill_assignments sa
                where sa.employee_id = %s and sa.skill_id = s.id and sa.revoked_at is null
                order by sa.id desc limit 1
           ) a on true
           join mts_training.products p on p.id = a.product_id
           join lateral (
                select version from mts_training.skill_versions sv
                where sv.skill_id = s.id order by version desc limit 1
           ) sv on true
           left join lateral (
                select at2.id, at2.status, at2.mode from mts_training.attempts at2
                where at2.assignment_id = a.id order by at2.id desc limit 1
           ) last on true
           where s.archived_at is null
           order by s.title""",
        (user["id"],),
    )
    return render(request, "catalog.html", user=user, assignments=assignments, is_admin=is_admin(user))


@app.post("/attempts")
async def create_attempt(
    request: Request,
    assignment_id: int = Form(...),
):
    user = await current_user(request)
    if not user:
        return login_redirect()
    try:
        attempt_id = await start_attempt(user["id"], assignment_id)
    except (PermissionError, LookupError, ValueError):
        return RedirectResponse("/?error=attempt", status_code=303)
    return RedirectResponse(f"/attempts/{attempt_id}", status_code=303)


# ---------------------------------------------------------------- попытка

@app.get("/attempts/{attempt_id}", response_class=HTMLResponse)
async def attempt_page(request: Request, attempt_id: int):
    user, attempt = await get_owned_attempt(request, attempt_id)
    if not user:
        return login_redirect()
    if not attempt:
        return RedirectResponse("/", status_code=303)
    messages = await attempt_messages(attempt_id)
    definition = attempt["definition"]
    questions = definition.get("exam", {}).get("questions") or []
    ban = await active_ban(user["id"])
    current_question = None
    if attempt["mode"] == "exam" and attempt["status"] == "in_progress":
        step = int(attempt["current_step"])
        if 0 <= step < len(questions):
            current_question = questions[step]
    return render(
        request,
        "attempt.html",
        user=user,
        attempt=attempt,
        messages=messages,
        lesson=definition.get("learn"),
        current_question=current_question,
        questions=questions,
        ban=ban,
    )


@app.get("/attempts/{attempt_id}/messages", response_class=HTMLResponse)
async def messages_fragment(request: Request, attempt_id: int):
    user, attempt = await get_owned_attempt(request, attempt_id)
    if not user:
        return HTMLResponse("", status_code=401)
    if not attempt:
        return HTMLResponse("", status_code=404)
    messages = await attempt_messages(attempt_id)
    return render(request, "_messages.html", user=user, attempt=attempt, messages=messages)


@app.post("/attempts/{attempt_id}/messages")
async def post_message(request: Request, attempt_id: int, text: str = Form(...)):
    user, attempt = await get_owned_attempt(request, attempt_id)
    if not user:
        return JSONResponse({"error": "auth"}, status_code=401)
    if not attempt:
        return JSONResponse({"error": "not_found"}, status_code=404)
    if attempt["status"] != "in_progress":
        return JSONResponse({"error": "finished"}, status_code=409)
    ban = await active_ban(user["id"])
    if ban:
        return JSONResponse(
            {
                "error": "banned",
                "message": f"Доступ приостановлен до {ban['banned_until'].strftime('%H:%M:%S')} UTC из-за грубости.",
                "until": ban["banned_until"].isoformat(),
            },
            status_code=403,
        )
    text = text.strip()
    if len(text) < 1:
        return JSONResponse({"error": "empty"}, status_code=400)
    if len(text) > 6000:
        text = text[:6000]
    running = active_tasks.get(attempt_id)
    if running and not running.done():
        return JSONResponse({"error": "busy"}, status_code=409)
    message = await append_message(attempt_id, "user", text)
    launch(attempt_id, int(message["id"]))
    return JSONResponse({"message_id": int(message["id"])})


@app.post("/messages/{message_id}/retry")
async def retry_message(request: Request, message_id: int):
    user = await current_user(request)
    if not user:
        return JSONResponse({"error": "auth"}, status_code=401)
    row = await db.fetch_one(
        """select m.id, m.attempt_id, m.seq, a.employee_id, a.status
           from mts_training.attempt_messages m
           join mts_training.attempts a on a.id = m.attempt_id
           where m.id = %s and m.role = 'user'""",
        (message_id,),
    )
    if not row or row["employee_id"] != user["id"]:
        return JSONResponse({"error": "not_found"}, status_code=404)
    if row["status"] != "in_progress":
        return JSONResponse({"error": "finished"}, status_code=409)
    ban = await active_ban(user["id"])
    if ban:
        return JSONResponse(
            {
                "error": "banned",
                "message": f"Доступ приостановлен до {ban['banned_until'].strftime('%H:%M:%S')} UTC из-за грубости.",
                "until": ban["banned_until"].isoformat(),
            },
            status_code=403,
        )
    bot_after = await db.fetch_one(
        """select id from mts_training.attempt_messages
           where attempt_id = %s and seq > %s and role = 'bot' limit 1""",
        (row["attempt_id"], row["seq"]),
    )
    if bot_after:
        return JSONResponse({"error": "already_answered"}, status_code=409)
    if not launch(int(row["attempt_id"]), message_id):
        return JSONResponse({"error": "busy"}, status_code=409)
    return JSONResponse({"ok": True})


ASSET_NAME_RE = re.compile(r"^[a-z0-9_.-]+\.png$")


@app.get("/attempts/{attempt_id}/assets/{name}")
async def attempt_asset(request: Request, attempt_id: int, name: str):
    """Картинки вопросов: только владелец попытки или админ."""
    user = await current_user(request)
    if not user:
        return HTMLResponse("", status_code=401)
    attempt = await load_attempt(attempt_id)
    if not attempt:
        return HTMLResponse("", status_code=404)
    if attempt["employee_id"] != user["id"] and not is_admin(user):
        return HTMLResponse("", status_code=403)
    if not ASSET_NAME_RE.match(name):
        return HTMLResponse("", status_code=404)
    path = ROOT / "skills" / attempt["skill_slug"] / "assets" / name
    if not path.is_file():
        return HTMLResponse("", status_code=404)
    return FileResponse(path, media_type="image/png")


@app.get("/attempts/{attempt_id}/events")
async def attempt_events(request: Request, attempt_id: int):
    user, attempt = await get_owned_attempt(request, attempt_id)
    if not user or not attempt:
        return HTMLResponse("", status_code=403)

    async def generate():
        queue = broker.subscribe(attempt_id)
        try:
            yield "retry: 3000\n\n"
            while True:
                if await request.is_disconnected():
                    break
                try:
                    event, data = await asyncio.wait_for(queue.get(), timeout=15)
                except asyncio.TimeoutError:
                    yield ": ping\n\n"
                    continue
                yield f"event: {event}\ndata: {json.dumps(data, ensure_ascii=False)}\n\n"
        finally:
            broker.unsubscribe(attempt_id, queue)

    return StreamingResponse(
        generate(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


# ---------------------------------------------------------------- админка

@app.get("/admin", response_class=HTMLResponse)
async def admin_dashboard(request: Request):
    user = await require_admin(request)
    if isinstance(user, RedirectResponse):
        return user
    attempts_by_status = await db.fetch_all(
        "select status, count(*)::int as n from mts_training.attempts group by status"
    )
    employees_n = await db.fetch_one("select count(*)::int as n from mts_training.employees where active")
    flagged = await db.fetch_one(
        "select count(*)::int as n from mts_training.message_decisions where moderation in ('warn','review')"
    )
    ai_labels = await db.fetch_all(
        "select label, count(*)::int as n from mts_training.attempt_ai_checks where status = 'completed' group by label"
    )
    ai_unavailable = await db.fetch_one(
        "select count(*)::int as n from mts_training.attempt_ai_checks where status = 'unavailable'"
    )
    calls = await db.fetch_one(
        """select count(*)::int as total,
                  count(*) filter (where outcome <> 'ok')::int as errors,
                  count(*) filter (where route_try > 1 and outcome = 'ok')::int as fallback_ok,
                  coalesce(round(avg(latency_ms)), 0)::int as avg_ms,
                  coalesce(round(percentile_cont(0.95) within group (order by latency_ms)), 0)::int as p95_ms,
                  coalesce(sum(input_tokens), 0)::int as input_tokens,
                  coalesce(sum(cached_tokens), 0)::int as cached_tokens,
                  coalesce(sum(output_tokens), 0)::int as output_tokens
           from mts_training.llm_calls
           where created_at > now() - interval '24 hours'"""
    )
    usage = await llm.usage()
    routes = llm.routes_config(reload=True)
    return render(
        request, "admin/dashboard.html", user=user,
        attempts_by_status={row["status"]: row["n"] for row in attempts_by_status},
        employees_n=employees_n["n"], flagged=flagged["n"],
        ai_labels={row["label"]: row["n"] for row in ai_labels},
        ai_unavailable=ai_unavailable["n"], calls=calls, usage=usage, routes=routes,
        is_admin=True,
    )


STATUS_LABELS = {
    "passed": "зачёт",
    "in_progress": "в работе",
    "needs_practice": "нужна практика",
    "abandoned": "прервано",
}


def _ai_label(score: float | None, medium: float, high: float) -> str | None:
    if score is None:
        return None
    if score >= high:
        return "high"
    if score >= medium:
        return "medium"
    return "low"


@app.get("/admin/stats", response_class=HTMLResponse)
async def admin_stats(request: Request):
    user = await require_admin(request)
    if isinstance(user, RedirectResponse):
        return user
    medium, high, _ = await ai_label_thresholds()
    employees = await db.fetch_all(
        """select e.id, e.login, e.full_name
           from mts_training.employees e
           where exists (
               select 1 from mts_training.skill_assignments sa
               where sa.employee_id = e.id and sa.revoked_at is null
           )
           order by e.login"""
    )
    students = []
    for employee in employees:
        courses = await db.fetch_all(
            """select a.id as assignment_id, s.title, s.archived_at, p.name as product_name,
                      last.id as attempt_id, last.status, last.questions, last.exam_state,
                      last.started_at,
                      (select count(*) from mts_training.attempts at
                       where at.assignment_id = a.id) as attempts_count
               from mts_training.skill_assignments a
               join mts_training.skills s on s.id = a.skill_id
               join mts_training.products p on p.id = a.product_id
               left join lateral (
                   select at.id, at.status, at.questions, at.exam_state, at.started_at
                   from mts_training.attempts at
                   where at.assignment_id = a.id
                   order by at.id desc limit 1
               ) last on true
               where a.employee_id = %s and a.revoked_at is null
               order by s.archived_at nulls first, s.title""",
            (employee["id"],),
        )
        overall = await db.fetch_one(
            """select round(avg(ac.score), 3) as avg, count(*) as n
               from mts_training.skill_assignments a
               join mts_training.attempts at on at.assignment_id = a.id
               join mts_training.attempt_messages m on m.attempt_id = at.id and m.role = 'user'
               join mts_training.attempt_ai_checks ac on ac.message_id = m.id
               where a.employee_id = %s and ac.status = 'completed' and ac.score is not null""",
            (employee["id"],),
        )
        for course in courses:
            state = course["exam_state"] or {}
            course["passed_questions"] = sum(
                1 for value in state.values() if isinstance(value, dict) and value.get("passed")
            )
            course["total_questions"] = len(course["questions"] or [])
            course["status_label"] = STATUS_LABELS.get(course["status"], "не начат")
            ai = await db.fetch_one(
                """select round(avg(ac.score), 3) as avg, count(*) as n
                   from mts_training.attempts at
                   join mts_training.attempt_messages m on m.attempt_id = at.id and m.role = 'user'
                   join mts_training.attempt_ai_checks ac on ac.message_id = m.id
                   where at.assignment_id = %s and ac.status = 'completed' and ac.score is not null""",
                (course["assignment_id"],),
            )
            course["ai_avg"] = float(ai["avg"]) if ai["avg"] is not None else None
            course["ai_n"] = ai["n"]
            course["ai_label"] = _ai_label(course["ai_avg"], medium, high)
        students.append(
            {
                "login": employee["login"],
                "full_name": employee["full_name"],
                "courses": courses,
                "completed": sum(1 for c in courses if c["status"] == "passed"),
                "in_progress": sum(1 for c in courses if c["status"] == "in_progress"),
                "ai_avg": float(overall["avg"]) if overall["avg"] is not None else None,
                "ai_n": overall["n"],
                "ai_label": _ai_label(
                    float(overall["avg"]) if overall["avg"] is not None else None, medium, high
                ),
            }
        )
    return render(request, "admin/stats.html", user=user, students=students, is_admin=True)


@app.get("/admin/attempts")
async def admin_attempts_redirect(request: Request):
    user = await require_admin(request)
    if isinstance(user, RedirectResponse):
        return user
    return RedirectResponse("/admin/stats", status_code=303)


@app.get("/admin/attempts/{attempt_id}", response_class=HTMLResponse)
async def admin_attempt_detail(request: Request, attempt_id: int):
    user = await require_admin(request)
    if isinstance(user, RedirectResponse):
        return user
    attempt = await db.fetch_one(
        """select a.*, e.login, e.full_name, s.title as skill_title, s.slug as skill_slug,
                  p.name as product_name, sv.version as skill_version
           from mts_training.attempts a
           join mts_training.employees e on e.id = a.employee_id
           join mts_training.skills s on s.id = a.skill_id
           join mts_training.products p on p.id = a.product_id
           join mts_training.skill_versions sv on sv.id = a.skill_version_id
           where a.id = %s""",
        (attempt_id,),
    )
    if not attempt:
        return RedirectResponse("/admin/attempts", status_code=303)
    messages = await attempt_messages(attempt_id)
    await db.execute(
        """insert into mts_training.admin_audit_log (actor_id, action, target_type, target_id)
           values (%s, 'view_attempt', 'attempt', %s)""",
        (user["id"], str(attempt_id)),
    )
    can_read = "transcript_reviewer" in (user.get("roles") or [])
    # вероятности из reason_code (rude=..,on_topic=..) — в отдельные поля для чипов
    import re as _re

    for m in messages:
        match = _re.search(r"rude=([\d.]+),on_topic=([\d.]+)", m.get("reason_code") or "")
        m["rude_p"] = float(match.group(1)) if match else None
        m["on_topic_p"] = float(match.group(2)) if match else None
        symbols = suspicious_symbols(m.get("content") or "")
        m["suspicious_total"] = sum(symbols.values())
        m["suspicious_names"] = ", ".join(
            f"{name} ×{count}" for name, count in symbols.items()
        )
    return render(
        request, "admin/attempt_detail.html", user=user, attempt=attempt,
        messages=messages, can_read=can_read, is_admin=True,
    )


@app.get("/admin/moderation", response_class=HTMLResponse)
async def admin_moderation(request: Request):
    user = await require_admin(request)
    if isinstance(user, RedirectResponse):
        return user
    rows = await db.fetch_all(
        """select m.id, m.attempt_id, m.content, m.created_at,
                  d.intent, d.moderation, d.reason_code,
                  e.full_name, s.title as skill_title, r.verdict, r.reviewed_at
           from mts_training.message_decisions d
           join mts_training.attempt_messages m on m.id = d.message_id
           join mts_training.attempts a on a.id = m.attempt_id
           join mts_training.employees e on e.id = a.employee_id
           join mts_training.skills s on s.id = a.skill_id
           left join mts_training.moderation_reviews r on r.message_id = m.id
           where d.moderation in ('warn','review')
           order by m.created_at desc limit 100"""
    )
    return render(request, "admin/moderation.html", user=user, rows=rows, is_admin=True)


@app.post("/admin/moderation/{message_id}")
async def review_moderation(request: Request, message_id: int, verdict: str = Form(...)):
    user = await require_admin(request)
    if isinstance(user, RedirectResponse):
        return user
    if verdict not in ("confirmed", "dismissed"):
        return RedirectResponse("/admin/moderation", status_code=303)
    await db.execute(
        """insert into mts_training.moderation_reviews (message_id, verdict, reviewer_id)
           values (%s, %s, %s)
           on conflict (message_id) do update
           set verdict=excluded.verdict, reviewer_id=excluded.reviewer_id, reviewed_at=now()""",
        (message_id, verdict, user["id"]),
    )
    await db.execute(
        """insert into mts_training.admin_audit_log (actor_id, action, target_type, target_id)
           values (%s, 'moderation_review', 'message', %s)""",
        (user["id"], str(message_id)),
    )
    return RedirectResponse("/admin/moderation", status_code=303)


@app.get("/admin/employees", response_class=HTMLResponse)
async def admin_employees(request: Request):
    user = await require_admin(request)
    if isinstance(user, RedirectResponse):
        return user
    employees = await db.fetch_all(
        """select e.id, e.login, e.full_name, e.active,
                  coalesce(array_agg(r.role) filter (where r.role is not null), '{}') as roles,
                  (select count(*) from mts_training.skill_assignments sa
                   where sa.employee_id = e.id and sa.revoked_at is null) as assignments
           from mts_training.employees e
           left join mts_training.user_roles r on r.employee_id = e.id
           group by e.id order by e.login"""
    )
    skills = await db.fetch_all(
        "select id, title from mts_training.skills where archived_at is null order by title"
    )
    products = await db.fetch_all("select id, name from mts_training.products order by name")
    return render(
        request, "admin/employees.html", user=user, employees=employees,
        skills=skills, products=products, is_admin=True,
    )


@app.post("/admin/employees")
async def admin_create_employee(
    request: Request,
    login: str = Form(...),
    full_name: str = Form(...),
    password: str = Form(""),
    role: str = Form("learner"),
    skill_id: int = Form(0),
    product_id: int = Form(0),
):
    user = await require_admin(request)
    if isinstance(user, RedirectResponse):
        return user
    login = login.strip().lower()
    if not login or not password:
        return RedirectResponse("/admin/employees?error=empty", status_code=303)
    existing = await db.fetch_one("select id from mts_training.employees where login = %s", (login,))
    if existing:
        return RedirectResponse("/admin/employees?error=exists", status_code=303)
    async with db.transaction() as conn:
        cur = await conn.execute(
            """insert into mts_training.employees (login, full_name, password_hash)
               values (%s, %s, %s) returning id""",
            (login, full_name.strip(), hash_password(password) if password else None),
        )
        employee_id = (await cur.fetchone())["id"]
        for role_value in dict.fromkeys(["learner", role]):
            await conn.execute(
                """insert into mts_training.user_roles (employee_id, role) values (%s, %s)
                   on conflict do nothing""",
                (employee_id, role_value),
            )
        if skill_id and product_id:
            await conn.execute(
                """insert into mts_training.skill_assignments (employee_id, skill_id, product_id)
                   values (%s, %s, %s)""",
                (employee_id, skill_id, product_id),
            )
    return RedirectResponse("/admin/employees", status_code=303)


@app.post("/admin/assignments")
async def admin_create_assignment(
    request: Request,
    employee_id: int = Form(...),
    skill_id: int = Form(...),
    product_id: int = Form(...),
):
    user = await require_admin(request)
    if isinstance(user, RedirectResponse):
        return user
    await db.execute(
        """insert into mts_training.skill_assignments (employee_id, skill_id, product_id)
           values (%s, %s, %s)""",
        (employee_id, skill_id, product_id),
    )
    return RedirectResponse("/admin/employees", status_code=303)


@app.get("/admin/settings", response_class=HTMLResponse)
async def admin_settings(request: Request, saved: int = 0, error: str | None = None):
    user = await require_admin(request)
    if isinstance(user, RedirectResponse):
        return user
    rows = await db.fetch_all("select key, value from mts_training.app_settings")
    values = {row["key"]: float(row["value"]) for row in rows}
    return render(
        request, "admin/settings.html", user=user,
        medium=round(values.get("ai_label_medium", 0.35) * 100),
        high=round(values.get("ai_label_high", 0.60) * 100),
        symbol_bonus=round(
            values.get("ai_suspicious_bonus", values.get("ai_dash_bonus", 0.20)) * 100
        ),
        saved=saved, error=error, is_admin=True,
    )


@app.post("/admin/settings")
async def admin_save_settings(
    request: Request,
    ai_medium: int = Form(...),
    ai_high: int = Form(...),
    ai_suspicious_bonus: int = Form(...),
):
    user = await require_admin(request)
    if isinstance(user, RedirectResponse):
        return user
    if not (0 <= ai_medium < ai_high <= 100):
        return RedirectResponse("/admin/settings?error=range", status_code=303)
    if not (0 <= ai_suspicious_bonus <= 100):
        return RedirectResponse("/admin/settings?error=bonus", status_code=303)
    async with db.transaction() as conn:
        for key, value in (
            ("ai_label_medium", ai_medium),
            ("ai_label_high", ai_high),
            ("ai_suspicious_bonus", ai_suspicious_bonus),
        ):
            await conn.execute(
                """insert into mts_training.app_settings (key, value) values (%s, %s)
                   on conflict (key) do update set value=excluded.value, updated_at=now()""",
                (key, f"{value / 100:.2f}"),
            )
    await db.execute(
        """insert into mts_training.admin_audit_log (actor_id, action, target_type, target_id)
           values (%s, 'update_settings', 'app_settings', 'ai_labels')""",
        (user["id"],),
    )
    return RedirectResponse("/admin/settings?saved=1", status_code=303)


@app.get("/admin/routes", response_class=HTMLResponse)
async def admin_routes(request: Request):
    user = await require_admin(request)
    if isinstance(user, RedirectResponse):
        return user
    routes = llm.routes_config(reload=True)
    usage = await llm.usage(force=True)
    return render(request, "admin/routes.html", user=user, routes=routes, usage=usage, is_admin=True)
