// A pretend build, to see the office without starting a real one. About 75 seconds, then it starts again.
"use strict";
const LOG = "Session logging", FB = "Session feedback";
const T = ["Save a workout", "Log a set", "Finish a session"];
const tasks = (done) => T.map((title, i) => ({ id: `T${i + 1}`, title, status: i < done ? "done" : "pending" }));
const plan = (a, b, done = 0) => [
  { title: LOG, status: a, reason: "", tasks: a === "building" ? tasks(done) : [] },
  { title: FB, status: b, reason: "", tasks: [] },
];
const work = (role, bubble, changes, model = "sonnet", attempt = 0) => ({ mode: "working", active: { role, bubble, model, attempt }, changes });

const SCENES = [
  [6, work("scoper", "Reading the project", [])],
  [6, work("drafter", `Writing the specs: ${LOG}, ${FB}`, plan("drafted", "drafted"), "opus")],
  [7, work("critic", `Reviewing the specs: ${LOG}, ${FB}`, plan("drafted", "drafted"), "opus")],
  [6, { mode: "asking", active: null, note: `Your approval is needed: ${LOG}`, changes: plan("drafted", "drafted") }],
  [5, work("planner", `Planning: ${LOG}`, plan("building", "drafted"), "opus")],
  [5, work("plancritic", `Checking the plan: ${LOG}`, plan("building", "drafted"), "opus")],
  [5, work("tester", `Writing the tests: ${LOG}`, plan("building", "drafted"))],
  [5, work("builder", `Writing the code: ${T[0]}`, plan("building", "drafted"), "sonnet", 1)],
  [4, work("checks", "Running your check: tests", plan("building", "drafted"), "")],
  [5, work("builder", `Writing the code: ${T[1]}`, plan("building", "drafted", 1), "opus", 2)],
  [5, work("builder", `Writing the code: ${T[2]}`, plan("building", "drafted", 2), "sonnet", 1)],
  [6, work("reviewer", `Reviewing the code: ${LOG}`, plan("building", "drafted", 3), "opus")],
  [5, work("builder", `Writing the tests and the code: ${FB}`, plan("done", "building"))],
  [6, { mode: "review", active: null, note: "Built. The request is waiting for your review.", changes: plan("done", "done") }],
];

function at(ms) {
  const total = SCENES.reduce((n, [s]) => n + s, 0) * 1000;
  let t = ms % total, i = 0;
  while (t >= SCENES[i][0] * 1000) t -= SCENES[i++][0] * 1000;
  return { title: "Demo: log a workout", since: Date.now() - t, note: "", cost: 0, url: "", pid: 0, demo: true, ...SCENES[i][1] };
}

module.exports = { at, SCENES };
