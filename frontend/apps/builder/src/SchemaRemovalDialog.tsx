import { useEffect, useRef } from "react";

import type { SchemaRemovalPlan } from "./schemaRemoval";

interface Props {
  plan: SchemaRemovalPlan;
  onCancel: () => void;
  onConfirm: () => void;
}

export function SchemaRemovalDialog({ plan, onCancel, onConfirm }: Props) {
  const dialogRef = useRef<HTMLElement>(null);
  const cancelRef = useRef<HTMLButtonElement>(null);

  useEffect(() => {
    cancelRef.current?.focus();
  }, []);

  return (
    <div className="bs-dialog-backdrop">
      <section
        ref={dialogRef}
        className="bs-dialog bs-schema-removal-dialog"
        role="alertdialog"
        aria-modal="true"
        aria-labelledby="bs-schema-removal-title"
        aria-describedby="bs-schema-removal-summary"
        tabIndex={-1}
        onKeyDown={(event) => {
          if (event.key === "Escape") {
            event.preventDefault();
            onCancel();
            return;
          }
          if (event.key !== "Tab") return;
          const dialog = dialogRef.current;
          if (!dialog) return;
          const focusable = Array.from(dialog.querySelectorAll<HTMLElement>(
            'button:not([disabled]), [href], input:not([disabled]), select:not([disabled]), textarea:not([disabled]), [tabindex]:not([tabindex="-1"])',
          ));
          const first = focusable[0];
          const last = focusable[focusable.length - 1];
          if (!first || !last) {
            event.preventDefault();
            dialog.focus();
            return;
          }
          const active = document.activeElement;
          if (event.shiftKey && (active === first || !dialog.contains(active))) {
            event.preventDefault();
            last.focus();
          } else if (!event.shiftKey && (active === last || !dialog.contains(active))) {
            event.preventDefault();
            first.focus();
          }
        }}
      >
        <h2 id="bs-schema-removal-title">{plan.title}</h2>
        <p className="bs-schema-removal-subject">{plan.subject}</p>
        <p id="bs-schema-removal-summary">{plan.summary}</p>
        {plan.references.length > 0 && (
          <div className="bs-schema-removal-blockers" role="alert">
            <strong>{plan.blockerTitle ?? "Powiązane elementy:"}</strong>
            <ul>
              {plan.references.map((reference) => <li key={reference}>{reference}</li>)}
            </ul>
          </div>
        )}
        <div className="bs-dialog-actions">
          <button ref={cancelRef} type="button" onClick={onCancel}>Anuluj</button>
          <button type="button" className="bs-danger" disabled={!plan.canConfirm} onClick={onConfirm}>
            {plan.confirmLabel}
          </button>
        </div>
      </section>
    </div>
  );
}
