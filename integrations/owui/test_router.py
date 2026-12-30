import base64
import io
import json
import unittest
import uuid

import httpx
from image_filter import Filter
from image_pipe import Invalid, Pipe, clean, execute, graph, parse
from PIL import Image


def png(color):
    buf = io.BytesIO()
    Image.new("RGB", (10, 10), color).save(buf, "PNG")
    return buf.getvalue()


def message(text, n=0):
    uri = "data:image/png;base64," + base64.b64encode(png("red")).decode()
    return {
        "role": "user",
        "content": [{"type": "text", "text": text}]
        + [{"type": "image_url", "image_url": {"url": uri}}] * n,
    }


class Tests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.v = Pipe.Valves()

    def test_turn(self):
        b = {"messages": [message("old", 2), message("/edit hat", 1)]}
        p, a = parse(b, "commands")
        self.assertEqual((p, len(a)), ("hat", 1))

    def test_invalid(self):
        for t, n in [
            ("/edit hat", 0),
            ("/generate cat", 1),
            ("/combine hat", 1),
            ("hat", 3),
            ("/edit", 1),
        ]:
            with self.assertRaises(Invalid):
                parse({"messages": [message(t, n)]}, "commands")

    def test_automatic(self):
        for n in range(3):
            self.assertEqual(
                len(parse({"messages": [message("hat", n)]}, "automatic")[1]), n
            )

    def test_no_remote_fetch(self):
        m = message("hat", 1)
        m["content"][1]["image_url"] = "https://example.org/test.png"
        with self.assertRaises(Invalid):
            parse({"messages": [m]}, "automatic")

    def test_transition(self):
        for names in [["A", "B"], ["C"], ["D", "E"]]:
            g, _ = graph(self.v, "hat", names)
            self.assertEqual(g["76"]["inputs"]["image"], names[0])
            self.assertEqual(g["128"]["inputs"]["image"], names[-1])
            self.assertIs(g["92:126"]["inputs"]["value"], len(names) == 2)
            self.assertEqual(g["92:109"]["inputs"]["text"], "hat")
            self.assertEqual(g["92:106"]["inputs"]["noise_seed"], 42)

    def test_generation(self):
        g, _ = graph(self.v, "cat", [])
        self.assertNotIn("128", g)
        self.assertEqual(g["92:103"]["inputs"]["positive"], ["92:109", 0])

    def test_bad_mapping(self):
        self.v.reference = "81.image"
        with self.assertRaises(Invalid):
            graph(self.v, "hat", ["A"])

    def test_black(self):
        with self.assertRaises(Invalid):
            clean(png("black"), "reject_black")

    async def test_filter(self):
        f = Filter()
        u = {"role": "admin"}
        b = {"messages": [message("/edit hat", 1)], "model": "chat"}
        self.assertIs(await f.inlet(b, u), b)
        f.valves.mode = "commands"
        self.assertEqual((await f.inlet(b, u))["model"], "aistation_image")
        b["messages"] = [message("Describe", 1)]
        self.assertIs(await f.inlet(b, u), b)

    async def test_task(self):
        p = Pipe()
        self.assertEqual(await p.pipe({}, __task__="title_generation"), "")
        self.assertIn("admin", await p.pipe({}))

    async def test_transport(self):
        job = str(uuid.uuid4())
        calls = []

        def handler(r):
            path = r.url.path
            calls.append(path)
            if path == "/api/upload/image":
                return httpx.Response(200, json={"name": "input.png"})
            if path == "/api/prompt":
                self.assertEqual(
                    json.loads(r.content)["prompt"]["128"]["inputs"]["image"],
                    "input.png",
                )
                return httpx.Response(200, json={"prompt_id": job})
            if path == "/api/history/" + job:
                return httpx.Response(
                    200,
                    json={
                        job: {
                            "status": {"status_str": "success"},
                            "outputs": {
                                "94": {
                                    "images": [
                                        {
                                            "filename": "out.png",
                                            "type": "output",
                                            "subfolder": "",
                                        }
                                    ]
                                }
                            },
                        }
                    },
                )
            self.assertEqual(path, "/api/view")
            return httpx.Response(200, content=png("blue"))

        async with httpx.AsyncClient(
            base_url="http://test/api/", transport=httpx.MockTransport(handler)
        ) as c:
            result = await execute(
                c, self.v, "hat", [base64.b64encode(png("red")).decode()]
            )
            self.assertEqual(result, png("blue"))
            self.assertEqual(len(calls), 4)

    async def test_pipe_routes(self):
        from unittest.mock import patch

        p = Pipe()
        p.valves.enabled = True
        p.valves.base_url = "http://test"
        p.valves.mode = "automatic"
        u = {"role": "admin"}
        with patch("image_pipe.execute", return_value=png("blue")) as executor:
            for count in [0, 2, 1]:
                response = await p.pipe({"messages": [message("paint", count)]}, u)
                self.assertTrue(response.startswith("![AIStation result]"), response)
                self.assertEqual(len(executor.await_args.args[-1]), count)
            await p.pipe({"messages": [message("paint", 0)]}, u, __files__=[{}])
            self.assertEqual(executor.await_count, 3)

    async def test_unauthorized(self):
        p = Pipe()
        p.valves.enabled = True
        self.assertIn("admin", await p.pipe({}, {"role": "user"}))
        f = Filter()
        f.valves.mode = "commands"
        with self.assertRaises(ValueError):
            await f.inlet({"messages": [message("/generate cat")]}, {"role": "user"})

    def test_uniform(self):
        with self.assertRaises(Invalid):
            clean(png("red"), "reject_uniform")

    def test_flat_guard(self):
        im = Image.new("RGB", (64, 64), "gray")
        im.putpixel((0, 0), (127, 126, 125))
        b = io.BytesIO()
        im.save(b, "PNG")
        with self.assertRaises(Invalid):
            clean(b.getvalue(), "reject_flat")
        self.assertTrue(clean(b.getvalue(), "reject_uniform"))
        im.paste("white", (0, 0, 32, 64))
        b = io.BytesIO()
        im.save(b, "PNG")
        self.assertTrue(clean(b.getvalue(), "reject_flat"))
