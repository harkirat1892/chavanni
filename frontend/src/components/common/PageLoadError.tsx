import React from "react";
import { resetFailedLazyLoads } from "../../lib/lazyRetry";
import { RightPanel } from "../shell/RightPanel";

interface PageLoadErrorBoundaryProps {
  /** Changing this value clears a previous load error (for example when the user switches tabs). */
  resetKey?: string;
  /** Show the error in the slide-over panel on phones instead of beside the page. */
  panel?: { title: string; onClose: () => void };
  children: React.ReactNode;
}

interface PageLoadErrorBoundaryState {
  error: Error | null;
  unreachable: boolean;
}

/**
 * Catches a failed page/chunk import (for example an old tab asking for a file an update replaced,
 * or the server being temporarily unreachable) and shows a clear message instead of a blank screen.
 */
export class PageLoadErrorBoundary extends React.Component<
  PageLoadErrorBoundaryProps,
  PageLoadErrorBoundaryState
> {
  state: PageLoadErrorBoundaryState = { error: null, unreachable: false };
  private probeSeq = 0;

  static getDerivedStateFromError(error: Error): Partial<PageLoadErrorBoundaryState> {
    const offlineNow = typeof navigator !== "undefined" && navigator.onLine === false;
    return { error, unreachable: offlineNow };
  }

  componentDidCatch(error: Error) {
    console.error("Page failed to load", error);
    void this.probeServerReachability();
  }

  componentDidUpdate(prevProps: PageLoadErrorBoundaryProps) {
    if (this.state.error && prevProps.resetKey !== this.props.resetKey) {
      this.probeSeq += 1;
      resetFailedLazyLoads();
      this.setState({ error: null, unreachable: false });
    }
  }

  componentWillUnmount() {
    this.probeSeq += 1;
  }

  private async probeServerReachability() {
    if (typeof fetch !== "function") return;
    const seq = ++this.probeSeq;
    try {
      const res = await fetch("/api/auth/status", { method: "GET", cache: "no-store" });
      if (seq !== this.probeSeq || !this.state.error) return;
      const proxyDown = res.status === 502 || res.status === 503 || res.status === 504;
      this.setState({ unreachable: proxyDown });
    } catch {
      if (seq !== this.probeSeq || !this.state.error) return;
      this.setState({ unreachable: true });
    }
  }

  private handleRetry = () => {
    this.probeSeq += 1;
    resetFailedLazyLoads();
    this.setState({ error: null, unreachable: false });
  };

  render() {
    if (!this.state.error) return this.props.children;
    const unreachable = this.state.unreachable;
    const message = (
      <div
        role="alert"
        className={`cv-card p-6 space-y-3 text-center ${this.props.panel ? "" : "max-w-xl mx-auto"}`}
      >
        <h2 className="text-[17px] font-semibold text-[var(--cv-ink)]">
          {unreachable ? "Chavanni can't be reached" : "This page could not be loaded"}
        </h2>
        <p className="text-[13px] text-[var(--cv-ink-muted)] leading-relaxed">
          {unreachable
            ? "Check that the server is running, then try again."
            : "An update may have replaced the app files while this tab was open. Reload to get the latest version."}
        </p>
        {unreachable ? (
          <button
            type="button"
            onClick={this.handleRetry}
            className="inline-flex items-center justify-center px-4 py-2 rounded-[2px] bg-[var(--cv-accent)] hover:bg-[var(--cv-accent-hover)] text-[var(--cv-accent-ink)] text-[13px] font-semibold"
          >
            Try again
          </button>
        ) : (
          <button
            type="button"
            onClick={() => window.location.reload()}
            className="inline-flex items-center justify-center px-4 py-2 rounded-[2px] bg-[var(--cv-accent)] hover:bg-[var(--cv-accent-hover)] text-[var(--cv-accent-ink)] text-[13px] font-semibold"
          >
            Reload page
          </button>
        )}
      </div>
    );
    if (!this.props.panel) return message;
    return (
      <RightPanel open title={this.props.panel.title} onClose={this.props.panel.onClose}>
        {message}
      </RightPanel>
    );
  }
}
