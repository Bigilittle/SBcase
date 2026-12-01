"""Установить сценарии SberHelp в выбранный workspace через SDK."""

import json
import os
from pathlib import Path
from tempfile import NamedTemporaryFile

from haas_sdk import HaaS

from .connection import connection_options, required, state_dir

ROOT = Path(__file__).resolve().parents[1]


def verify_skill(client: HaaS, skillset: str, version: str) -> None:
    catalog = client.management.skillsets
    page = 1
    while True:
        response = catalog.skills(skillset, version, page=page)
        skill = next((s for s in response["data"] if s["slug"] == "sberhelp-v15"), None)
        if skill:
            break
        if not response["data"] or page * 50 >= response["pagination"]["total"]:
            raise SystemExit(f"В версии {version} отсутствует навык sberhelp-v15.")
        page += 1
    source = ROOT / "skill"
    for path in sorted(source.rglob("*.md")):
        name = path.relative_to(source).as_posix()
        remote = catalog.file_content(skillset, version, skill["id"], path=name)
        if remote.get("content") != path.read_text(encoding="utf-8"):
            raise SystemExit(f"Содержимое {name} в SkillHub отличается от комплекта.")


def install() -> None:
    skillset = required("SBERHELP_SKILLSET_ID")
    version = os.getenv("SBERHELP_SKILLSET_VERSION") or "0.0.1"
    directory = state_dir()
    directory.mkdir(parents=True, exist_ok=True)
    manifest = directory / "agents.json"
    agents = json.loads(manifest.read_text(encoding="utf-8")) if manifest.exists() else {}
    with HaaS(**connection_options(), timeout=45) as client:
        verify_skill(client, skillset, version)
        for role in ("editor", "designer", "main"):
            scenario = json.loads((ROOT / "agents" / f"{role}.json").read_text(encoding="utf-8"))
            config = scenario["config"]
            haas = config["haas"]
            haas["skillsets"] = [{"id": skillset, "version": version}]
            if os.getenv("SBERHELP_MODEL"):
                config["model"] = os.environ["SBERHELP_MODEL"]
            if os.getenv("SBERHELP_HARNESS_VERSION"):
                haas["kernel"]["version"] = os.environ["SBERHELP_HARNESS_VERSION"]
            if role == "main":
                haas["allowed_agent_ids"] = [agents["editor"]["id"], agents["designer"]["id"]]
            if role in agents:
                agent = client.agents.retrieve(agents[role]["id"])
            else:
                agent = client.agents.import_scenario(
                    scenario, idempotency_key=f"sberhelp-v15-{directory.name}-{role}"
                )
            if client.agents.export(agent.id) != scenario:
                raise SystemExit(f"Конфигурация {agent.id} отличается от устанавливаемой. Проверьте её в UI.")
            agents[role] = {"id": agent.id, "version": agent.version}
            with NamedTemporaryFile(mode="w", dir=directory, encoding="utf-8", delete=False) as tmp:
                json.dump(agents, tmp, indent=2)
            Path(tmp.name).replace(manifest)
            print(f"{config['name']} · {agent.id} · версия {agent.version}", flush=True)


if __name__ == "__main__":
    install()
