import assert from "node:assert/strict";
import test from "node:test";
import { category } from "./ig1.ts";

test("review filters use the workflow decision, including custom thresholds", () => {
  const result = { score: 6, index: 42, expectancy: 2, impacts: [1, 3, 1], band: "Needs review", below_threshold: false };
  assert.equal(category({ result }), "review");
  assert.equal(category({ result: { ...result, band: "Below threshold", below_threshold: true } }), "below");
  assert.equal(category({ result: null }), "unrated");
});
