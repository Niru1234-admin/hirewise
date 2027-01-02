import asyncio
from contextlib import contextmanager
import json
from unittest import TestCase
from unittest.mock import patch
from uuid import uuid4

import httpx

import interview_ai as ai
from interview_materials_models import CandidateFact


class InterviewAiTests(TestCase):
    @contextmanager
    def client_patch(self, handler):
        client, async_client = httpx.Client, httpx.AsyncClient
        with (
            patch.object(ai.httpx, "Client", side_effect=lambda **settings: client(
                transport=httpx.MockTransport(handler), **settings,
            )),
            patch.object(ai.httpx, "AsyncClient", side_effect=lambda **settings: async_client(
                transport=httpx.MockTransport(handler), **settings,
            )),
        ):
            yield

    def test_preparation_uses_structured_loopback_payload_and_guard(self):
        events = []
        criterion = str(uuid4())

        @contextmanager
        def guard():
            events.append("dispatch")
            yield
            events.append("sent")

        def model(request):
            self.assertEqual(str(request.url), ai.LOCAL_CHAT)
            self.assertEqual(events, ["dispatch", "sent"])
            body = json.loads(request.content)
            self.assertFalse(body["stream"])
            context = json.loads(body["messages"][1]["content"])
            self.assertEqual(context["round_title"], "Technical discussion")
            fact = context["candidate_facts"][0]
            actions = f"actions/{fact['ref']}"
            verification = f"verification/{fact['ref']}"
            self.assertEqual(body["format"]["required"], ["criterion_1"])
            self.assertEqual(body["format"]["properties"]["criterion_1"]["enum"], [actions, verification])
            self.assertEqual(context["competencies"], [{
                "key": "criterion_1", "label": "Evidence", "description": "Links claims to observations.",
                "evidence_status": "demonstrated", "allowed_options": [actions, verification],
            }])
            self.assertEqual(fact["competency"], "criterion_1")
            self.assertEqual(fact["text"], "Used execution traces.")
            return httpx.Response(200, json={
                "done": True, "message": {"content": json.dumps({"criterion_1": actions})},
            })

        with self.client_patch(model):
            questions, _ = ai.generate_follow_ups(
                [CandidateFact(criterion_id=criterion, status="demonstrated", text="Used execution traces.")],
                [{"id": criterion, "label": "Evidence", "description": "Links claims to observations."}],
                "Technical discussion", guard,
            )
        self.assertEqual(str(questions[0].criterion_ids[0]), criterion)
        self.assertEqual(questions[0].text, "A preparation note records “Used execution traces.” "
                         "What did you personally do in that example?")

    def test_follow_up_rejects_sql_assumption_from_rubric_alone(self):
        def model(request):
            context = json.loads(json.loads(request.content)["messages"][1]["content"])
            self.assertEqual(context["competencies"][0]["evidence_status"], "missing")
            return httpx.Response(200, json={
                "done": True,
                "message": {"content": json.dumps({"questions": [{
                    "text": "Which SQL query did you run to diagnose the flaky test?",
                    "criterion_numbers": [1],
                }]})},
            })

        with self.client_patch(model), self.assertRaises(ai.DraftUnavailable):
            ai.generate_follow_ups(
                [],
                [{"id": str(uuid4()), "label": "SQL",
                  "description": "Use SQL to inspect test-run records when investigating flaky tests."}],
                "Technical discussion", None,
            )

    def test_shared_generation_keeps_plain_text_anchors_in_score_order(self):
        anchors = [
            {"value": value, "descriptor": f"Observable evidence at score {value}."}
            for value in range(6)
        ]

        def model(request):
            schema = json.loads(request.content)["format"]
            self.assertEqual(schema["$defs"]["ProposedCriterion"]["properties"]["anchors"]["items"], {
                "$ref": "#/$defs/Anchor",
            })
            return httpx.Response(200, json={
                "done": True,
                "message": {"content": json.dumps({
                    "criteria": [{"label": "Evidence", "description": "Links claims to facts.", "anchors": anchors}],
                    "questions": [{"text": "How did you test your conclusion?", "criterion_numbers": [1]}],
                })},
            })

        with self.client_patch(model):
            args = ("Investigate defects", "Technical interview", "interview")
            content, _ = asyncio.run(ai.generate_shared(*args))
            self.assertEqual([anchor.model_dump() for anchor in content.criteria[0].anchors], anchors)
            self.assertEqual(content.questions[0].criterion_ids, [content.criteria[0].id])
            anchors[0]["descriptor"] = '{"anchor":"0","description":"No evidence"}'
            with self.assertRaises(ai.DraftUnavailable):
                asyncio.run(ai.generate_shared(*args))
            anchors[0]["descriptor"] = anchors[1]["descriptor"]
            with self.assertRaises(ai.DraftUnavailable):
                asyncio.run(ai.generate_shared(*args))

    def test_rejects_malformed_oversized_incomplete_and_timed_out_generation(self):
        def timeout(_):
            raise httpx.ReadTimeout("Synthetic timeout")

        def unavailable(reply):
            return lambda _: httpx.Response(200, content=reply)

        cases = (
            timeout, unavailable(b"not JSON"), unavailable(b"x" * (ai.MAX_REPLY_BYTES + 1)),
            unavailable(b'{"done":true,"done_reason":"length"}'),
            unavailable(b'{"done":true,"message":{"content":"{}"}}'),
        )
        for handler in cases:
            with self.subTest(handler=handler), self.client_patch(handler), self.assertRaises(ai.DraftUnavailable):
                asyncio.run(ai.generate_shared("Valid role description", "Round", "interview"))

    def test_shared_deadline_is_absolute_and_releases_slot_even_with_regular_chunks(self):
        class SlowReply(httpx.AsyncByteStream):
            async def __aiter__(self):
                while True:
                    await asyncio.sleep(0.01)
                    yield b"x" * 4096

        async def run():
            with self.assertRaises(ai.DraftTimedOut):
                await ai.generate_shared("Valid role description", "Round", "interview")
            self.assertTrue(ai.MODEL_SLOT.acquire(blocking=False))
            try:
                with self.assertRaises(ai.ModelBusy):
                    await ai.generate_shared("Valid role description", "Round", "interview")
            finally:
                ai.MODEL_SLOT.release()

        with (
            patch.object(ai, "SHARED_GENERATION_SECONDS", 0.05),
            self.client_patch(lambda _: httpx.Response(200, stream=SlowReply())),
        ):
            asyncio.run(run())
