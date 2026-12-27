/**
 * How much Scout was used, and how well it went (F23 §4.5, T3.17).
 *
 * Everything here was counted on this laptop and stays on it. The panel shows
 * what the core worked out and decides nothing by it.
 *
 * The chart is also a table: a bar is a height, and a height cannot be read out
 * loud or checked.
 */
import { useState, type JSX, type ReactNode } from "react";

import {
  ROUTE_WORDS,
  SPANS,
  dayText,
  seconds,
  summarise,
  type Span,
  type Usage,
  type UsageDay,
} from "./usage";

export interface UsagePanelProps {
  /** Null until the core has answered. */
  usage: Usage | null;
  /** The privacy switches, which come first. */
  children?: ReactNode;
  onClose: () => void;
}

export function UsagePanel({ usage, children, onClose }: UsagePanelProps): JSX.Element {
  const [span, setSpan] = useState<Span>(7);
  const nothing = usage?.days.every((each) => each.commands === 0) ?? false;

  return (
    <section
      data-testid="usage-panel"
      aria-label="Usage and privacy"
      className="absolute inset-x-4 bottom-4 max-h-[90%] overflow-y-auto rounded-xl bg-neutral-900/95 p-4 text-neutral-100 shadow-lg"
    >
      <header className="mb-2 flex items-center justify-between">
        <h2 className="text-sm font-medium">Usage and privacy</h2>
        <button type="button" aria-label="Close usage" onClick={onClose} className="text-xs">
          Close
        </button>
      </header>

      {children}
      {usage === null ? (
        <p className="text-sm text-neutral-400">Counting...</p>
      ) : (
        <>
          {nothing ? (
            <p data-testid="no-usage" className="text-sm text-neutral-400">
              No commands yet. The numbers start with your first one.
            </p>
          ) : (
            <Numbers usage={usage} span={span} onSpan={setSpan} />
          )}
          <Tokens usage={usage} />
        </>
      )}
      <p className="mt-3 text-xs text-neutral-400">These numbers are counted on this laptop and never leave it.</p>
    </section>
  );
}

function Numbers({
  usage,
  span,
  onSpan,
}: {
  usage: Usage;
  span: Span;
  onSpan: (span: Span) => void;
}): JSX.Element {
  const summary = summarise(usage, span);
  return (
    <>
      <div role="group" aria-label="Span" className="mb-3 flex gap-2">
        {SPANS.map((each) => (
          <button
            key={each.days}
            type="button"
            aria-pressed={each.days === span}
            onClick={() => {
              onSpan(each.days);
            }}
            className={`rounded px-2 py-1 text-xs ${each.days === span ? "bg-neutral-600" : "bg-neutral-800"}`}
          >
            {each.name}
          </button>
        ))}
      </div>

      <dl className="grid grid-cols-2 gap-3">
        <Tile name={span === 1 ? "Commands" : "Commands a day"}>
          {span === 1 ? String(summary.commands) : summary.perDay.toFixed(1)}
        </Tile>
        <Tile name="Finished without a problem">
          {summary.okPercent === null ? "None yet" : `${String(summary.okPercent)}%`}
        </Tile>
      </dl>

      {span === 1 ? null : <Bars days={summary.days} />}

      <h3 className="mt-4 text-xs font-medium">Typical time</h3>
      {summary.routes.length === 0 ? (
        <p data-testid="no-times" className="text-xs text-neutral-400">
          No times are kept for these days.
        </p>
      ) : (
        <ul className="text-xs text-neutral-300">
          {summary.routes.map((each) => (
            <li key={each.route} className="flex justify-between gap-3">
              <span>{ROUTE_WORDS[each.route] ?? each.route}</span>
              <span>
                {seconds(each.medianMs)}{" "}
                <span className="text-neutral-400">
                  (middle of {each.commands} {each.commands === 1 ? "command" : "commands"})
                </span>
              </span>
            </li>
          ))}
        </ul>
      )}
      <p className="mt-1 text-xs text-neutral-400">Commands that waited for your answer are left out.</p>
    </>
  );
}

