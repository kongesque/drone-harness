"""Exercise DeepSeek HTTP contracts without credentials, network, or a vehicle."""

import json
import os
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import httpx
from openai import OpenAI

from talk_to_fly.core import bootstrap
from talk_to_fly.llm import controller, provider
from talk_to_fly.skillset import SkillSet


class DeepSeekTests(unittest.TestCase):
    def setUp(self):
        self.environment = patch.dict(os.environ, {
            "DEEPSEEK_API_KEY": "test-deepseek-key",
            "DEEPSEEK_BASE_URL": "https://api.deepseek.com",
            "PYTHON_DOTENV_DISABLED": "1",
        }, clear=True)
        self.environment.start()
        self.addCleanup(self.environment.stop)
        self.requests = []
        self.reject_stream = False
        self.transport = httpx.MockTransport(self.respond)
        self.factory = patch.object(provider, "OpenAI", side_effect=lambda **kwargs: OpenAI(
            **kwargs, http_client=httpx.Client(transport=self.transport)
        ))
        self.factory.start()
        self.addCleanup(self.factory.stop)
        self.estimator = patch.object(controller, "_count_messages_tokens_locally", return_value=42)
        self.estimator.start()
        self.addCleanup(self.estimator.stop)
        self.drone = SimpleNamespace(
            hist=[], skills=SkillSet("both"),
            get_status=lambda: "Simulated vehicle is on the ground.",
            get_status_dict=lambda: {"is_simulation": True, "armed": False, "altitude": 0},
        )

    def respond(self, request):
        self.requests.append(request)
        self.assertEqual(request.headers["authorization"], "Bearer test-deepseek-key")
        self.assertNotEqual(request.url.host, "api.openai.com")
        if request.method == "GET":
            self.assertEqual(request.url.path, "/models")
            return httpx.Response(200, json={"object": "list", "data": [
                {"id": "deepseek-flash", "object": "model", "owned_by": "deepseek"}
            ]})

        self.assertEqual(request.url.path, "/chat/completions")
        body = json.loads(request.content)
        self.assertEqual(body["model"], "deepseek-flash")
        self.assertEqual(body["thinking"], {"type": "disabled"})
        self.assertNotIn("prompt_cache_key", body)
        self.assertNotIn("prompt_cache_retention", body)
        usage = {"prompt_tokens": 100, "completion_tokens": 10, "total_tokens": 110,
                 "prompt_cache_hit_tokens": 64, "prompt_cache_miss_tokens": 36}
        if body.get("stream"):
            if self.reject_stream:
                return httpx.Response(400, json={"error": {"message": "Stream unavailable", "type": "invalid_request_error"}})
            chunks = []
            for text, finish, stats in [("tk(5);", None, None), ("ld;", None, None), ("", "stop", usage)]:
                chunk = {"id": "test-stream", "object": "chat.completion.chunk", "created": 0,
                         "model": "deepseek-flash", "choices": [{"index": 0, "delta": {"content": text}, "finish_reason": finish}],
                         "usage": stats}
                chunks.append("data: " + json.dumps(chunk) + "\n\n")
            return httpx.Response(200, headers={"content-type": "text/event-stream"},
                                  text="".join(chunks) + "data: [DONE]\n\n")

        self.assertNotIn("stream_options", body)
        content = "tk(5);ld;"
        if body.get("response_format") == {"type": "json_object"}:
            content = json.dumps({"requires_clarification": True,
                                  "clarification_question": "What altitude should I use?",
                                  "summary": "Altitude is missing.", "confidence": 0.9})
        return httpx.Response(200, json={
            "id": "test-completion", "object": "chat.completion", "created": 0,
            "model": "deepseek-flash", "usage": usage,
            "choices": [{"index": 0, "message": {"role": "assistant", "content": content}, "finish_reason": "stop"}],
        })

    def test_startup_uses_deepseek_models_endpoint(self):
        self.assertTrue(bootstrap.ping_deepseek(timeout=3))
        self.assertEqual(len(self.requests), 1)
        self.assertEqual(self.requests[0].url.host, "api.deepseek.com")

    def test_streamed_dsl_and_usage_from_final_content_chunk(self):
        tokens = []
        plan, timing = controller.plan_dsl("Take off to 5 m and land", self.drone, on_token=tokens.append)
        self.assertEqual(plan, "tk(5);ld;")
        self.assertEqual(tokens, ["tk(5);", "ld;"])
        self.assertEqual(timing.cached_tokens, 64)
        self.assertEqual(timing.total_tokens, 110)
        self.assertIsNotNone(timing.ttft_ms)
        self.assertEqual(len(self.requests), 1)  # No token-count API call.
        payload = json.loads(self.requests[0].content)
        self.assertIn("Take off to 5 m and land", payload["messages"][-1]["content"])
        self.assertIn('"is_simulation": true', payload["messages"][-1]["content"])

    def test_nonstream_dsl_uses_deepseek(self):
        plan, timing = controller.plan_dsl("Take off and land", self.drone, stream=False)
        self.assertEqual(plan, "tk(5);ld;")
        self.assertIsNone(timing.ttft_ms)
        self.assertEqual(len(self.requests), 1)

    def test_stream_failure_falls_back_on_same_provider(self):
        self.reject_stream = True
        plan, _ = controller.plan_dsl("Take off and land", self.drone)
        self.assertEqual(plan, "tk(5);ld;")
        self.assertEqual(len(self.requests), 2)
        self.assertTrue(json.loads(self.requests[0].content)["stream"])
        self.assertFalse(json.loads(self.requests[1].content)["stream"])
        self.assertTrue(all(r.url.host == "api.deepseek.com" for r in self.requests))

    def test_plan_review_requests_json_and_preserves_clarification(self):
        review = controller.review_dsl("Fly a square", "sq(5);", self.drone)
        self.assertTrue(review.requires_clarification)
        self.assertEqual(review.clarification_question, "What altitude should I use?")
        self.assertEqual(len(self.requests), 1)
        self.assertEqual(json.loads(self.requests[0].content)["response_format"], {"type": "json_object"})

    def test_reviewer_receives_prior_facts_separately_from_current_episode_log(self):
        seed = 'Partial previous execution: tk(2);mf(2);tcw(90);mf(2);'
        controller.review_dsl('Complete the remaining sides', 'tk(2);mf(2);tcw(90);mf(2);ld;',
            self.drone, execution_history=[], conversation_history=[{'role':'assistant','kind':'history_seed','content':seed}])
        payload = json.loads(self.requests[0].content)
        system, prompt = (message['content'] for message in payload['messages'])
        self.assertIn('does not\n  erase previous or partial executions', system)
        self.assertIn('Supplied prior-command context', prompt)
        self.assertIn(seed, prompt)
        self.assertIn('CURRENT episode (empty before its first action)', prompt)

    def test_missing_deepseek_key_does_not_use_openai_key(self):
        os.environ.pop("DEEPSEEK_API_KEY")
        os.environ["OPENAI_API_KEY"] = "unrelated-openai-key"
        with self.assertRaisesRegex(ValueError, "DEEPSEEK_API_KEY"):
            controller.plan_dsl("Take off", self.drone)
        self.assertEqual(self.requests, [])

    def test_example_key_is_rejected_without_a_request(self):
        os.environ["DEEPSEEK_API_KEY"] = "your_deepseek_api_key_here"
        with self.assertRaisesRegex(ValueError, "DEEPSEEK_API_KEY"):
            provider.create_client()
        self.assertEqual(self.requests, [])

    def test_custom_deepseek_base_url_is_honored(self):
        os.environ["DEEPSEEK_BASE_URL"] = "https://deepseek-gateway.example/v1"
        with provider.create_client() as client:
            self.assertEqual(str(client.base_url), "https://deepseek-gateway.example/v1/")


if __name__ == "__main__":
    unittest.main()
