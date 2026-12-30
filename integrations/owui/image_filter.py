"""
title: AIStation Image Commands
version: 0.1.0
"""

from typing import Literal

from pydantic import BaseModel, Field


class Filter:
    class Valves(BaseModel):
        mode: Literal["off", "commands"] = "off"
        pipe_id: str = Field(
            default="aistation_image", description="Exact installed image Pipe ID."
        )

    def __init__(self):
        self.valves = self.Valves()

    async def inlet(
        self, body: dict, __user__: dict | None = None, __metadata__: dict | None = None
    ) -> dict:
        if self.valves.mode == "off" or (__metadata__ or {}).get("task"):
            return body
        m = (body.get("messages") or [{}])[-1]
        if m.get("role") != "user":
            return body
        c = m.get("content", "")
        text = (
            c
            if isinstance(c, str)
            else next(
                (
                    x.get("text", "")
                    for x in c or []
                    if x.get("type") in ("text", "input_text")
                ),
                "",
            )
        )
        if (text.split() or [""])[0].lower() not in ("/generate", "/edit", "/combine"):
            return body
        if (__user__ or {}).get("role") != "admin":
            raise ValueError("Image commands require an administrator.")
        if not self.valves.pipe_id.strip():
            raise ValueError("Configure the image Pipe ID.")
        return {**body, "model": self.valves.pipe_id, "features": {}, "messages": [m]}
