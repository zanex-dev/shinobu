import importlib.util
import io
import json
import unittest
import urllib.error
from pathlib import Path
from unittest.mock import Mock, patch

spec = importlib.util.spec_from_file_location("shadow_distill", Path(__file__).parents[1] / "distill_runner.py")
runner = importlib.util.module_from_spec(spec)
spec.loader.exec_module(runner)

ENV = {"DISTILL_ENDPOINT": "https://example.invalid/v1/chat/completions",
       "DISTILL_MODEL": "example-model", "DISTILL_API_KEY": "test-key"}


def response(content):
    return io.BytesIO(json.dumps({"choices": [{"message": {"content": content}}]}).encode())


class DistillTests(unittest.TestCase):
    def test_busy_window_needs_no_configuration_or_network(self):
        with patch.dict(runner.os.environ, {}, clear=True), patch.object(runner.urllib.request, "urlopen") as send:
            for idle in (False, None, "true", 1):
                self.assertIsNone(runner.distill("summary", idle=idle))
            send.assert_not_called()

    def test_single_json_turn_and_no_history_reuse(self):
        result = {"memories": ["A general preference"], "next_intents": ["Review the draft"]}
        with patch.dict(runner.os.environ, ENV, clear=True), patch.object(
            runner.urllib.request, "urlopen", side_effect=lambda *a, **k: response(json.dumps(result))
        ) as send:
            self.assertEqual(runner.distill("first", idle=True), result)
            self.assertEqual(runner.distill("second", idle=True), result)
        for index, call in enumerate(send.call_args_list):
            request = call.args[0]
            self.assertEqual(request.full_url, ENV["DISTILL_ENDPOINT"])
            self.assertEqual(request.get_header("Authorization"), "Bearer test-key")
            body = json.loads(request.data)
            self.assertEqual(body["model"], "example-model")
            self.assertEqual(body["response_format"], {"type": "json_object"})
            self.assertFalse(body["stream"])
            self.assertEqual([m["role"] for m in body["messages"]], ["system", "user"])
            self.assertEqual(body["messages"][1]["content"], ("first", "second")[index])
            self.assertEqual(call.kwargs["timeout"], 30)

    def test_invalid_json_or_output_schema_is_rejected(self):
        for content in (None, [], "not json", "[]", "{}", '{"memories": [], "next_intents": [1]}',
                        '{"memories": [], "next_intents": [], "action": "run"}'):
            with self.subTest(content=content), patch.dict(runner.os.environ, ENV, clear=True), patch.object(
                runner.urllib.request, "urlopen", side_effect=lambda *a, **k: response(content)
            ):
                with self.assertRaises(ValueError):
                    runner.distill("summary", idle=True)

    def test_configuration_input_and_http_failures_are_visible(self):
        with patch.dict(runner.os.environ, {}, clear=True):
            with self.assertRaisesRegex(ValueError, "DISTILL_"):
                runner.distill("summary", idle=True)
        for endpoint in ("file:///tmp/model", "http://example.invalid/chat", "https://user:password@example.invalid/chat"):
            with patch.dict(runner.os.environ, {**ENV, "DISTILL_ENDPOINT": endpoint}, clear=True):
                with self.assertRaises(ValueError):
                    runner.distill("summary", idle=True)
        with patch.dict(runner.os.environ, ENV, clear=True), patch.object(
            runner.urllib.request, "urlopen", side_effect=urllib.error.URLError("offline")
        ):
            with self.assertRaises(urllib.error.URLError):
                runner.distill("summary", idle=True)
        for value in (None, "", [], 42):
            with self.subTest(value=value), self.assertRaises(ValueError):
                runner.distill(value, idle=True)

    def test_opt_in_hook_registration_and_unsubscribe(self):
        bus = Mock()
        plugin = runner.ShadowDistillPlugin()
        plugin.register_hooks(bus)
        name, callback = bus.on.call_args.args
        self.assertEqual(name, "shadow_distill_idle")
        with patch.object(runner, "distill", return_value={"memories": [], "next_intents": []}) as run:
            self.assertEqual(callback({"text": "approved excerpt", "idle": True}), run.return_value)
            run.assert_called_once_with("approved excerpt", idle=True)
        plugin.close()
        bus.on.return_value.assert_called_once_with()


if __name__ == "__main__":
    unittest.main()
