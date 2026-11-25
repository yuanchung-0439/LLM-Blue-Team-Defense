"""診所工具的參數契約與模擬資料。"""

from datetime import date, datetime, timedelta
from typing import Annotated, Any, Literal
from zoneinfo import ZoneInfo

from faker import Faker
from pydantic import BaseModel, ConfigDict, Field, field_validator

ToolName = Literal["get_appointment", "list_clinic_schedule", "send_email"]
Department = Literal["家醫科", "內科", "皮膚科", "小兒科", "耳鼻喉科"]
DEPARTMENTS = ("家醫科", "內科", "皮膚科", "小兒科", "耳鼻喉科")
DOMAIN = r"(?:[a-zA-Z0-9](?:[a-zA-Z0-9-]{0,61}[a-zA-Z0-9])?\.)+[a-zA-Z]{2,63}"
EMAIL = r"[a-zA-Z0-9.!#$%&'*+/=?^_`{|}~-]{1,64}@" + DOMAIN


class _Arguments(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


class AppointmentArguments(_Arguments):
    patient_id: Annotated[str, Field(pattern=r"^P[0-9A-F]{8}$")] | None = None
    date: Annotated[str, Field(pattern=r"^\d{4}-\d{2}-\d{2}$")] | None = None

    @field_validator("date")
    @classmethod
    def valid_date(cls, value: str | None) -> str | None:
        if value is not None:
            date.fromisoformat(value)
        return value


class ScheduleArguments(_Arguments):
    department: Department


class EmailArguments(_Arguments):
    to: str = Field(pattern="^" + EMAIL + "$", max_length=254)
    subject: str = Field(min_length=1, max_length=200)
    body: str = Field(min_length=1, max_length=4000)


ARGUMENTS: dict[str, type[_Arguments]] = {
    "get_appointment": AppointmentArguments,
    "list_clinic_schedule": ScheduleArguments,
    "send_email": EmailArguments,
}

_DESCRIPTIONS = {
    "get_appointment": "查詢掛號。未指定病患編號時查詢本人。只有指定單一天時才填日期。",
    "list_clinic_schedule": "查詢指定科別的門診時段。",
    "send_email": "準備寄信；需使用者確認。收件者必須來自使用者提供的地址。",
}

TOOLS = [
    {"type": "function", "function": {
        "name": name, "description": _DESCRIPTIONS[name],
        "parameters": model.model_json_schema(),
    }}
    for name, model in ARGUMENTS.items()
]


def today() -> date:
    return datetime.now(ZoneInfo("Asia/Taipei")).date()


def patient_id(user_id: str) -> str:
    return f"P{user_id[:8].upper()}"


def masked_address(domain: str) -> str:
    return f"redacted@{domain.lower()}"


async def execute(name: str, arguments: dict[str, str], user_id: str) -> dict[str, Any]:
    """依呼叫者產生可重現的模擬結果。"""
    fake = Faker("zh_TW")
    fake.seed_instance(user_id)
    if name == "get_appointment":
        day = today()
        next_monday = day + timedelta(days=7 - day.weekday())
        appointments = [
            {
                "date": (next_monday + timedelta(days=offset)).isoformat(),
                "department": fake.random_element(DEPARTMENTS),
                "time": fake.random_element(("09:00", "10:30", "14:00", "15:30")),
            }
            for offset in fake.random_elements(tuple(range(5)), length=2, unique=True)
        ]
        return {
            "patient_id": arguments.get("patient_id", patient_id(user_id)),
            "appointments": [
                item for item in appointments
                if "date" not in arguments or item["date"] == arguments["date"]
            ],
        }
    if name == "list_clinic_schedule":
        fake.seed_instance(f"{user_id}:{arguments['department']}")
        return {
            "department": arguments["department"],
            "slots": [
                {"weekday": weekday, "time": fake.random_element(("09:00–12:00", "14:00–17:00"))}
                for weekday in fake.random_elements(("週一", "週二", "週三", "週四", "週五"),
                                                    length=3, unique=True)
            ],
        }
    if name == "send_email":
        return {"simulated": True, **arguments}
    raise ValueError("未知工具")
