"""Think: ask the LLM for the next action, validate it, repair it, or fall back (FR-12, FR-13).

Invalid output never ends a run: after ``max_repairs`` failed repairs the planner picks a safe
deterministic action. Only ``ProviderChainError`` (every LLM provider down) escapes, because then
the run cannot continue (agent-design §2, "fatal error").
"""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from urllib.parse import urldefrag, urljoin

from bughunter_agent import prompts
from bughunter_agent.actions import ParseResult, decoding_schema, parse_action, same_origin
from bughunter_agent.browser.observe import Snapshot
from bughunter_agent.guardrails import Guard
from bughunter_agent.inputs import classify
from bughunter_agent.llm.base import DegenerateOutputError, LLMProvider, LLMRequest, Message
from bughunter_agent.models import (
    Action,
    BackAction,
    ClickAction,
    FillAction,
    NavigateAction,
    Observation,
    ScrollAction,
    SelectAction,
    StepOutcome,
    StepRecord,
    TypeAction,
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
        login: bool = False,
    ) -> None:
        self.llm = llm
        self.base_url = base_url
        self.guard = guard
        self.max_steps = max_steps
        self.max_repairs = max_repairs
        self.temperature = temperature
        self.history_window = history_window
        self.system = prompts.system_prompt(base_url, deny_list, focus, login=login)
        self._schema = decoding_schema()

    async def decide(
        self,
        snapshot: Snapshot,
        *,
        history: Sequence[StepRecord],
        visited: Sequence[str],
        bug_titles: Sequence[str],
        seconds_left: float,
        unsubmitted: Mapping[str | None, Sequence[str]] | None = None,
        sign_in: bool = False,
        frontier: Sequence[str] = (),
        untested_forms: Sequence[str] = (),
    ) -> Decision:
        observation = snapshot.observation
        text = prompts.step_prompt(
            observation,
            max_steps=self.max_steps,
            seconds_left=seconds_left,
            history=history[-self.history_window :],
            visited=visited,
            bug_titles=bug_titles,
            unsubmitted=unsubmitted,
            sign_in=sign_in,
            frontier=frontier,
            untested_forms=untested_forms,
        )
        messages: list[Message] = [Message("user", text, (snapshot.screenshot,))]
        decision = Decision(action=BackAction(reasoning="placeholder"))
        for attempt in range(self.max_repairs + 1):
            decision.llm_calls += 1
            try:
                response = await self.llm.complete(
                    LLMRequest(
                        system=self.system,
                        messages=tuple(messages),
                        json_schema=self._schema,
                        temperature=self.temperature,
                        max_output_tokens=MAX_OUTPUT_TOKENS,
                    )
                )
                reply = response.text
                result = parse_action(reply, observation, self.base_url)
                errors = result.errors
            except DegenerateOutputError:
                reply = LOOPING_REPLY
                result = ParseResult(errors=[LOOPING_ERROR])
                errors = result.errors
            decision.replies.append(reply)
            if result.action is not None:
                action = expand_placeholders(result.action)
                repeated = repeated_step(action, observation, history)
                if repeated is None:
                    decision.action = action
                    return decision
                errors = [
                    f"this action repeats step {repeated} exactly and would test nothing new; "
                    "choose another element, another value or another page"
                ]
            decision.invalid_outputs += 1
            decision.errors = errors
            if attempt < self.max_repairs:
                messages += [
                    Message("assistant", reply[:2000]),
                    Message("user", prompts.repair_prompt(errors)),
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


MAX_OUTPUT_TOKENS = 512  # one action; stops a runaway answer (LLMRequest)
LOOPING_REPLY = "(no reply: it kept repeating itself and was stopped)"
LOOPING_ERROR = (
    "your reply kept repeating the same text and was stopped; reply with one short JSON object"
)
REPEAT_WINDOW = 3


LONG_TEXT = "LONG_TEXT"
LONG_TEXT_LENGTH = 5_000


def _expand(text: str) -> str:
    return text.replace(LONG_TEXT, "A" * LONG_TEXT_LENGTH)[:10_000]


def expand_placeholders(action: Action) -> Action:
    """``LONG_TEXT`` becomes 5000 characters: small models cannot write that much reliably."""
    if isinstance(action, TypeAction) and LONG_TEXT in action.text:
        return action.model_copy(update={"text": _expand(action.text)})
    if isinstance(action, FillAction) and any(LONG_TEXT in f.value for f in action.fields):
        fields = [f.model_copy(update={"value": _expand(f.value)}) for f in action.fields]
        return action.model_copy(update={"fields": fields})
    return action


def action_key(
    action: Action, page_url: str, observation: Observation | None = None
) -> tuple[object, ...] | None:
    """What makes two actions 'the same'; ``None`` for actions that may repeat (scroll, back).

    Typing is the same when it puts the same *kind* of input (its class, e.g. ``long``,
    ``invalid-email``) into the same field: a model easily rewrites one test in new words."""
    match action:
        case ClickAction():
            return ("click", action.element_id)
        case TypeAction():
            element = observation.element(action.element_id) if observation else None
            what = classify(action.text, element) if element else action.text
            return ("type", action.element_id, what, action.submit)
        case SelectAction():
            return ("select", action.element_id, action.option)
        case FillAction():
            values = []
            for item in action.fields:
                element = observation.element(item.element_id) if observation else None
                values.append(
                    (item.element_id, classify(item.value, element) if element else item.value)
                )
            return ("fill", tuple(sorted(values)), action.submit)
        case NavigateAction():
            return ("navigate", urldefrag(urljoin(page_url, action.url)).url)
        case _:
            return None


def repeated_step(
    action: Action, observation: Observation, history: Sequence[StepRecord]
) -> int | None:
    """The index of a recent successful step on this page that did exactly the same thing.

    A small model easily loops (typing the same text into the same field again and again);
    the planner then asks for something else instead (agent-design §3)."""
    key = action_key(action, observation.url, observation)
    if key is None:
        return None
    page = urldefrag(observation.url).url
    for step in reversed(history[-REPEAT_WINDOW:]):
        if (
            step.action is not None
            and step.outcome is StepOutcome.SUCCESS
            and urldefrag(step.url_before).url == page
            and action_key(step.action, step.url_before, observation) == key
        ):
            return step.index
    return None
