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
      className="arrive rounded-card border border-hairline bg-raised p-3"
    >
      <p className="text-label text-quiet">Remember this?</p>
      <p data-testid="proposal-content" className="mt-1 text-label">
        {proposal.content}
      </p>
      {proposal.source !== null && (
        <p data-testid="proposal-source" className="mt-1 text-label text-asking">
          Suggested after reading: {proposal.source}
        </p>
      )}
      <div className="mt-2 flex gap-2 text-label">
        <button
          type="button"
          aria-label="Remember it"
          onClick={() => {
            onAnswer(proposal.proposal_id, true);
          }}
          className="rounded-card border border-edge bg-raised px-2 py-1"
        >
          Remember it
        </button>
        <button
          type="button"
          aria-label="Do not remember it"
          onClick={() => {
            onAnswer(proposal.proposal_id, false);
          }}
          className="px-2 py-1 text-quiet"
        >
          No
        </button>
      </div>
    </aside>
  );
}
