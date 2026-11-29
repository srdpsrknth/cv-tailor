"""A stand-in model provider for the e2e server, so drafting needs no key and costs nothing.

``install()`` replaces ``services.provider.build_provider``. The stub answers the portal-answers
prompt from the questions inside it: a question that mentions relocation gets "needs facts",
every other one gets a short draft that cites the posting.
"""
from __future__ import annotations

import json


def install() -> None:
    from services import provider as provider_module

    class Stub(provider_module.Provider):
        name = "openrouter"

        def generate(self, prompt, *, schema=None, max_tokens=None, model=None):
            payload = json.loads(prompt.rsplit("\n", 1)[1])
            answers = []
            for question in payload["questions"]:
                if "relocat" in question["text"].lower():
                    answers.append({"question_id": question["id"], "text": "",
                                    "evidence_ids": [], "missing_facts": ["Where you would relocate from"]})
                else:
                    answers.append({"question_id": question["id"],
                                    "text": f"Stub draft: I own the dbt project work that this question asks about.",
                                    "evidence_ids": ["posting"], "missing_facts": []})
            return provider_module.ProviderResponse(
                json.dumps({"answers": answers}), 400, 120, reported_cost_usd=0.0021, reported_model="stub")

    provider_module.build_provider = lambda config, api_key=None: Stub()
