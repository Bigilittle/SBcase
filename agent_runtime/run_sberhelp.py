"""Преобразовать исходный HTML агентом SberHelp и сохранить возвращённые файлы."""

import argparse
import asyncio
from pathlib import Path
from time import monotonic

from .connection import coordinator_id, open_client, state_dir
from .sberhelp.tools import sberhelp_tools


async def run(source: Path, message: str, output: Path) -> int:
    agent_id = coordinator_id()
    state = state_dir()
    content = source.read_bytes()
    started = monotonic()
    async with (
        open_client() as client,
        client.receiver(
            tools=sberhelp_tools(client),
            store=state / "cli-receiver",
            max_concurrency=32,
            max_orchestration_concurrency=16,
        ) as receiver,
    ):
        attachment = await client.files.create(file=(source.name, content, "text/html"))
        session = await client.sessions.create(
            agent_id=agent_id,
            input=[
                {
                    "type": "message",
                    "role": "user",
                    "content": [
                        {"type": "input_text", "text": message},
                        {"type": "input_file", "file_id": attachment.id},
                    ],
                }
            ],
        )
        print(f"{session.id} · {session.initial_turn_id}", flush=True)
        await receiver.attach(session.id)
        result = await client.sessions.turns.wait(session.id, session.initial_turn_id)
        print(f"{result.status} · {monotonic() - started:.1f} с", flush=True)
        if result.error:
            print(result.error.code, result.error.message)
        print(result.output_text, flush=True)
        if result.output_files:
            output.mkdir(parents=True, exist_ok=True)
        for artifact in result.output_files:
            path = output / f"{artifact.file_id}-{Path(artifact.filename or 'article.html').name}"
            path.write_bytes(await client.files.content(artifact.file_id))
            print(path, flush=True)
        if result.status in {"completed", "failed", "cancelled"}:
            await receiver.detach(session.id)
        return 0 if result.status == "completed" and result.output_files else 1


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("--message", default="Преобразуй приложенную статью.")
    parser.add_argument("--output", type=Path, default=Path("state/output"))
    args = parser.parse_args()
    raise SystemExit(asyncio.run(run(args.source, args.message, args.output)))
