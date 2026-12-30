"""
title: AIStation Image Router
version: 0.1.1
description: Dedicated image endpoint. Use current-turn images in source, reference order.
"""

import asyncio
import base64
import io
import json
import secrets
import uuid
from typing import Literal
from urllib.parse import urlsplit

import httpx
from PIL import Image, ImageOps, ImageStat
from pydantic import BaseModel, Field

LIMIT = 16 * 1024 * 1024


class Invalid(ValueError):
    pass


def check(ok, message):
    if not ok:
        raise Invalid(message)


def clean(data, policy="allow"):
    check(0 < len(data) <= LIMIT, "Invalid image length or image exceeds 16 MiB.")
    with Image.open(io.BytesIO(data), formats=["PNG", "JPEG", "WEBP"]) as im:
        check(
            im.width * im.height <= 16000000 and not im.is_animated,
            "Use a still image up to 16 MP.",
        )
        rgb = ImageOps.exif_transpose(im).convert("RGB")
        rgb.info.clear()
        if policy != "allow":
            check(
                rgb.getbbox() is not None,
                "Black result. Check ComfyUI history before retrying.",
            )
            if policy == "reject_flat":
                check(
                    max(ImageStat.Stat(rgb).stddev) >= 5,
                    "Low-contrast result withheld. Check ComfyUI history before retrying.",
                )
            if policy == "reject_uniform":
                check(any(a != b for a, b in rgb.getextrema()), "Uniform result.")
        out = io.BytesIO()
        rgb.save(out, "PNG")
        check(out.tell() <= LIMIT, "PNG exceeds 16 MiB.")
        return out.getvalue()


def parse(body, mode):
    msg = (body.get("messages") or [{}])[-1]
    check(msg.get("role") == "user", "Provide a current user request.")
    c = msg.get("content")
    parts = [{"type": "text", "text": c}] if isinstance(c, str) else c or []
    text = []
    images = []
    for x in parts:
        if x["type"] in ("text", "input_text"):
            text.append(x["text"])
            continue
        check(x["type"] in ("image_url", "input_image"), "Unsupported attachment.")
        url = x["image_url"]
        url = url["url"] if isinstance(url, dict) else url
        header, _, raw = url.partition(",")
        check(
            header.lower()
            in (
                "data:image/jpeg;base64",
                "data:image/png;base64",
                "data:image/webp;base64",
            )
            and len(raw) <= LIMIT * 4 // 3 + 4,
            "Expected an inline PNG, JPEG or WebP from WebUI.",
        )
        images.append(raw)
        check(len(images) <= 2, "At most two images are supported.")
    prompt = "\n".join(text).strip()
    words = prompt.split(maxsplit=1)
    cmd = words[0].lower() if words else ""
    expected = ("/generate", "/edit", "/combine")[len(images)]
    if cmd.startswith("/") or mode == "commands":
        check(
            cmd == expected,
            "Use /generate with no image, /edit with one, /combine with two.",
        )
        prompt = words[1] if len(words) > 1 else ""
    check(prompt and len(prompt) <= 8000, "Supply an instruction of 1–8000 characters.")
    return prompt, images


