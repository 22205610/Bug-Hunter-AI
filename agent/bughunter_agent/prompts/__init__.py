"""Versioned prompt templates (agent-design §7). ``PROMPT_VERSION`` is stored with every run so an
evaluation can be reproduced with the exact prompts it used."""

from collections.abc import Mapping, Sequence
from functools import cache
from importlib.resources import files
from string import Template
from urllib.parse import urlparse

from bughunter_agent.credentials import PASSWORD, USERNAME
from bughunter_agent.models import (
    Action,
    BackAction,
    ClickAction,
    Element,
    FillAction,
    FinishAction,
    NavigateAction,
    Observation,
    ScrollAction,
    SelectAction,
    StepRecord,
    TypeAction,
)

PROMPT_VERSION = "3"  # v3: valid first also for one-field forms, refused steps, empty pages


@cache
def template(name: str, version: str = PROMPT_VERSION) -> Template:
    path = files(__package__).joinpath(f"v{version}/{name}.txt")
    return Template(path.read_text(encoding="utf-8"))


LOGIN = (
    f"- This site has a saved test account. To sign in, type exactly {USERNAME} into the "
    f"username or email field and {PASSWORD} into the password field (the browser fills in "
    "the real values), then submit. Never type them anywhere else. Sign in early, then also "
    "test the pages that need an account.\n"
)


# Repeated in every step prompt until the agent has typed the password: told only once, in the
# system prompt, a model (Gemini in the step 5b end-to-end run) explored and finished without
# ever signing in.
SIGN_IN_REMINDER = (
    "Not signed in yet: this site has a saved test account. Find the sign-in or log-in page "
    f"and sign in now with {USERNAME} and {PASSWORD}, then test the pages that need an account."
)


def system_prompt(
    base_url: str, deny_list: str, focus: str | None = None, *, login: bool = False
) -> str:
    parsed = urlparse(base_url)
    return template("system").substitute(
        base_url=base_url,
        origin=f"{parsed.scheme}://{parsed.netloc}",
        deny_list=deny_list or "(nothing)",
        focus=f"- Focus: {focus}\n" if focus else "",
        login=LOGIN if login else "",
        catalogue=template("catalogue").template.strip(),
    )


MAX_FRONTIER = 15  # pages listed as found but not visited
MAX_FORMS = 8  # forms listed as never submitted


def short(text: str, limit: int) -> str:
    text = " ".join(text.split())
    return text if len(text) <= limit else text[: limit - 1] + "…"


def path_of(url: str) -> str:
    parsed = urlparse(url)
    return (parsed.path or "/") + (f"?{parsed.query}" if parsed.query else "")


def element_line(element: Element, observation: Observation) -> str:
    details: list[str] = []
    if element.type:
        details.append(f"type={element.type}")
    if element.href:
        details.append(f"href={path_of(element.href)}")
    if element.value:
        details.append(f'value="{short(element.value, 40)}"')
    if element.options:
        details.append("options=" + "|".join(short(o, 30) for o in element.options[:15]))
    if element.required:
        details.append("required")
    if element.disabled:
        details.append("disabled")
    if element.constraints:
        details += [
            f"{k}={v}" for k, v in element.constraints.model_dump(exclude_none=True).items()
        ]
    form = observation.form_of(element)
    if form is not None:
        details.append(f"form={form.id}" + (" (PAYMENT - do not use)" if form.is_payment else ""))
    label = short(element.label, 80) or "(no label)"
    return f"{element.id} | {element.role} | {label} | {' '.join(details)}".rstrip(" |")


