/**
 * "Shall I remember that?" (T2.20).
 *
 * `F15-memory.md` §4.2's second path in: a proposal Scout makes, which saves
 * nothing until the user says yes. The line is shown in full and unedited,
 * because what the user is agreeing to is these exact words -- a card that
 * summarised them would be asking about something else.
 *
 * Ignoring it is an answer too, and the rule is already the right way round: a
 * proposal nobody answers is never saved. So there is no timer here and no
 * default button.
 */
import type { JSX } from "react";

import type { MemoryProposedPayload } from "../ipc/generated";

export interface MemoryProposalProps {
  proposal: MemoryProposedPayload;
  onAnswer: (proposalId: string, approved: boolean) => void;
}

export function MemoryProposal({ proposal, onAnswer }: MemoryProposalProps): JSX.Element {
  return (
    <aside
      data-testid="memory-proposal"
      aria-label="Remember this?"
      className="absolute inset-x-4 top-4 rounded-xl bg-neutral-900/95 p-3 text-neutral-100 shadow-lg"
    >
      <p className="text-xs text-neutral-400">Remember this?</p>
      <p data-testid="proposal-content" className="mt-1 text-sm">
        {proposal.content}
      </p>
      {proposal.source !== null && (
        <p data-testid="proposal-source" className="mt-1 text-xs text-amber-300">
          Suggested after reading: {proposal.source}
        </p>
      )}
      <div className="mt-2 flex gap-2 text-xs">
        <button
          type="button"
          aria-label="Remember it"
          onClick={() => {
            onAnswer(proposal.proposal_id, true);
          }}
          className="rounded bg-neutral-700 px-2 py-1"
        >
          Remember it
        </button>
        <button
          type="button"
          aria-label="Do not remember it"
          onClick={() => {
            onAnswer(proposal.proposal_id, false);
          }}
          className="px-2 py-1 text-neutral-300"
        >
          No
        </button>
      </div>
    </aside>
  );
}
