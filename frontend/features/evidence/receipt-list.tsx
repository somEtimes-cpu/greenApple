"use client";

import { Component, createRef, type ReactNode } from "react";
import { prefersReducedMotion } from "../../lib/motion";
import { withViewTransition } from "../../lib/navigation-transition";
import type { EvidenceSummary } from "./contracts";
import { receiptCapture, receiptMorphing } from "./receipt-motion";

type Props = {
  // null holds the rendered cards during the upload's existing refresh/read sequence.
  rows: EvidenceSummary[] | null;
  upload: { id: string; origin: HTMLElement | null } | null;
  children: (bundle: EvidenceSummary) => ReactNode;
};

export class ReceiptList extends Component<Props, { rows: EvidenceSummary[] }> {
  state = { rows: this.props.rows ?? [] };
  private list = createRef<HTMLUListElement>();
  private capture?: ReturnType<typeof receiptCapture>;
  private transition?: ViewTransition;
  private presenting = false;
  private mounted = true;

  componentDidUpdate(previous: Props) {
    if (previous.rows !== this.props.rows && !this.presenting) this.present();
  }

  private present() {
    const rows = this.props.rows;
    if (!rows || rows === this.state.rows) return;
    const changed =
      rows.map((row) => row.id).join() !== this.state.rows.map((row) => row.id).join();
    const upload = this.props.upload;
    const inserting =
      upload &&
      rows.some((row) => row.id === upload.id) &&
      !this.state.rows.some((row) => row.id === upload.id);
    if (
      !changed ||
      (!this.state.rows.length && !inserting) ||
      !document.startViewTransition ||
      prefersReducedMotion() ||
      receiptMorphing() ||
      document.documentElement.dataset.navigationTransition
    ) {
      this.setState({ rows });
      return;
    }
    this.presenting = true;
    this.capture = receiptCapture({
      list: this.list.current,
      ...(inserting ? { id: upload.id, origin: upload.origin, destination: "card" as const } : {}),
    });
    this.transition = withViewTransition(() => {
      if (this.mounted) this.setState({ rows: this.props.rows ?? rows });
    }, this.capture);
    const settled = () => {
      this.presenting = false;
      if (this.mounted) this.present();
    };
    if (this.transition) void this.transition.finished.then(settled, settled);
    else settled();
  }

  componentWillUnmount() {
    this.mounted = false;
    this.transition?.skipTransition();
    this.capture?.cleanup();
  }

  render() {
    return (
      <ul
        className="receipt-list"
        aria-label="Receipt bundles"
        ref={this.list}
        hidden={!this.state.rows.length}
      >
        {this.state.rows.map((bundle) => (
          <li key={bundle.id}>{this.props.children(bundle)}</li>
        ))}
      </ul>
    );
  }
}
