import { expect, it } from "vitest";

import { ORB_VIEWS, nameOf } from "./state";

it("AC2: every state has words of its own, for somebody who cannot see the orb", () => {
  expect(ORB_VIEWS).toHaveLength(8);
  expect(new Set(ORB_VIEWS.map(nameOf)).size).toBe(8);
});
