"""Checks for generated and static website files that need no browser."""

from __future__ import annotations

import pathlib
import re
import subprocess
import sys
import tomllib
import xml.etree.ElementTree as ET

ROOT = pathlib.Path(__file__).resolve().parent.parent
WEBSITE = ROOT / "website"
SITE_URL = "https://charles2ke.github.io/aero/"


def test_api_reference_matches_the_package():
    result = subprocess.run(
        [sys.executable, str(ROOT / "scripts" / "build_api_reference.py"), "--check"],
        capture_output=True,
        text=True,
    )
    assert result.returncode == 0, result.stdout + result.stderr


def test_sitemap_lists_the_published_page():
    namespace = {"sm": "http://www.sitemaps.org/schemas/sitemap/0.9"}
    root = ET.parse(WEBSITE / "sitemap.xml").getroot()
    assert [loc.text for loc in root.findall("sm:url/sm:loc", namespace)] == [SITE_URL]


def test_opensearch_uses_the_page_search_parameter():
    namespace = {"os": "http://a9.com/-/spec/opensearch/1.1/"}
    root = ET.parse(WEBSITE / "opensearch.xml").getroot()
    url = root.find("os:Url[@type='text/html']", namespace)
    assert url.get("template") == SITE_URL + "?q={searchTerms}"


def test_readme_images_exist():
    readme = (ROOT / "README.md").read_text(encoding="utf-8")
    paths = re.findall(r"!\[[^\]]*\]\(([^)\s]+)\)|<img[^>]*\ssrc=\"([^\"]+)\"", readme)
    local = [a or b for a, b in paths if not (a or b).startswith(("http://", "https://"))]
    assert local, "README.md should show the website screenshots"
    missing = [path for path in local if not (ROOT / path).is_file()]
    assert not missing, f"README.md links to missing images: {missing}"


def test_ci_input_includes_every_runtime_mcp_and_units_requirement():
    # Dependabot recompiles the lock from requirements-ci.in alone.
    project = tomllib.loads((ROOT / "pyproject.toml").read_text())["project"]
    required = (
        project["dependencies"]
        + project["optional-dependencies"]["mcp"]
        + project["optional-dependencies"]["units"]
    )
    listed = (ROOT / "requirements-ci.in").read_text().splitlines()
    assert set(required) <= set(listed)


def test_installation_requests_minimum_matches_pyproject():
    project = tomllib.loads((ROOT / "pyproject.toml").read_text())["project"]
    requests_minimum = next(
        requirement.split(">=", 1)[1]
        for requirement in project["dependencies"]
        if requirement.startswith("requests")
    )
    website = (WEBSITE / "index.html").read_text(encoding="utf-8")
    assert f"<code>requests</code> {requests_minimum} or newer" in website
