import { cleanup, render, screen } from "@testing-library/react";
import { afterEach, expect, test } from "vitest";

import App from "./App";

afterEach(() => {
  cleanup();
});

test("renders the shell root", () => {
  render(<App />);
  expect(screen.getByTestId("scout-root")).toBeDefined();
});

test("renders nothing inside the root yet", () => {
  render(<App />);
  // T0.4 is one empty window. The orb and panels arrive with F9 and F17.
  expect(screen.getByTestId("scout-root").childElementCount).toBe(0);
});
