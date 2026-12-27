// The parts every screen is made of: named, described, and usable by keyboard.

import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import { Button } from "./Button";
import { SelectField, Switch, TextField } from "./Field";
import { Notice } from "./Notice";
import { Card, Panel } from "./Surface";

afterEach(cleanup);

describe("a button", () => {
  it("does not send a form unless it is told to", () => {
    render(<Button>Allow</Button>);
    expect(screen.getByRole("button", { name: "Allow" }).getAttribute("type")).toBe("button");
  });

  it("is at least 32 px high in every kind, and only the primary one has the accent", () => {
    render(
      <>
        <Button kind="primary">One</Button>
        <Button>Two</Button>
        <Button kind="quiet">Three</Button>
      </>,
    );
    const classes = screen.getAllByRole("button").map((each) => each.className.split(" "));
    expect(classes.every((each) => each.includes("min-h-8"))).toBe(true);
    expect(classes.map((each) => each.includes("accent"))).toEqual([true, false, false]);
  });
});

describe("a field", () => {
  it("is found by its name and read with its help and its problem", () => {
    render(<TextField label="Your name" help="Scout greets you with it." problem="It is empty." />);
    const field = screen.getByLabelText("Your name");
    const said = (field.getAttribute("aria-describedby") ?? "")
      .split(" ")
      .map((id) => document.getElementById(id)?.textContent);
    expect(said).toEqual(["Scout greets you with it.", "It is empty."]);
    expect(field.getAttribute("aria-invalid")).toBe("true");
    expect(screen.getByRole("alert").textContent).toBe("It is empty.");
  });

  it("points at nothing when there is nothing to read", () => {
    render(<TextField label="Your name" />);
    const field = screen.getByLabelText("Your name");
    expect(field.hasAttribute("aria-describedby")).toBe(false);
    expect(field.hasAttribute("aria-invalid")).toBe(false);
  });

  it("offers a list and passes on what was chosen from it", () => {
    const chosen = vi.fn();
    render(
      <SelectField
        label="Language"
        value="auto"
        options={[
          { value: "auto", label: "Auto" },
          { value: "en", label: "English" },
        ]}
        onChange={chosen}
      />,
    );
    fireEvent.change(screen.getByLabelText("Language"), { target: { value: "en" } });
    expect(chosen).toHaveBeenCalledExactlyOnceWith("en");
  });
});

describe("a switch", () => {
  it("says its name and whether it is on, and asks for the other", () => {
    const changed = vi.fn();
    render(<Switch label="Spoken replies" help="Text is shown either way." on onChange={changed} />);
    const control = screen.getByRole("switch", { name: "Spoken replies" });
    expect(control.getAttribute("aria-checked")).toBe("true");
    fireEvent.click(control);
    expect(changed).toHaveBeenCalledExactlyOnceWith(false);
  });
});

describe("a surface", () => {
  it("is a region with its title as its name", () => {
    render(
      <Panel title="Activity">
        <Card label="Today">nothing yet</Card>
      </Panel>,
    );
    expect(screen.getByRole("region", { name: "Activity" })).toBeTruthy();
    expect(screen.getByRole("region", { name: "Today" })).toBeTruthy();
  });
});

it("announces a problem, and leaves a note to be read in its turn", () => {
  render(
    <>
      <Notice kind="problem">That key was refused.</Notice>
      <Notice>This applies from the next start.</Notice>
    </>,
  );
  expect(screen.getAllByRole("alert")).toHaveLength(1);
  expect(screen.getByRole("note").textContent).toBe("This applies from the next start.");
});
