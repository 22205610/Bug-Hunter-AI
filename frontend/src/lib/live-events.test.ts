import { readdirSync, readFileSync } from "node:fs";
import { resolve } from "node:path";

import { describe, expect, it } from "vitest";

import { EMPTY, applyEvents, bugList, describeAction, parseEvent, readEvent, type RunEvent } from "./live-events";

const EXAMPLES = resolve(__dirname, "../../../docs/architecture/examples/run-event");
const load = (kind: "valid" | "invalid") =>
  readdirSync(resolve(EXAMPLES, kind)).map((name) => [name, JSON.parse(readFileSync(resolve(EXAMPLES, kind, name), "utf8"))] as const);

describe("parseEvent agrees with the contract's examples", () => {
  it.each(load("valid"))("accepts %s", (_, example) => {
    expect(parseEvent(example)).toEqual(example);
  });

  it.each(load("invalid"))("rejects %s", (_, example) => {
    expect(parseEvent(example)).toBeNull();
  });

  it.each([null, "text", [], { run_id: "x" }])("rejects %j", (value) => {
    expect(parseEvent(value)).toBeNull();
  });
});

describe("readEvent", () => {
  const RUN_ID = "3f1c2b8e-6a0d-4c7e-9b1a-2d4e6f8a0b1c";
  it("keeps the seq of an event it cannot show, so no gap stays open", () => {
    expect(readEvent({ run_id: RUN_ID, seq: 7, ts: "x", type: "run.paused", data: {} })).toEqual({ seq: 7, type: "skipped" });
    expect(applyEvents(EMPTY, [{ seq: 1, type: "skipped" }]).state.lastSeq).toBe(1);
  });

  it("returns real events as they are and rejects anything without a run and seq", () => {
    const ok = { run_id: RUN_ID, seq: 1, ts: "2026-12-07T10:00:00Z", type: "run.status", data: { status: "queued" } };
    expect(readEvent(ok)).toEqual(ok);
    expect(readEvent({ run_id: "nope", seq: 1 })).toBeNull();
    expect(readEvent({ run_id: RUN_ID, seq: 0 })).toBeNull();
    expect(readEvent("text")).toBeNull();
  });
});

const RUN = "3f1c2b8e-6a0d-4c7e-9b1a-2d4e6f8a0b1c";
const SHOT = "9a8b7c6d-5e4f-4a3b-8c2d-1e0f9a8b7c6d";
const ts = "2026-12-07T10:00:00Z";
const step = (seq: number, index: number, screenshot = true): RunEvent => ({
  run_id: RUN,
  seq,
  ts,
  type: "step.completed",
  data: {
    index,
    url: "http://demo-site:8080/",
    action: { type: "scroll", direction: "down", reasoning: "see more" },
    outcome: "success",
    duration_ms: 1200,
    ...(screenshot ? { screenshot_id: SHOT } : {}),
  },
});
const bug = (seq: number, id: string, severity: "critical" | "low", occurrences = 1): RunEvent => ({
  run_id: RUN,
  seq,
  ts,
  type: "bug.found",
  data: { bug_id: id, title: `Bug ${id.slice(0, 4)}`, category: "network", severity, occurrences },
});

describe("applyEvents", () => {
  it("builds the view in seq order: status, steps, latest screenshot, bugs, end", () => {
    const events: RunEvent[] = [
      { run_id: RUN, seq: 1, ts, type: "run.status", data: { status: "running", message: "started" } },
      step(2, 0),
      bug(3, "11111111-1111-4111-8111-111111111111", "low"),
      step(4, 1, false),
      { run_id: RUN, seq: 5, ts, type: "run.finished", data: { status: "completed", steps: 2, bugs: 1 } },
    ];
    const { state, missing } = applyEvents(EMPTY, [...events].reverse());
    expect(missing).toBe(false);
    expect(state.lastSeq).toBe(5);
    expect(state.status).toBe("completed");
    expect(state.message).toBe("started");
    expect(state.steps.map((s) => s.index)).toEqual([0, 1]);
    expect(state.screenshotId).toBe(SHOT); // step 2 had none: the last screenshot stays
    expect(state.screenshotStep?.index).toBe(0);
    expect(Object.keys(state.bugs)).toHaveLength(1);
    expect(state.finished).toEqual({ status: "completed", steps: 2, bugs: 1 });
  });

  it("skips events it has applied (a replay after a reconnect)", () => {
    const once = applyEvents(EMPTY, [step(1, 0), step(2, 1)]).state;
    const again = applyEvents(once, [step(1, 0), step(2, 1), step(3, 2)]);
    expect(again.state.steps.map((s) => s.index)).toEqual([0, 1, 2]);
  });

  it("stops at a gap and says something is missing", () => {
    const { state, missing } = applyEvents(EMPTY, [step(1, 0), step(3, 2)]);
    expect(missing).toBe(true);
    expect(state.lastSeq).toBe(1);
    expect(state.steps).toHaveLength(1);
  });

  it("updates a bug found again", () => {
    const id = "22222222-2222-4222-8222-222222222222";
    const { state } = applyEvents(EMPTY, [bug(1, id, "low"), bug(2, id, "low", 3)]);
    expect(bugList(state)).toHaveLength(1);
    expect(bugList(state)[0].occurrences).toBe(3);
  });
});

