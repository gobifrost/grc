import assert from "node:assert/strict";
import test from "node:test";
import { assessmentScores, method, parseProfile } from "./ig1.ts";

// Synthetic boundary cases only. No CIS lookup data.
const fixture = {
  version: method,
  snapshot: "2024-02-29",
  threshold: 6,
  indices: { fake: 42 },
  expectancy: { "42": [3, 2, 2, 1, 1] },
  safeguards: [{ ref: "test", asset: "fake", impacts: [1, 3, 2] }],
};
const profile = parseProfile(JSON.stringify(fixture));
const control = { id: "c", framework_id: "f", control_id: "test", title: "Test" };
const row = { id: "r", assessment_id: "a", control_id: "c", ig1_maturity: 2 };

test("lookup uses maturity, maximum impact and strict threshold", () => {
  for (const [i, expected] of [9, 6, 6, 3, 3].entries()) {
    const [score] = assessmentScores(profile, [control], [{ ...row, ig1_maturity: i + 1 }]);
    assert.equal(score.result?.score, expected);
    assert.equal(score.result?.band === "Catastrophic", expected === 9);
    assert.equal(score.result?.belowThreshold, expected < 6);
  }
  const higher = parseProfile(JSON.stringify({ ...fixture, threshold: 7 }));
  assert.equal(assessmentScores(higher, [control], [row])[0].result?.belowThreshold, true);
  assert.equal(assessmentScores(profile, [control], [row])[0].result?.belowThreshold, false);
});

test("status and implementation percentage cannot substitute for maturity", () => {
  for (const ig1_maturity of [undefined, null, 0, 6, 1.5, "3", true]) {
    const invalid = { ...row, ig1_maturity, status: "compliant", implementation_percentage: 100 };
    assert.equal(assessmentScores(profile, [control], [invalid])[0].reason, "Needs maturity");
  }
  const na = { ...row, status: "not_applicable" };
  assert.equal(assessmentScores(profile, [control], [na])[0].reason, "Not applicable");
});

test("missing and ambiguous mappings never produce a score", () => {
  for (const controls of [[], [control, control], [{ ...control, control_id: "other" }]]) {
    assert.equal(assessmentScores(profile, controls, [row])[0].result, undefined);
  }
  for (const rows of [[], [row, row], [{ ...row, control_id: "other" }]]) {
    assert.equal(assessmentScores(profile, [control], rows)[0].result, undefined);
  }
});

test("reject malformed, unsupported or incomplete profiles", () => {
  assert.throws(() => parseProfile(""));
  for (const patch of [
    { version: "IG2" }, { snapshot: "2025-02-29" }, { threshold: 0 }, { threshold: 10 },
    { threshold: "6" }, { indices: {} }, { indices: { fake: 41 } }, { expectancy: {} },
    { expectancy: { "42": [1, 2] } }, { expectancy: { "42": [1, 1, 1, 1, 4] } },
    { safeguards: [] }, { safeguards: [...fixture.safeguards, ...fixture.safeguards] },
    { safeguards: [{ ...fixture.safeguards[0], impacts: [1, 2, 0] }] },
    { safeguards: [{ ...fixture.safeguards[0], asset: "constructor" }] },
  ]) assert.throws(() => parseProfile(JSON.stringify({ ...fixture, ...patch })));
});