function Tile({ name, children }: { name: string; children: string }): JSX.Element {
  return (
    <div className="rounded-lg bg-neutral-800 p-3">
      <dt className="text-xs text-neutral-400">{name}</dt>
      <dd className="text-xl font-semibold">{children}</dd>
    </div>
  );
}

function Tokens({ usage }: { usage: Usage }): JSX.Element | null {
  const used = usage.days.at(-1)?.tokens ?? 0;
  if (usage.budget === null) return null;
  return (
    <div className="mt-4 text-xs">
      <label htmlFor="usage-tokens">
        Tokens today: {used.toLocaleString()} of {usage.budget.toLocaleString()}
      </label>
      <meter
        id="usage-tokens"
        // Left alone, an empty one is drawn as a white strip, which looks full.
        className="mt-1 block h-2 w-full appearance-none [&::-webkit-meter-bar]:h-2 [&::-webkit-meter-bar]:rounded-full [&::-webkit-meter-bar]:border-0 [&::-webkit-meter-bar]:bg-neutral-700 [&::-webkit-meter-bar]:bg-none [&::-webkit-meter-optimum-value]:rounded-full [&::-webkit-meter-optimum-value]:bg-[#338ced] [&::-webkit-meter-optimum-value]:bg-none"
        min={0}
        max={usage.budget}
        value={Math.min(used, usage.budget)}
      />
    </div>
  );
}

const WIDTH = 300;
const HEIGHT = 72;

/** Commands on each day. One series, so its name is the title and not a legend. */
function Bars({ days }: { days: UsageDay[] }): JSX.Element {
  const most = Math.max(1, ...days.map((each) => each.commands));
  const slot = WIDTH / Math.max(1, days.length);
  const bar = Math.min(24, slot - 2);
  const first = days[0];
  const last = days.at(-1);
  return (
    <figure className="mt-4">
      <figcaption className="text-xs font-medium">
        Commands on each day <span className="text-neutral-400">(most: {most})</span>
      </figcaption>
      <svg viewBox={`0 0 ${String(WIDTH)} ${String(HEIGHT)}`} className="mt-2 w-full" aria-hidden="true">
        {days.map((each, index) => {
          const height = (each.commands / most) * (HEIGHT - 2);
          return (
            <g key={each.day}>
              <title>{`${dayText(each.day)}: ${String(each.commands)}`}</title>
              <rect x={index * slot} y={0} width={slot} height={HEIGHT} fill="transparent" />
              <path d={column(index * slot + (slot - bar) / 2, bar, height)} fill="#338ced" />
            </g>
          );
        })}
        <line x1={0} x2={WIDTH} y1={HEIGHT} y2={HEIGHT} stroke="#525252" />
      </svg>
      <div className="flex justify-between text-xs text-neutral-400" aria-hidden="true">
        <span>{first === undefined ? "" : dayText(first.day)}</span>
        <span>{last === undefined ? "" : dayText(last.day)}</span>
      </div>
      <details className="mt-1 text-xs">
        <summary>As a table</summary>
        <table className="w-full text-left">
          <thead>
            <tr>
              <th scope="col">Day</th>
              <th scope="col">Commands</th>
              <th scope="col">Without a problem</th>
            </tr>
          </thead>
          <tbody>
            {days.map((each) => (
              <tr key={each.day}>
                <th scope="row" className="font-normal">
                  {dayText(each.day)}
                </th>
                <td>{each.commands}</td>
                <td>{each.ok}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </details>
    </figure>
  );
}

/** A column standing on the baseline, rounded only at the top. */
function column(x: number, width: number, height: number): string {
  if (height <= 0) return "";
  const round = Math.min(4, width / 2, height);
  const top = HEIGHT - height;
  return [
    `M${String(x)} ${String(HEIGHT)}`,
    `V${String(top + round)}`,
    `Q${String(x)} ${String(top)} ${String(x + round)} ${String(top)}`,
    `H${String(x + width - round)}`,
    `Q${String(x + width)} ${String(top)} ${String(x + width)} ${String(top + round)}`,
    `V${String(HEIGHT)}Z`,
  ].join("");
}
