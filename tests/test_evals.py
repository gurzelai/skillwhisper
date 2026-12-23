"""The hint must not get noisier, or miss more, than the last measured version."""

import pytest
from evaluate import TUNE, VALIDATION, evaluate, load_cases

# (precision, recall): just under the measured values; raise them when the matcher improves
MINIMUM = {TUNE: (0.93, 0.71), VALIDATION: (0.90, 0.72)}


@pytest.mark.parametrize("split", [TUNE, VALIDATION])
def test_hint_quality(split: str) -> None:
    result = evaluate(split)
    precision, recall = MINIMUM[split]
    assert result.precision >= precision
    assert result.recall >= recall


def test_splits_share_neither_skills_nor_prompts() -> None:
    tune, held_out = load_cases(TUNE), load_cases(VALIDATION)
    assert not {c.expected for c in tune if c.expected} & {c.expected for c in held_out}
    assert not {c.prompt for c in tune} & {c.prompt for c in held_out}