EDIT = '{"76":{"class_type":"LoadImage","inputs":{"image":""}},"94":{"class_type":"SaveImage","inputs":{"filename_prefix":"AIStation","images":["92:105",0]}},"92:101":{"class_type":"KSamplerSelect","inputs":{"sampler_name":"euler"}},"92:102":{"class_type":"Flux2Scheduler","inputs":{"steps":4,"width":["92:114",0],"height":["92:114",1]}},"92:103":{"class_type":"CFGGuider","inputs":{"cfg":1.0,"model":["92:107",0],"positive":["92:124",0],"negative":["92:125",0]}},"92:104":{"class_type":"SamplerCustomAdvanced","inputs":{"noise":["92:106",0],"guider":["92:103",0],"sampler":["92:101",0],"sigmas":["92:102",0],"latent_image":["92:113",0]}},"92:105":{"class_type":"VAEDecode","inputs":{"samples":["92:104",0],"vae":["92:110",0]}},"92:106":{"class_type":"RandomNoise","inputs":{"noise_seed":42}},"92:107":{"class_type":"UNETLoader","inputs":{"unet_name":"flux-2-klein-4b-fp8.safetensors","weight_dtype":"default"}},"92:108":{"class_type":"CLIPLoader","inputs":{"clip_name":"qwen_3_4b.safetensors","type":"flux2","device":"default"}},"92:109":{"class_type":"CLIPTextEncode","inputs":{"text":"","clip":["92:108",0]}},"92:110":{"class_type":"VAELoader","inputs":{"vae_name":"flux2-vae.safetensors"}},"92:111":{"class_type":"ImageScaleToTotalPixels","inputs":{"upscale_method":"nearest-exact","megapixels":1.0,"resolution_steps":1,"image":["76",0]}},"92:85":{"class_type":"ImageScaleToTotalPixels","inputs":{"upscale_method":"nearest-exact","megapixels":1.0,"resolution_steps":1,"image":["128",0]}},"92:112:115":{"class_type":"ReferenceLatent","inputs":{"conditioning":["92:86",0],"latent":["92:112:116",0]}},"92:112:116":{"class_type":"VAEEncode","inputs":{"pixels":["92:111",0],"vae":["92:110",0]}},"92:112:117":{"class_type":"ReferenceLatent","inputs":{"conditioning":["92:109",0],"latent":["92:112:116",0]}},"92:84:118":{"class_type":"ReferenceLatent","inputs":{"conditioning":["92:112:115",0],"latent":["92:84:119",0]}},"92:84:119":{"class_type":"VAEEncode","inputs":{"pixels":["92:85",0],"vae":["92:110",0]}},"92:84:120":{"class_type":"ReferenceLatent","inputs":{"conditioning":["92:112:117",0],"latent":["92:84:119",0]}},"92:86":{"class_type":"ConditioningZeroOut","inputs":{"conditioning":["92:109",0]}},"92:113":{"class_type":"EmptyFlux2LatentImage","inputs":{"width":["92:114",0],"height":["92:114",1],"batch_size":1}},"92:114":{"class_type":"GetImageSize","inputs":{"image":["92:111",0]}},"92:124":{"class_type":"ComfySwitchNode","inputs":{"switch":["92:126",0],"on_false":["92:112:117",0],"on_true":["92:84:120",0]}},"92:125":{"class_type":"ComfySwitchNode","inputs":{"switch":["92:126",0],"on_false":["92:112:115",0],"on_true":["92:84:118",0]}},"92:126":{"class_type":"PrimitiveBoolean","inputs":{"value":false}},"128":{"class_type":"LoadImage","inputs":{"image":""}}}'


def generation():
    # Reuse Klein 4B without either reference path.
    g = json.loads(EDIT)
    for k in list(g):
        if k in (
            "76",
            "128",
            "92:85",
            "92:111",
            "92:114",
            "92:124",
            "92:125",
            "92:126",
        ) or k.startswith(("92:84:", "92:112:")):
            del g[k]
    g["92:103"]["inputs"].update(positive=["92:109", 0], negative=["92:86", 0])
    for k in ("92:102", "92:113"):
        g[k]["inputs"].update(width=1024, height=1024)
    return json.dumps(g)


def graph(v, prompt, names):
    edit = bool(names)
    g = json.loads(v.edit_json if edit else v.generation_json)

    def put(address, value, kind):
        k, _, field = address.rpartition(".")
        check(
            g.get(k, {}).get("class_type") == kind and field in g[k]["inputs"],
            "Check Valve address: " + address,
        )
        g[k]["inputs"][field] = value

    out = v.edit_output if edit else v.generation_output
    check(
        [k for k, n in g.items() if n["class_type"] == "SaveImage"] == [out],
        "Configure exactly one SaveImage output.",
    )
    loaders = {k for k, n in g.items() if n["class_type"] == "LoadImage"}
    if edit:
        check(
            len(loaders) == 2 and v.source != v.reference,
            "Expected distinct source and reference loaders.",
        )
        put(v.source, names[0], "LoadImage")
        put(v.reference, names[-1], "LoadImage")
        put(v.switch, len(names) == 2, "PrimitiveBoolean")
    else:
        check(not loaders, "Generation cannot use saved image loaders.")
    put(v.edit_prompt if edit else v.generation_prompt, prompt, "CLIPTextEncode")
    put(
        v.edit_seed if edit else v.generation_seed,
        v.seed if v.seed_mode == "fixed" else secrets.randbits(50),
        "RandomNoise",
    )
    for node in g.values():
        for x in node["inputs"].values():
            if isinstance(x, list):
                check(len(x) == 2 and x[0] in g, "Dangling workflow link.")
    return g, out


