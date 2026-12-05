"""Think: ask the LLM for the next action, validate it, repair it, or fall back (FR-12, FR-13).

Invalid output never ends a run: after ``max_repairs`` failed repairs the planner picks a safe
deterministic action. Only ``ProviderChainError`` (every LLM provider down) escapes, because then
the run cannot continue (agent-design §2, "fatal error").
"""

from collections.abc import Sequence
from dataclasses import dataclass, field
from urllib.parse import urldefrag

from bughunter_agent import prompts
from bughunter_agent.actions import decoding_schema, parse_action, same_origin
from bughunter_agent.browser.observe import Snapshot
from bughunter_agent.guardrails import Guard
from bughunter_agent.llm.base import LLMProvider, LLMRequest, Message
from bughunter_agent.models import (
    Action,
    BackAction,
    ClickAction,
    Observation,
    ScrollAction,
    StepRecord,
)


@dataclass
class Decision:
    action: Action
    llm_calls: int = 0
    invalid_outputs: int = 0
    used_fallback: bool = False
    errors: list[str] = field(default_factory=list)
    replies: list[str] = field(default_factory=list)


class Planner:
    def __init__(
        self,
        llm: LLMProvider,
        base_url: str,
        guard: Guard,
        *,
        max_steps: int,
        max_repairs: int = 2,
        temperature: float = 0.2,
        history_window: int = 8,
        focus: str | None = None,
        deny_list: str = "",
    ) -> None:
        self.llm = llm
        self.base_url = base_url
        self.guard = guard
        self.max_steps = max_steps
        self.max_repairs = max_repairs
        self.temperature = temperature
        self.history_window = history_window
        self.system = prompts.system_prompt(base_url, deny_list, focus)
        self._schema = decoding_schema()

    async def decide(
        self,
        snapshot: Snapshot,
        *,
        history: Sequence[StepRecord],
        visited: Sequence[str],
        bug_titles: Sequence[str],
        seconds_left: float,
    ) -> Decision:
        observation = snapshot.observation
        text = prompts.step_prompt(
            observation,
            max_steps=self.max_steps,
            seconds_left=seconds_left,
            history=history[-self.history_window :],
            visited=visited,
            bug_titles=bug_titles,
        )
        messages: list[Message] = [Message("user", text, (snapshot.screenshot,))]
        decision = Decision(action=BackAction(reasoning="placeholder"))
        for attempt in range(self.max_repairs + 1):
            response = await self.llm.complete(
                LLMRequest(
                    system=self.system,
                    messages=tuple(messages),
                    json_schema=self._schema,
                    temperature=self.temperature,
                )
            )
            decision.llm_calls += 1
            decision.replies.append(response.text)
            result = parse_action(response.text, observation, self.base_url)
            if result.action is not None:
                decision.action = result.action
                return decision
            decision.invalid_outputs += 1
            decision.errors = result.errors
            if attempt < self.max_repairs:
                messages += [
                    Message("assistant", response.text[:2000]),
                    Message("user", prompts.repair_prompt(result.errors)),
                ]
        decision.action = self.fallback(observation, visited)
        decision.used_fallback = True
        return decision

    def fallback(self, observation: Observation, visited: Sequence[str]) -> Action:
        """An unvisited same-origin link, else scroll down, else go back (agent-design §3)."""
        seen = {urldefrag(u).url for u in visited}
        for element in observation.elements:
            if not element.href or element.disabled:
                continue
            target = urldefrag(element.href).url
            if target in seen or not same_origin(target, self.base_url):
                continue
            action = ClickAction(
                element_id=element.id,
                reasoning="Fallback after invalid LLM output: open a page not visited yet.",
                test_intent="explore",
            )
            if self.guard.check(action, observation) is None:
                return action
        viewport = observation.viewport
        if viewport.scroll_y + viewport.height < viewport.page_height:
            return ScrollAction(
                direction="down", reasoning="Fallback: scroll to see more of the page."
            )
        return BackAction(reasoning="Fallback: nothing new here, go back.")
