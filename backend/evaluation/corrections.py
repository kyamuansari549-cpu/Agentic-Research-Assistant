"""Replay first drafts through one repair cycle with a permissive mock reviewer."""
import json
import statistics
import time
from unittest.mock import patch

import tiktoken

from app.agents import critic, writer
from evaluation.replay import CASES


def profile():
    rows = []
    enc = tiktoken.get_encoding("cl100k_base")
    for repeat in range(3):
        for query, claim, passage, counter, unsafe in CASES:
            sources = [dict(id=f"S{i}", title="Study", url=f"https://example.org/{i}", passage=text)
                       for i, text in enumerate([passage, "Methods.", "Background.", "History.", counter or "Notes."], 1)]
            state = dict(query=query, evidence=sources, options={"mode": "deep"})
            prompts, outputs = [], []
            original = claim + " [S1]."
            corrected = (counter or passage).rstrip(".") + (" [S5]." if counter else " [S1].")

            def respond(system, prompt, *, task, original=original, corrected=corrected,
                        prompts=prompts, outputs=outputs, **kwargs):
                prompts.append(system + prompt)
                answer = {"critic": '{"verdict":"APPROVE","issues":[]}', "writer": original,
                          "repair": json.dumps({"1": corrected})}[task]
                outputs.append(answer)
                return answer

            with patch.object(writer, "call_llm", respond), patch.object(critic, "call_llm", respond):
                start = time.perf_counter()
                state.update(writer.writer_node(state))
                state.update(critic.critic_node(state))
                if state["review_status"] == "needs_review":
                    state.update(writer.writer_node(state))
                    state.update(critic.critic_node(state))
                ms = (time.perf_counter() - start) * 1000
            rows.append(dict(repeat=repeat, question=query,
                             unsafe_approval=unsafe and state["approved"] and state["draft_report"] == original,
                             corrected=unsafe and state["approved"] and state["draft_report"] == corrected,
                             unresolved=not state["approved"], calls=len(prompts), ms=round(ms, 4),
                             input_proxy=sum(len(enc.encode(p)) for p in prompts),
                             output_proxy=sum(len(enc.encode(p)) for p in outputs)))
    times = sorted(r["ms"] for r in rows)
    totals = {key: sum(r[key] for r in rows) for key in
              ("unsafe_approval", "corrected", "unresolved", "calls", "input_proxy", "output_proxy")}
    return dict(mode="scripted offline corrections", median_ms=statistics.median(times),
                p95_ms=times[28], **totals, rows=rows)


if __name__ == "__main__":
    print(json.dumps(profile(), indent=2))
