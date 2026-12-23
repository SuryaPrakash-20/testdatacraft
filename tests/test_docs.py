"""Keep the documentation honest: every command, path and code sample in the README must work."""

import re
from pathlib import Path

import typer.main

import testdatacraft
from testdatacraft.cli import app

ROOT = Path(__file__).parent.parent
README = (ROOT / "README.md").read_text(encoding="utf-8")


def blocks(language: str) -> list[str]:
    return re.findall(rf"```{language}\n(.*?)```", README, flags=re.DOTALL)


def test_every_tdc_command_in_the_readme_exists():
    commands = set(typer.main.get_command(app).commands)
    used = set()
    for block in blocks("bash"):
        for line in block.splitlines():
            parts = line.strip().split()
            if len(parts) > 1 and parts[0] == "tdc" and not parts[1].startswith("-"):
                used.add(parts[1])
    assert used and used <= commands, used - commands


def test_every_command_is_documented():
    commands = set(typer.main.get_command(app).commands)
    documented = {
        line.split()[1]
        for block in blocks("bash")
        for line in block.splitlines()
        if line.startswith("tdc ") and not line.split()[1].startswith("-")
    }
    assert commands <= documented, commands - documented


def test_example_files_mentioned_exist():
    for path in set(re.findall(r"examples/[\w./-]+", README)):
        assert (ROOT / path).exists(), path


def test_python_samples_run(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    namespace: dict = {}
    samples = blocks("python")
    assert samples
    for sample in samples:
        exec(compile(sample, "README.md", "exec"), namespace)  # noqa: S102


def test_diagram_and_sections_present():
    assert "```mermaid" in README and "flowchart" in README
    for heading in ("## Quick start", "## How it works", "## Limitations", "## Development"):
        assert heading in README


def test_changelog_matches_version():
    changelog = (ROOT / "CHANGELOG.md").read_text(encoding="utf-8")
    assert f"## {testdatacraft.__version__}" in changelog


def test_top_level_api():
    for name in testdatacraft.__all__:
        assert hasattr(testdatacraft, name)
