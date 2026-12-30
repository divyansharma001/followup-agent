"""Reads playbook.json and fills in the email text."""

import json
import re
from datetime import date
from pathlib import Path

from pydantic import BaseModel, Field, field_validator, model_validator

from app.config import ROOT

ALLOWED = {"contact_name", "invoice_no", "amount_inr", "due_date"}
PLACEHOLDER = re.compile(r"\{(\w*)\}")


class Step(BaseModel):
    step: int
    name: str = Field(min_length=1)
    day: int = Field(ge=0)
    subject: str = Field(min_length=1)
    body: str = Field(min_length=1)
    body_if_replied: str | None = None

    @field_validator("subject", "body", "body_if_replied")
    @classmethod
    def _known_placeholders(cls, text):
        unknown = set(PLACEHOLDER.findall(text or "")) - ALLOWED
        if unknown:
            raise ValueError(f"unknown placeholders: {sorted(unknown)}")
        return text


class Playbook(BaseModel):
    steps: list[Step] = Field(min_length=1)

    @model_validator(mode="after")
    def _in_order(self):
        if [s.step for s in self.steps] != list(range(1, len(self.steps) + 1)):
            raise ValueError("steps must be numbered 1, 2, 3 and so on")
        days = [s.day for s in self.steps]
        if days[0] != 0 or any(b <= a for a, b in zip(days, days[1:])):
            raise ValueError("days must start at 0 and go up")
        return self


def load(path: Path = ROOT / "playbook.json") -> Playbook:
    return Playbook(**json.loads(path.read_text()))


def rupees(paise: int) -> str:
    """Indian grouping: 13028000 paise is 1,30,280."""
    whole, part = divmod(paise, 100)
    head, tail = str(whole)[:-3], str(whole)[-3:]
    groups = []
    while head:
        groups.insert(0, head[-2:])
        head = head[:-2]
    text = ",".join([*groups, tail])
    return f"{text}.{part:02d}" if part else text


def long_date(day: date) -> str:
    return f"{day.day} {day:%B %Y}"


def fill(step: Step, *, contact_name: str, invoice_no: str, unpaid_paise: int,
         due_date: date, has_replied: bool) -> tuple[str, str]:
    values = {
        "contact_name": contact_name,
        "invoice_no": invoice_no,
        "amount_inr": rupees(unpaid_paise),
        "due_date": long_date(due_date),
    }
    body = step.body_if_replied if has_replied and step.body_if_replied else step.body

    def put(text: str) -> str:
        return PLACEHOLDER.sub(lambda m: values[m[1]], text)

    return put(step.subject), put(body)
