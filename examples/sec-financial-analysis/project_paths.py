"""Shared paths for report builds and validation results."""

import os
from pathlib import Path


PROJECT_ROOT = Path(__file__).resolve().parent
OUTPUT_DIR = Path(os.environ.get(
    "SEC_FINANCIAL_ANALYSIS_OUTPUT",
    PROJECT_ROOT / "outputs",
))
EVIDENCE_DIR = Path(os.environ.get(
    "SEC_FINANCIAL_ANALYSIS_EVIDENCE",
    PROJECT_ROOT / "evidence",
))
CHATBOT_EVIDENCE_DIR = EVIDENCE_DIR / "chatbot"