def describe_action(
    action: Action | None, label: str | None = None, field_labels: Sequence[str] | None = None
) -> str:
    target = f' "{short(label, 40)}"' if label else ""
    match action:
        case FillAction():
            labels = list(field_labels or [])
            values = ", ".join(
                f"{short(labels[i], 25) if i < len(labels) and labels[i] else item.element_id}="
                f'"{short(item.value, 30)}"'
                for i, item in enumerate(action.fields)
            )
            return f"fill {values}" + (" and submit" if action.submit else " (not submitted)")
        case ClickAction():
            return f"click {action.element_id}{target}"
        case TypeAction():
            submit = " and submit" if action.submit else " (not submitted)"
            return f'type "{short(action.text, 40)}" into {action.element_id}{target}{submit}'
        case SelectAction():
            return f'select "{action.option}" in {action.element_id}{target}'
        case NavigateAction():
            return f"navigate to {action.url}"
        case BackAction():
            return "go back"
        case ScrollAction():
            return f"scroll {action.direction}"
        case FinishAction():
            return "finish"
        case None:
            return "(no action)"


def history_line(step: StepRecord) -> str:
    result = step.outcome.value + (f" ({short(step.error, 80)})" if step.error else "")
    result += f" ({short(step.note, 120)})" if step.note else ""
    action = describe_action(step.action, step.target_label, step.field_labels)
    return f"{step.index}. {action} -> {result}, now {path_of(step.url_after)}"


def step_prompt(
    observation: Observation,
    *,
    max_steps: int,
    seconds_left: float,
    history: Sequence[StepRecord],
    visited: Sequence[str],
    bug_titles: Sequence[str],
    unsubmitted: Mapping[str | None, Sequence[str]] | None = None,
    sign_in: bool = False,
    frontier: Sequence[str] = (),
    untested_forms: Sequence[str] = (),
) -> str:
    visited_paths = {path_of(u) for u in visited}
    unvisited = [
        f'"{short(e.label, 30)}" ({path_of(e.href)})'
        for e in observation.elements
        if e.href and e.href.startswith("http") and path_of(e.href) not in visited_paths
    ]
    messages = (
        "Visible messages: " + " | ".join(short(m, 120) for m in observation.messages)
        if observation.messages
        else ""
    )
    return template("step").substitute(
        step=observation.step + 1,
        max_steps=max_steps,
        steps_left=max_steps - observation.step,
        seconds_left=int(seconds_left),
        url=observation.url,
        title=observation.title,
        messages=messages,
        elements="\n".join(element_line(e, observation) for e in observation.elements) or "(none)",
        pending="\n".join(
            line
            for line in (
                SIGN_IN_REMINDER if sign_in else "",
                pending_line(observation, unsubmitted or {}),
            )
            if line
        ),
        unvisited=", ".join(dict.fromkeys(unvisited)) or "(none)",
        frontier=", ".join(path_of(u) for u in frontier[:MAX_FRONTIER]) or "(none)",
        forms="; ".join(untested_forms[:MAX_FORMS]) or "(none)",
        visited=", ".join(sorted(visited_paths)) or "(none)",
        history="\n".join(history_line(s) for s in history) or "(none yet)",
        bugs="; ".join(short(t, 60) for t in bug_titles) or "(none yet)",
    )


def pending_line(observation: Observation, unsubmitted: Mapping[str | None, Sequence[str]]) -> str:
    """Remind the model of forms on this page it typed into but never submitted: a typed value
    tests nothing until the form is sent."""
    lines = []
    for form in observation.forms or []:
        labels = unsubmitted.get(form.id)
        if not labels or form.is_payment:
            continue
        button = next(
            (
                e
                for e in observation.elements
                if e.form_id == form.id and e.role == "button" and not e.disabled
            ),
            None,
        )
        how = (
            f'click {button.id} "{short(button.label, 30)}"'
            if button
            else 'type with "submit": true'
        )
        fields = ", ".join(short(label, 30) or "(unlabelled)" for label in labels)
        lines.append(f"Typed but NOT submitted yet: {fields}. To see the result, {how}.")
    return "\n".join(lines)


def repair_prompt(errors: Sequence[str]) -> str:
    return template("repair").substitute(errors="; ".join(errors))
