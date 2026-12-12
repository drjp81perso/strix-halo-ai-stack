#!/usr/bin/env python3
"""Tests for generated long-context llama.cpp policy."""
from pathlib import Path
import importlib.util
import sys
import unittest
import yaml

ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location("renderer", ROOT / "scripts/render-config.py")
renderer = importlib.util.module_from_spec(SPEC)
assert SPEC.loader
sys.modules[SPEC.name] = renderer
SPEC.loader.exec_module(renderer)


class LongContextPolicyTests(unittest.TestCase):
    def test_enabled_chat_models_use_cache_policy(self):
        config = yaml.safe_load(renderer.render())
        required = (
            "--ctx-size 1048576", "--fit-ctx 524288", "--cache-type-k q8_0", "--cache-type-v q8_0",
            "--cache-ram 8192", "--ctx-checkpoints 64",
            "--checkpoint-min-step 4096", "--cache-reuse 256",
            "--batch-size 4096", "--ubatch-size 1024",
        )
        for model_id, model in config["models"].items():
            command = model.get("cmd", "")
            if "llama-server" not in command or "--embedding" in command or "--reranking" in command:
                continue
            with self.subTest(model_id):
                for value in required:
                    self.assertIn(value, command)

    def test_runtime_floor_cannot_exceed_context(self):
        original = renderer.load_yaml_source
        def load(path, text=None):
            data = original(path, text)
            if path == renderer.REGISTRY:
                model = next(item for item in data['models'] if item.get('enabled'))
                model['runtime_definition']['cmd'] = 'llama-server --ctx-size 32768 --fit-ctx 524288'
            return data
        renderer.load_yaml_source = load
        try:
            with self.assertRaises(ValueError):
                renderer.render()
        finally:
            renderer.load_yaml_source = original

    def test_retrieval_models_keep_task_specific_context(self):
        config = yaml.safe_load(renderer.render())
        self.assertIn("--ctx-size 32768", config["models"]["retrieval/embedding"]["cmd"])
        self.assertIn("--ctx-size 32768", config["models"]["retrieval/reranker"]["cmd"])


if __name__ == "__main__":
    unittest.main()
