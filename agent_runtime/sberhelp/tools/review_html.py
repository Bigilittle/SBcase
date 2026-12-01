"""Парное ревью статьи Редактором и Дизайнером."""

import asyncio
import hashlib
import json
from typing import Any, Literal

from haas_sdk import AsyncHaaS, ConflictError, current_tool_call, tool
from pydantic import BaseModel, ConfigDict, ValidationError

from ..article.documents import DocumentCache
from .files import compare_files, upload_artifact
from .review_turn import original_request, wait_for_report

# Бюджет одного ревью SberHelp. Такой лимит задан у Редактора и Дизайнера.
REVIEW_MODEL_CALLS = 100


def delivery_key(call_id: str, agent_id: str) -> str:
    """Keep a stable task key inside the API's 120-character identifier limit."""
    return (
        "simple-" + hashlib.sha256(json.dumps([call_id, agent_id]).encode()).hexdigest()
    )


def validate_previous(previous: dict[str, Any], source_id: str, author_id: str) -> None:
    """A delta must belong to this author's review of the same original."""
    if (
        previous.get("source_file_id") != source_id
        or previous.get("author_id") != author_id
    ):
        raise ValueError("Previous review belongs to another source or author")


class Report(BaseModel):
    """A verdict refers to the exact file and retains every finding."""

    model_config = ConfigDict(strict=True)
    file_id: str
    verdict: Literal["ok", "changes_required", "incomplete"]
    checks: list[str]
    blockers: list[str]
    notes: list[str]


