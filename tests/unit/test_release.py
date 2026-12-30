import json
import re
import tomllib
from pathlib import Path

ROOT = Path(__file__).parents[2]


def test_compose_files_run_the_version_being_built_and_release_please_bumps_them():
    version = tomllib.loads((ROOT / "pyproject.toml").read_text())["project"]["version"]
    config = json.loads((ROOT / "release-please-config.json").read_text())
    listed = [entry["path"] for entry in config["packages"]["."]["extra-files"]]
    composes = {str(p.relative_to(ROOT)) for d in ("deploy", "docker") for p in (ROOT / d).rglob("*compose*.yml")
                if "relayd:" in p.read_text()}
    assert composes == set(listed)
    for name in listed:
        lines = (ROOT / name).read_text().splitlines()
        for number, line in enumerate(lines):
            tag = re.search(r"relayd:([\d.]+)", line)
            if tag:
                assert tag[1] == version, line
                assert "x-release-please-version" in line or "x-release-please-start-version" in lines[number - 1]
