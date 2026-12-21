import { Check, Copy } from "lucide-react";
import React, { useState } from "react";

export const SettingsMcpConfig: React.FC<{
  httpConfigSnippet: string;
  stdioConfigSnippet: string;
  copiedKey: string | null;
  copyFailedKey: string | null;
  copyText: (key: string, text: string) => Promise<unknown>;
}> = ({ httpConfigSnippet, stdioConfigSnippet, copiedKey, copyFailedKey, copyText }) => {
  const [mode, setMode] = useState<"http" | "stdio">("http");
  const key = mode === "http" ? "http_cfg" : "stdio_cfg";
  const snippet = mode === "http" ? httpConfigSnippet : stdioConfigSnippet;
  const title = mode === "http" ? "Remote client (HTTP)" : "Local client (stdio)";
  const help =
    mode === "http"
      ? "Use this on another device or through a TLS proxy. It needs an assistant token — create one with Create assistant token."
      : "Runs on this computer as your user and needs no token or network endpoint.";
  return (
    <div className="cv-card overflow-hidden">
      <div className="px-3.5 py-2.5 border-b border-[var(--cv-rule)] bg-[var(--cv-surface)] flex flex-wrap items-center justify-between gap-2">
        <div className="inline-flex items-center border border-[var(--cv-rule)] rounded-[2px] bg-[var(--cv-surface-raised)] p-0.5 text-[12px]" role="tablist" aria-label="MCP client configuration type">
          {(
            [
              ["http", "Remote (HTTP)"],
              ["stdio", "Local (stdio)"],
            ] as const
          ).map(([id, label]) => (
            <button
              key={id}
              type="button"
              role="tab"
              aria-selected={mode === id}
              onClick={() => setMode(id)}
              className={`px-2.5 py-1 rounded-[2px] ${
                mode === id
                  ? "bg-[var(--cv-accent)] text-[var(--cv-accent-ink)] font-semibold"
                  : "text-[var(--cv-ink-muted)] hover:text-[var(--cv-ink)]"
              }`}
            >
              {label}
            </button>
          ))}
        </div>
        <button
          type="button"
          onClick={() => void copyText(key, snippet)}
          className="inline-flex items-center gap-1 text-[12px] px-2.5 py-1 rounded-[2px] border border-[var(--cv-rule)] bg-[var(--cv-surface-raised)] hover:border-[var(--cv-accent)]"
        >
          {copiedKey === key ? (
            <Check className="w-3 h-3 text-[var(--cv-gain)]" aria-hidden="true" />
          ) : (
            <Copy className="w-3 h-3" aria-hidden="true" />
          )}
          <span>{copiedKey === key ? "Copied" : `Copy ${mode === "http" ? "HTTP" : "stdio"} config`}</span>
        </button>
      </div>
      <div className="px-3.5 pt-2.5 text-[11.5px] text-[var(--cv-ink-muted)]">{help}</div>
      {copyFailedKey === key && (
        <p role="status" className="px-3.5 pt-1.5 text-[11px] text-[var(--cv-warning)]">
          Couldn&apos;t copy automatically — select the text and copy it by hand.
        </p>
      )}
      <pre className="p-3.5 font-mono-code text-[11.5px] overflow-x-auto" tabIndex={0} aria-label={title}>
        {snippet}
      </pre>
    </div>
  );
};
