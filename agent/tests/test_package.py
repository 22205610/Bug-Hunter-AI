import re

import bughunter_agent


def test_version_is_semver() -> None:
    assert re.fullmatch(r"\d+\.\d+\.\d+", bughunter_agent.__version__)