describe("bugList", () => {
  it("puts the most severe first, then the earliest", () => {
    const a = "aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa";
    const b = "bbbbbbbb-bbbb-4bbb-8bbb-bbbbbbbbbbbb";
    const c = "cccccccc-cccc-4ccc-8ccc-cccccccccccc";
    const { state } = applyEvents(EMPTY, [bug(1, a, "low"), bug(2, b, "critical"), bug(3, c, "low")]);
    expect(bugList(state).map((x) => x.bug_id)).toEqual([b, a, c]);
  });
});

describe("describeAction", () => {
  it.each([
    [{ type: "click", element_id: "e-3fa2c1" }, "Clicked e-3fa2c1"],
    [{ type: "click" }, "Clicked an element"],
    [{ type: "type", element_id: "e-1", text: "abc", submit: true }, 'Typed "abc" into e-1 and submitted'],
    [{ type: "type", text: "{{password}}" }, 'Typed "{{password}}" into a field'],
    [{ type: "type", element_id: "e-1", text: "x".repeat(100) }, `Typed "${"x".repeat(79)}…" into e-1`],
    [{ type: "fill", fields: [{ element_id: "e-1", value: "Ada" }, { element_id: "e-2", value: "a@b.c" }] }, "Filled in 2 fields and submitted the form"],
    [{ type: "fill", fields: [{ element_id: "e-1", value: "x" }], submit: false }, "Filled in 1 field"],
    [{ type: "fill" }, "Filled in 0 fields and submitted the form"],
    [{ type: "select", element_id: "e-2", option: "Blue" }, 'Chose "Blue" in e-2'],
    [{ type: "navigate", url: "/cart" }, "Went to /cart"],
    [{ type: "back" }, "Went back"],
    [{ type: "scroll", direction: "up" }, "Scrolled up"],
    [{ type: "scroll" }, "Scrolled down"],
    [{ type: "finish" }, "Finished exploring"],
    [{ type: "none" }, "No action"],
  ] as const)("%j", (action, text) => {
    expect(describeAction(action)).toBe(text);
  });

describe("describeAction with the element's name", () => {
  it.each([
    [{ type: "click", element_id: "e-3fa2c1" }, "Sign in", 'Clicked "Sign in"'],
    [{ type: "type", element_id: "e-1", text: "a@b.c", submit: true }, "Email", 'Typed "a@b.c" into "Email" and submitted'],
    [{ type: "select", element_id: "e-2", option: "M" }, "Size", 'Chose "M" in "Size"'],
    [{ type: "fill", fields: [{ element_id: "e-1", value: "x" }] }, "Contact", 'Filled in 1 field of "Contact" and submitted the form'],
    [{ type: "click", element_id: "e-1" }, "x".repeat(100), `Clicked "${"x".repeat(59)}…"`],
    [{ type: "navigate", url: "/cart" }, "Cart", "Went to /cart"],
  ] as const)("%j named %s", (action, target, text) => {
    expect(describeAction(action, target)).toBe(text);
  });
});

describe("step events with a target", () => {
  const step = (data: Record<string, unknown>) => ({
    run_id: "3f1c2b8e-6a0d-4c7e-9b1a-2d4e6f8a0b1c",
    seq: 2,
    ts: "2026-12-05T10:00:04Z",
    type: "step.completed",
    data: { index: 1, url: "http://x/", action: { type: "click" }, outcome: "success", duration_ms: 1, ...data },
  });
  it("keeps a valid target and refuses a wrong one", () => {
    expect(parseEvent(step({ target: "Sign in" }))).not.toBeNull();
    expect(parseEvent(step({ target: 5 }))).toBeNull();
    expect(parseEvent(step({ target: "x".repeat(201) }))).toBeNull();
  });
});
});