def read_report(text: str, file_id: str, status: str) -> dict[str, Any]:
    """Accept one unambiguous JSON report, including inside prose or Markdown."""

    def unique_keys(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
        value = dict(pairs)
        if len(value) != len(pairs):
            raise ValueError("Duplicate report keys")
        return value

    reports = []
    decoder = json.JSONDecoder(object_pairs_hook=unique_keys)
    offset = 0
    while (offset := text.find("{", offset)) >= 0:
        try:
            value, end = decoder.raw_decode(text, offset)
        except ValueError:
            offset += 1
            continue
        offset = end
        try:
            report = Report.model_validate(value)
        except ValidationError:
            continue
        if report not in reports:
            reports.append(report)
    if status == "completed" and len(reports) == 1 and (reports[0].file_id == file_id):
        result = reports[0].model_dump()
        if result["blockers"] and result["verdict"] == "ok":
            result["verdict"] = "changes_required"
        if result["verdict"] != "ok" or result["checks"]:
            return result
    return {
        "file_id": file_id,
        "verdict": "incomplete",
        "checks": [],
        "blockers": [],
        "notes": [f"Unfinished or ambiguous review: {status}"],
        "report": text,
    }


async def compact_report(client: AsyncHaaS, report: dict[str, Any]) -> dict[str, Any]:
    """Keep large findings intact in Files instead of exceeding the tool result limit."""
    content = json.dumps(report, ensure_ascii=False).encode()
    if len(content) <= 24000:
        return report
    file = await upload_artifact(client, content, filename="review.json")
    return {
        "file_id": report["file_id"],
        "verdict": report["verdict"],
        "check_count": len(report["checks"]),
        "blocker_count": len(report["blockers"]),
        "full_report": {"file_id": file["id"], "bytes": len(content)},
        "instruction": "Read the complete report from full_report before deciding what to fix.",
    }


async def previous_participants(client, ctx, review_id, task):
    states = client.sessions.recipe_state
    record = await states.retrieve(ctx.session_id, review_id)
    previous = (record.value or {}).get("result")
    if not previous:
        raise ValueError("Previous review is not complete")
    validate_previous(previous, task["source_file_id"], ctx.participant_id)
    # Один следующий черновик может продолжить тот же диалог специалиста.
    # Параллельная ветка получает собственных участников.
    if record.value.get("successor_call_id") is None:
        try:
            record = await states.update(
                ctx.session_id,
                review_id,
                value={**record.value, "successor_call_id": ctx.call_id},
                expected_revision=record.revision,
            )
        except ConflictError:
            record = await states.retrieve(ctx.session_id, review_id)
    participants = {}
    if record.value.get("successor_call_id") == ctx.call_id:
        for review in previous["reviews"]:
            if review["status"] == "completed" and review.get("participant_id"):
                person = await client.sessions.participants.retrieve(
                    ctx.session_id, review["participant_id"]
                )
                if person.status == "idle" and not person.current_turn_id:
                    participants[review["agent_id"]] = person.id
    return previous, participants


async def prepare_review(
    client, cache, ctx, source_id, candidate_id, previous_id
):
    messages, attachments = await original_request(client, ctx)
    if source_id not in attachments:
        raise ValueError("source_file_id must be an original user attachment")

    session = await client.sessions.retrieve(ctx.session_id)
    if (session.agent.id, session.agent.version) != (ctx.agent_id, ctx.agent_version):
        raise ValueError("Review must be requested by the session coordinator")
    reviewers = session.agent.haas.allowed_agent_ids
    if len(reviewers) != 2:
        raise ValueError("SberHelp needs an editor and a designer")
    task = {
        "user_request": messages,
        "source_file_id": source_id,
        "candidate_file_id": candidate_id,
    }
    participants = {}
    if previous_id:
        previous, participants = await previous_participants(
            client, ctx, previous_id, task
        )
        previous_file = previous["file_id"]
        task["previous_reports"] = previous["reviews"]
        task["previous_candidate_file_id"] = previous_file
        delta = await compare_files(client, cache, previous_file, candidate_id)
        if len(json.dumps(delta, ensure_ascii=False).encode()) > 32000:
            delta = {
                "read_with": "compare_html",
                "source_file_id": previous_file,
                "candidate_file_id": candidate_id,
                "instruction": "Delta is too large to inline. Page it with compare_html if available; otherwise read the previous and current candidates with read_html. Read relevant fragments when identifiable, otherwise the documents.",
            }
        task["delta"] = delta
    return {
        "task": task,
        "reviewers": reviewers,
        "participants": participants,
        "versions": session.haas.agent_versions,
    }


async def ask_reviewer(client, ctx, state, agent_id):
    sessions = client.sessions
    version = state["versions"][agent_id]
    key = delivery_key(ctx.call_id, agent_id)
    if participant_id := state["participants"].get(agent_id):
        person = await sessions.participants.retrieve(ctx.session_id, participant_id)
        if (person.agent_id, person.agent_version) != (agent_id, version):
            raise ValueError("Previous reviewer does not match the pinned agent")
    else:
        person = await sessions.participants.create(
            ctx.session_id,
            agent_id=agent_id,
            agent_version=version,
            parent_call_id=ctx.call_id,
            idempotency_key=key,
        )
    task = dict(state["task"])
    if reports := task.pop("previous_reports", None):
        task["previous_report"] = next(r for r in reports if r["agent_id"] == agent_id)
    candidate_id = task["candidate_file_id"]
    message = [
        {
            "type": "message",
            "role": "user",
            "content": [
                {"type": "input_text", "text": json.dumps(task, ensure_ascii=False)},
                {"type": "input_file", "file_id": task["source_file_id"]},
                {"type": "input_file", "file_id": candidate_id},
            ],
        }
    ]
    accepted = await sessions.messages.create(
        ctx.session_id,
        input=message,
        participant_id=person.id,
        parent_call_id=ctx.call_id,
        max_model_calls=REVIEW_MODEL_CALLS,
        idempotency_key=key + "-task",
    )
    status, text = await wait_for_report(client, ctx.session_id, accepted.turn_id)
    report = await compact_report(client, read_report(text, candidate_id, status))
    return {
        "agent_id": agent_id,
        "participant_id": person.id,
        "turn_id": accepted.turn_id,
        "status": status,
        **report,
    }


def review_tool(client: AsyncHaaS, cache: DocumentCache):
    @tool(version="6008af2777a94a11")
    async def review_html(
        source_file_id: str,
        candidate_file_id: str,
        previous_review_id: str | None = None,
    ) -> dict[str, Any]:
        """Ask the configured editor and designer in parallel. For corrections, pass previous_review_id to include their reports and the delta. Returns feedback, not a publication gate."""
        ctx = current_tool_call()
        key = "html-simple-review-" + hashlib.sha256(ctx.call_id.encode()).hexdigest()
        identity = [
            source_file_id,
            candidate_file_id,
            previous_review_id,
            ctx.participant_id,
        ]
        states = client.sessions.recipe_state
        record = await states.retrieve(ctx.session_id, key)
        if record.value:
            if record.value["identity"] != identity:
                raise ValueError("A retried review cannot change its files")
            if result := record.value.get("result"):
                return result

        if not record.value:
            state = await prepare_review(
                client,
                cache,
                ctx,
                source_file_id,
                candidate_file_id,
                previous_review_id,
            )
            try:
                record = await states.update(
                    ctx.session_id,
                    key,
                    value={"identity": identity, **state},
                    expected_revision=record.revision,
                )
            except ConflictError:
                record = await states.retrieve(ctx.session_id, key)
            if record.value["identity"] != identity:
                raise ValueError("Conflicting review delivery")
            if result := record.value.get("result"):
                return result
        state = record.value
        async with asyncio.TaskGroup() as group:
            tasks = [
                group.create_task(ask_reviewer(client, ctx, state, agent_id))
                for agent_id in state["reviewers"]
            ]
        result = {
            "review_id": key,
            "source_file_id": source_file_id,
            "file_id": candidate_file_id,
            "author_id": ctx.participant_id,
            "reviews": [t.result() for t in tasks],
        }
        try:
            await states.update(
                ctx.session_id,
                key,
                value={"identity": identity, "result": result},
                expected_revision=record.revision,
            )
        except ConflictError:
            stored = await states.retrieve(ctx.session_id, key)
            if not stored.value or stored.value.get("result") is None:
                raise
            return stored.value["result"]
        return result

    return review_html