async def execute(client, v, prompt, raw):
    graph(v, prompt, ["pending"] * len(raw))
    blobs = [
        await asyncio.to_thread(clean, base64.b64decode(x, validate=True)) for x in raw
    ]
    names = []
    for blob in blobs:
        r = await client.post(
            "upload/image",
            files={"image": (uuid.uuid4().hex + ".png", blob, "image/png")},
        )
        r.raise_for_status()
        name = r.json()["name"]
        check(
            name and "/" not in name and chr(92) not in name,
            "Unexpected upload result.",
        )
        names.append(name)
    g, out = graph(v, prompt, names)
    r = await client.post("prompt", json={"prompt": g})
    r.raise_for_status()
    job = str(uuid.UUID(r.json()["prompt_id"]))
    while True:
        r = await client.get("history/" + job)
        r.raise_for_status()
        entry = r.json().get(job)
        if entry:
            break
        await asyncio.sleep(1)
    check(
        entry["status"]["status_str"] == "success",
        "ComfyUI execution failed. Inspect job " + job,
    )
    images = entry.get("outputs", {}).get(out, {}).get("images", [])
    check(
        len(images) == 1 and images[0].get("type") == "output",
        "Expected one saved output.",
    )
    params = {k: images[0][k] for k in ("filename", "subfolder", "type")}
    data = bytearray()
    async with client.stream("GET", "view", params=params) as response:
        response.raise_for_status()
        async for chunk in response.aiter_bytes():
            check(len(data) + len(chunk) <= LIMIT, "Oversize result.")
            data.extend(chunk)
    return await asyncio.to_thread(clean, bytes(data), v.validation)


class Pipe:
    class Valves(BaseModel):
        enabled: bool = False
        base_url: str = Field(
            default="",
            description="Trusted ComfyUI server root, without /api. No credentials.",
        )
        mode: Literal["commands", "automatic"] = "commands"
        operations: Literal["all", "generation", "editing", "single_only"] = "all"
        seed_mode: Literal["fixed", "random"] = "fixed"
        seed: int = Field(default=42, ge=0, le=2**53 - 1)
        validation: Literal[
            "reject_flat", "reject_black", "reject_uniform", "allow"
        ] = "reject_black"
        timeout_seconds: int = Field(default=300, ge=10, le=1800)
        edit_json: str = Field(
            default=EDIT,
            description="Trusted Super Edit API export",
            json_schema_extra={"input": {"type": "textarea"}},
        )
        generation_json: str = Field(
            default=generation(),
            description="Trusted generation API export",
            json_schema_extra={"input": {"type": "textarea"}},
        )
        source: str = "76.image"
        reference: str = "128.image"
        switch: str = "92:126.value"
        edit_prompt: str = "92:109.text"
        edit_seed: str = "92:106.noise_seed"
        edit_output: str = "94"
        generation_prompt: str = "92:109.text"
        generation_seed: str = "92:106.noise_seed"
        generation_output: str = "94"

    def __init__(self):
        self.valves = self.Valves()

    async def pipe(
        self, body: dict, __user__: dict | None = None, __task__=None, __files__=None
    ) -> str:
        if __task__:
            return ""
        v = self.valves.model_copy()
        try:
            check(
                v.enabled and (__user__ or {}).get("role") == "admin",
                "Image router disabled or admin access required.",
            )
            url = urlsplit(v.base_url)
            check(
                url.scheme in ("http", "https")
                and url.hostname
                and not (url.username or url.password or url.query or url.fragment),
                "Configure a trusted ComfyUI root URL.",
            )
            prompt, raw = parse(body, v.mode)
            n = len(raw)
            check(
                not __files__ or len(__files__) == n,
                "Attachment count mismatch. Use inline images only.",
            )
            check(
                n
                in {
                    "all": [0, 1, 2],
                    "generation": [0],
                    "editing": [1, 2],
                    "single_only": [1],
                }[v.operations],
                "Operation disabled.",
            )
            async with asyncio.timeout(v.timeout_seconds):
                async with httpx.AsyncClient(
                    base_url=v.base_url.rstrip("/") + "/api/",
                    trust_env=False,
                    follow_redirects=False,
                    timeout=30,
                ) as client:
                    data = await execute(client, v, prompt, raw)
            return (
                "![AIStation result](data:image/png;base64,"
                + base64.b64encode(data).decode()
                + ")"
            )
        except Invalid as e:
            return str(e)
        except (TimeoutError, httpx.TimeoutException):
            return "Timed out. The job may still run. Check ComfyUI before retrying."
        except httpx.HTTPStatusError as e:
            return f"ComfyUI HTTP {e.response.status_code}. Check the endpoint and workflow."
        except (
            ValueError,
            TypeError,
            OSError,
            KeyError,
            AttributeError,
            httpx.HTTPError,
            Image.DecompressionBombError,
        ):
            return "Image request failed. Verify image encoding, workflow mapping and ComfyUI history."
