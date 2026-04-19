"""Shared fixtures for accelerator tests using the local (pandas) platform."""
from __future__ import annotations

import pandas as pd
import pytest

from accelerators.core.local_platform import LocalPlatform
from accelerators.core.platform import TableRef


@pytest.fixture
def platform() -> LocalPlatform:
    return LocalPlatform({})


@pytest.fixture
def benefits_df() -> pd.DataFrame:
    return pd.DataFrame({
        "claim_id": [1, 2, 3, 4, 5, 6],
        "citizen_id": [100, 101, 102, 103, None, 105],
        "ssn": ["123-45-6789", "987-65-4321", "111-22-3333", "invalid", "555-66-7777", "222-33-4444"],
        "email": ["a@b.gov", "c@d.gov", "not-email", "e@f.gov", "g@h.gov", "i@j.gov"],
        "status": ["APPROVED", "PENDING", "DENIED", "OTHER", "APPROVED", "PENDING"],
        "amount": [100.0, 250.5, -50.0, 999.99, 1500.0, 75.0],
        "county_code": ["A", "B", "A", "C", "B", "A"],
    })


@pytest.fixture
def populated_platform(platform: LocalPlatform, benefits_df: pd.DataFrame) -> LocalPlatform:
    ref = TableRef.parse("gov.bronze.benefits")
    platform.write_table(benefits_df, ref, mode="overwrite")
    return platform
